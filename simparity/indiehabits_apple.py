"""Check whether the unchanged IndieHabits app builds on the Apple simulator SDK."""
import argparse
from pathlib import Path
import platform
import plistlib
import re
import sys
import tempfile
import time

from . import apple, collect, external, external_apple, notification_scope

PIN = {
    "revision": "d61cc25b7cc06243ab3b14578cb468c6ccd9847d",
    "source_sha256": "4054cb7f6359f06dfff5cbf36a7fc017eb67a4f10657aa263566ca10fd9d87a2",
    "source_file_count": 42,
    "build_output": "build",
}
TARGET = "HabitTracker"
BUNDLE_ID = "com.saikatkumardey.indiehabits"


def source_blockers(log: str, checkout: Path) -> list[int]:
    source = re.escape(str(checkout / "HabitTracker/HabitStore.swift"))
    return sorted({int(line) for line in re.findall(
        rf"^{source}:(123|124):\d+: error: assigning a property to itself$", log, re.MULTILINE
    )})


def run(checkout: Path, output: Path) -> dict:
    started = time.monotonic()
    checkout, output = checkout.resolve(), output.resolve()
    if output.is_relative_to(checkout):
        raise RuntimeError("IndieHabits evidence must be outside the source checkout")
    output.mkdir(parents=True, exist_ok=False)
    identity = external.verify_checkout(checkout, PIN)

    version, build = external_apple.REFERENCE_XCODE
    arch = platform.machine()
    actual = apple._invoke(["xcodebuild", "-version"]).stdout.strip().splitlines()
    if actual != [f"Xcode {version}", f"Build version {build}"] or arch != external_apple.REFERENCE_ARCHITECTURE:
        raise RuntimeError("IndieHabits requires the pinned Intel Xcode build")
    sdk_command = ["xcrun", "--sdk", "iphonesimulator"]
    sdk = apple._invoke([*sdk_command, "--show-sdk-path"]).stdout.strip()
    sdk_version = apple._invoke([*sdk_command, "--show-sdk-version"]).stdout.strip()
    if not Path(sdk).is_absolute() or not sdk_version:
        raise RuntimeError("Missing Apple Simulator SDK")

    log_path = output / "build.log"
    with tempfile.TemporaryDirectory(prefix="simparity-indiehabits-") as scratch:
        work = Path(scratch)
        products = work / "products"
        with log_path.open("x") as log:
            code = apple._invoke([
                "xcodebuild", "build", "-project", checkout / "HabitTracker.xcodeproj",
                "-target", TARGET, "-sdk", sdk, "-configuration", "Debug",
                f"SYMROOT={products}", f"OBJROOT={work / 'objects'}", "CODE_SIGNING_ALLOWED=NO",
                f"ARCHS={arch}", f"MODULE_CACHE_DIR={work / 'modules'}",
            ], timeout=600, log=log).returncode
        blockers = source_blockers(log_path.read_text(errors="replace"), checkout)
        if code == 0:
            product = products / "Debug-iphonesimulator" / f"{TARGET}.app"
            with (product / "Info.plist").open("rb") as info:
                plist = plistlib.load(info)
            if (blockers or plist.get("CFBundleIdentifier") != BUNDLE_ID
                    or plist.get("CFBundleExecutable") != TARGET or not (product / TARGET).is_file()):
                raise RuntimeError("IndieHabits build evidence disagrees with the expected app")
            outcome = "built"
        elif code == 65 and blockers == [123, 124]:
            outcome = "source_blocked"
        else:
            raise RuntimeError(f"IndieHabits build did not establish a result (exit {code})")
        notification_scope.run([*sdk_command, "swiftc", "-sdk", sdk],
                               output / "notification-scope", work / "notification-modules")

    if external.verify_checkout(checkout, PIN) != identity:
        raise RuntimeError("IndieHabits source changed during the build")
    result = {
        "schema_version": 1, "kind": "apple-build-reference", "outcome": outcome,
        "paired": False, "journeys": [], "build_exit": code, "self_assignment_lines": blockers,
        "source": {key: PIN[key] for key in ("revision", "source_sha256", "source_file_count")},
        "profile": {"architecture": arch, "sdk_version": sdk_version, "xcode_version": version,
                    "xcode_build": build},
        "collection_seconds": round(time.monotonic() - started, 3),
        "sha256": {name: collect.digest((output / name).read_bytes())
                   for name in ("build.log", "notification-scope/result.json")},
    }
    collect.write(output / "result.json", result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        run(args.checkout, args.out)
    except (OSError, RuntimeError, ValueError, TypeError, AttributeError) as error:
        print(f"Incomplete IndieHabits build reference: {error}", file=sys.stderr)
        return 2
    # The JSON outcome distinguishes a built app from a measured compiler blocker.
    return 0


if __name__ == "__main__":
    sys.exit(main())
