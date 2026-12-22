#!/usr/bin/env bash
# Rebuild just the SwiftUI overlay from the Apache-2.0 isim sources.
# Use the same iOS simulator target and links as isim/buildlib/swift.py.
set -eo pipefail
cd "$(dirname "$0")/../.."
source activate.sh
trap 'rm -rf -- "$work" "$ISIM_DATA"' EXIT
work=$(mktemp -d)
root="$PWD"
archive=.downloads/isim-source.tar.gz
ref=a9d8a1b82ef570e925c3d950706c8e8447f59a91
sha=fb46882858acb2430987f19d1de952eb4036dc78313df8cbb5477c1f05af2634
mkdir -p .downloads
if [[ ! -e "$archive" ]]; then
    curl --fail --location --proto '=https' --retry 2 --max-time 300 \
        "https://codeload.github.com/kolabs-dev/isim/tar.gz/$ref" -o "$work/source.tar.gz"
    echo "$sha  $work/source.tar.gz" | sha256sum -c -
    mv "$work/source.tar.gz" "$archive"
fi
echo "$sha  $archive" | sha256sum -c -
tar -xzf "$archive" -C "$work" --strip-components=1 "isim-$ref/isim/swift/overlays/SwiftUI"
(cd "$work" && git apply "$root/experiments/sp001/live-dates.patch")
sdk="$root/.tools/isim/sdk"
dest="$root/runs/sp001-tools"
mkdir -p "$root/runs"
test ! -e "$dest" || { echo "Use a fresh runs/sp001-tools directory" >&2; exit 1; }
cd "$work"
mkdir SwiftUI.swiftmodule
isim swiftc -parse-as-library -module-name SwiftUI -module-link-name swiftSwiftUI \
    -Xfrontend -disable-objc-attr-requires-foundation-module -enable-library-evolution \
    -emit-module -emit-module-path SwiftUI.swiftmodule/x86_64-apple-ios-simulator.swiftmodule \
    -wmo -c -o SwiftUI.o isim/swift/overlays/SwiftUI/*.swift
ld64.lld -arch x86_64 -platform_version ios-simulator 17.0 0 -dylib \
    -install_name /usr/lib/swift/libswiftSwiftUI.dylib -o libswiftSwiftUI.dylib SwiftUI.o \
    -L "$sdk/usr/lib" -L "$sdk/usr/lib/swift" -F "$sdk/System/Library/Frameworks" \
    -lSystem -lobjc -lswiftCore -lswiftDeveloperToolsSupport -lswiftObjectiveC \
    -lswiftFoundation -lswiftUIKit -lswiftUniformTypeIdentifiers -lswiftCoreTransferable \
    -lswiftCombine -lswiftDispatch -lswiftCoreGraphics -lswiftObservation -lswift_Concurrency \
    -framework Foundation -framework UIKit -framework CoreText -framework Accessibility -lisim_host
mkdir "$dest"
cp -a "$root/.tools/isim" "$dest/isim"
cp libswiftSwiftUI.dylib "$dest/isim/sdk/usr/lib/swift/"
cp SwiftUI.swiftmodule/* "$dest/isim/sdk/usr/lib/swift/SwiftUI.swiftmodule/"
sha256sum libswiftSwiftUI.dylib SwiftUI.swiftmodule/*.swiftmodule
cd "$root"
python3 -m simparity.overlay
