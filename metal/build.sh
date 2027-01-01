#!/bin/bash
# Keep the client independent of the driver: Metal must find it via IOAcceleratorES.
set -eo pipefail
here=$(cd "$(dirname "$0")" && pwd)
port=$(dirname "$here")
kernel=$port/../hakios-xnu-kernel
engine=$kernel/graphics/arcturus
export BOARD=pong OBJ=$port/build/metal
source "$kernel/darwin/userland/env.sh"
set -u
if [[ $DARWIN_LLD != 0 ]]; then
    echo "Use the arm64e ld64 toolchain (DARWIN_LD)" >&2
    exit 1
fi
mesa=$XNUDEPS/build/mesa
mkdir -p "$OBJ" "$mesa"
if [[ -n ${MESA_ARCHIVE:-} && ! -e $mesa/mesa-25.0.7.tar.xz ]]; then
    cp "$MESA_ARCHIVE" "$mesa/mesa-25.0.7.tar.xz"
fi
bash "$kernel/darwin/userland/arcturus.sh"
cp "$engine/runtime/ArcturusEngine.plist" "$OBJ/Info.plist"
python3 "$here/library.py" "$engine/validation/fixtures" "$OBJ/test.metallib"
$DYN -Wall -Wextra -fobjc-arc -framework Metal -framework Foundation -framework IOSurface \
    -framework CoreFoundation -o "$OBJ/metal-test" "$here/probe.m"
pac_strip "$OBJ/metal-test"
"$LDID" -Cadhoc -S "$OBJ/metal-test"
python3 "$port/mesa/image.py" --client metal-test "${MESA_ROOT:-$IOS/root26-static.apfs}" "$OBJ" "$OBJ/metal.apfs"
echo "BENCH_RAMDISK=$OBJ/metal.apfs"
# A second, isolated volume uses Darwin's own window server and QuartzCore shaders.
python3 "$port/mesa/image.py" --client backboardd "${MESA_ROOT:-$IOS/root26-static.apfs}" "$OBJ" "$OBJ/coreanimation.apfs"
echo "CoreAnimation: BENCH_RAMDISK=$OBJ/coreanimation.apfs"
