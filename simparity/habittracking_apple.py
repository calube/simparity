"""Collect an unscored Apple compiler reference for unchanged HabitTracking."""
import argparse
from hashlib import sha256
from pathlib import Path
import platform
import plistlib
import subprocess
import sys
import tempfile
import time

from . import apple, collect, external
from .external_apple import REFERENCE_ARCHITECTURE, REFERENCE_XCODE


REVISION = "dfad4a03c1ebd8661288ff7373e0601aa0b986ca"
SOURCE_SHA256 = "79f7cfa90fcad8ff4eaed488a7d21a6ecccaf71b594b254ae252bfbba8a40d22"
SOURCE_FILES = 21
BUNDLE_ID = "com.bozdemir.HabitTracking"
FIXTURE = collect.ROOT / "experiments/external/habittracking/DefaultsData.swift"


def run(checkout: Path, output: Path) -> dict:
    started = time.monotonic()
    checkout, output = checkout.resolve(), output.resolve()
    if output.is_relative_to(checkout):
        raise RuntimeError("HabitTracking evidence must be outside the source checkout")
    output.mkdir(parents=True, exist_ok=False)
    pin = {"revision": REVISION, "source_sha256": SOURCE_SHA256,
           "source_file_count": SOURCE_FILES, "build_output": "build"}
    source = external.verify_checkout(checkout, pin)
    version, build = REFERENCE_XCODE
    toolchain = apple._invoke(["xcodebuild", "-version"]).stdout.strip()
    architecture = platform.machine()
    if (toolchain.splitlines() != [f"Xcode {version}", f"Build version {build}"]
            or architecture != REFERENCE_ARCHITECTURE):
        raise RuntimeError("HabitTracking requires the pinned Intel Xcode build")
    sdk_command = ["xcrun", "--sdk", "iphonesimulator"]
    sdk = apple._invoke([*sdk_command, "--show-sdk-path"]).stdout.strip()
    sdk_version = apple._invoke([*sdk_command, "--show-sdk-version"]).stdout.strip()
    if not Path(sdk).is_absolute() or not sdk_version:
        raise RuntimeError("Missing iOS Simulator compiler SDK")

    with tempfile.TemporaryDirectory(prefix="simparity-habittracking-") as scratch:
        derived = Path(scratch) / "derived"
        with (output / "typecheck.log").open("x") as log:
            typecheck = apple._invoke([
                "xcrun", "swiftc", "-typecheck", "-sdk", sdk,
                "-target", f"{architecture}-apple-ios15.5-simulator",
                "-module-cache-path", Path(scratch) / "modules", FIXTURE,
            ], timeout=120, log=log).returncode
        with (output / "build.log").open("x") as log:
            compiled = apple._invoke([
                "xcodebuild", "build", "-project", checkout / "HabitTracking.xcodeproj",
                "-scheme", "HabitTracking", "-configuration", "Debug", "-sdk", sdk,
                "-destination", "generic/platform=iOS Simulator", "-derivedDataPath", derived,
                "CODE_SIGNING_ALLOWED=NO", f"ARCHS={architecture}",
            ], timeout=600, log=log).returncode
        if typecheck not in (0, 1) or compiled not in (0, 65):
            raise RuntimeError("Unexpected compiler exit. Inspect the retained logs.")
        if compiled == 0:
            app = derived / "Build/Products/Debug-iphonesimulator/HabitTracking.app"
            with (app / "Info.plist").open("rb") as info:
                bundle = plistlib.load(info)
            if (bundle.get("CFBundleIdentifier") != BUNDLE_ID
                    or bundle.get("CFBundleExecutable") != "HabitTracking"
                    or not (app / "HabitTracking").is_file()):
                raise RuntimeError("The build did not produce the declared HabitTracking app")
    if external.verify_checkout(checkout, pin) != source:
        raise RuntimeError("HabitTracking sources changed during the compiler reference")
    result = {
        "schema_version": 1, "kind": "apple-build-reference", "paired": False, "journeys": [],
        "source": {key: pin[key] for key in ("revision", "source_sha256", "source_file_count")},
        "profile": {"xcode_version": version, "xcode_build": build,
                    "architecture": architecture, "sdk_version": sdk_version},
        "fixture_sha256": sha256(FIXTURE.read_bytes()).hexdigest(),
        "typecheck_exit": typecheck, "build_exit": compiled,
        "collection_seconds": round(time.monotonic() - started, 3),
        "sha256": {name: sha256((output / name).read_bytes()).hexdigest()
                   for name in ("typecheck.log", "build.log")},
    }
    collect.write(output / "result.json", result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = run(args.checkout, args.out)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"Incomplete HabitTracking build reference: {error}", file=sys.stderr)
        return 2
    return int(result["typecheck_exit"] != 0 or result["build_exit"] != 0)


if __name__ == "__main__":
    sys.exit(main())
