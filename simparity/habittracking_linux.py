"""Measure a header-only Linux compiler candidate using unchanged HabitTracking."""
import argparse
from pathlib import Path
import platform
import plistlib
import shutil
import subprocess
import sys
import tempfile
import time

from . import collect, external, overlay
from .habittracking_apple import BUNDLE_ID, FIXTURE, REVISION, SOURCE_FILES, SOURCE_SHA256


HEADER = Path("isim/sdk/System/Library/Frameworks/Foundation.framework/Headers/NSUserDefaults.h")
PATCH = FIXTURE.with_name("user-defaults-data.patch")
BASELINE_HEADER = "53ab60bbdbaba2a610d31315719c0bacadf11ac53551227563cbc2f6a350a86c"
CANDIDATE_HEADER = "2f1b4572276680838fc91ef48a13532f29460a433ef1eddac0e628377b54af0a"
PIN = {"revision": REVISION, "source_sha256": SOURCE_SHA256,
       "source_file_count": SOURCE_FILES, "build_output": "build"}
MISSING_DATA = "value of type 'UserDefaults' has no member 'data'"


def patch_header(runtime: Path) -> None:
    header = runtime / HEADER
    if header.resolve() != header or overlay.sha(header) != BASELINE_HEADER:
        raise RuntimeError("Unexpected SP-002 Foundation header")
    subprocess.run(["git", "apply", PATCH], cwd=runtime, check=True, timeout=20)
    if overlay.sha(header) != CANDIDATE_HEADER:
        raise RuntimeError("Unexpected patched Foundation header")


def _execute(args, *, checkout, env, log, timeout):
    with log.open("xb") as stream:
        return subprocess.run(args, cwd=checkout, env=env, stdout=stream,
                              stderr=subprocess.STDOUT, timeout=timeout).returncode


def _collect(checkout: Path, runtime: Path, output: Path, scratch: Path,
             *, header_digest: str, identity: dict) -> dict:
    output.mkdir()
    source = external.verify_checkout(checkout, PIN)
    env = external.runtime_environment(runtime)
    env.update(XDG_DATA_HOME=str(scratch / "data"), XDG_CACHE_HOME=str(scratch / "cache"))
    isim = runtime / "isim/bin/isim"
    version = external.version_line(subprocess.check_output(
        [isim, "version"], env=env, text=True, timeout=20,
    ))
    swift = external.version_line(subprocess.check_output(
        [isim, "toolchain", "status"], env=env, text=True, timeout=20,
    ))
    if version != "isim 0.36.0" or not swift.startswith("Swift 6.2.4"):
        raise RuntimeError("Unexpected HabitTracking Linux compiler")
    typecheck_log, build_log = output / "typecheck.log", output / "build.log"
    common = {"checkout": checkout, "env": env}
    typecheck = _execute([isim, "swiftc", "-typecheck", FIXTURE],
                         log=typecheck_log, timeout=120, **common)
    build = _execute([isim, "build", "-project", "HabitTracking.xcodeproj",
                      "-scheme", "HabitTracking"], log=build_log, timeout=120, **common)
    if typecheck not in (0, 1) or build not in (0, 1):
        raise RuntimeError("Unexpected compiler exit. Inspect the retained logs.")
    if build == 0:
        app = checkout / "build/HabitTracking.app"
        with (app / "Info.plist").open("rb") as info:
            bundle = plistlib.load(info)
        if (bundle.get("CFBundleIdentifier") != BUNDLE_ID
                or bundle.get("CFBundleExecutable") != "HabitTracking"
                or not (app / "HabitTracking").is_file()):
            raise RuntimeError("Linux build did not produce the declared HabitTracking app")
    if external.source_inventory(checkout, "build") != source:
        raise RuntimeError("HabitTracking sources changed during Linux collection")
    if (overlay.verify(runtime, sp002=True) != identity
            or overlay.sha(runtime / HEADER) != header_digest):
        raise RuntimeError("Runtime changed during Linux collection")
    return {
        "typecheck_exit": typecheck, "build_exit": build,
        "typecheck_missing_data": MISSING_DATA in typecheck_log.read_text(errors="replace"),
        "build_missing_data": MISSING_DATA in build_log.read_text(errors="replace"),
        "header_sha256": header_digest, "isim": version, "swift": swift,
        "sha256": {log.name: overlay.sha(log) for log in (typecheck_log, build_log)},
    }


def run(checkout: Path, runtime: Path, output: Path) -> dict:
    started = time.monotonic()
    checkout, runtime, output = checkout.resolve(), runtime.resolve(), output.resolve()
    if output.is_relative_to(checkout) or output.is_relative_to(runtime):
        raise RuntimeError("HabitTracking evidence must be outside the source and runtime")
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise RuntimeError("HabitTracking Linux build requires x86_64 Linux")
    external.verify_checkout(checkout, PIN)
    identity = overlay.verify(runtime, sp002=True)
    if overlay.sha(runtime / HEADER) != BASELINE_HEADER:
        raise RuntimeError("Expected the stock SP-002 Foundation header")
    output.mkdir(parents=True, exist_ok=False)
    arms = {}
    for name, digest in (("baseline", BASELINE_HEADER), ("candidate", CANDIDATE_HEADER)):
        with tempfile.TemporaryDirectory(prefix="simparity-habittracking-") as directory:
            scratch = Path(directory).resolve()
            source = scratch / "source"
            subprocess.run(["git", "clone", "--quiet", "--no-local", "--no-checkout",
                            checkout, source], check=True, timeout=30)
            subprocess.run(["git", "-C", source, "checkout", "--quiet", "--detach", REVISION],
                           check=True, timeout=30)
            isolated = scratch / "runtime"
            shutil.copytree(runtime, isolated, symlinks=True)
            if name == "candidate":
                patch_header(isolated)
            arms[name] = _collect(source, isolated, output / name, scratch,
                                  header_digest=digest, identity=identity)
    if (overlay.verify(runtime, sp002=True) != identity
            or overlay.sha(runtime / HEADER) != BASELINE_HEADER):
        raise RuntimeError("Original SP-002 runtime changed during Linux collection")
    if any(arms["baseline"][key] != arms["candidate"][key] for key in ("isim", "swift")):
        raise RuntimeError("Compiler version differed between HabitTracking arms")
    baseline, candidate = arms["baseline"], arms["candidate"]
    result = {
        "schema_version": 1, "kind": "linux-build-experiment", "paired": False, "journeys": [],
        "source": {key: PIN[key] for key in ("revision", "source_sha256", "source_file_count")},
        "profile": {"architecture": platform.machine(), "overlay": identity},
        "fixture_sha256": overlay.sha(FIXTURE), "patch_sha256": overlay.sha(PATCH),
        "arms": arms,
        "hypothesis_matched": (
            baseline["typecheck_exit"] == baseline["build_exit"] == 1
            and baseline["typecheck_missing_data"] and baseline["build_missing_data"]
            and candidate["typecheck_exit"] == candidate["build_exit"] == 0
            and not candidate["typecheck_missing_data"] and not candidate["build_missing_data"]
        ),
        "collection_seconds": round(time.monotonic() - started, 3),
    }
    collect.write(output / "result.json", result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--checkout", type=Path, required=True)
    parser.add_argument("--runtime", type=Path, required=True)
    parser.add_argument("--out", type=Path, required=True)
    args = parser.parse_args()
    try:
        result = run(args.checkout, args.runtime, args.out)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"Incomplete HabitTracking Linux build experiment: {error}", file=sys.stderr)
        return 2
    return int(not result["hypothesis_matched"])


if __name__ == "__main__":
    sys.exit(main())
