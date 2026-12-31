#!/bin/bash
# Build the engine with its real AIR/ir3 backend and no OpenGL dependency.
set -eo pipefail
here=$(cd "$(dirname "$0")" && pwd)
port=$(dirname "$here")
kernel=$port/../hakios-xnu-kernel
engine=$kernel/graphics/arcturus
export BOARD=pong IOS_ARCH=arm64e
source "$kernel/darwin/userland/env.sh"
set -u
if [[ $DARWIN_LLD != 0 ]]; then
    echo "Use the arm64e ld64 toolchain (DARWIN_LD)" >&2
    exit 1
fi
out=$port/build/arcturus
mesa=$XNUDEPS/build/mesa
mkdir -p "$out" "$mesa"
# mk-mesa.sh checks the upstream checksum before extracting the archive.
if [[ -n ${MESA_ARCHIVE:-} && ! -e $mesa/mesa-25.0.7.tar.xz ]]; then
    cp "$MESA_ARCHIVE" "$mesa/mesa-25.0.7.tar.xz"
fi
bash "$engine/tools/mk-mesa.sh"
# Linux clang may pick host libc++ headers with symbols absent in iOS.
cxx="xnu-clang++ -arch $IOS_ARCH -isysroot $SDK -mios-version-min=16.0 -nostdinc++ -isystem $SDK/usr/include/c++/v1 -fuse-cxa-atexit"
args=(-C "$engine" MESA=1 IOS_ARCH="$IOS_ARCH" SDK="$SDK" XNUDEPS="$XNUDEPS" IOS_CXX="$cxx")
# The upstream archive target is shared with builds without Mesa and with arm64.
make -B "${args[@]}" out/ios/libarcturus-engine.a
libs=$(make -s "${args[@]}" --eval='arc-libs: ; @echo $(ARCTURUS_ENGINE_IOS_MESA_LIBS)' arc-libs)
$cxx --ld-path="$DARWIN_LD" -O2 -std=c++17 -Wall -Wextra -I"$engine/include" -I"$engine/validation/fixtures" \
    "$here/probe.cpp" "$engine/out/ios/libarcturus-engine.a" $libs -framework CoreFoundation -framework IOSurface \
    -framework IOKit -Wl,-dead_strip -o "$out/arc-test"
pac_strip "$out/arc-test"
"$LDID" -Cadhoc -S "$out/arc-test"
python3 "$port/mesa/image.py" --client arc-test "${MESA_ROOT:-$IOS/root26-static.apfs}" "$out" "$out/arc.apfs"
echo "BENCH_RAMDISK=$out/arc.apfs"
