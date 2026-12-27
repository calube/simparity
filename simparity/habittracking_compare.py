"""Replay the fixed HabitTracking journeys from complete, same-attempt artifacts."""
import argparse
from collections import Counter
from contextlib import closing
import math
from pathlib import Path
import plistlib
import re
import sqlite3
import sys
from uuid import UUID
from xml.parsers.expat import ExpatError

from . import collect, compare, external_apple, habittracking_journeys_apple as apple
from . import habittracking_journeys_linux as linux, habittracking_linux as compiler, overlay


TRIALS = (1, 2, 3)
JOURNEYS = tuple(apple.METHODS)
APP = {key: compiler.PIN[key] for key in ("revision", "source_sha256", "source_file_count")}
LIFECYCLE = re.compile(
    r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}) "
    r"HabitTracking\[(\d+):[0-9a-fA-F]+\] isim: "
    r"(launching HabitTracking \(com\.bozdemir\.HabitTracking\) on iPhone 15|application terminated)$",
    re.MULTILINE,
)


def _verify_files(directory: Path, expected: dict, *, apple_bundle: bool = False) -> None:
    actual = {}
    for path in directory.rglob("*"):
        relative = path.relative_to(directory)
        collect.require(not path.is_symlink(), f"Unexpected HabitTracking artifact symlink: {relative}")
        if relative == Path("result.json") or (apple_bundle and "HabitTracking.xcresult" in relative.parts):
            continue
        if path.is_file():
            actual[relative.as_posix()] = overlay.sha(path)
    collect.require(actual and actual == expected, "HabitTracking artifact bytes do not match")


def _verify_xcresult(bundle: Path) -> str:
    message = f"Incomplete HabitTracking XCResult: {bundle.parent.name}"
    try:
        with (bundle / "Info.plist").open("rb") as plist:
            root = plistlib.load(plist)["rootId"]["hash"]
        with (bundle / "database.sqlite3").open("rb") as database:
            header = database.read(16)
    except (OSError, KeyError, TypeError, ValueError, ExpatError) as error:
        raise ValueError(message) from error
    collect.require(header == b"SQLite format 3\0", message)
    collect.require(isinstance(root, str) and re.fullmatch(r"0~[A-Za-z0-9_-]+={0,2}", root), message)
    for prefix in ("data.", "refs."):
        blob = bundle / "Data" / (prefix + root)
        collect.require(blob.is_file() and blob.stat().st_size > 0, message)
    return root


def _verify_native_outcome(bundle: Path, journey: str, device: str, profile: dict, outcome: str) -> None:
    database = (bundle / "database.sqlite3").absolute().as_uri()
    try:
        with closing(sqlite3.connect(database + "?mode=ro&immutable=1", uri=True)) as connection:
            connection.execute("PRAGMA trusted_schema = OFF")
            destinations = connection.execute("""
                SELECT device.identifier, device.modelName, destination.architecture,
                       device.operatingSystemVersionWithBuildNumber
                FROM RunDestinations AS destination
                LEFT JOIN Devices AS device ON device.rowid = destination.device_fk
            """).fetchmany(2)
            results = connection.execute("""
                SELECT test.identifier, run.result
                FROM TestCaseRuns AS run
                LEFT JOIN TestCases AS test ON test.rowid = run.testCase_fk
            """).fetchmany(2)
    except sqlite3.DatabaseError as error:
        raise ValueError("Cannot read the HabitTracking native XCTest result") from error
    expected_device = (device, profile["device"], profile["architecture"], f"{profile['os']} ({profile['build']})")
    expected_test = f"{apple.CLASS}/{apple.METHODS[journey]}()"
    expected_result = {"pass": "Success", "fail": "Failure"}[outcome]
    collect.require(destinations == [expected_device] and results == [(expected_test, expected_result)],
                    "HabitTracking native XCResult disagrees with the XCTest export")


def _elapsed(record: dict) -> float:
    value = record["collection_seconds"]
    collect.require(type(value) in (float, int) and math.isfinite(value) and value >= 0,
                    "HabitTracking collection timing is invalid")
    return value


def _launch_identity(log: Path) -> tuple[str, str]:
    events = LIFECYCLE.findall(log.read_text(errors="replace"))
    collect.require(len(events) == 2 and events[0][2].startswith("launching ")
                    and events[1][2] == "application terminated" and events[0][1] == events[1][1],
                    f"Expected one matching HabitTracking launch and termination: {log.name}")
    started, pid, _ = events[0]
    return started, pid


def _verify_linux_compile(folder: Path) -> None:
    typecheck_log = folder / "compile/typecheck.log"
    build_log = folder / "compile/build.log"
    collect.require(typecheck_log.is_file() and build_log.is_file(),
                    "Missing HabitTracking compiler logs")
    typecheck = typecheck_log.read_text(errors="replace")
    build = build_log.read_text(errors="replace")
    collect.require(compiler.MISSING_DATA not in typecheck and compiler.MISSING_DATA not in build,
                    "HabitTracking compiler still reports the missing Foundation declaration")
    completed = re.findall(r"^isim build: done: /[^\n]+/build/HabitTracking\.app$",
                           build, re.MULTILINE)
    collect.require(len(completed) == 1, "HabitTracking Linux build did not complete")


def _linux(directory: Path, sp002: Path) -> tuple[list, list]:
    root = collect.read(directory / "result.json")
    collect.require(root["schema_version"] == 1 and root["backend"] == "linux"
                    and root["paired"] is False and root["app"] == APP,
                    "Unexpected HabitTracking Linux identity")
    _, runtime = collect.load(sp002, "linux", sp002=True)
    collect.require(root["profile"] == {
        "device": "iphone15", "os_major": 18, "architecture": "x86_64",
        "overlay": runtime["overlay"], "header_sha256": compiler.CANDIDATE_HEADER,
        "patch_sha256": overlay.sha(compiler.PATCH),
    }, "HabitTracking Linux runtime does not match the measured overlay")
    collect.require(len(root["samples"]) == len(TRIALS), "Incomplete HabitTracking Linux trials")
    outcomes, timings, launches = [], [], set()
    for trial, declared in zip(TRIALS, root["samples"], strict=True):
        folder = directory / f"trial-{trial}"
        sample = collect.read(folder / "result.json")
        collect.require(sample == declared and type(sample["trial"]) is int and sample["trial"] == trial,
                        "Unexpected HabitTracking Linux trial identity")
        hashes = sample["sha256"]
        _verify_files(folder, hashes)
        _verify_linux_compile(folder)
        for journey, logs in linux.LAUNCHES.items():
            for name in logs:
                log = f"{journey}/{name}.log"
                collect.require(log in hashes, f"Missing HabitTracking launch log: {log}")
                identity = _launch_identity(folder / log)
                collect.require(identity not in launches, "HabitTracking Linux launch reused")
                launches.add(identity)
        replay = linux.replay(folder)
        collect.require(replay == sample["journeys"], "HabitTracking Linux observation disagrees")
        outcomes.append(replay)
        timings.append(_elapsed(sample))
    return outcomes, timings


def _apple(directories: list[Path]) -> tuple[list, list]:
    collect.require(len(directories) == len(TRIALS), "Incomplete HabitTracking Apple trials")
    version, build = external_apple.REFERENCE_XCODE
    os_version, os_build = external_apple.REFERENCE_RUNTIME
    runtime = {"version": os_version, "buildversion": os_build}
    profile = {"device": external_apple.DEVICE, "os": os_version, "build": os_build,
               "architecture": external_apple.REFERENCE_ARCHITECTURE,
               "xcode_version": version, "xcode_build": build}
    outcomes, timings, devices = [], [], set()
    native_roots = set()
    for trial, folder in zip(TRIALS, directories, strict=True):
        record = collect.read(folder / "result.json")
        collect.require(record["schema_version"] == 1 and record["paired"] is False
                        and record["backend"] == "apple" and record["app"] == APP
                        and type(record["trial"]) is int and record["trial"] == trial
                        and record["profile"] == profile and record["fixture_sha256"] == overlay.sha(apple.FIXTURE),
                        "Unexpected HabitTracking Apple trial identity")
        _verify_files(folder, record["sha256"], apple_bundle=True)
        collect.require(set(record["journeys"]) == set(JOURNEYS), "Incomplete HabitTracking Apple journeys")
        observed = {}
        for journey, declared in record["journeys"].items():
            device = UUID(declared["device"])
            collect.require(device not in devices, "HabitTracking Apple simulator reused")
            devices.add(device)
            raw = folder / journey
            root = _verify_xcresult(raw / "HabitTracking.xcresult")
            collect.require(root not in native_roots, "HabitTracking native XCResult reused")
            native_roots.add(root)
            result = apple._result(collect.read(raw / "tests.json"), journey,
                                   str(device).upper(), runtime, declared["exit"])
            _verify_native_outcome(raw / "HabitTracking.xcresult", journey, str(device).upper(), profile, result)
            apple._replay(raw / "attachments", journey, result, str(device).upper())
            collect.require(result == declared["result"], "HabitTracking Apple observation disagrees")
            observed[journey] = result
        outcomes.append(observed)
        timings.append(_elapsed(record))
    return outcomes, timings


def report(linux_dir: Path, sp002: Path, apple_dirs: list[Path]) -> dict:
    left, linux_times = _linux(linux_dir, sp002)
    right, apple_times = _apple(apple_dirs)
    rows = {}
    for journey in JOURNEYS:
        l, r = [compare.stable([sample[journey] for sample in samples]) for samples in (left, right)]
        classification = "flaky" if "flaky" in (l, r) else compare.LABELS[l, r]
        rows[journey] = {"linux": l, "apple": r, "result": classification}
    counts = Counter(row["result"] for row in rows.values())
    stable = sum(counts[label] for label in compare.LABELS.values())
    positive = counts["false_pass"] + counts["both_pass"]
    return {
        "schema_version": 1, "app": APP, "rows": rows, "counts": dict(counts),
        "planned": len(JOURNEYS), "stable_pairs": stable,
        "confirmed_fraction": counts["both_pass"] / len(JOURNEYS) if stable else None,
        "false_pass_rate": counts["false_pass"] / positive if positive else None,
        "all_confirmed": counts["both_pass"] == len(JOURNEYS),
        "collection_seconds": {"linux": linux_times, "apple": apple_times},
    }


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--linux", type=Path, required=True)
    parser.add_argument("--sp002", type=Path, required=True)
    parser.add_argument("--apple", type=Path, nargs=3, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = report(args.linux, args.sp002, args.apple)
        args.out.mkdir(parents=True, exist_ok=False)
        collect.write(args.out / "report.json", result)
        (args.out / "summary.md").write_text(compare.markdown(result))
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError) as error:
        print(f"Incomplete HabitTracking comparison: {error}", file=sys.stderr)
        return 2
    return int(not result["all_confirmed"])


if __name__ == "__main__":
    sys.exit(main())
