#!/usr/bin/env python3
"""Install pinned tools inside this checkout on x86_64 Debian 13. No sudo or shell profile changes."""
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import platform
import subprocess
import tempfile

ROOT = Path(__file__).resolve().parent
LOCK = ROOT / "toolchain.lock.json"
CACHE = ROOT / ".downloads"
TOOLS = ROOT / ".tools"
PIN = hashlib.sha256(LOCK.read_bytes()).hexdigest()

def sha256(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()

def obtain(entry):
    name, (expected, url) = entry
    dest = CACHE / name
    if dest.is_file() and sha256(dest) == expected:
        return dest
    print("Fetching", name, flush=True)
    temp = dest.with_suffix(".partial")
    subprocess.run(["curl", "--proto", "=https", "--proto-redir", "=https",
                    "--fail", "--silent", "--show-error", "--location", "--retry", "3",
                    "--max-time", "900", "--output", str(temp), url], check=True)
    if sha256(temp) != expected:
        raise SystemExit("Digest mismatch for " + name)
    temp.replace(dest)
    return dest

def main():
    if platform.system() != "Linux" or platform.machine() != "x86_64":
        raise SystemExit("This setup targets Debian 13 on x86_64 Linux.")
    if TOOLS.exists():
        if (TOOLS / "lock").read_text().strip() != PIN:
            raise SystemExit("Toolchain changed. Move .tools aside before reinstalling.")
        print("Pinned tools already installed.")
        return
    CACHE.mkdir(exist_ok=True)
    with concurrent.futures.ThreadPoolExecutor(max_workers=4) as pool:
        paths = list(pool.map(obtain, json.loads(LOCK.read_text()).items()))
    with tempfile.TemporaryDirectory(dir=ROOT) as stage:
        out = Path(stage) / "tools"
        out.mkdir()
        for path in paths:
            print("Extracting", path.name, flush=True)
            if path.name.endswith(".deb"):
                subprocess.run(["dpkg-deb", "-x", path, out / "llvm"], check=True)
            else:
                target = out / path.name.split(".")[0]
                target.mkdir()
                subprocess.run(["tar", "--no-same-owner", "--strip-components=1",
                                "-xzf", path, "-C", target], check=True)
        env = dict(os.environ, LD_LIBRARY_PATH=str(out / "llvm/usr/lib/x86_64-linux-gnu"),
                   ISIM_SWIFT_TOOLCHAIN=str(out / "swift"))
        for exe, opts in [("llvm/usr/lib/llvm-21/bin/clang", ["--version"]),
                          ("isim/bin/isim", ["version"]), ("isim/bin/isim", ["toolchain", "status"])]:
            subprocess.run([out / exe, *opts], check=True, env=env)
        (out / "lock").write_text(PIN + "\n")
        out.rename(TOOLS)
    print("Ready. Run python3 legacy/demo.py or source activate.sh in Bash.")

if __name__ == "__main__":
    main()
