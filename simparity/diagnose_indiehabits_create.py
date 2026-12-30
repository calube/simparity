"""Collect an unscored Apple comparison of navigation and content gesture scopes."""

import argparse
from pathlib import Path
import platform
import shutil
import subprocess
import sys
from tempfile import TemporaryDirectory
from uuid import UUID

from . import apple, collect, external_apple as reference


FIXTURES = collect.ROOT / "experiments/external/indiehabits"
METHODS = (
    "testCreateWithContentGesture",
    "testCreateWithNavigationGesture",
    "testCreateWithSimultaneousNavigationGesture",
)
SCOPES = ("content", "navigation", "simultaneous")
TRIALS = (1, 2, 3)
SELECTORS = tuple(f"CountertopUITests/CreateGestureUITests/{method}" for method in METHODS)
ASSERTION = "XCTAssertTrue failed - create.navigationButton"


def prepare(project: Path) -> dict[str, str]:
    shutil.copytree(collect.ROOT / "Countertop", project)
    sources = {
        "Countertop/CountertopApp.swift": "CreateGestureApp.swift",
        "CountertopUITests/CountertopUITests.swift": "CreateGestureUITests.swift",
    }
    for destination, source in sources.items():
        shutil.copyfile(FIXTURES / source, project / destination)
    return {path: collect.digest((project / path).read_bytes()) for path in sources}


def validate(results: dict, failures: dict) -> None:
    collect.require(set(results) == set(METHODS) and set(results.values()) <= {"pass", "fail"},
                    "Incomplete Create diagnostic inventory")
    collect.require(set(failures) == {name for name, outcome in results.items() if outcome == "fail"},
                    "Create diagnostic failures disagree with XCTest")
    for messages in failures.values():
        collect.require(len(messages) == 1 and messages[0].endswith(ASSERTION),
                        "Create diagnostic stopped before its button assertion")


def run(out: Path, *, trial: int | None = None) -> dict:
    collect.require(platform.system() == "Darwin" and platform.machine() == reference.REFERENCE_ARCHITECTURE,
                    "Create diagnostic requires the pinned native reference architecture")
    collect.require(trial is None or trial in TRIALS, "Unexpected Create diagnostic trial")
    trials = TRIALS if trial is None else (trial,)
    out.mkdir(parents=True, exist_ok=False)
    version, build = reference.REFERENCE_RUNTIME
    xcode, xcode_build = reference.REFERENCE_XCODE
    profile = {"device": reference.DEVICE, "runtime_version": version, "runtime_build": build,
               "xcode_version": xcode, "xcode_build": xcode_build, "architecture": reference.REFERENCE_ARCHITECTURE}
    report = {"kind": "indiehabits-create-gesture-diagnostic", "paired": False, "complete": False,
              "profile": profile, "samples": {}}
    if trial is not None:
        report.update(kind="indiehabits-create-gesture-trial", trial=trial)
    ledger = out / "diagnostic.json"
    devices = set()
    with TemporaryDirectory(prefix="simparity-create-") as scratch:
        project = Path(scratch) / "Countertop"
        report["fixture"] = prepare(project)
        collect.write(ledger, report)
        for trial_number in trials:
            folder = out / str(trial_number)
            observed = apple.run(project, folder, reference.DEVICE, 18, only_testing=SELECTORS,
                                 capture_counter_trace=True)
            meta = collect.read(folder / "apple.json")
            collect.require(all(meta.get(key) == value for key, value in profile.items()),
                            "Create diagnostic ran on a different Apple reference")
            udid = UUID(meta["udid"])
            collect.require(udid not in devices, "Create diagnostic simulator reused")
            devices.add(udid)
            validate(observed, meta["failure_messages"])
            trace = (folder / "counter-trace.log").read_bytes()
            traces = {}
            for scope in SCOPES:
                dismissals = trace.count(f"create.dismiss scope={scope}".encode())
                actions = trace.count(f"create.action scope={scope}".encode())
                collect.require(dismissals >= 1, "Missing Create diagnostic keyboard gesture trace")
                traces[scope] = {"dismissals": dismissals, "create_actions": actions}
            report["samples"][str(trial_number)] = {
                "results": observed,
                "gestures": traces,
                "files": {**collect.raw_hashes(folder, "apple"), "counter-trace.log": collect.digest(trace)},
                "native_result": reference.verify_xcresult(folder / "Countertop.xcresult"),
            }
            collect.write(ledger, report)
    report["complete"] = True
    collect.write(ledger, report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--out", required=True, type=Path)
    parser.add_argument("--trial", type=int, choices=TRIALS)
    args = parser.parse_args()
    try:
        run(args.out, trial=args.trial)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, subprocess.SubprocessError) as error:
        print(f"Incomplete Create diagnostic: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
