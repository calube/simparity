"""Collect one real ViewLifecycle reference sample with a separate XCUITest host."""
from __future__ import annotations

import argparse
from contextlib import closing, suppress
import json
from pathlib import Path
import platform
import plistlib
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import time
from uuid import UUID, uuid4
from xml.parsers.expat import ExpatError

from . import apple, collect, external


ROOT = Path(__file__).resolve().parents[1]
PROBE = ROOT / "experiments/external/ViewLifecycleUITests.swift"
BUNDLE_ID = "net.oleb.ViewLifecycle"
DEVICE = "iPhone 15"
TESTS = {"testConditionalContent": "conditional-content", "testElapsedTime": "elapsed-time"}
REFERENCE_RUNTIME = ("18.6", "22G86")
REFERENCE_XCODE = ("16.4", "16F6")
REFERENCE_ARCHITECTURE = "x86_64"
XCTEST_BUDGET = 900
APPLICATION_RELATIVE_PRESS = b"app.coordinate(withNormalizedOffset: offset).press(forDuration: 0.05)"
SWITCH_RELATIVE_PRESS = b"""let switchOffset = CGVector(dx: (actuator.x - switchFrame.minX) / switchFrame.width,
                                    dy: (actuator.y - switchFrame.minY) / switchFrame.height)
        toggle.coordinate(withNormalizedOffset: switchOffset).press(forDuration: 0.05)"""


def _prepare_probe(path: Path, *, application_relative_press: bool) -> str:
    source = PROBE.read_bytes()
    if application_relative_press:
        collect.require(source.count(SWITCH_RELATIVE_PRESS) == 1, "ViewLifecycle switch press fixture changed")
        source = source.replace(SWITCH_RELATIVE_PRESS, APPLICATION_RELATIVE_PRESS)
    path.write_bytes(source)
    return collect.digest(source)


def verify_xcresult(bundle: Path) -> str:
    message = f"Incomplete {bundle.stem} XCResult: {bundle.parent.name}"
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


def verify_native_outcome(bundle: Path, test: str, device: str, profile: dict, outcome: str) -> None:
    verify_native_outcomes(bundle, {test: outcome}, device, profile)


def verify_native_outcomes(bundle: Path, outcomes: dict[str, str], device: str, profile: dict) -> None:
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
            """).fetchmany(len(outcomes) + 1)
    except sqlite3.DatabaseError as error:
        raise ValueError(f"Cannot read the {bundle.stem} native XCTest result") from error
    expected_device = (device, profile["device"], profile["architecture"], f"{profile['os']} ({profile['build']})")
    native_status = {"pass": "Success", "fail": "Failure"}
    expected_results = {(test, native_status[outcome]) for test, outcome in outcomes.items()}
    collect.require(destinations == [expected_device] and len(results) == len(expected_results)
                    and set(results) == expected_results,
                    f"{bundle.stem} native XCResult disagrees with the XCTest export")


def _test_identifiers(nodes):
    for node in nodes:
        if node["nodeType"] == "Test Case":
            yield node["nodeIdentifier"].removesuffix("()")
        yield from _test_identifiers(node.get("children", []))


def validate_xcresult(report: dict, exit_code: int, udid: str, runtime: dict, *,
                      expected_architecture: str | None = None) -> dict:
    devices = report["devices"]
    if len(devices) != 1:
        raise RuntimeError("Expected exactly one simulator in the external XCResult")
    actual = devices[0]
    if (
        actual["platform"] != "iOS Simulator" or actual["deviceId"].upper() != udid
        or actual["modelName"] != DEVICE or actual["osBuildNumber"] != runtime["buildversion"]
        or actual["osVersion"] != runtime["version"]
        or (expected_architecture is not None and actual["architecture"] != expected_architecture)
    ):
        raise RuntimeError("External XCResult device does not match the selected simulator")
    outcomes, failures = apple.parse_results(report)
    if set(outcomes) != TESTS.keys() or "skip" in outcomes.values():
        raise RuntimeError("Incomplete external XCTest journey inventory")
    identifiers = set(_test_identifiers(report["testNodes"]))
    if identifiers != {f"ViewLifecycleUITests/{method}" for method in TESTS}:
        raise RuntimeError("Unexpected external XCTest identifier")
    if exit_code != (65 if failures else 0):
        raise RuntimeError("External XCTest assertions disagree with xcodebuild exit status")
    return {TESTS[test]: outcome for test, outcome in outcomes.items()}


def _observation_matches(journey: str, payload: object) -> bool:
    if journey == "conditional-content":
        if not isinstance(payload, list) or len(payload) != 2 or any(
            not isinstance(state, dict) or set(state) != {"switchOn", "branch"}
            or type(state["switchOn"]) is not bool or not isinstance(state["branch"], str)
            for state in payload
        ):
            raise RuntimeError("Invalid ViewLifecycle switch observations")
        return payload == [{"switchOn": True, "branch": "on"}, {"switchOn": False, "branch": "off"}]
    if not isinstance(payload, dict) or set(payload) != {"@State", "onAppear"} or any(
        not isinstance(values, list) or len(values) != 2
        or any(type(value) is not int or value < 0 for value in values)
        for values in payload.values()
    ):
        raise RuntimeError("Invalid ViewLifecycle timer observations")
    return all(after > before for before, after in payload.values())


def validate_attachments(directory: Path, outcomes: dict, udid: str) -> None:
    """Replay the two Swift assertions against their exported observations."""
    identifiers = {f"ViewLifecycleUITests/{method}": journey for method, journey in TESTS.items()}
    observations = {}
    filenames = set()
    for test in collect.read(directory / "manifest.json"):
        identifier = test["testIdentifier"].removesuffix("()")
        for attachment in test["attachments"]:
            name = attachment["suggestedHumanReadableName"]
            if not name.startswith("ViewLifecycle_"):
                continue
            journey = identifiers.get(identifier)
            filename = attachment["exportedFileName"]
            if (journey is None or not name.endswith("." + journey) or journey in observations
                    or attachment["deviceId"].upper() != udid or filename in filenames
                    or Path(filename).name != filename or Path(filename).suffix != ".json"):
                raise RuntimeError("Unexpected ViewLifecycle observation identity")
            path = directory / filename
            if path.is_symlink():
                raise RuntimeError("ViewLifecycle observations must be regular files")
            observations[journey] = _observation_matches(journey, collect.read(path))
            filenames.add(filename)
    if set(observations) != set(TESTS.values()):
        raise RuntimeError("Missing ViewLifecycle observations")
    if {key: "pass" if passed else "fail" for key, passed in observations.items()} != outcomes:
        raise RuntimeError("ViewLifecycle observations disagree with XCTest outcomes")


def _log(command: list, path: Path, timeout: int | float) -> int:
    with path.open("x") as stream:
        return apple._invoke(command, log=stream, timeout=timeout).returncode


def run(manifest: dict, checkout: Path, output: Path, *, require_pilot_profile: bool = False,
        application_relative_press: bool = False) -> dict:
    collection_started = time.monotonic()
    checkout, output = checkout.resolve(), output.resolve()
    if checkout == output or checkout in output.parents:
        raise RuntimeError("Apple output must be outside the external checkout")
    if manifest["id"] != "ole-swiftui-view-lifecycle" or set(TESTS.values()) != {
        journey["id"] for journey in manifest["journeys"]
    }:
        raise RuntimeError("This Apple test host only supports the two ViewLifecycle journeys")
    output.mkdir(parents=True, exist_ok=False)
    source = external.verify_checkout(checkout, manifest)
    version = apple._invoke(["xcodebuild", "-version"]).stdout.strip()
    match = re.fullmatch(r"Xcode (\S+)\s+Build version (\S+)", version)
    if not match or tuple(map(int, match[1].split("."))) < (16, 3):
        raise RuntimeError("Xcode 16.3 or newer is required for the ViewLifecycle test host")
    if require_pilot_profile and (
        match.groups() != REFERENCE_XCODE or platform.machine() != REFERENCE_ARCHITECTURE
    ):
        raise RuntimeError("ViewLifecycle replication requires the pilot Xcode build and architecture")
    simctl = ["xcrun", "simctl"]
    listing = apple._invoke([*simctl, "list", "--json"], timeout=240)
    runtime, model = apple._destination(
        json.loads(listing.stdout), DEVICE, manifest["os_major"],
        runtime_pin=REFERENCE_RUNTIME if require_pilot_profile else None,
    )
    created = apple._invoke([*simctl, "create", f"ViewLifecycle-{uuid4().hex[:12]}",
                             model, runtime["identifier"]])
    udid = str(UUID(created.stdout.strip())).upper()
    destination = f"platform=iOS Simulator,id={udid}"
    try:
        if _log([*simctl, "bootstatus", udid, "-b"], output / "boot.log", 420):
            raise RuntimeError("External simulator failed to boot")
        with tempfile.TemporaryDirectory(prefix="simparity-view-lifecycle-") as scratch:
            work = Path(scratch)
            derived = work / "app-derived"
            start = time.monotonic()
            if _log([
                "xcodebuild", "build", "-project", checkout / manifest["project"],
                "-scheme", manifest["scheme"], "-configuration", "Debug",
                "-destination", destination, "-derivedDataPath", derived, "CODE_SIGNING_ALLOWED=NO",
            ], output / "build.log", 600):
                raise RuntimeError("Unchanged ViewLifecycle failed to build")
            build_seconds = round(time.monotonic() - start, 3)
            if external.verify_checkout(checkout, manifest) != source:
                raise RuntimeError("ViewLifecycle source changed during the Xcode build")
            app = derived / "Build/Products/Debug-iphonesimulator" / Path(manifest["app"]).name
            with (app / "Info.plist").open("rb") as info:
                if plistlib.load(info)["CFBundleIdentifier"] != BUNDLE_ID:
                    raise RuntimeError("Unexpected ViewLifecycle app bundle identifier")
            apple._invoke([*simctl, "install", udid, app], timeout=120)
            host = work / "host"
            shutil.copytree(ROOT / "Countertop", host)
            probe_sha256 = _prepare_probe(host / "CountertopUITests" / PROBE.name,
                                          application_relative_press=application_relative_press)
            bundle = output / "ViewLifecycle.xcresult"
            command = [
                "-project", host / "Countertop.xcodeproj",
                "-scheme", "Countertop", "-destination", destination,
                "-parallel-testing-enabled", "NO", "-derivedDataPath", work / "test-derived",
            ]
            start = time.monotonic()
            if _log(["xcodebuild", "build-for-testing", *command], output / "test-build.log", XCTEST_BUDGET):
                raise RuntimeError("ViewLifecycle test host did not build")
            built = time.monotonic()
            remaining = XCTEST_BUDGET - (built - start)
            if remaining <= 0:
                raise RuntimeError("ViewLifecycle test host exhausted the XCTest budget")
            code = _log([
                "xcodebuild", "test-without-building", *command,
                "-only-testing:CountertopUITests/ViewLifecycleUITests", "-resultBundlePath", bundle,
            ], output / "xcodebuild.log", remaining)
            finished = time.monotonic()
            test_seconds = round(finished - start, 3)
            test_host_build_seconds = round(built - start, 3)
            test_execution_seconds = round(finished - built, 3)
        if code not in (0, 65) or not (bundle / "Info.plist").is_file():
            raise RuntimeError(f"No usable external XCResult (xcodebuild exit {code})")
        raw = apple._invoke(["xcrun", "xcresulttool", "get", "test-results", "tests",
                             "--path", bundle]).stdout
        (output / "tests.json").write_text(raw)
        report = collect.read(output / "tests.json")
        outcomes = validate_xcresult(
            report, code, udid, runtime,
            expected_architecture=REFERENCE_ARCHITECTURE if require_pilot_profile else None,
        )
        apple._invoke(["xcrun", "xcresulttool", "export", "attachments",
                       "--path", bundle, "--output-path", output / "attachments"])
        validate_attachments(output / "attachments", outcomes, udid)
        profile = {"device": DEVICE, "udid": udid, "os": runtime["version"],
                   "build": runtime["buildversion"], "architecture": report["devices"][0]["architecture"],
                   "xcode_version": match[1], "xcode_build": match[2]}
        verify_xcresult(bundle)
        verify_native_outcomes(bundle, {
            f"ViewLifecycleUITests/{method}()": outcomes[journey] for method, journey in TESTS.items()
        }, udid, profile)
        if external.verify_checkout(checkout, manifest) != source:
            raise RuntimeError("ViewLifecycle source changed during reference collection")
        result = {
            "schema_version": 1, "backend": "apple", "paired": False, "outcome": "reference_sample",
            "app": {"revision": manifest["revision"], "source_sha256": source[0], "source_file_count": source[1]},
            "profile": profile,
            "test_exit": code, "build_seconds": build_seconds, "test_seconds": test_seconds,
            "test_host_build_seconds": test_host_build_seconds, "test_execution_seconds": test_execution_seconds,
            "journeys": outcomes,
        }
        if application_relative_press:
            result.update(outcome="diagnostic_sample", diagnostic="application-relative-press",
                          probe_sha256=probe_sha256)
    finally:
        with suppress(RuntimeError):
            apple._invoke([*simctl, "shutdown", udid])
        apple._invoke([*simctl, "delete", udid])
    result["collection_seconds"] = round(time.monotonic() - collection_started, 3)
    (output / "result.json").write_text(json.dumps(result, indent=2, sort_keys=True) + "\n")
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--manifest", type=Path, required=True)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--require-pilot-profile", action="store_true",
                        help="Require the iOS runtime, Xcode build and architecture of the pilot")
    parser.add_argument("--application-relative-press", action="store_true",
                        help="Collect an unscored press anchored to the application's frame")
    args = parser.parse_args()
    try:
        result = run(
            external.load_manifest(args.manifest), args.checkout, args.out,
            require_pilot_profile=args.require_pilot_profile,
            application_relative_press=args.application_relative_press,
        )
    except (RuntimeError, OSError, ValueError, KeyError, TypeError, AttributeError,
            subprocess.SubprocessError) as exc:
        print(f"Incomplete ViewLifecycle Apple evidence: {exc}", file=sys.stderr)
        return 2
    print(json.dumps(result, sort_keys=True))
    return 1 if "fail" in result["journeys"].values() else 0


if __name__ == "__main__":
    sys.exit(main())
