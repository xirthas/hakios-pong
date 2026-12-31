"""Check actual GPU submissions, readbacks and teardown in a complete bench log."""
import argparse
from pathlib import Path
import re


def verify(log):
    for error in ('panic(cpu', 'SMMU REFUSED', 'THE BUS HUNG', 'adreno: gpu: no answer',
                  'adreno7: shutdown FAIL', 'arc-test: FAIL', 'HakiosGPU: hang blame'):
        if error in log:
            raise ValueError(error)
    # The loader can echo a prefix of the console before its full copy.
    log = log.rsplit('== KERNEL LOG ==\n', 1)[-1]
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
        expect(rf'arc-test: {name} fence {n} status 4\b')

    expect(r'adreno7: chip 0x7030002 test 4 for HakiosGPU')
    expect('35 checks, 0 failed')
    expect(r'arc-test: chip 0x7030002 compiler [0-9a-f]+')
    src, = expect(r'arc-test: AIR vertex \+ fragment compiled, IOSurface (\d+) BGRA8')
    submission(1, 'draw')
    expect('arc-test: AIR compute compiled')
    submission(2, 'compute')
    expect('arc-test: compute mismatches 0/4096 guard OK')
    dst, = expect(rf'arc-test: sample IOSurface {src} into (\d+)')
    submission(3, 'sample')
    expect('arc-test: sample mismatches 0/4096')
    expect('arc-test: draw mismatches 0/4096')
    expect('arc-test: PASS')
    expect('adreno7: shutdown PASS fence 3/3 idle 1 global fault 0 reset 1 detached 6')
    imports = re.findall(r"HakiosGPU: surface (\d+) for pid (\d+): 0 \(64x64 'BGRA', 256 a row", log)
    if src == dst or not any((dst, pid) in imports for sid, pid in imports if sid == src):
        raise ValueError('missing two distinct IOSurface imports by the same client')
    return src, dst


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log', type=Path)
    args = parser.parse_args()
    try:
        src, dst = verify(args.log.read_text(errors='replace'))
    except (OSError, ValueError) as error:
        raise SystemExit(f'Arcturus FAIL: {error}')
    print(f'Arcturus PASS, surfaces {src} and {dst}, 8192 pixels, 4096 compute values, GPU stopped')
