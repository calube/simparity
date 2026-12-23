"""Isolate overlay candidates from stock v1 and bind each run to one local build."""
import argparse
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / "experiments/sp001"
RUNTIME = ROOT / "runs/sp001-tools"
DISMISSAL = ROOT / "experiments/sp002"
CANDIDATE = ROOT / "runs/sp002-tools"
LIBRARY = "libswiftSwiftUI.dylib"
MODULE = "SwiftUI.swiftmodule/x86_64-apple-ios-simulator.swiftmodule"
MODULE_SHA = "e92c6a2cfb75ffdb267111a1e5b67f275788baba97e3b37a4b6bde8875c71711"
UIKIT = "System/Library/Frameworks/UIKit.framework/UIKit"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def identity(library, *, sp002=False, uikit=None):
    record = {"name": "SP-001", "library_sha256": library, "module_sha256": MODULE_SHA,
              "recipe_sha256": sha(RECIPE / "build.sh"), "patch_sha256": sha(RECIPE / "live-dates.patch")}
    if sp002:
        if not isinstance(uikit, str) or not re.fullmatch("[0-9a-f]{64}", uikit):
            raise ValueError("Missing SP-002 UIKit overlay identity")
        record.update(name="SP-001 + SP-002",
                      dismissal_patch_sha256=sha(DISMISSAL / "on-dismiss.patch"),
                      dismissal_recipe_sha256=sha(DISMISSAL / "build.py"),
                      cover_patch_sha256=sha(DISMISSAL / "cover-accessibility.patch"),
                      uikit_patch_sha256=sha(DISMISSAL / "uikit-accessibility.patch"),
                      uikit_sha256=uikit)
    return record


def check_record(value, *, sp002=False):
    if not isinstance(value, dict):
        raise ValueError("Missing overlay identity")
    library = value.get("library_sha256")
    uikit = value.get("uikit_sha256") if sp002 else None
    if (not isinstance(library, str) or not re.fullmatch("[0-9a-f]{64}", library)
            or value != identity(library, sp002=sp002, uikit=uikit)):
        raise ValueError("Unexpected overlay identity")


def measured(runtime, *, sp002=False):
    sdk = runtime / "isim/sdk/usr/lib/swift"
    if sha(sdk / MODULE) != MODULE_SHA:
        raise ValueError("Unexpected SwiftUI overlay module")
    uikit = sha(runtime / "isim/sdk" / UIKIT) if sp002 else None
    return identity(sha(sdk / LIBRARY), sp002=sp002, uikit=uikit)


def verify(runtime, *, sp002=False):
    build = measured(runtime, sp002=sp002)
    if json.loads((runtime / "build.json").read_text()) != build:
        raise ValueError(f"{build['name']} overlay changed since build")
    return build


if __name__ == "__main__":
    parser = argparse.ArgumentParser()
    parser.add_argument("--sp002", action="store_true")
    args = parser.parse_args()
    runtime = CANDIDATE if args.sp002 else RUNTIME
    build = measured(runtime, sp002=args.sp002)
    with (runtime / "build.json").open("x") as manifest:
        json.dump(build, manifest, sort_keys=True, indent=2)
        manifest.write("\n")
