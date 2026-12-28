#!/usr/bin/env python3
"""Build a standalone Pong test root from HakiOS qemu-init and selected local firmware."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

PORT = Path(__file__).resolve().parent
KERNEL = PORT.parent / 'hakios-xnu-kernel'
TOOLS = KERNEL / 'tools'
FW = KERNEL / 'firmware/pong/fw'
OUTPUT = PORT / 'build/test-root.img'
sys.path.insert(0, str(TOOLS / 'apfs'))
import apfs


def firmware_files(names):
    # Other local files (notably fw/network) must never be picked up implicitly.
    for name in names:
        path = Path(name)
        if path.is_absolute() or not path.parts or '..' in path.parts or path.parts[0] == 'network':
            raise ValueError(f'expected a relative firmware path below {FW}: {name}')
        src = FW / path
        if not src.is_file() or src.resolve() != FW.resolve() / path:
            raise ValueError(f'expected a regular file without symlinks: {src}')
        yield path, src


def unpack_base(image, root):
    # Reuse the upstream build as-is, including its executable mode and empty mount points.
    with closing(apfs.Container(str(image))) as container:
        volume = apfs.pick_volume(container, 'Root')
        for path, _, oid, kind in apfs.walk(volume, apfs.ROOT_DIR_INO_NUM):
            dest = root / path.lstrip('/')
            node = volume.inode(oid)
            if kind == 4:
                dest.mkdir()
            elif kind == 8:
                dest.write_bytes(node.contents())
            else:
                raise ValueError(f'unexpected qemu-root entry: {path}')
            dest.chmod(node.mode & 0o777)


def test_builder(tmp, test):
    # Stage a private source tree for the stock linker script. Only the test
    # translation unit includes the shell entry and the thread helpers.
    tools = tmp / 'tools'
    init = tools / 'qemu-init'
    init.mkdir(parents=True)
    (tmp / 'kernel').symlink_to(KERNEL / 'kernel')
    (tools / 'apfs').symlink_to(TOOLS / 'apfs')
    script = tools / 'qemu-root.sh'
    script.symlink_to(TOOLS / script.name)
    includes = {'main.c': 'shell.h', 'threads.c': 'workers.h'}
    for src in (TOOLS / 'qemu-init').iterdir():
        if src.suffix in ('.h', '.c'):
            (init / includes.get(src.name, src.name)).symlink_to(src)
    (init / test).symlink_to(PORT / test)
    return script


def build(names, output=None, *, cpu_test=False, display_test=False, haptic_test=False, torch_test=False,
          battery_test=False):
    tests = [name for name, enabled in [('cpu-test', cpu_test), ('display-test', display_test),
                                         ('haptic-test', haptic_test), ('torch-test', torch_test),
                                         ('battery-test', battery_test)] if enabled]
    if len(tests) > 1:
        raise ValueError('choose one RAM disk test')
    test = tests[0] if tests else None
    if haptic_test and 'haptic_ram.bin' not in names:
        raise ValueError('haptic test requires --fw haptic_ram.bin')
    if output is None:
        output = OUTPUT.with_name(test + '.img') if test else OUTPUT
    files = dict(firmware_files(names))
    # The loader reserves 1 MiB of the 64 MiB XNUP window. These are lower
    # bounds because bench adds its own headers, cmdline and optional identity.
    limit = 63 << 20
    kernel = os.environ.get('BENCH_KERNEL')
    if kernel:
        limit -= Path(kernel).stat().st_size
    if sum(src.stat().st_size for src in files.values()) >= limit:
        raise ValueError('firmware exceeds the space available for the test RAM disk')
    output.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        image = Path(tmp) / 'root.img'
        builder = test_builder(Path(tmp), test + '.c') if test else TOOLS / 'qemu-root.sh'
        subprocess.run([builder, image], check=True)
        if files:
            root = Path(tmp) / 'root'
            root.mkdir()
            unpack_base(image, root)
            for path, src in files.items():
                dest = root / 'fw' / path
                dest.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(src, dest)
            subprocess.run([sys.executable, TOOLS / 'apfs/mkapfs.py', '-o', image, f'Root={root}'], check=True)
        if image.stat().st_size >= limit:
            raise ValueError('APFS image too large for the test payload')
        # Verify the finished APFS, then replace the last usable image atomically.
        with closing(apfs.Container(str(image))) as container:
            volume = apfs.pick_volume(container, 'Root')
            init = volume.lookup('/sbin/launchd')
            if not init or not volume.inode(init[0]).mode & 0o111:
                raise ValueError('missing executable /sbin/launchd')
            for path, src in files.items():
                entry = volume.lookup(f'/fw/{path}')
                if not entry or volume.inode(entry[0]).contents() != src.read_bytes():
                    raise ValueError(f'firmware mismatch: {path}')
        image.chmod(0o600)
        image.replace(output)
    print(f'{output} ({output.stat().st_size} bytes, {len(files)} firmware files)')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--fw', action='append', default=[], metavar='FILE',
                        help=f'include one file relative to {FW}, repeatable')
    tests = parser.add_mutually_exclusive_group()
    tests.add_argument('--battery-test', action='store_true',
                       help='sample battery sysctls three times before starting the shell')
    tests.add_argument('--torch-test', action='store_true',
                       help='build torch-test.img to request two low torch levels and switch off')
    tests.add_argument('--haptic-test', action='store_true',
                       help='build haptic-test.img for two taps and a sustained request with --fw haptic_ram.bin')
    tests.add_argument('--display-test', action='store_true',
                       help='build display-test.img with all six 60/90/120 Hz transitions before the shell')
    tests.add_argument('--cpu-test', action='store_true',
                        help='build cpu-test.img with a bounded 30-second load before the shell')
    args = parser.parse_args()
    try:
        build(args.fw, cpu_test=args.cpu_test, display_test=args.display_test,
              haptic_test=args.haptic_test, torch_test=args.torch_test, battery_test=args.battery_test)
    except (OSError, ValueError, apfs.ApfsError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
