"""Verify system Metal discovery, hardware submissions and readbacks on Pong."""
import argparse
from pathlib import Path
import re


def verify(log):
    for error in ('panic(cpu', 'SMMU REFUSED', 'THE BUS HUNG', 'adreno: gpu: no answer',
                  'adreno7: shutdown FAIL', 'metal-test: FAIL', 'HakiosGPU: hang blame'):
        if error in log:
            raise ValueError(error)
    # The loader may include a partial console before its complete copy.
    log = log.rsplit('== KERNEL LOG ==\n', 1)[-1]
    args = re.search(r'boot-args = (.*)', log)
    required = {'gpu=1', 'metal=1', 'metal_only=metal-test', 'metal_strict=1', 'cpus=7'}
    if not args or not required.issubset(args[1].split()):
        raise ValueError('missing isolated seven-core Metal boot arguments')
    if '== END OF LOG ==' not in log:
        raise ValueError('incomplete bench log')
    cursor = 0

    def expect(pattern):
        nonlocal cursor
        m = re.search(pattern, log[cursor:])
        if not m:
            raise ValueError(f'missing or out of order: {pattern}')
        cursor += m.end()
        return m.groups()

    def submission(n, name):
        expect(rf'tl: Q {n} at \d+: \d+ buffers, \d+ big, [1-9]\d* words')
        expect(rf'metal-test: {name} status 4\b')

    expect(r'ArcturusEngine: metal=1: advertised ArcturusDevice via HakiosMetal\.bundle')
    expect(r'adreno7: chip 0x7030002 test 4 for HakiosGPU')
    expect('35 checks, 0 failed')
    expect('metal-test: MTLCreateSystemDefaultDevice')
    pid, = expect(r'ArcturusEngine\[metal-test (\d+)\]: device: Adreno 730v3 .*compiler is in this build')
    expect(r'metal-test: ArcturusDevice Adreno 730v3 .*chip 0x7030002\)')
    expect('metal-test: library 4 functions')
    expect('metal-test: private 256x256 OK')
    src, dst = expect(r'metal-test: IOSurfaces (\d+) and (\d+)')
    submission(1, 'draw')
    submission(2, 'compute')
    expect('metal-test: compute mismatches 0/4096 guard OK')
    submission(3, 'sample')
    expect('metal-test: draw mismatches 0/4096 sample mismatches 0/4096')
    expect('metal-test: PASS')
    expect('adreno7: shutdown PASS fence 3/3 idle 1 global fault 0 reset 1 detached 6')
    if src == dst or '0' in (src, dst):
        raise ValueError('expected two distinct IOSurfaces')
    for sid in (src, dst):
        if f"HakiosGPU: surface {sid} for pid {pid}: 0 (64x64 'BGRA', 256 a row" not in log:
            raise ValueError(f'missing GPU import of surface {sid} by metal-test')
    if re.search(r'ArcturusEngine\[metal-test [0-9]+\]: refused:|hakios: crash (metal-test|backboardd)\[', log):
        raise ValueError('driver refusal or client crash')
    if re.search(r'ArcturusEngine\[(?!metal-test )[^\]]+\]: device:', log):
        raise ValueError('another process obtained a Metal device')
    return src, dst


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log', type=Path)
    args = parser.parse_args()
    try:
        src, dst = verify(args.log.read_text(errors='replace'))
    except (OSError, ValueError) as error:
        raise SystemExit(f'Metal FAIL: {error}')
    print(f'Metal PASS, ArcturusDevice, surfaces {src} and {dst}, 8192 pixels, 4096 compute values, GPU stopped')
