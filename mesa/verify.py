#!/usr/bin/env python3
"""Check a complete bench run of the isolated Mesa demo, including GPU teardown."""
import argparse
from pathlib import Path
import re


def verify(log):
    for error in ('panic(cpu', 'SMMU REFUSED', 'adreno: gpu: no answer', 'adreno7: shutdown FAIL',
                  'mesa-test: FAIL', 'HakiosGPU: hang blame'):
        if error in log:
            raise ValueError(error)
    for marker in ('adreno7: chip 0x7030002 test 4 for HakiosGPU', '35 checks, 0 failed',
                   'mesa-test: freedreno / FD725 / OpenGL ES ', 'mesa-test: both imports ready'):
        if marker not in log:
            raise ValueError(f'missing {marker}')

    # Never assume that IOSurface IDs start at 1 on a running system.
    surfaces = re.findall(r'mesa-test: IOSurface (\d+) 256x128 BGRA stride 1024', log)
    if len(surfaces) != 2 or surfaces[0] == surfaces[1]:
        raise ValueError('expected two distinct BGRA IOSurfaces')
    # The kernel records actual imports separately from description queries.
    clients = set(re.findall(r'HakiosGPU: surface (\d+) for pid (\d+): 0 ', log))
    pids = {pid for sid, pid in clients if sid == surfaces[0]}
    if not any((surfaces[1], pid) in clients for pid in pids):
        raise ValueError('missing a pair of GPU imports by the same client')
    cursor = log.index('mesa-test: both imports ready')
    markers = []
    for n in range(1, 4):
        markers.extend([f'mesa-test: draw {n}', f'tl: Q {n} at ',
                        f'mesa-test: pass {n} surface {surfaces[n % 2]} mismatches 0/32768'])
    markers.extend(['mesa-test: PASS', 'adreno7: shutdown PASS fence 3/3 idle 1 global fault 0 reset 1 detached 6'])
    for marker in markers:
        at = log.find(marker, cursor)
        if at < 0:
            raise ValueError(f'missing or out of order: {marker}')
        cursor = at + len(marker)
    return surfaces


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log', type=Path)
    args = parser.parse_args()
    try:
        src, dst = verify(args.log.read_text(errors='replace'))
    except (OSError, ValueError) as error:
        raise SystemExit(f'Mesa: FAIL: {error}') from error
    print(f'Mesa: PASS, IOSurfaces {src} and {dst}, 98304 pixels verified, GPU stopped')
