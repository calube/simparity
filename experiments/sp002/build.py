"""Build the cumulative SwiftUI and UIKit candidate from the pinned isim source."""
from pathlib import Path
import subprocess
import tempfile

HERE = Path(__file__).resolve().parent

UIKIT_BUILD = r'''uikit_objects="$work/uikit-objects"
mkdir "$uikit_objects"
for src in isim/frameworks/UIKit/*.m isim/frameworks/UIKit/*.c; do
    arc=()
    case "$src" in
        *.mrc.m) arc=(-fno-objc-arc) ;;
        *.m) arc=(-fobjc-arc) ;;
    esac
    "$CLANG" -target x86_64-apple-ios15.0-simulator -nostdlibinc \
        -isystem "$sdk/usr/include" -iframework "$sdk/System/Library/Frameworks" \
        -O1 -g -fobjc-runtime=ios-15.0 -Wall -Wno-unused-parameter \
        -Wno-objc-designated-initializers -Wno-missing-noescape \
        -Wno-mismatched-parameter-types -fno-stack-protector \
        -Werror -Wno-error=deprecated-declarations "${arc[@]}" \
        -Iisim/frameworks/UIKit -c "$src" -o "$uikit_objects/${src##*/}.o"
done
ld64.lld -arch x86_64 -platform_version ios-simulator 15.0 0 -dylib \
    -install_name /System/Library/Frameworks/UIKit.framework/UIKit -o UIKit \
    "$uikit_objects"/*.o -L "$sdk/usr/lib" -F "$sdk/System/Library/Frameworks" \
    -lSystem -lobjc -framework Foundation -framework CoreGraphics -lisim_host
'''


def recipe():
    source = (HERE.parent / "sp001/build.sh").read_text()
    swift_tree = '"isim-$ref/isim/swift/overlays/SwiftUI"'
    for before, after in (
        (swift_tree, swift_tree + ' "isim-$ref/isim/frameworks/UIKit"'),
        ('live-dates.patch")',
         'live-dates.patch" "$root/experiments/sp002/on-dismiss.patch" '
         '"$root/experiments/sp002/cover-accessibility.patch" '
         '"$root/experiments/sp002/uikit-accessibility.patch")'),
        ('dest="$root/runs/sp001-tools"', 'dest="$root/runs/sp002-tools"'),
        ('fresh runs/sp001-tools', 'fresh runs/sp002-tools'),
        ('mkdir "$dest"', UIKIT_BUILD + 'mkdir "$dest"'),
        ('cp SwiftUI.swiftmodule/* "$dest/isim/sdk/usr/lib/swift/SwiftUI.swiftmodule/"',
         'cp SwiftUI.swiftmodule/* "$dest/isim/sdk/usr/lib/swift/SwiftUI.swiftmodule/"\n'
         'cp UIKit "$dest/isim/sdk/System/Library/Frameworks/UIKit.framework/UIKit"'),
        ('sha256sum libswiftSwiftUI.dylib SwiftUI.swiftmodule/*.swiftmodule',
         'sha256sum libswiftSwiftUI.dylib SwiftUI.swiftmodule/*.swiftmodule UIKit'),
        ('python3 -m simparity.overlay', 'python3 -m simparity.overlay --sp002'),
    ):
        if source.count(before) != 1:
            raise ValueError(f"Unexpected SP-001 build recipe at {before!r}")
        source = source.replace(before, after)
    return source


if __name__ == "__main__":
    with tempfile.NamedTemporaryFile(mode="w", dir=HERE) as build:
        build.write(recipe())
        build.flush()
        subprocess.run(["bash", build.name], check=True)
