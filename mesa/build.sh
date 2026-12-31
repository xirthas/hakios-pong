#!/bin/bash
# Cross-build OSMesa and HakiOS's GLES adapter for Darwin 27 on Linux.
# Keep this separate from Arcturus's compiler-only Mesa build.
set -eo pipefail
here=$(cd "$(dirname "$0")" && pwd)
port=$(dirname "$here")
kernel=$port/../hakios-xnu-kernel
export BOARD=pong
source "$kernel/darwin/userland/env.sh"
set -u
if [[ $DARWIN_LLD != 0 ]]; then
    echo "Mesa needs the arm64e ld64 toolchain. Set DARWIN_LD." >&2
    exit 1
fi
version=25.0.7
digest=592272df3cf01e85e7db300c449df5061092574d099da275d19e97ef0510f8a6
out=$port/build/mesa
mkdir -p "$out"
archive=${MESA_ARCHIVE:-$out/mesa-$version.tar.xz}
if [[ ! -f $archive && -z ${MESA_ARCHIVE:-} ]]; then
    curl -fL --remove-on-error -o "$archive" "https://archive.mesa3d.org/mesa-$version.tar.xz"
fi
echo "$digest  $archive" | sha256sum -c -
archive=$(realpath "$archive")
patches=$kernel/graphics/arcturus/tools/mesa
# A different SDK, compiler location or patch set needs fresh Meson metadata.
key=$({
    printf '%s\n' "$SDK" "$DARWIN_LD" "$XNUDEPS"
    cat "$0" "$here/ios.patch" "$patches"/{freedreno-darwin,darwin-sdk}.patch "$patches"/hakios-drm/*
} | sha256sum | cut -c1-16)
work=$out/$key
src=$work/mesa-$version
mkdir -p "$work"
if [[ ! -e $work/patched ]]; then
    tar -xf "$archive" -C "$work"
    for patch in "$patches"/{freedreno-darwin,darwin-sdk}.patch "$here/ios.patch"; do
        patch --batch -F0 -s -d "$src" -p1 < "$patch"
    done
    mkdir -p "$src/src/hakios-drm"
    cp "$patches"/hakios-drm/* "$src/src/hakios-drm/"
    touch "$work/patched"
fi

cd "$work"
CC=$XNUDEPS/host/bin/xnu-clang
cat > ios.ini <<INI
[binaries]
objc = ['$CC', '-arch', 'arm64e', '-isysroot', '$SDK', '-D_DARWIN_C_SOURCE', '--ld-path=$DARWIN_LD', '-mios-version-min=16.0']
c = ['$CC', '-arch', 'arm64e', '-isysroot', '$SDK', '-D_DARWIN_C_SOURCE', '--ld-path=$DARWIN_LD', '-mios-version-min=16.0']
cpp = ['$CC++', '-arch', 'arm64e', '-isysroot', '$SDK', '-D_DARWIN_C_SOURCE', '--ld-path=$DARWIN_LD', '-mios-version-min=16.0', '-fuse-cxa-atexit']
ar = 'llvm-ar'
ranlib = 'llvm-ranlib'
strip = 'llvm-strip'
pkg-config = 'false'

[host_machine]
system = 'darwin'
subsystem = 'ios'
cpu_family = 'aarch64'
cpu = 'arm64e'
endian = 'little'

[properties]
needs_exe_wrapper = true
INI

if [[ ! -f build/build.ninja ]]; then
    meson setup build "$src" --cross-file ios.ini --wrap-mode=nofallback \
        --prefix=/hakios --libdir=lib --buildtype=release -Db_ndebug=true \
        -Dplatforms= -Dgallium-drivers=softpipe,freedreno -Dfreedreno-kmds=msm \
        -Dvulkan-drivers= -Dglx=disabled -Degl=disabled -Dgbm=disabled -Dosmesa=true \
        -Dllvm=disabled -Dshared-glapi=enabled -Dgles1=disabled -Dgles2=enabled -Dopengl=true \
        -Dzstd=disabled -Dxmlconfig=disabled -Dexpat=disabled -Dshader-cache=disabled \
        -Dvalgrind=disabled -Dlibunwind=disabled -Dglvnd=disabled -Dvideo-codecs= -Dtools= \
        -Dgallium-vdpau=disabled -Dgallium-va=disabled -Dgallium-xa=disabled \
        -Dlmsensors=disabled -Dbuild-tests=false
fi
lib=libOSMesa.8.dylib
target=src/gallium/targets/osmesa/$lib
ninja -C build -j "${JOBS:-8}" "$target"
llvm-strip -x -o "$lib" "build/$target"
llvm-install-name-tool -id "/hakios/lib/$lib" "$lib"
$DYN -I"$src/include" -I"$US/src" -Wall -Wextra "$here/surface.c" "$US/src/gl_osmesa.c" \
    "./$lib" -framework CoreFoundation -framework IOSurface -o mesa-test
for file in "$lib" mesa-test; do
    pac_strip "$file"
    "$LDID" -Cadhoc -S "$file"
done
# Resolve caller-supplied MESA_ROOT and BENCH_KERNEL from the launch directory.
cd - >/dev/null
python3 "$here/image.py" "${MESA_ROOT:-$IOS/root26-static.apfs}" "$work" "$out/mesa.apfs"
echo "BENCH_RAMDISK=$out/mesa.apfs"
