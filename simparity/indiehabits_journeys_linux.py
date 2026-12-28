"""Collect unchanged IndieHabits on a measured local isim runtime."""

import argparse
import math
import os
from pathlib import Path
import platform
import re
import shutil
import signal
import subprocess
import sys
import tempfile
import time
from uuid import UUID, uuid4
from xml.etree import ElementTree as ET

from . import collect, external, indiehabits_apple as app, linux, overlay
from .indiehabits_journeys_apple import COUNTS, FIXTURE, METHODS, SUITE, persistence_failure


RUNTIME_FILES = (
    "bin/isim", "bin/isim-build.py", "bin/isim-runtime", "sdk/usr/bin/xctest",
    "sdk/" + overlay.UIKIT,
    "sdk/System/Library/Frameworks/Foundation.framework/Headers/NSUserDefaults.h",
    "sdk/usr/lib/swift/libswiftFoundation.dylib",
    "sdk/usr/lib/swift/libswiftSwiftUI.dylib",
    "sdk/usr/lib/swift/Foundation.swiftmodule/x86_64-apple-ios-simulator.swiftmodule",
    "sdk/usr/lib/swift/" + overlay.MODULE,
)
SDK_SOURCE = "a9d8a1b82ef570e925c3d950706c8e8447f59a91"
SDK_TREE = "b82457d0a75e860a902e58cc9300230f5066742d"
RECIPE = external.ROOT / "experiments/external/indiehabits"
HOST = "CountertopUITests"
LAUNCHES = {"save": 2, "completion": 3}
TEST_CASE = re.compile(r"^Test Case '-\[([^ ]+) ([^ ]+)\]' ([a-z]+)\b", re.MULTILINE)
LIFECYCLE = re.compile(
    r"^(\d{4}-\d{2}-\d{2} \d{2}:\d{2}:\d{2}\.\d{3}) HabitTracker\[(\d+):[0-9a-fA-F]+\] isim: "
    r"(launching HabitHub \(com\.saikatkumardey\.indiehabits\) on iPhone 15|application terminated)$",
    re.MULTILINE,
)


def replay(folder: Path, journey: str, code: int) -> tuple[str, list[tuple[str, str]]]:
    method = METHODS[journey]
    classname = f"{HOST}.{SUITE}"
    root = ET.parse(folder / "xctest.xml").getroot()
    suites = root.findall("./testsuite")
    cases = root.findall("./testsuite/testcase")
    if (root.tag != "testsuites" or root.get("name") != f"{HOST}.xctest"
            or len(suites) != 1 or suites[0].get("name") != SUITE or len(cases) != 1
            or cases != root.findall(".//testcase")):
        raise RuntimeError("Unexpected IndieHabits JUnit test inventory")
    case, = cases
    failures = case.findall("failure")
    if (case.get("classname") != classname or case.get("name") != method
            or any(child.tag != "failure" for child in case)
            or root.findall(".//failure") != failures or len(failures) > 1
            or root.find(".//error") is not None or root.find(".//skipped") is not None
            or any(x.get("tests") != "1" or x.get("skipped") != "0"
                   or x.get("failures") != str(len(failures)) for x in (root, suites[0]))):
        raise RuntimeError("Incomplete or ambiguous IndieHabits JUnit test")
    duration = float(case.attrib["time"])
    if not math.isfinite(duration) or duration < 0 or type(code) is not int or code != len(failures):
        raise RuntimeError("IndieHabits JUnit timing or exit code is invalid")
    if failures:
        message = failures[0].get("message", "")
        if not (message.startswith("XCTAssertEqual failed:") and message.endswith(f" - indiehabits.{journey}")):
            raise RuntimeError("IndieHabits stopped before the declared persistence assertion")

    attachments = folder / "attachments"
    matches = list(attachments.rglob("IndieHabits.*.json"))
    expected_path = attachments / classname / method / f"IndieHabits.{journey}.json"
    if matches != [expected_path] or any(path.is_symlink() for path in attachments.rglob("*")):
        raise RuntimeError("Missing or repeated IndieHabits persistence observation")
    counts = collect.read(expected_path)
    expected = COUNTS[journey]
    if (not isinstance(counts, list) or len(counts) != len(expected)
            or any(type(count) is not int or count < 0 for count in counts)
            or (counts != expected) != bool(failures)):
        raise RuntimeError("IndieHabits persistence observations disagree with XCTest")

    if failures and message != persistence_failure(journey, counts):
        raise RuntimeError("IndieHabits assertion disagrees with the captured persistence counts")

    log = (folder / "xctest.log").read_text(errors="replace")
    verdict = "failed" if failures else "passed"
    case_events = list(TEST_CASE.finditer(log))
    if [event.groups() for event in case_events] != [(classname, method, "started"), (classname, method, verdict)]:
        raise RuntimeError("IndieHabits console disagrees with JUnit")
    started, finished = case_events
    events = list(LIFECYCLE.finditer(log))
    if len(events) != 2 * LAUNCHES[journey]:
        raise RuntimeError("Incomplete IndieHabits launch and relaunch evidence")
    if events[0].start() < started.end() or events[-2].end() > finished.start():
        raise RuntimeError("IndieHabits launch outside the named XCTest")
    launches = []
    for opened, closed in zip(events[::2], events[1::2], strict=True):
        start, stop = opened.groups(), closed.groups()
        if (not start[2].startswith("launching ") or stop[2] != "application terminated"
                or start[1] != stop[1] or start[0] > stop[0]):
            raise RuntimeError("Mismatched IndieHabits launch and termination")
        launches.append(start[:2])
    if len(set(launches)) != len(launches):
        raise RuntimeError("Reused IndieHabits launch")
    return "fail" if failures else "pass", launches


def _check_build(build: dict, abi_log: Path, profile: dict, binaries: dict) -> None:
    expected = {
        "schema_version": 1, "source_revision": SDK_SOURCE, "source_tree": SDK_TREE,
        "profile": profile, "build_recipe_sha256": overlay.sha(RECIPE / "build_runtime.py"),
        "uikit_recipe_sha256": overlay.sha(external.ROOT / "experiments/sp002/build.py"),
        "patch_sha256": overlay.sha(RECIPE / "sdk.patch"), "abi_log_sha256": overlay.sha(abi_log),
        "runtime_files": binaries,
    }
    if build != expected or not abi_log.read_text(errors="replace").rstrip().endswith("abi check: OK"):
        raise RuntimeError("IndieHabits runtime does not match its pinned source build receipt")


def replay_collection(output: Path) -> list[dict[str, str]]:
    if any(path.is_symlink() for path in output.rglob("*")):
        raise RuntimeError("Unexpected symlink in IndieHabits Linux evidence")
    receipt = collect.read(output / "result.json")
    profile = receipt["profile"]
    source = {name: app.PIN[name] for name in ("revision", "source_file_count", "source_sha256")}
    binaries = receipt["runtime_files"]
    if (receipt["schema_version"] != 1 or receipt["backend"] != "linux" or receipt["paired"] is not False
            or receipt["app"] != source or receipt["fixture_sha256"] != overlay.sha(FIXTURE)
            or (profile["device"], profile["os_major"], profile["architecture"]) != ("iphone15", 18, "x86_64")
            or profile["toolchain_lock_sha256"] != overlay.sha(external.ROOT / "toolchain.lock.json")
            or profile["isim"] != "isim 0.36.0" or not profile["swift"].startswith("Swift 6.2.4")
            or not profile["clang"].startswith("Debian clang version 21.1.8 ")
            or set(binaries) != set(RUNTIME_FILES)
            or any(not re.fullmatch(r"[0-9a-f]{64}", digest) for digest in binaries.values())):
        raise RuntimeError("Unknown IndieHabits Linux source, fixture or runtime identity")
    build = collect.read(output / "runtime-build.json")
    _check_build(build, output / "runtime-abi.log", profile, binaries)
    if receipt["runtime_build_sha256"] != overlay.sha(output / "runtime-build.json"):
        raise RuntimeError("IndieHabits runtime receipt changed")
    planned = (1, 2, 3)
    if set(path.name for path in output.iterdir()) != {
        "result.json", "runtime-build.json", "runtime-abi.log", *(f"trial-{n}" for n in planned),
    }:
        raise RuntimeError("Unexpected IndieHabits Linux trial inventory")
    results, samples, launches = [], set(), set()
    for trial, declared in zip(planned, receipt["samples"], strict=True):
        folder = output / f"trial-{trial}"
        record = collect.read(folder / "result.json")
        files = {path.relative_to(folder).as_posix(): overlay.sha(path)
                 for path in folder.rglob("*") if path.is_file() and path != folder / "result.json"}
        elapsed = record["collection_seconds"]
        if (record != declared or record["trial"] != trial or record["sha256"] != files
                or not {"app-build.log", "test-build.log"} <= files.keys()
                or set(record["journeys"]) != set(METHODS)
                or type(elapsed) not in (int, float) or not math.isfinite(elapsed) or elapsed < 0
                or not re.fullmatch(r"[0-9a-f]{64}", record["executable_sha256"])):
            raise RuntimeError("Invalid IndieHabits trial receipt")
        for name, product in (("app-build.log", f"{app.TARGET}.app"), ("test-build.log", f"{HOST}.xctest")):
            lines = (folder / name).read_text(errors="replace").splitlines()
            marker = f"isim build: done: work/products/{product}"
            if not lines or lines[-1] != marker or lines.count(marker) != 1:
                raise RuntimeError("IndieHabits build log does not record a completed product")
        result = {}
        for journey, observation in record["journeys"].items():
            identifier = UUID(observation["sample_id"])
            status, processes = replay(folder / journey, journey, observation["exit"])
            if (status != observation["result"] or [list(launch) for launch in processes] != observation["launches"]
                    or identifier in samples or not launches.isdisjoint(processes)):
                raise RuntimeError("Reused or inconsistent IndieHabits Linux observation")
            samples.add(identifier)
            launches.update(processes)
            result[journey] = status
        results.append(result)
    return results


def _run(command: list, cwd: Path, environment: dict, log: Path, timeout: int) -> int:
    with log.open("xb") as output:
        process = subprocess.Popen(command, cwd=cwd, env=environment, stdout=output,
                                   stderr=subprocess.STDOUT, start_new_session=True)
        try:
            return process.wait(timeout)
        except BaseException:
            try:
                os.killpg(process.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
            process.wait()
            raise


def _journey(runtime: Path, product: Path, target: Path, folder: Path, state: Path, env: dict, journey: str) -> dict:
    folder.mkdir()
    state.mkdir()
    sample_id = str(uuid4())
    code = _run(
        [runtime / "bin/isim-runtime", "--root", runtime / "sdk", runtime / "sdk/usr/bin/xctest", target],
        folder, dict(env, ISIM_DATA=str(state), ISIM_XCUI_APPS=str(product), ISIM_XCUI_TARGET_APP=str(product),
                     ISIM_XCTEST_ONLY=f"{HOST}/{SUITE}/{METHODS[journey]}",
                     ISIM_XCTEST_ATTACHMENTS=str(folder / "attachments"), ISIM_XCTEST_JUNIT=str(folder / "xctest.xml")),
        folder / "xctest.log", 140,
    )
    result, launches = replay(folder, journey, code)
    return {"sample_id": sample_id, "exit": code, "result": result, "launches": [list(launch) for launch in launches]}


def _environment(tools: Path, runtime: Path) -> tuple[dict, dict]:
    llvm = tools / "llvm/usr/lib/llvm-21/bin"
    locked = overlay.sha(external.ROOT / "toolchain.lock.json")
    if (tools / "lock").read_text().strip() != locked:
        raise RuntimeError("IndieHabits tool directory does not match toolchain.lock.json")
    env = {key: value for key, value in os.environ.items()
           if not key.startswith(("ISIM_", "SWIFT_", "OTHER_SWIFT_FLAGS"))}
    env.update(PATH=f"{llvm}:{env['PATH']}", CLANG=str(llvm / "clang"),
               LD_LIBRARY_PATH=str(tools / "llvm/usr/lib/x86_64-linux-gnu"),
               ISIM_SWIFT_TOOLCHAIN=str(tools / "swift"), ISIM_HEADLESS="1", ISIM_DEVICE="iphone15",
               ISIM_OS_VERSION="18", ISIM_STANDALONE="1", ISIM_MDNS="0", ISIM_AASA_FETCH="0",
               ISIM_SKIP_LAUNCH_SCREEN="1", SDL_AUDIO_DRIVER="dummy", GIT_ALLOW_PROTOCOL="file")
    isim = runtime / "bin/isim"
    versions = {name: linux.version_line(subprocess.check_output(command, env=env, text=True, timeout=20))
                for name, command in (("isim", [isim, "version"]), ("swift", [isim, "toolchain", "status"]),
                                      ("clang", [llvm / "clang", "--version"]))}
    if (versions["isim"] != "isim 0.36.0" or not versions["swift"].startswith("Swift 6.2.4")
            or not versions["clang"].startswith("Debian clang version 21.1.8 ")):
        raise RuntimeError("Unsupported IndieHabits Linux toolchain")
    return env, {"device": "iphone15", "os_major": 18, "architecture": "x86_64",
                 "toolchain_lock_sha256": locked, **versions}


def run(checkout: Path, runtime: Path, tools: Path, output: Path) -> dict:
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise RuntimeError("IndieHabits requires x86_64 Linux")
    checkout, runtime, tools, output = (path.resolve() for path in (checkout, runtime, tools, output))
    if any(output.is_relative_to(path) for path in (checkout, runtime, tools)):
        raise RuntimeError("IndieHabits evidence must be outside the app, runtime and tools")
    source = external.verify_checkout(checkout, app.PIN)
    env, profile = _environment(tools, runtime)
    binaries = {name: overlay.sha(runtime / name) for name in RUNTIME_FILES}
    build_file = runtime.parent / "build.json"
    abi_log = runtime.parent / "abi.log"
    build = collect.read(build_file)
    _check_build(build, abi_log, profile, binaries)
    fixture = overlay.sha(FIXTURE)
    output.mkdir(parents=True, exist_ok=False)
    shutil.copyfile(build_file, output / "runtime-build.json")
    shutil.copyfile(abi_log, output / "runtime-abi.log")
    samples = []
    for trial in range(1, 4):
        started = time.monotonic()
        folder = output / f"trial-{trial}"
        folder.mkdir()
        with tempfile.TemporaryDirectory(prefix="simparity-indiehabits-linux-") as temporary:
            work = Path(temporary)
            trial_env = dict(env, XDG_CACHE_HOME=str(work / "cache"))
            products = work / "products"
            isim = runtime / "bin/isim"
            if _run([isim, "build", "-project", checkout / "HabitTracker.xcodeproj", "-target", app.TARGET,
                     "-configuration", "Debug", "-disableAutomaticPackageResolution", "-o", products],
                    work, trial_env, folder / "app-build.log", 180):
                raise RuntimeError("Unchanged IndieHabits did not build")
            product = products / f"{app.TARGET}.app"
            if not (product / app.TARGET).is_file():
                raise RuntimeError("IndieHabits executable is missing")
            host = work / "host"
            shutil.copytree(external.ROOT / "Countertop", host)
            shutil.copyfile(FIXTURE, host / HOST / FIXTURE.name)
            if _run([isim, "build", "-project", "Countertop.xcodeproj", "-target", HOST,
                     "-configuration", "Debug", "-o", products],
                    host, trial_env, folder / "test-build.log", 180):
                raise RuntimeError("IndieHabits XCTest host did not build")
            target = products / f"{HOST}.xctest"
            if not target.is_dir():
                raise RuntimeError("IndieHabits XCTest bundle is missing")
            outcomes = {name: _journey(runtime, product, target, folder / name, work / f"device-{name}",
                                       trial_env, name) for name in METHODS}
            for file in folder.rglob("*"):
                if file.suffix in (".log", ".xml", ".txt"):
                    file.write_text(file.read_text(errors="replace").replace(str(checkout), "IndieHabits")
                                    .replace(str(work), "work").replace(str(output), "evidence")
                                    .replace(str(runtime), "isim"))
            sample = {"trial": trial, "journeys": outcomes, "collection_seconds": round(time.monotonic() - started, 3),
                      "executable_sha256": overlay.sha(product / app.TARGET),
                      "sha256": {path.relative_to(folder).as_posix(): overlay.sha(path)
                                 for path in sorted(folder.rglob("*")) if path.is_file()}}
        if (external.verify_checkout(checkout, app.PIN) != source or overlay.sha(FIXTURE) != fixture
                or {name: overlay.sha(runtime / name) for name in RUNTIME_FILES} != binaries):
            raise RuntimeError("IndieHabits source, fixture or runtime changed during collection")
        collect.write(folder / "result.json", sample)
        samples.append(sample)
    result = {
        "schema_version": 1, "backend": "linux", "paired": False, "profile": profile,
        "app": {name: app.PIN[name] for name in ("revision", "source_file_count", "source_sha256")},
        "fixture_sha256": fixture, "runtime_files": binaries,
        "runtime_build_sha256": overlay.sha(output / "runtime-build.json"), "samples": samples,
    }
    collect.write(output / "result.json", result)
    return result


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for name in ("checkout", "runtime", "tools", "out"):
        parser.add_argument(f"--{name}", type=Path, required=True)
    args = parser.parse_args()
    try:
        run(args.checkout, args.runtime, args.tools, args.out)
        result = replay_collection(args.out)
    except (OSError, RuntimeError, ValueError, KeyError, TypeError, AttributeError, ET.ParseError,
            subprocess.SubprocessError) as error:
        print(f"Incomplete IndieHabits Linux evidence: {error}", file=sys.stderr)
        return 2
    return int(any("fail" in row.values() for row in result))


if __name__ == "__main__":
    sys.exit(main())
