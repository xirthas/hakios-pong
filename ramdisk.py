#!/usr/bin/env python3
"""Build a standalone Pong test root from HakiOS qemu-init and selected local firmware."""
import argparse
import json
from contextlib import closing
import os
from pathlib import Path
import re
import shutil
import struct
import subprocess
import sys
import tarfile
import tempfile

import gpu_texture

PORT = Path(__file__).resolve().parent
KERNEL = PORT.parent / 'hakios-xnu-kernel'
TOOLS = KERNEL / 'tools'
FW = KERNEL / 'firmware/pong/fw'
OUTPUT = PORT / 'build/test-root.img'
# Only the four files consumed by the cold-start probe. Leave the other
# ZAP formats and all unrelated firmware on the host.
GEN7_FILES = ('gmu_gen70000.bin', 'a730_sqe.fw', 'a730_zap.mdt', 'a730_zap.b01')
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


def dsp_files(dsp):
    # Split MDT files contain the signed header and hashes. The numbered
    # files we actually need are indexed by the ELF program header table.
    if dsp not in ('adsp', 'slpi'):
        raise ValueError(f'unknown DSP: {dsp}')
    name = dsp + '.mdt'
    _, src = next(firmware_files([name]))
    if not 52 <= src.stat().st_size <= 16384:
        raise ValueError(f'invalid MDT size: {src}')
    header = src.read_bytes()
    offset, = struct.unpack_from('<I', header, 28)
    stride, count = struct.unpack_from('<HH', header, 42)
    if (header[:6] != b'\x7fELF\x01\x01' or offset != 52 or stride != 32
            or not 3 <= count <= 48 or offset + count * stride > len(header)):
        raise ValueError(f'invalid ELF32 program headers: {src}')
    files = [name]
    for i in range(count):
        kind, _, _, _, size, mem, flags, _ = struct.unpack_from('<8I', header, offset + i * stride)
        if kind != 1 or (flags >> 24) & 7 == 2 or not size:
            continue
        part = f'{dsp}.b{i:02d}'
        _, segment = next(firmware_files([part]))
        if size > mem or segment.stat().st_size != size:
            raise ValueError(f'invalid segment size: {segment}')
        files.append(part)
    if len(files) == 1:
        raise ValueError(f'no loadable data: {src}')
    return files


def check_sensor_times(index, mtimes):
    # SSC compares these seconds to stat(). A stale snapshot makes the
    # read-only listener face a registry rebuild before ALS can start.
    records = index.get('sns_reg_config') if isinstance(index, dict) else None
    if not isinstance(records, dict):
        raise ValueError('missing sns_reg_config timestamp index')
    prefix = 'vendor/etc/sensors/config/'
    configs = {name for name in mtimes if name.startswith(prefix) and name.endswith('.json')}
    expected = {key[1:] for key in records if key.startswith('/' + prefix) and key.endswith('.json')}
    if not configs or configs != expected:
        raise ValueError('sensor JSON list differs from the registry, capture a fresh snapshot')
    for name in sorted(configs):
        record = records['/' + name]
        if (not isinstance(record, dict) or not mtimes[name]
                or str(record.get('data')) != str(mtimes[name])):
            raise ValueError(f'sensor timestamp mismatch for {name}, capture a fresh snapshot')


def sensor_files(source, stage):
    """Stage just the Android registry, board identity and SSC configuration."""
    registry = 'mnt/vendor/persist/sensors/registry/'
    config = 'vendor/etc/sensors/'
    names = {}
    mtimes = {}
    total = 0

    def add(name, data):
        nonlocal total
        total += len(data)
        key = Path('sensors') / name
        if key in names or total > 8 << 20 or len(names) >= 4096:
            raise ValueError(f'duplicate or excessive sensor data: {name}')
        dest = stage / key
        dest.parent.mkdir(parents=True, exist_ok=True)
        dest.write_bytes(data)
        names[key] = dest

    if (source / 'registry.tar').resolve() != source.resolve() / 'registry.tar':
        raise ValueError('unexpected sensor archive symlink')
    with tarfile.open(source / 'registry.tar', 'r:') as archive:
        for entry in archive:
            if entry.isdir():
                continue
            name = entry.name
            leaf = name.rsplit('/', 1)[-1]
            if (not entry.isfile() or not 0 <= entry.size <= 1 << 20 or len(name) > 180
                    or not re.fullmatch(r'[\w.-]+', leaf, re.ASCII) or '..' in leaf or leaf == '.'
                    or name not in (registry + 'registry/' + leaf, registry + 'sns_reg_version',
                                    config + 'config/' + leaf, config + 'sns_reg_config')):
                raise ValueError(f'unexpected sensor archive entry: {name}')
            add(name, archive.extractfile(entry).read())
            if not 0 <= entry.mtime <= 0x7fffffffffffffff:
                raise ValueError(f'invalid modification time: {name}')
            mtimes[name] = int(entry.mtime)
    for prop in ('hw_platform', 'platform_subtype', 'platform_subtype_id', 'platform_version', 'soc_id', 'revision'):
        path = source / 'identity' / prop
        if not path.is_file() or path.resolve() != source.resolve() / 'identity' / prop or not 0 < path.stat().st_size <= 256:
            raise ValueError(f'invalid SoC property: {path}')
        add('sys/devices/soc0/' + prop, path.read_bytes())
    lines = sorted(key.relative_to('sensors').as_posix() for key in names)
    if (config + 'sns_reg_config' not in lines or registry + 'sns_reg_version' not in lines
            or not any(n.startswith(config + 'config/') for n in lines)
            or not any(n.startswith(registry + 'registry/') for n in lines)):
        raise ValueError('incomplete SSC snapshot')
    index = names.get(Path('sensors') / registry / 'registry/sns_reg_config')
    if not index:
        raise ValueError('missing sns_reg_config timestamp index')
    check_sensor_times(json.loads(index.read_bytes().rstrip(b'\0')), mtimes)
    add('manifest', ''.join(line + '\n' for line in lines).encode('ascii'))
    # SSC compares stat() against its registry before applying vendor JSONs.
    add('mtimes', b''.join(struct.pack('<Q', mtimes.get(line, 0)) for line in lines))
    return names


def unpack_base(image, root, *, volume_name='Root', skip=()):
    # Reuse the upstream build as-is, including its executable mode and empty mount points.
    with closing(apfs.Container(str(image))) as container:
        volume = apfs.pick_volume(container, volume_name)
        for path, _, oid, kind in apfs.walk(volume, apfs.ROOT_DIR_INO_NUM):
            rel = Path(path.lstrip('/'))
            if '..' in rel.parts or not rel.parts:
                raise ValueError(f'unexpected {volume_name} path: {path}')
            if rel.parts[0] in skip:
                continue
            dest = root / rel
            node = volume.inode(oid)
            if kind == 4:
                dest.mkdir()
            elif kind == 8:
                dest.write_bytes(node.contents())
            else:
                raise ValueError(f'unexpected {volume_name} entry: {path}')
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
    if test == 'gpu-client-test.c':
        # Reuse qemu-init's static Mach/IOKit helpers in this one program.
        includes['iokit.c'] = 'client.h'
    for src in (TOOLS / 'qemu-init').iterdir():
        if src.suffix in ('.h', '.c'):
            (init / includes.get(src.name, src.name)).symlink_to(src)
    if test == 'sensor-test.c':
        (init / 'motion.h').symlink_to(KERNEL / 'include/board/motion.h')
        (init / 'backlight_core.h').symlink_to(KERNEL / 'drivers/board/backlight_core.h')
    (init / test).symlink_to(PORT / test)
    return script


def build(names, output=None, *, cpu_test=False, display_test=False, haptic_test=False, torch_test=False,
          battery_test=False, sensor_data=None, gpu_test=False, gpu_client_test=False):
    tests = [name for name, enabled in [('cpu-test', cpu_test), ('display-test', display_test),
                                         ('haptic-test', haptic_test), ('torch-test', torch_test),
                                         ('gpu-client-test', gpu_client_test),
                                         ('sensor-test', sensor_data is not None), ('battery-test', battery_test)] if enabled]
    if len(tests) + int(gpu_test) > 1:
        raise ValueError('choose one RAM disk test')
    test = tests[0] if tests else None
    if haptic_test and 'haptic_ram.bin' not in names:
        raise ValueError('haptic test requires --fw haptic_ram.bin')
    if gpu_client_test and set(names) != set(GEN7_FILES):
        raise ValueError('GPU client test requires the A730 firmware set')
    if output is None:
        output = OUTPUT.with_name(test + '.img') if test else OUTPUT
    textures = {'texture.bgra': gpu_texture.texture(), 'overlay.bgra': gpu_texture.overlay()} if gpu_test else {}
    files = dict(firmware_files(names))
    if sensor_data and any(p.parts[0] == 'sensors' for p in files):
        raise ValueError('cannot mix a sensor snapshot with --fw sensors/...')

    # The loader reserves 1 MiB of the 64 MiB XNUP window. These are lower
    # bounds because bench adds its own headers, cmdline and optional identity.
    limit = 63 << 20
    kernel = os.environ.get('BENCH_KERNEL')
    if kernel:
        limit -= Path(kernel).stat().st_size
    output.parent.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        if sensor_data:
            files.update(sensor_files(sensor_data, Path(tmp) / 'snapshot'))
        if sum(src.stat().st_size for src in files.values()) >= limit:
            raise ValueError('firmware exceeds the space available for the test RAM disk')
        image = Path(tmp) / 'root.img'
        builder = test_builder(Path(tmp), test + '.c') if test else TOOLS / 'qemu-root.sh'
        subprocess.run([builder, image], check=True)
        if files or textures:
            root = Path(tmp) / 'root'
            root.mkdir()
            unpack_base(image, root)
            if textures:
                (root / 'gpu').mkdir()
                for name, pixels in textures.items():
                    (root / 'gpu' / name).write_bytes(pixels)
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
            for name, pixels in textures.items():
                entry = volume.lookup('/gpu/' + name)
                if not entry or volume.inode(entry[0]).contents() != pixels:
                    raise ValueError(f'GPU texture mismatch: {name}')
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
    parser.add_argument('--sensor-data', type=Path, help='include registry.tar and identity/ with --dsp-test both')
    tests = parser.add_mutually_exclusive_group()
    tests.add_argument('--gpu-client-test', action='store_true',
                       help='build gpu-client-test.img with A730 firmware and an IOKit submission test')
    tests.add_argument('--gpu-test', action='store_true',
                       help='build gen7.img with the stock A730 GMU, SQE, split ZAP and test textures')
    tests.add_argument('--dsp-test', choices=('adsp', 'both'),
                       help='include the ADSP or both DSP images and sample the battery source')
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
        output = None
        if args.sensor_data and args.dsp_test != 'both':
            parser.error('--sensor-data requires --dsp-test both')
        if args.gpu_test or args.gpu_client_test:
            if args.fw:
                parser.error('GPU testing uses only the A730 firmware set, omit --fw')
            args.fw = GEN7_FILES
            output = OUTPUT.with_name('gpu-client-test.img' if args.gpu_client_test else 'gen7.img')
        if args.dsp_test:
            args.fw.extend(dsp_files('adsp'))
            if args.dsp_test == 'both':
                args.fw.extend(dsp_files('slpi'))
            args.battery_test = args.sensor_data is None
            output = OUTPUT.with_name('adsp-slpi.img' if args.dsp_test == 'both' else 'adsp.img')
        if args.sensor_data:
            output = OUTPUT.with_name('sensors.img')
        build(args.fw, output, gpu_test=args.gpu_test, gpu_client_test=args.gpu_client_test,
              sensor_data=args.sensor_data,
              cpu_test=args.cpu_test, display_test=args.display_test, haptic_test=args.haptic_test,
              torch_test=args.torch_test, battery_test=args.battery_test)
    except (OSError, ValueError, tarfile.TarError, apfs.ApfsError, subprocess.CalledProcessError) as error:
        parser.error(str(error))
