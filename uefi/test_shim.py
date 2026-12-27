#!/usr/bin/env python3
"""Exercise the actual AArch64 shim on virt. Replace Mu with a branch to self."""
import json
from pathlib import Path
import struct
import subprocess
import tempfile
import time

OUT = Path(__file__).resolve().parents[1] / 'build'
BASE = 0xb0000000


def exercise(shim, fd, stub, addr, data, expected):
    with tempfile.TemporaryDirectory() as work:
        path = Path(work)
        (path / 'kernel').write_bytes(shim + stub + data + bytes(16))
        with subprocess.Popen([
                'qemu-system-aarch64', '-machine', 'virt', '-cpu', 'cortex-a76', '-m', '2048M',
                '-display', 'none', '-serial', 'none', '-monitor', 'none', '-nic', 'none',
                '-device', f'loader,file=kernel,force-raw=on,addr={addr:#x},cpu-num=0',
                '-qmp', 'stdio'], cwd=path, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                text=True) as qemu:
            def command(name, **args):
                print(json.dumps(dict(execute=name, arguments=args)), file=qemu.stdin, flush=True)
                while True:
                    line = json.loads(qemu.stdout.readline())
                    if 'error' in line:
                        raise ValueError(line)
                    if 'return' in line:
                        return line['return']

            try:
                command('qmp_capabilities')
                for _ in range(100):
                    regs = command('human-monitor-command', **{'command-line': 'info registers'})
                    if f'PC={fd + 4:016x}' in regs:
                        break
                    time.sleep(0.02)
                else:
                    raise RuntimeError(regs)
                command('pmemsave', val=fd, size=len(stub), filename='fd')
                command('pmemsave', val=BASE, size=len(expected), filename='xnup')
                if (path / 'fd').read_bytes() != stub or (path / 'xnup').read_bytes() != expected:
                    raise ValueError(f'bad copy from {addr:#x}')
            finally:
                command('quit')
    print(f'BootShim at {addr:#x} -> {fd:#x}, XNUP {len(expected)} bytes OK')


if __name__ == '__main__':
    SHIM = (OUT / 'BootShim.bin').read_bytes()
    FD, SIZE = struct.unpack_from('<QQ', SHIM, 8)
    PAYLOAD = (OUT / 'pong-usb.payload').read_bytes()
    STUB = struct.pack('<II', 0xd503201f, 0x14000000) + bytes(range(256)) * (SIZE // 256)
    STUB = STUB[:SIZE]
    for address in (0x80080000, FD - len(SHIM), FD, FD - 4096, BASE):
        exercise(SHIM, FD, STUB, address, PAYLOAD, PAYLOAD)
    for bad in (b'junk' + PAYLOAD[4:], b'XNUP' + b'\xff' * 4):
        # Start on top of the XNUP destination so stale memory isn't zero.
        exercise(SHIM, FD, STUB, BASE, bad, bytes(8))
