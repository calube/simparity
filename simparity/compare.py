"""Measure agreement on a fixed set of behaviors. No denominator changes for missing probes."""
from collections import Counter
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


def report(linux_path, apple_path, *, sp001=False):
    require(not sp001 or linux_path is not None, "SP-001 requires Linux evidence")
    observations, versions = {}, {}
    for backend, path in [("linux", linux_path), ("apple", apple_path)]:
        if path is not None:
            observations[backend], versions[backend] = load(path, backend, sp001=sp001 and backend == "linux")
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
        lines.insert(2, "**Linux runtime** · isim 0.36.0 with the SP-001 SwiftUI patch  ")
    for key, row in data["rows"].items():
        lines.append(f"| `{key}` | {row['linux']} | {row['apple']} | {row['result']} |")
    return "\n".join(lines) + "\n"
