"""Compare two IndieHabits journeys from complete Linux and native Apple evidence."""

import argparse
from collections import Counter
import math
from pathlib import Path
import re
import sys
from uuid import UUID
from xml.etree import ElementTree as ET

from . import collect, compare, external_apple as reference, indiehabits_apple as app
from . import indiehabits_journeys_apple as apple, indiehabits_journeys_linux as linux, overlay


TRIALS = (1, 2, 3)
JOURNEYS = tuple(apple.METHODS)
SOURCE = {key: app.PIN[key] for key in ("revision", "source_sha256", "source_file_count")}
VALIDATED_PRODUCT = re.compile(
    rf"^Validate .+/Debug-iphonesimulator/{app.TARGET}\.app "
    rf"\(in target '{app.TARGET}' from project '{app.TARGET}'\)$",
    re.MULTILINE,
)


def native_trials(archives: list[Path]) -> tuple[list[dict], list[float]]:
    version, build = reference.REFERENCE_XCODE
    os_version, os_build = reference.REFERENCE_RUNTIME
    runtime = {"version": os_version, "buildversion": os_build}
    profile = {"architecture": reference.REFERENCE_ARCHITECTURE, "sdk_version": "18.5",
               "xcode_version": version, "xcode_build": build}
    observed, durations = [], []
    devices, roots = set(), set()
    for trial, folder in zip(TRIALS, archives, strict=True):
        if any(path.is_symlink() for path in folder.rglob("*")):
            raise RuntimeError("Unexpected symlink in IndieHabits Apple evidence")
        metadata = collect.read(folder / "result.json")
        artifacts = {name: overlay.sha(folder / name)
                     for name in ("build.log", "notification-scope/result.json", "journeys/result.json")}
        duration = metadata["collection_seconds"]
        if (metadata["schema_version"] != 1 or metadata["kind"] != "apple-build-reference"
                or metadata["outcome"] != "built" or metadata["source"] != SOURCE
                or metadata["profile"] != profile or metadata["paired"] is not False
                or metadata["build_exit"] != 0 or metadata["sha256"] != artifacts
                or type(duration) not in (int, float) or not math.isfinite(duration) or duration < 0):
            raise RuntimeError("Unexpected IndieHabits native build identity")
        build_log = (folder / "build.log").read_text(errors="replace").rstrip()
        if (len(VALIDATED_PRODUCT.findall(build_log)) != 1
                or not build_log.endswith("\n** BUILD SUCCEEDED **")):
            raise RuntimeError("Missing verified IndieHabits simulator build")
        proof = folder / "journeys"
        receipt = collect.read(proof / "result.json")
        files = {path.relative_to(proof).as_posix(): overlay.sha(path)
                 for path in proof.rglob("*") if path.is_file() and path != proof / "result.json"
                 and apple.BUNDLE not in path.relative_to(proof).parts}
        if (receipt["trial"] != trial or receipt["fixture_sha256"] != overlay.sha(apple.FIXTURE)
                or receipt["profile"] != {"device": reference.DEVICE, "os": os_version, "build": os_build}
                or receipt["journeys"] != metadata["journeys"] or set(receipt["journeys"]) != set(JOURNEYS)
                or receipt["sha256"] != files):
            raise RuntimeError("Incomplete IndieHabits native journey receipt")
        outcomes = {}
        for journey, outcome in receipt["journeys"].items():
            device = UUID(outcome["device"])
            native = reference.verify_xcresult(proof / journey / apple.BUNDLE)
            if device in devices or native in roots:
                raise RuntimeError("Reused IndieHabits simulator or native result")
            devices.add(device)
            roots.add(native)
            result = apple.replay(proof / journey, journey, str(device).upper(), runtime, outcome["exit"])
            if result != outcome["result"]:
                raise RuntimeError("IndieHabits receipt disagrees with the native assertion")
            outcomes[journey] = result
        observed.append(outcomes)
        durations.append(duration)
    return observed, durations


def classify(linux_results: list[dict], apple_results: list[dict]) -> dict:
    for platform in (linux_results, apple_results):
        if len(platform) != len(TRIALS) or any(set(row) != set(JOURNEYS) for row in platform):
            raise RuntimeError("Incomplete IndieHabits paired inventory")
    rows = {}
    for journey in JOURNEYS:
        left, right = (compare.stable([trial[journey] for trial in platform])
                       for platform in (linux_results, apple_results))
        if "skipped" in (left, right):
            raise RuntimeError("Skipped IndieHabits journey cannot be scored")
        label = "flaky" if "flaky" in (left, right) else compare.LABELS[left, right]
        rows[journey] = {"linux": left, "apple": right, "result": label}
    counts = Counter(row["result"] for row in rows.values())
    stable = sum(counts[label] for label in compare.LABELS.values())
    positive = counts["false_pass"] + counts["both_pass"]
    return {"rows": rows, "counts": dict(counts), "planned": len(JOURNEYS), "stable_pairs": stable,
            "confirmed_fraction": counts["both_pass"] / len(JOURNEYS) if stable else None,
            "false_pass_rate": counts["false_pass"] / positive if positive else None,
            "all_confirmed": counts["both_pass"] == len(JOURNEYS)}


def report(linux_directory: Path, apple_directories: list[Path]) -> dict:
    left = linux.replay_collection(linux_directory)
    right, native_seconds = native_trials(apple_directories)
    receipt = collect.read(linux_directory / "result.json")
    return {
        "schema_version": 1, "app": SOURCE, "fixture_sha256": receipt["fixture_sha256"],
        "runtime_build_sha256": receipt["runtime_build_sha256"],
        "collection_seconds": {"linux": [sample["collection_seconds"] for sample in receipt["samples"]],
                               "apple": native_seconds},
        **classify(left, right),
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--linux", type=Path, required=True)
    parser.add_argument("--apple", type=Path, nargs=len(TRIALS), required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        score = report(args.linux, args.apple)
        args.out.mkdir(parents=True, exist_ok=False)
        collect.write(args.out / "report.json", score)
        (args.out / "summary.md").write_text(compare.markdown(score))
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError, ET.ParseError) as error:
        print(f"Incomplete IndieHabits comparison: {error}", file=sys.stderr)
        return 2
    return 0 if score["all_confirmed"] else 1


if __name__ == "__main__":
    sys.exit(main())
