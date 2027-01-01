"""Check an isolated CoreAnimation run using the full bench log."""
import argparse
from pathlib import Path
import re
from statistics import median


def verify(text):
    # A returned log often starts with a short replay of the boot console.
    if '== END OF LOG ==' not in text or '--- loader_return_after expired ---' not in text:
        raise ValueError('incomplete bench log')
    for problem in ('panic(cpu', 'SMMU REFUSED', 'THE BUS HUNG', 'adreno7: shutdown FAIL',
                    'HakiosGPU: hang blame', 'adreno: gpu: no answer', 'metal-test:'):
        if problem in text:
            raise ValueError(problem)
    args = re.search(r'^cmdline: (.*)', text, re.M)
    required = {'gpu=1', 'metal=1', 'metal_only=backboardd', 'metal_fps=1', 'cpus=7'}
    if not args or not required.issubset(args[1].split()):
        raise ValueError('expected an isolated seven-core compositor run')
    log = text.rsplit('== KERNEL LOG ==\n', 1)[-1]
    active, shutdown = log.split('--- loader_return_after expired ---', 1)
    if re.search(r'(?:hakios: crash|exec:) (?:backboardd|SpringBoard)\[\d+\].*signal', active):
        raise ValueError('window server or SpringBoard terminated')
    devices = re.findall(r'ArcturusEngine\[([^\]]+)\]: device:', active)
    if len(devices) != 1 or not re.fullmatch(r'backboardd \d+', devices[0]):
        raise ValueError(f'expected one window server device, found {devices}')
    tag = f'ArcturusEngine[{devices[0]}]: '
    messages = [line.split(tag, 1)[1] for line in active.splitlines() if tag in line]
    if not any(m.startswith('device: Adreno 730v3') and 'chip 0x7030002' in m for m in messages):
        raise ValueError('unexpected Metal device')
    if any('refused:' in m for m in messages):
        raise ValueError('Metal refused a command before teardown')
    if not any(m.startswith('linked ') for m in messages):
        raise ValueError('missing pipeline creation')
    if not any('passes timed by the GPU' in m and 'draw ' in m for m in messages):
        raise ValueError('missing GPU draw timings')
    targets = set(re.findall(r'a render target over surface (\d+): 828x1792, format 80', '\n'.join(messages)))
    # CoreAnimation uses the framebuffer swap path. The count of Metal
    # drawable presents can be zero even while these surfaces reach the panel.
    swaps = re.findall(r"the last swap's surface (\d+): its last GPU submission (\d+)", active)
    shown = {int(fence) for surface, fence in swaps if surface in targets and int(fence)}
    if len(shown) < 2:
        raise ValueError('missing distinct swapped submissions from CoreAnimation targets')
    done = re.search(r'adreno7: shutdown PASS fence (\d+)/(\d+) idle 1 global fault 0 reset 1 detached 6', shutdown)
    if not done or done[1] != done[2] or int(done[1]) < max(shown):
        raise ValueError('GPU failed to finish all submissions and stop')
    return devices[0], len(shown), int(done[1])


def motion_samples(text):
    # A returned log also contains a replay of the kernel message buffer.
    # Count the display driver's motion windows once, ignoring short bursts.
    active = text.rsplit('== KERNEL LOG ==\n', 1)[-1].split('--- loader_return_after expired ---', 1)[0]
    rows = re.findall(r'fps: [0-9.]+: \d+ frames, (\d+\.\d+) a second while moving \(\d+ in (\d+) ms\)', active)
    return [float(rate) for rate, ms in rows if int(ms) >= 500]


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('log', type=Path)
    args = parser.parse_args()
    try:
        log = args.log.read_text(errors='replace')
        process, samples, done = verify(log)
    except (OSError, ValueError) as error:
        raise SystemExit(f'CoreAnimation FAIL: {error}')
    print(f'CoreAnimation PASS, {process}, {samples} sampled swaps, {done} completed submissions, GPU stopped')
    rates = motion_samples(log)
    if rates:
        print(f'{len(rates)} display motion intervals >= 500 ms, median {median(rates):.1f} fps, '
              f'range {min(rates):.1f} to {max(rates):.1f}')
