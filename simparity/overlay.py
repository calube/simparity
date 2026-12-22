"""Isolate SP-001 from stock v1 and bind each run to one local build."""
import hashlib
import json
from pathlib import Path
import re

ROOT = Path(__file__).resolve().parents[1]
RECIPE = ROOT / "experiments/sp001"
RUNTIME = ROOT / "runs/sp001-tools"
LIBRARY = "libswiftSwiftUI.dylib"
MODULE = "SwiftUI.swiftmodule/x86_64-apple-ios-simulator.swiftmodule"
MODULE_SHA = "e92c6a2cfb75ffdb267111a1e5b67f275788baba97e3b37a4b6bde8875c71711"


def sha(path):
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def identity(library):
    return {"name": "SP-001", "library_sha256": library, "module_sha256": MODULE_SHA,
            "recipe_sha256": sha(RECIPE / "build.sh"), "patch_sha256": sha(RECIPE / "live-dates.patch")}


def check_record(value):
    if not isinstance(value, dict):
        raise ValueError("Missing overlay identity")
    library = value.get("library_sha256")
    if not isinstance(library, str) or not re.fullmatch("[0-9a-f]{64}", library) or value != identity(library):
        raise ValueError("Unexpected overlay identity")


def measured(runtime):
    sdk = runtime / "isim/sdk/usr/lib/swift"
    if sha(sdk / MODULE) != MODULE_SHA:
        raise ValueError("Unexpected SP-001 overlay module")
    return identity(sha(sdk / LIBRARY))


def verify(runtime):
    build = measured(runtime)
    if json.loads((runtime / "build.json").read_text()) != build:
        raise ValueError("SP-001 overlay changed since build")
    return build


if __name__ == "__main__":
    build = measured(RUNTIME)
    with (RUNTIME / "build.json").open("x") as manifest:
        json.dump(build, manifest, sort_keys=True, indent=2)
        manifest.write("\n")
