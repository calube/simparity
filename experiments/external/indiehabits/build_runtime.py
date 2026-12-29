"""Build the IndieHabits runtime candidate from a pinned isim source checkout."""

import argparse
import ast
from pathlib import Path
import shlex
import shutil
import subprocess
import sys
import tempfile

from experiments.sp002.build import UIKIT_BUILD
from simparity import collect, external, indiehabits_journeys_linux as linux, overlay


REVISION = "a9d8a1b82ef570e925c3d950706c8e8447f59a91"
TREE = "d1ce452cb719c006a3ce41bef6a23e901326645a"
PATCH = Path(__file__).with_name("sdk.patch")
FOUNDATION_HEADER = Path("System/Library/Frameworks/Foundation.framework/Headers/NSUserDefaults.h")


def foundation_aliases(recipe: str) -> list[str]:
    names = next(
        ast.literal_eval(node.value) for node in ast.parse(recipe).body
        if isinstance(node, ast.Assign) and len(node.targets) == 1
        and ast.unparse(node.targets[0]) == "OBJC_NAMES['Foundation']"
    )
    aliases = []
    for swift, objc in names.items():
        legacy = f"_TtC10Foundation{len(swift)}{swift}"
        for kind in ("OBJC_CLASS", "OBJC_METACLASS"):
            aliases.extend(("-alias", f"_{kind}_$_{objc}", f"_{kind}_$_{legacy}"))
    return aliases


def _require(command: list, cwd: Path, environment: dict, log: Path, timeout: int) -> None:
    code = linux._run(command, cwd, environment, log, timeout)
    if code:
        raise RuntimeError(f"{command[0]} exited {code}, see {log.name}")


def build(source: Path, tools: Path, output: Path) -> dict:
    source, tools, output = (path.resolve() for path in (source, tools, output))
    if any(output.is_relative_to(path) for path in (source, tools)):
        raise RuntimeError("Runtime output must be outside the pinned source and tools")
    locked = overlay.sha(external.ROOT / "toolchain.lock.json")
    if (tools / "lock").read_text().strip() != locked:
        raise RuntimeError("IndieHabits runtime tools do not match toolchain.lock.json")
    subprocess.run(["git", "-C", source, "cat-file", "-e", REVISION + "^{commit}"], timeout=10, check=True)
    output.mkdir(parents=True, exist_ok=False)
    with tempfile.TemporaryDirectory(prefix="simparity-indiehabits-runtime-") as temporary:
        work = Path(temporary)
        checkout = work / "source"
        subprocess.run(["git", "-c", "protocol.file.allow=always", "clone", "--quiet", "--shared",
                        "--no-checkout", "--", source, checkout], timeout=90, check=True)
        subprocess.run(["git", "-C", checkout, "-c", "core.hooksPath=/dev/null", "checkout", "--quiet",
                        "--detach", REVISION], timeout=90, check=True)
        subprocess.run(["git", "-C", checkout, "apply", "--index", PATCH], timeout=10, check=True)
        tree = subprocess.check_output(["git", "-C", checkout, "write-tree"], text=True, timeout=10).strip()
        if tree != TREE:
            raise RuntimeError("Patched IndieHabits SDK source tree changed")

        runtime = output / "runtime"
        shutil.copytree(tools / "isim", runtime, symlinks=True)
        sdk = runtime / "sdk"
        shutil.copyfile(checkout / "isim/sdk-src/Frameworks/Foundation/NSUserDefaults.h", sdk / FOUNDATION_HEADER)
        llvm = tools / "llvm/usr/lib/llvm-21/bin"
        environment, profile = linux._environment(tools, runtime)
        environment["XDG_CACHE_HOME"] = str(work / "cache")
        recipe = (checkout / "isim/buildlib/swift.py").read_text()
        overlays = checkout / "isim/swift/overlays"
        for module in ("Foundation", "SwiftUI"):
            stage = work / module
            stage.mkdir()
            obj = stage / f"{module}.o"
            swiftmodule = stage / f"{module}.swiftmodule"
            _require(
                [runtime / "bin/isim", "swiftc", "-parse-as-library", "-module-name", module,
                 "-module-link-name", f"swift{module}", "-enable-library-evolution",
                 "-Xfrontend", "-disable-objc-attr-requires-foundation-module", "-warnings-as-errors",
                 "-Wwarning", "DeprecatedDeclaration", "-emit-module", "-emit-module-path", swiftmodule,
                 "-wmo", "-c", "-o", obj, *sorted((overlays / module).glob("*.swift")),
                 *sorted(overlays.glob(f"{module}+*.swift"))],
                stage, environment, output / f"{module}-swift.log", 600,
            )
            link, = (line for line in recipe.splitlines() if line.startswith(f"{module} "))
            libraries = shlex.split(link.split("#", 1)[0])[1:]
            objects = [obj]
            if module == "Foundation":
                if libraries.pop(0) != "Foundation-compat.o":
                    raise RuntimeError("Unexpected Foundation link inputs")
                compat = stage / "Foundation-compat.o"
                _require([llvm / "clang", "-target", "x86_64-apple-ios17.0-simulator", "-isysroot", sdk,
                          "-c", overlays / "Foundation/compat.c", "-o", compat],
                         stage, environment, output / "Foundation-compat.log", 120)
                objects.append(compat)
                libraries.extend(foundation_aliases(recipe))
            filename = f"libswift{module}.dylib"
            lib = sdk / "usr/lib/swift"
            _require(
                [llvm / "ld64.lld", "-arch", "x86_64", "-platform_version", "ios-simulator", "17.0", "0",
                 "-dylib", "-install_name", f"/usr/lib/swift/{filename}", "-o", stage / filename, *objects,
                 "-L", sdk / "usr/lib", "-L", lib, "-F", sdk / "System/Library/Frameworks",
                 "-lSystem", "-lobjc", "-lswiftCore", *libraries],
                stage, environment, output / f"{module}-link.log", 120,
            )
            shutil.copyfile(stage / filename, lib / filename)
            for suffix in (".swiftmodule", ".swiftdoc", ".swiftsourceinfo"):
                shutil.copyfile(swiftmodule.with_suffix(suffix),
                                lib / f"{module}.swiftmodule" / ("x86_64-apple-ios-simulator" + suffix))

        command = work / "build-uikit.sh"
        command.write_text("set -euo pipefail\n" + UIKIT_BUILD.replace("isim/frameworks/UIKit", "source/isim/frameworks/UIKit"))
        _require(["bash", command], work, dict(environment, work=str(work), sdk=str(sdk)),
                 output / "UIKit-build.log", 650)
        shutil.copyfile(work / "UIKit", sdk / overlay.UIKIT)
        _require(["python3", checkout / "isim/tools/abi-check.py", sdk], work, environment, output / "abi.log", 180)
    report = {
        "schema_version": 1, "source_revision": REVISION, "source_tree": TREE, "profile": profile,
        "build_recipe_sha256": overlay.sha(Path(__file__)), "uikit_recipe_sha256": overlay.sha(external.ROOT / "experiments/sp002/build.py"),
        "patch_sha256": overlay.sha(PATCH), "abi_log_sha256": overlay.sha(output / "abi.log"),
        "runtime_files": {name: overlay.sha(runtime / name) for name in linux.RUNTIME_FILES},
    }
    collect.write(output / "build.json", report)
    return report


def main() -> int:
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ("source", "tools", "out"):
        parser.add_argument(f"--{option}", type=Path, required=True)
    args = parser.parse_args()
    try:
        build(args.source, args.tools, args.out)
    except (OSError, RuntimeError, ValueError, subprocess.SubprocessError) as error:
        print(f"Incomplete IndieHabits runtime build: {error}", file=sys.stderr)
        return 2
    return 0


if __name__ == "__main__":
    sys.exit(main())
