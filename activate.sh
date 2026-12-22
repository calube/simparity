# Source from Bash to use the tools with other projects on Linux.
toolroot="$(cd -- "$(dirname -- "${BASH_SOURCE[0]}")" && pwd)/.tools"
if ! test -x "$toolroot/isim/bin/isim"; then
    echo "Run python3 setup.py first" >&2
    return 1
fi
export PATH="$toolroot/isim/bin:$toolroot/llvm/usr/lib/llvm-21/bin:$PATH"
export CLANG="$toolroot/llvm/usr/lib/llvm-21/bin/clang"
export ISIM_SWIFT_TOOLCHAIN="$toolroot/swift"
export LD_LIBRARY_PATH="$toolroot/llvm/usr/lib/x86_64-linux-gnu${LD_LIBRARY_PATH:+:$LD_LIBRARY_PATH}"
export ISIM_DATA="$(mktemp -d)"
export ISIM_ANIMATIONS=0 ISIM_SKIP_LAUNCH_SCREEN=1
unset toolroot
