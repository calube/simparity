"""Build a disposable UIKit routing trace over the validated IndieHabits runtime."""

from pathlib import Path
import shutil
import subprocess

from experiments.external.indiehabits import build_runtime
from experiments.sp002.build import UIKIT_BUILD
from simparity import collect, overlay


PATCH = Path(__file__).with_name("trace-uikit.patch")
UIKIT_FILE = "sdk/" + overlay.UIKIT
ROUTING_SOURCE_FILE = "isim/frameworks/UIKit/UIApplication.m"


def instrument(source: Path, runtime: Path, work: Path, output: Path, environment: dict) -> tuple[Path, dict]:
    checkout = work / "source"
    subprocess.run(["git", "-c", "protocol.file.allow=always", "clone", "--quiet", "--shared",
                    "--no-checkout", "--", source.resolve(), checkout], timeout=90, check=True)
    git = ["git", "-C", checkout, "-c", "core.hooksPath=/dev/null"]
    subprocess.run([*git, "checkout", "--quiet", "--detach", build_runtime.REVISION], timeout=90, check=True)
    subprocess.run([*git, "apply", "--index", build_runtime.PATCH], timeout=10, check=True)
    base = subprocess.check_output([*git, "write-tree"], text=True, timeout=10).strip()
    collect.require(base == build_runtime.TREE, "Linux Create trace base tree differs from the pinned runtime")
    subprocess.run([*git, "apply", "--index", PATCH], timeout=10, check=True)
    changed = subprocess.check_output([*git, "diff", "--cached", "--name-only", base],
                                      text=True, timeout=10).splitlines()
    collect.require(changed == [ROUTING_SOURCE_FILE], "Linux Create trace patch modifies unexpected files")
    tree = subprocess.check_output([*git, "write-tree"], text=True, timeout=10).strip()

    measured = work / "runtime"
    shutil.copytree(runtime, measured, symlinks=True)
    destination = measured / UIKIT_FILE
    collect.require(not destination.is_symlink() and destination.resolve().is_relative_to(measured),
                    "Linux Create trace UIKit destination escaped the copied runtime")
    script = work / "build-traced-uikit.sh"
    script.write_text("set -euo pipefail\n" + UIKIT_BUILD.replace("isim/frameworks/UIKit", "source/isim/frameworks/UIKit"))
    sdk = measured / "sdk"
    build_log = output / "routing-uikit-build.log"
    build_runtime._require(["bash", script], work, dict(environment, work=str(work), sdk=str(sdk)), build_log, 650)
    stock_hash = overlay.sha(runtime / UIKIT_FILE)
    instrumented_hash = overlay.sha(work / "UIKit")
    collect.require(stock_hash != instrumented_hash, "Linux Create trace did not build a distinct UIKit")
    shutil.copyfile(work / "UIKit", destination)
    abi_log = output / "routing-abi.log"
    build_runtime._require(["python3", checkout / "isim/tools/abi-check.py", sdk], work, environment, abi_log, 180)
    collect.require(abi_log.read_text(errors="replace").rstrip().endswith("abi check: OK"),
                    "Linux Create trace did not verify its ABI")
    return measured, {
        "base_tree": base, "instrumented_tree": tree, "patch_sha256": overlay.sha(PATCH),
        "original_uikit_sha256": stock_hash, "instrumented_uikit_sha256": instrumented_hash,
        "build_log_sha256": overlay.sha(build_log), "abi_log_sha256": overlay.sha(abi_log),
    }
