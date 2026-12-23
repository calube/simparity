"""Collect structured XCTest results from the pinned Linux implementation."""
from pathlib import Path
import json
import os
import platform
import signal
import subprocess
import tempfile
import xml.etree.ElementTree as ET

from . import overlay

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / ".tools"


def version_line(output: str) -> str:
    lines = output.splitlines()
    if not lines:
        raise RuntimeError("Tool returned no version information")
    return lines[0].split(": /")[0]


def parse_results(directory: Path):
    results, messages = {}, {}
    for bundle in ("CountertopTests", "CountertopUITests"):
        root = ET.parse(directory / f"{bundle}.junit.xml").getroot()
        cases = root.findall("./testsuite/testcase")
        # Only direct children of these cases contribute to outcomes. Bundle
        # totals alone also count orphan failures and skips that would be lost.
        if (root.get("name") != bundle + ".xctest" or not cases
                or cases != root.findall(".//testcase")
                or root.findall(".//failure") != root.findall("./testsuite/testcase/failure")
                or root.findall(".//skipped") != root.findall("./testsuite/testcase/skipped")
                or len(cases) != int(root.get("tests", "-1"))
                or len(root.findall(".//failure")) != int(root.get("failures", "-1"))
                or len(root.findall(".//skipped")) != int(root.get("skipped", "-1"))
                or root.find(".//error") is not None):
            raise RuntimeError(f"Invalid or incomplete JUnit bundle: {bundle}")
        for case in cases:
            name = case.get("name")
            if (not name or name in results or case.get("classname") != f"{bundle}.{bundle}"
                    or any(x.tag not in ("failure", "skipped") for x in case)):
                raise RuntimeError(f"Ambiguous test case: {name}")
            failures = [x.get("message", "") for x in case.findall("failure")]
            skip = case.find("skipped") is not None
            if failures:
                if skip or not all(x.startswith(("XCTAssert", "XCTFail", "failed -")) for x in failures):
                    raise RuntimeError(f"Unexpected error in {name}: {failures}")
                messages[name] = failures
            results[name] = "skip" if skip else "fail" if failures else "pass"
    return results, messages


def run(project: Path, output: Path, device: str, os_major: int, *, sp001=False, sp002=False):
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise RuntimeError("Use x86_64 Linux for the isim backend.")
    if device != "iPhone 15":
        raise RuntimeError("Add an explicit isim device mapping to change the profile.")
    llvm = TOOLS / "llvm/usr/lib/llvm-21/bin"
    if sp001 and sp002:
        raise ValueError("Choose one Linux build")
    runtime = overlay.CANDIDATE if sp002 else overlay.RUNTIME if sp001 else TOOLS
    isim = runtime / "isim/bin/isim"
    if not isim.is_file():
        raise RuntimeError("Run python3 setup.py before collecting Linux results.")
    env = {k: v for k, v in os.environ.items() if not k.startswith("ISIM_")}
    env.update(PATH=f"{llvm}:" + env["PATH"], CLANG=str(llvm / "clang"),
               LD_LIBRARY_PATH=str(TOOLS / "llvm/usr/lib/x86_64-linux-gnu"),
               ISIM_SWIFT_TOOLCHAIN=str(TOOLS / "swift"), ISIM_TEST_TIMEOUT="140")
    meta = {"device": device, "os_major": os_major}
    if sp001 or sp002:
        meta["overlay"] = overlay.verify(runtime, sp002=sp002)
    for key, command in [("isim", [isim, "version"]), ("swift", [isim, "toolchain", "status"]),
                         ("clang", [llvm / "clang", "--version"])]:
        version = subprocess.check_output(command, env=env, timeout=20, text=True)
        meta[key] = version_line(version)
    if meta["isim"] != "isim 0.36.0" or not meta["swift"].startswith("Swift 6.2.4"):
        raise RuntimeError("Toolchain does not match the pinned build")
    with tempfile.TemporaryDirectory() as state:
        env["ISIM_DATA"] = state
        command = [isim, "test", "-project", "Countertop.xcodeproj", "-scheme", "Countertop",
                   "--device", "iphone15", "--os", str(os_major), "-resultBundlePath", output]
        with (output / "isim.log").open("wb") as handle:
            p = subprocess.Popen(command, cwd=project, stdout=handle, stderr=subprocess.STDOUT,
                                 env=env, start_new_session=True)
            try:
                meta["test_exit"] = p.wait(timeout=180)
            except BaseException:
                os.killpg(p.pid, signal.SIGKILL)
                p.wait()
                raise
    # Keep paths in published results independent of local usernames and temp folders.
    for path in output.iterdir():
        if path.suffix in {".log", ".xml"}:
            path.write_text(path.read_text(errors="replace").replace(str(project), "Countertop")
                            .replace(str(ROOT), "simparity"))
    (output / "linux.json").write_text(json.dumps(meta, indent=2) + "\n")
    results, _ = parse_results(output)
    if meta["test_exit"] != (65 if "fail" in results.values() else 0):
        raise RuntimeError("isim exit code does not match its JUnit results")
    return results
