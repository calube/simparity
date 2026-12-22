#!/usr/bin/env python3
"""Run a clean simulator test and inject a duplicate-order bug into a disposable copy."""
import hashlib
import json
import os
import platform
import re
import shutil
import subprocess
import tempfile
import time
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
TOOLS = ROOT / ".tools"
PROJECT = ["-project", "Countertop.xcodeproj", "-scheme", "Countertop"]
DEVICE = ["--device", "iphone15", "--os", "18"]
NAMES = ["testDifferentOrdersAreNotCollapsed", "testLostResponseAndRetry", "testRetryKeepsOneOrder"]

def require(condition, reason):
    if not condition:
        raise RuntimeError(reason)

def fingerprint(root):
    files = {str(p.relative_to(root)): hashlib.sha256(p.read_bytes()).hexdigest()
             for p in sorted(root.rglob("*")) if p.is_file()}
    return hashlib.sha256(json.dumps(files, sort_keys=True).encode()).hexdigest()

def run_case(folder, broken, result):
    logs = folder / ("duplicate" if broken else "baseline")
    logs.mkdir()
    with tempfile.TemporaryDirectory(prefix="checkout-") as d:
        work = Path(d) / "Countertop"
        shutil.copytree(ROOT / "legacy" / "Countertop", work,
                        ignore=shutil.ignore_patterns("build", "DerivedData", "xcuserdata", ".DS_Store"))
        if broken:
            source = work / "Countertop/Checkout.swift"
            old = "cafe.place(key: orderKey)"
            new = "cafe.place(key: orderKey + attempts)"
            original = source.read_text()
            require(original.count(old) == 1, "Mutation site changed")
            source.write_text(original.replace(old, new))
            result["change"] = [old, new]
        result["input_sha256"] = fingerprint(work)
        result["seconds"] = {}
        env = dict(os.environ)
        env.update(PATH=f"{TOOLS}/isim/bin:{TOOLS}/llvm/usr/lib/llvm-21/bin:" + env["PATH"],
                   CLANG=str(TOOLS / "llvm/usr/lib/llvm-21/bin/clang"),
                   LD_LIBRARY_PATH=str(TOOLS / "llvm/usr/lib/x86_64-linux-gnu"),
                   ISIM_SWIFT_TOOLCHAIN=str(TOOLS / "swift"),
                   ISIM_ANIMATIONS="0", ISIM_SKIP_LAUNCH_SCREEN="1")
        def execute(tag, command, expected=0):
            env["ISIM_DATA"] = str(Path(d) / ("state-" + tag))
            start = time.monotonic()
            p = subprocess.run(command, cwd=work, env=env, stdout=subprocess.PIPE,
                               stderr=subprocess.STDOUT, text=True, errors="replace", timeout=120)
            result["seconds"][tag] = round(time.monotonic() - start, 3)
            log = p.stdout.replace(d, "<tmp>").replace(str(ROOT), "<kit>")
            (logs / (tag + ".log")).write_text(log)
            print(f"{logs.name:10} {tag:7} exit {p.returncode:2}   {result['seconds'][tag]:.3f}s", flush=True)
            require(p.returncode == expected, f"Unexpected exit from {tag}. See {logs}/{tag}.log")
            return log

        execute("build", ["isim", "build", *PROJECT])
        binary = "build/Countertop.app"
        info = execute("binary", ["isim", "info", binary])
        require("platform iossimulator" in info, "Missing simulator platform")
        result["binary_sha256"] = hashlib.sha256((work / binary / "Countertop").read_bytes()).hexdigest()
        trace = "wait 0.6; dump views start.txt; shot start.png; tapid submit; wait 0.5; " \
                "dump views lost.txt; shot lost.png; tapid submit; wait 0.5; " \
                "dump views retry.txt; shot retry.png; quit"
        execute("run", ["isim", "run", binary, *DEVICE, "--headless", "--script", trace])
        result["states"] = []
        for stage, status, attempts, orders in [
                ("start", "Your order", 0, 0), ("lost", "No reply yet", 1, 1),
                ("retry", "Order confirmed", 2, 2 if broken else 1)]:
            for suffix in [".txt", ".png"]:
                shutil.copyfile(work / (stage + suffix), logs / (stage + suffix))
            tree = (logs / (stage + ".txt")).read_text()
            require((logs / (stage + ".png")).read_bytes().startswith(b"\x89PNG\r\n\x1a\n"), "Missing screenshot")
            actual = dict(re.findall(r" id=(status|attempts|orders) text=(.+)$", tree, re.M))
            require(actual == {"status": status, "attempts": f"Attempts: {attempts}",
                               "orders": f"Orders: {orders}"}, f"Unexpected {stage} view tree: {actual}")
            if stage == "retry":
                number = re.findall(r" text=Pickup #(\d+)$", tree, re.M)
                require(number == ["105" if broken else "104"], "Unexpected receipt")
                actual["receipt"] = number[0]
            result["states"].append(actual)

        code = 65 if broken else 0
        test = execute("test", ["isim", "test", *PROJECT, *DEVICE], expected=code)
        result["test_exit"] = code
        result["tests"] = {}
        for name in NAMES:
            hits = re.findall(r"^Test Case .* " + name + r"\]' (passed|failed) ", test, re.M)
            want = "failed" if broken and name in NAMES[1:] else "passed"
            require(hits == [want], f"{name} must run once and be {want}, got {hits}")
            result["tests"][name] = hits[0]
        if broken:
            require('XCTAssertEqual failed: ("2") is not equal to ("1")' in test and
                    "CountertopUITests.swift:" in test and "XCTAssertTrue failed" in test,
                    "No evidence both test layers detected the mutation")

def main():
    if not (TOOLS / "lock").exists():
        raise SystemExit("Run python3 setup.py first.")
    lock = hashlib.sha256((ROOT / "toolchain.lock.json").read_bytes()).hexdigest()
    require((TOOLS / "lock").read_text().strip() == lock, "Toolchain lock changed")
    runs = ROOT / "runs"
    runs.mkdir(exist_ok=True)
    dest = Path(tempfile.mkdtemp(prefix="run-", dir=runs))
    report = {"host": platform.system() + " " + platform.machine(), "backend": "isim 0.36.0",
              "profile": "iphone15 / 18", "apple_simulator": "unverified",
              "toolchain_lock_sha256": lock, "outcome": "incomplete", "baseline": {}, "duplicate": {}}
    try:
        run_case(dest, False, report["baseline"])
        run_case(dest, True, report["duplicate"])
        report["outcome"] = "baseline passed and injected defect detected"
        print(report["outcome"])
    except Exception as exc:
        report["error"] = str(exc)
        raise
    finally:
        (dest / "report.json").write_text(json.dumps(report, indent=2) + "\n")
        print(dest / "report.json")

if __name__ == "__main__":
    main()
