"""Measure agreement on a fixed set of behaviors. No denominator changes for missing probes."""
from collections import Counter
from uuid import UUID
from .collect import CASES, ROOT, SUITE, VARIANTS, contract, load, read, require
from .linux import parse_results

LABELS = {
    ("pass", "pass"): "both_pass",
    ("fail", "pass"): "linux_gap",
    ("pass", "fail"): "false_pass",
    ("fail", "fail"): "both_fail",
}


def stable(values):
    if values is None:
        return "missing"
    require(len(values) == SUITE["trials"] and set(values) <= {"pass", "fail", "skip"},
            "Missing trial or invalid status")
    if "skip" in values:
        return "skipped"
    return values[0] if len(set(values)) == 1 else "flaky"


def compare(linux, apple):
    require(linux is not None or apple is not None, "Provide at least one evidence directory")
    for run in (linux, apple):
        if run is not None:
            require(set(run) == set(CASES), "Incomplete inventory")
    rows = {}
    for probe in CASES:
        left, right = [stable(run[probe] if run is not None else None) for run in (linux, apple)]
        if "missing" in (left, right):
            result = "unpaired"
        elif "skipped" in (left, right):
            result = "skipped"
        elif "flaky" in (left, right):
            result = "flaky"
        else:
            result = LABELS[left, right]
        rows[probe] = {"linux": left, "apple": right, "result": result}
    counts = Counter(row["result"] for row in rows.values())
    paired = sum(counts[k] for k in LABELS.values())
    positive = counts["false_pass"] + counts["both_pass"]
    return {
        "rows": rows, "counts": dict(counts), "planned": len(CASES), "stable_pairs": paired,
        "confirmed_fraction": counts["both_pass"] / len(CASES) if paired else None,
        "false_pass_rate": counts["false_pass"] / positive if positive else None,
        "all_confirmed": counts["both_pass"] == len(CASES)
    }


def report(linux_path, apple_path, *, sp001=False, sp002=False):
    require(not (sp001 or sp002) or linux_path is not None, "Overlays require Linux evidence")
    observations, versions = {}, {}
    for backend, path in [("linux", linux_path), ("apple", apple_path)]:
        if path is not None:
            observations[backend], versions[backend] = load(
                path, backend, sp001=sp001 and backend == "linux", sp002=sp002 and backend == "linux")
    result = compare(observations.get("linux"), observations.get("apple"))
    return {**result, "versions": versions, "contract": contract(), "observations": observations}


def validate_stock(stock, linux_path):
    """Require the live control arm to reproduce every published v1 observation."""
    reference = read(ROOT / "evidence/paired-v1/report.json")
    require(stock["contract"] == reference["contract"], "Stock v1 contract changed")
    require(stock["observations"] == reference["observations"], "Stock v1 observations changed")
    # The score alone cannot distinguish a stalled timer from a missing label.
    for trial in range(1, SUITE["trials"] + 1):
        for variant in VARIANTS:
            key = f"{trial}-{variant}"
            _, failures = parse_results(linux_path / key)
            messages = failures.get(CASES["timer.stack"], [])
            require(len(messages) == 1 and messages[0].startswith("XCTAssertNotEqual failed:")
                    and messages[0].rstrip().endswith(" - timer.didNotAdvance"),
                    f"Stock timer stall not reproduced: {key}")


def validate_builds(before, after, left, right):
    """A runtime comparison needs separate samples on matching profiles."""
    old, new = (dict(run["versions"]["linux"]) for run in (before, after))
    require(old.pop("overlay")["library_sha256"] != new.pop("overlay")["library_sha256"],
            "Baseline and candidate have the same library")
    require(old == new, "Linux environment changed between builds")

    def identities(path):
        samples = read(path / "run.json")["samples"].values()
        # The overlay manifest differs even when the test output was copied.
        outputs = {tuple(sorted((k, v) for k, v in row["files"].items() if k != "linux.json"))
                   for row in samples}
        return {UUID(row["id"]) for row in samples}, outputs

    old_ids, old_outputs = identities(left)
    new_ids, new_outputs = identities(right)
    require(old_ids.isdisjoint(new_ids), "Linux samples reused across builds")
    require(old_outputs.isdisjoint(new_outputs), "Linux evidence reused across builds")


def validate_dismissal(before, linux_path):
    """SP-001 must reproduce the known stale presentation buttons and nothing else."""
    sheet = "presentation.dismissal"
    cover = "presentation.coverReturn"
    expected_failures = {sheet}
    if cover in CASES:
        expected_failures.add(cover)
    for probe in CASES:
        expected = "fail" if probe in expected_failures else "pass"
        require(before["observations"]["linux"][probe] == [expected] * SUITE["trials"],
                f"SP-001 baseline changed: {probe}")
    # Both methods have one final XCTAssertFalse after their success label appears.
    for probe in expected_failures:
        for trial in range(1, SUITE["trials"] + 1):
            for variant in VARIANTS:
                key = f"{trial}-{variant}"
                _, failures = parse_results(linux_path / key)
                require(failures.get(CASES[probe]) == ["XCTAssertFalse failed"],
                        f"Stale presentation not reproduced: {probe}: {key}")


def markdown(data):
    def display(number):
        return "unmeasured" if number is None else f"{number:.1%}"
    title = "All probes confirmed" if data["all_confirmed"] else "Compatibility unconfirmed"
    lines = [
        f"## {title}", "",
        f"Stable paired probes **{data['stable_pairs']} / {data['planned']}**  ",
        f"Confirmed share **{display(data['confirmed_fraction'])}**  ",
        f"False pass rate **{display(data['false_pass_rate'])}**", "",
        "| Probe | Linux | Apple | Classification |", "| --- | --- | --- | --- |",
    ]
    if data.get("versions", {}).get("linux", {}).get("overlay"):
        name = data["versions"]["linux"]["overlay"]["name"]
        lines.insert(2, f"**Linux runtime** · isim 0.36.0 with the {name} SwiftUI patch  ")
    for key, row in data["rows"].items():
        lines.append(f"| `{key}` | {row['linux']} | {row['apple']} | {row['result']} |")
    return "\n".join(lines) + "\n"
