"""Collect the two HabitTracking journeys on separate Apple simulators."""
import argparse
from collections.abc import Callable
import math
from contextlib import suppress
import json
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time
from uuid import UUID, uuid4

from . import apple, collect, external, external_apple, habittracking_observations as probe, overlay
from .habittracking_apple import BUNDLE_ID, REVISION, SOURCE_FILES, SOURCE_SHA256


METHODS = {"save": "testSaveThenRelaunch", "completion": "testCompletionThenRelaunch"}
CLASS = "HabitTrackingUITests"
FIXTURE = external_apple.ROOT / f"experiments/external/habittracking/{CLASS}.swift"
PIN = {"revision": REVISION, "source_sha256": SOURCE_SHA256,
       "source_file_count": SOURCE_FILES, "build_output": "build"}


def _matches(journey: str, value: dict) -> bool:
    if journey == "save":
        if (not isinstance(value, dict) or set(value) != {"listEntries"}
                or not isinstance(value["listEntries"], list) or len(value["listEntries"]) != 3
                or any(type(n) is not int or n < 0 for n in value["listEntries"])):
            raise RuntimeError("Invalid HabitTracking save observation")
        return value["listEntries"] == [0, 1, 1]

    expected = {
        "target": [{"title": probe.TARGET, "count": n} for n in (0, 2, 2)],
        "control": [{"title": probe.CONTROL, "count": 0}] * 2,
    }
    if not isinstance(value, dict) or value.keys() != expected.keys() or any(
        not isinstance(value[key], list) or len(value[key]) != len(readings)
        or any(not isinstance(row, dict) or set(row) != {"title", "count"}
               or not isinstance(row["title"], str) or type(row["count"]) is not int
               for row in value[key])
        for key, readings in expected.items()
    ):
        raise RuntimeError("Invalid HabitTracking completion observation")
    return value == expected


def _result(report: dict, journey: str, udid: str, runtime: dict, code: int) -> str:
    expected_device = {
        "platform": "iOS Simulator", "modelName": external_apple.DEVICE,
        "osBuildNumber": runtime["buildversion"], "osVersion": runtime["version"],
        "architecture": external_apple.REFERENCE_ARCHITECTURE,
    }
    devices = report["devices"]
    if (len(devices) != 1 or devices[0]["deviceId"].upper() != udid
            or any(devices[0].get(k) != v for k, v in expected_device.items())):
        raise RuntimeError("Unexpected HabitTracking XCResult device")
    method = METHODS[journey]
    outcomes, failures = apple.parse_results(report)
    identifiers = list(external_apple._test_identifiers(report["testNodes"]))
    if identifiers != [f"{CLASS}/{method}"] or set(outcomes) != {method} or outcomes[method] == "skip":
        raise RuntimeError("Incomplete HabitTracking XCTest inventory")
    if code != (65 if failures else 0):
        raise RuntimeError("HabitTracking XCTest disagrees with xcodebuild exit status")
    if failures and (len(failures[method]) != 1 or f"habittracking.{journey}" not in failures[method][0]):
        raise RuntimeError("HabitTracking test failed before a declared assertion")
    return outcomes[method]


def _replay(directory: Path, journey: str, outcome: str, udid: str) -> None:
    expected_id = f"{CLASS}/{METHODS[journey]}"
    found = []
    for test in collect.read(directory / "manifest.json"):
        identifier = test["testIdentifier"].removesuffix("()")
        for a in test["attachments"]:
            name = a["suggestedHumanReadableName"]
            if not name.startswith("HabitTracking_"):
                continue
            filename = a["exportedFileName"]
            if (identifier != expected_id or a["deviceId"].upper() != udid
                    or not name.endswith("." + journey) or Path(filename).name != filename
                    or Path(filename).suffix != ".json"):
                raise RuntimeError("Unexpected HabitTracking observation identity")
            path = directory / filename
            if path.is_symlink() or not path.is_file():
                raise RuntimeError("Missing regular HabitTracking observation")
            found.append(_matches(journey, collect.read(path)))
    if len(found) != 1:
        raise RuntimeError("Expected one HabitTracking observation")
    if found[0] != (outcome == "pass"):
        raise RuntimeError("HabitTracking observation disagrees with the XCTest")


def _journey(build_app: Callable[[Path], Path], run_test: Callable[[Path, str, str, Path], int],
             output: Path, journey: str, runtime: dict, model: str) -> dict:
    output.mkdir()
    simctl = ["xcrun", "simctl"]
    created = apple._invoke([*simctl, "create", f"HabitTracking-{uuid4().hex[:12]}",
                             model, runtime["identifier"]])
    device = str(UUID(created.stdout.strip())).upper()
    bundle = output / "HabitTracking.xcresult"
    try:
        boot_log = output / "boot.log"
        boot_exit = external_apple._log([*simctl, "bootstatus", device, "-b"], boot_log, 420)
        if "Data Migration Failed" in boot_log.read_text(errors="replace"):
            raise RuntimeError("HabitTracking simulator data migration failed, see boot.log")
        if boot_exit:
            raise RuntimeError("HabitTracking simulator failed to boot")
        app = build_app(output)
        try:
            if external_apple._log([*simctl, "install", device, app], output / "install.log", 120):
                raise RuntimeError("HabitTracking simulator install failed, see install.log")
        except RuntimeError:
            # An app can register before the install RPC returns. Record that state
            # without admitting the failed install or extending its deadline.
            lookup_exit = None
            with suppress(RuntimeError), tempfile.TemporaryFile(mode="w+") as capture:
                lookup_exit = apple._invoke(
                    [*simctl, "get_app_container", device, BUNDLE_ID, "app"], timeout=20, log=capture
                ).returncode
            collect.write(output / "install-registration.json", {"lookup_exit": lookup_exit})
            raise
        code = run_test(output, journey, device, bundle)
        if code not in (0, 65) or not (bundle / "Info.plist").is_file():
            raise RuntimeError(f"No usable HabitTracking XCResult (xcodebuild exit {code})")
        raw = apple._invoke(["xcrun", "xcresulttool", "get", "test-results", "tests",
                             "--path", bundle]).stdout
        (output / "tests.json").write_text(raw)
        attachments = output / "attachments"
        apple._invoke(["xcrun", "xcresulttool", "export", "attachments",
                       "--path", bundle, "--output-path", attachments])
        result = _result(collect.read(output / "tests.json"), journey, device, runtime, code)
        _replay(attachments, journey, result, device)
        return {"device": device, "exit": code, "result": result}
    finally:
        with suppress(RuntimeError):
            apple._invoke([*simctl, "shutdown", device])
        apple._invoke([*simctl, "delete", device])


def run(checkout: Path, output: Path, trial: int) -> dict:
    started = time.monotonic()
    checkout, output = checkout.resolve(), output.resolve()
    if output.is_relative_to(checkout):
        raise RuntimeError("HabitTracking evidence must be outside the source checkout")
    output.mkdir(parents=True, exist_ok=False)
    source = external.verify_checkout(checkout, PIN)
    xcode = apple._invoke(["xcodebuild", "-version"]).stdout.strip().splitlines()
    version, build = external_apple.REFERENCE_XCODE
    if xcode != [f"Xcode {version}", f"Build version {build}"] or (
        platform.machine() != external_apple.REFERENCE_ARCHITECTURE
    ):
        raise RuntimeError("HabitTracking requires the pinned Xcode version and architecture")
    listing = apple._invoke(["xcrun", "simctl", "list", "--json"], timeout=240)
    runtime, model = apple._destination(json.loads(listing.stdout), external_apple.DEVICE, 18,
                                        runtime_pin=external_apple.REFERENCE_RUNTIME)
    # Use the same two journeys to distinguish a second-device install stall
    # from a problem specific to Completion.
    order = tuple(reversed(METHODS)) if trial == 2 else tuple(METHODS)
    collect.write(output / "journey-order.json", order)
    outcomes = {}
    errors = []
    with tempfile.TemporaryDirectory(prefix="simparity-habittracking-apple-") as scratch:
        work = Path(scratch)
        # Build the unchanged app once per trial, as on Linux. Both devices
        # install the trial's own product into fresh application containers.
        app_attempted = False
        app: Path | None = None

        def build_app(journey_output: Path) -> Path:
            nonlocal app_attempted, app
            if app is not None:
                return app
            if app_attempted:
                raise RuntimeError("Unchanged HabitTracking did not build")
            app_attempted = True
            derived = work / "app-derived"
            exit_code = external_apple._log([
                "xcodebuild", "build", "-project", checkout / "HabitTracking.xcodeproj",
                "-scheme", "HabitTracking", "-configuration", "Debug", "-sdk", "iphonesimulator",
                "-destination", "generic/platform=iOS Simulator", "-derivedDataPath", derived,
                f"MODULE_CACHE_DIR={work / 'ModuleCache.noindex'}",
                "CODE_SIGNING_ALLOWED=NO", f"ARCHS={external_apple.REFERENCE_ARCHITECTURE}",
            ], journey_output / "build.log", 600)
            if exit_code:
                raise RuntimeError("Unchanged HabitTracking did not build")
            product = derived / "Build/Products/Debug-iphonesimulator/HabitTracking.app"
            with (product / "Info.plist").open("rb") as handle:
                info = plistlib.load(handle)
            if (info.get("CFBundleIdentifier") != BUNDLE_ID
                    or info.get("CFBundleExecutable") != "HabitTracking"
                    or not (product / "HabitTracking").is_file()):
                raise RuntimeError("Unexpected HabitTracking app bundle")
            if external.verify_checkout(checkout, PIN) != source:
                raise RuntimeError("HabitTracking source changed during the Xcode build")
            app = product
            return product

        # Build the test host once per trial. Charge that build to the first
        # journey's existing XCTest watchdog and keep the second launch independent.
        host_attempted = False
        host_ready = False
        host_build_seconds = 0

        def run_test(evidence: Path, journey: str, device: str, bundle: Path) -> int:
            nonlocal host_attempted, host_ready, host_build_seconds
            args = [
                "-project", work / "host/Countertop.xcodeproj", "-scheme", "Countertop",
                "-destination", f"platform=iOS Simulator,id={device}",
                "-parallel-testing-enabled", "NO", "-derivedDataPath", work / "test-derived",
                f"MODULE_CACHE_DIR={work / 'ModuleCache.noindex'}",
            ]
            remaining = 900
            if not host_ready:
                if host_attempted:
                    raise RuntimeError("HabitTracking test host did not build")
                host_attempted = True
                started_build = time.monotonic()
                code = external_apple._log(
                    ["xcodebuild", "build-for-testing", *args], evidence / "test-build.log", remaining
                )
                host_build_seconds = math.ceil(time.monotonic() - started_build)
                if code:
                    raise RuntimeError("HabitTracking test host did not build")
                remaining -= host_build_seconds
                if remaining <= 0:
                    raise RuntimeError("HabitTracking test host exhausted its XCTest budget")
                host_ready = True
            elif journey == "save":
                # Keep Save's original budget even when it runs second.
                remaining -= host_build_seconds
            return external_apple._log([
                "xcodebuild", "test-without-building", *args,
                f"-only-testing:CountertopUITests/{CLASS}/{METHODS[journey]}", "-resultBundlePath", bundle,
            ], evidence / "xcodebuild.log", remaining)

        host = work / "host"
        shutil.copytree(external_apple.ROOT / "Countertop", host)
        shutil.copyfile(FIXTURE, host / "CountertopUITests" / FIXTURE.name)
        for journey in order:
            try:
                outcomes[journey] = _journey(build_app, run_test, output / journey, journey, runtime, model)
            except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError) as exc:
                errors.append(f"{journey}: {exc}")
    if errors:
        raise RuntimeError("; ".join(errors))
    if len({r["device"] for r in outcomes.values()}) != len(METHODS):
        raise RuntimeError("Reused HabitTracking simulator")
    if external.verify_checkout(checkout, PIN) != source:
        raise RuntimeError("HabitTracking source changed during Apple collection")
    result = {
        "schema_version": 1, "backend": "apple", "paired": False, "trial": trial,
        "app": {"revision": REVISION, "source_sha256": source[0], "source_file_count": source[1]},
        "profile": {"device": external_apple.DEVICE, "os": runtime["version"],
                    "build": runtime["buildversion"], "architecture": platform.machine(),
                    "xcode_version": version, "xcode_build": build},
        "fixture_sha256": overlay.sha(FIXTURE), "journeys": outcomes,
        "collection_seconds": round(time.monotonic() - started, 3),
        "sha256": {path.relative_to(output).as_posix(): overlay.sha(path)
                   for path in sorted(output.rglob("*"))
                   if path.is_file() and "HabitTracking.xcresult" not in path.relative_to(output).parts},
    }
    collect.write(output / "result.json", result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    parser.add_argument("--trial", type=int, choices=(1, 2, 3), required=True)
    args = parser.parse_args()
    try:
        result = run(args.checkout, args.out, args.trial)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError,
            subprocess.SubprocessError) as error:
        print(f"Incomplete HabitTracking Apple journeys: {error}", file=sys.stderr)
        return 2
    return int(any(r["result"] != "pass" for r in result["journeys"].values()))


if __name__ == "__main__":
    sys.exit(main())
