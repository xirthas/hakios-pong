"""Recover a retained XNU console after a warm reset, before starting another kernel."""
import argparse
import fcntl
import os
from pathlib import Path
import re
import struct
import subprocess
import tempfile


def fastboot(*args):
    try:
        return subprocess.check_output(['fastboot', '-s', 'xnuloader', *args],
                                       stderr=subprocess.STDOUT, timeout=12)
    except subprocess.CalledProcessError as error:
        raise ValueError(error.output.decode(errors='replace').strip()) from error


def peek(address, size):
    with tempfile.TemporaryDirectory() as tmp:
        target = Path(tmp) / 'data'
        fastboot('oem', 'peek', f'{address:x}', f'{size:x}')
        fastboot('get_staged', target)
        data = target.read_bytes()
        if len(data) != size:
            raise ValueError('short read from loader')
        return data


def recover(live, symbols, read):
    # Translate only the log symbols of the exact kernel that made the snapshot.
    # Never follow an unchecked pointer from retained RAM.
    header, sep, prefix = live.partition(b'== KERNEL LOG (the kernel is still running) ==\n')
    va = re.search(rb'^kernel va ([0-9a-f]+)\.\.([0-9a-f]+)', header, re.M)
    pa = re.search(rb'^kernel loaded at pa ([0-9a-f]+)\.\.([0-9a-f]+)', header, re.M)
    if not (sep and va and pa and len(prefix) >= 1024):
        raise ValueError('need a bench .live snapshot with the start of the kernel log')
    start, end = (int(x, 16) for x in va.groups())
    base, limit = (int(x, 16) for x in pa.groups())

    def field(name, size):
        address = symbols['_loader_' + name]
        if not (start <= address < address + size <= end and end - start == limit - base):
            raise ValueError(f'{name} outside the logged kernel range')
        return read(base + address - start, size)

    # struct loader_live, arch/arm64/kernel/loader_return.c
    tag, beats, buf, length, cursor, wrapped, head, ring = struct.unpack('<8Q', field('live', 64))
    expected = tuple(symbols['_loader_' + s] for s in ('log', 'log_len', 'log_ring_at', 'log_wrapped'))
    if tag != int.from_bytes(b'XNULIVE!', 'little') or (buf, length, cursor, wrapped) != expected:
        raise ValueError('no matching XNULIVE in RAM')
    size = int.from_bytes(field('log_len', 4), 'little')
    if not (1024 <= head and ring and head + ring <= length - buf <= 4 << 20 and 0 < size <= length - buf):
        raise ValueError('invalid console dimensions')
    log = field('log', size)
    # bench strips NULs. Only the fixed head is immutable once the ring wraps.
    log_head = log[:head].replace(b'\0', b'')
    common = min(len(log_head), len(prefix))
    if size < len(prefix) or common < 1024 or log_head[:common] != prefix[:common]:
        raise ValueError('retained console does not match this run')
    if field('log_wrapped', 1) == b'\x01' and field('log_linear', 1) == b'\x00':
        offset = int.from_bytes(field('log_ring_at', 4), 'little')
        if offset >= ring or size != head + ring:
            raise ValueError('invalid console ring')
        log = log[:head] + log[head + offset:] + log[head:head + offset]
    entered = field('return_entered', 1) == b'\x01'
    return log.replace(b'\0', b''), beats, entered, common


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('kernel', type=Path)
    parser.add_argument('live', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    nm = subprocess.check_output(['llvm-nm', args.kernel], text=True)
    symbols = {k: int(v, 16) for v, k in re.findall(r'^([0-9a-f]+) \w (_loader_\w+)$', nm, re.M)}
    phone = Path(os.environ.get('XDG_RUNTIME_DIR') or '/tmp') / 'hakios-phone'
    with phone.with_suffix('.run').open('a') as run, phone.with_suffix('.lock').open('a') as usb:
        for handle in (run, usb):
            fcntl.flock(handle, fcntl.LOCK_EX | fcntl.LOCK_NB)
        if b'running' in fastboot('getvar', 'result'):
            raise ValueError('a kernel is still running')
        log, beats, entered, common = recover(args.live.read_bytes(), symbols, peek)
    with os.fdopen(os.open(args.output, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600), 'wb') as out:
        out.write(log)
    print(f'{len(log)} bytes, {common} matched, heartbeat {beats}, loader_return_entered {int(entered)}')


if __name__ == '__main__':
    try:
        main()
    except (OSError, KeyError, ValueError, subprocess.SubprocessError) as error:
        raise SystemExit(f'Cannot recover log: {error}')
