#!/usr/bin/env python3
"""Headless session. Supply an isim .app and exchange one JSON object per line."""
import argparse
import json
import os
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import time

ROOT = Path(__file__).resolve().parent
ISIM = ROOT / ".tools/isim/bin/isim"

def output(payload):
    print(json.dumps(payload, ensure_ascii=False), flush=True)

def action(req, previous):
    if not isinstance(req, dict) or set(req) - {"tap", "wait", "expect"}:
        raise ValueError("Use tap (id), wait (seconds), expect (id -> text), or {} to observe")
    pause = req.get("wait", 0.35)
    if type(pause) not in (int, float) or not 0 <= pause <= 10:
        raise ValueError("Expected wait in [0,10]")
    target = req.get("tap")
    prefix = ""
    if target is not None:
        if not isinstance(target, str) or not re.fullmatch(r"[A-Za-z0-9._-]{1,100}", target):
            raise ValueError("Invalid accessibility identifier")
        if len(previous.get(target, [])) != 1:
            raise ValueError("Unknown or ambiguous identifier: " + target)
        prefix = f"tapid {target}; "
    expected = req.get("expect", {})
    if not isinstance(expected, dict) or any(not isinstance(v, str) for v in expected.values()):
        raise ValueError("Expected id -> text strings")
    return prefix + f"wait {pause:.3f}; ", expected

def extract(tree):
    # isim includes offscreen content. These are view observations, not hit-test results.
    nodes = {}
    for line in tree.splitlines():
        match = re.search(r" id=([^ ]+)(?: text=(.*))?$", line)
        if match and " hidden " not in line:
            nodes.setdefault(match[1], []).append(match[2])
    return nodes

def session(app):
    if not ISIM.exists() or not app.is_dir():
        raise ValueError("Run setup.py and supply an existing .app directory")
    runs = ROOT / "runs"
    runs.mkdir(exist_ok=True)
    out = Path(tempfile.mkdtemp(prefix="session-", dir=runs))
    with tempfile.TemporaryDirectory() as state, (out / "device.log").open("w") as log:
        env = dict(os.environ, ISIM_DATA=state, ISIM_ANIMATIONS="0", ISIM_SKIP_LAUNCH_SCREEN="1")
        env.pop("ISIM_SCRIPT", None)
        env.pop("ISIM_CONTROL", None)
        env.pop("ISIM_SDK", None)
        fifo = Path(state) / "commands"
        device = subprocess.Popen([ISIM, "run", app, "--headless", "--device", "iphone15",
                                   "--os", "18", "--control", fifo],
                                  cwd=out, env=env, stdout=log, stderr=subprocess.STDOUT)
        def until(predicate, seconds=10):
            end = time.monotonic() + seconds
            while not predicate():
                if device.poll() is not None or time.monotonic() > end:
                    raise RuntimeError(f"Simulator stopped or timed out. See {out}/device.log")
                time.sleep(0.025)
        def send(command):
            subprocess.run([ISIM, "send", command], env=env, cwd=out, timeout=8,
                           stdout=log, stderr=subprocess.STDOUT, check=True)
        try:
            until(lambda: (Path(state) / "Library/isim/control").exists()
                  and Path(f"/proc/{device.pid}/exe").resolve().name == "isim-runtime")
            nodes = {}
            index = 0
            while True:
                if index == 0:
                    req = {"wait": 0.65}
                else:
                    line = sys.stdin.readline()
                    if not line:
                        break
                    req = json.loads(line)
                    if req == {"quit": True}:
                        break
                cmd, expected = action(req, nodes)
                tree, png = out / f"{index}.txt", out / f"{index}.png"
                send(cmd + f"dump views {tree.name}; shot {png.name}")
                until(lambda: png.exists() and png.read_bytes().endswith(b"IEND\xaeB`\x82")
                      and tree.is_file(), 18)
                nodes = extract(tree.read_text())
                missing = [key for key, val in expected.items() if nodes.get(key) != [val]]
                output({"step": index, "ids": nodes, "tree": str(tree), "png": str(png),
                        "mismatches": missing, "backend": "isim"})
                if missing:
                    raise ValueError("View expectation failed: " + ", ".join(missing))
                index += 1
            send("quit")
            if device.wait(timeout=5) != 0:
                raise RuntimeError(f"Abnormal exit. See {out}/device.log")
        finally:
            if device.poll() is None:
                device.terminate()
                try:
                    device.wait(timeout=3)
                except subprocess.TimeoutExpired:
                    device.kill()
                    device.wait()

if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("app", type=Path)
    try:
        session(parser.parse_args().app.resolve())
    except (ValueError, OSError, RuntimeError, subprocess.SubprocessError) as error:
        output({"error": str(error)})
        sys.exit(1)
