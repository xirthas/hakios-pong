#!/usr/bin/env python3
"""Build a resident USB boot image in an isolated, pinned uefi-pong checkout."""
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tomllib
from uuid import UUID

SRC = Path(__file__).resolve().parent
PORT = SRC.parent
MU = PORT.parent / 'uefi-pong'
KERNEL = PORT.parent / 'hakios-xnu-kernel'
BASE = MU / 'Mu_Basecore'
PKG = Path('Platforms/Nothing/pongPkg')
BDS = Path('Silicon/Silicium/SiliciumPkg/Library/BootManagerLib')
REV = '8cbcb170451c407c902ad0826e086e8b57eac6a2'

sys.path[:0] = [str(PORT), str(KERNEL / 'tools'), str(KERNEL / 'boot/opencore')]
from check import OUT, PAYLOAD, build_loader, require
from Library import OcDuetLib
import boards
import image

LIMIT = OcDuetLib.PAYLOAD_MAX


def run(*args, cwd=MU):
    subprocess.run(args, cwd=cwd, check=True)


def git(*args, cwd=MU):
    return subprocess.check_output(['git', *args], cwd=cwd)


def edit(path, transform, root=MU):
    """Apply edits only to clean or already prepared files at the pinned revision."""
    original = git('show', f'HEAD:{path}', cwd=root)
    newline = b'\r\n' if b'\r\n' in original else b'\n'
    result = transform(original.decode().replace('\r\n', '\n')).encode().replace(b'\n', newline)
    target = root / path
    if target.read_bytes() != result:
        require(target.read_bytes() == original, f'local changes in {target}')
        target.write_bytes(result)


def prepare():
    require(git('rev-parse', 'HEAD').decode().strip() == REV, f'expected uefi-pong {REV}')
    for line in git('submodule', 'status').splitlines():
        require(line.startswith(b' '), f'unexpected Mu dependency {line!r}')

    # Use the platform timer, USB and BDS patches. This Basecore already
    # supplies COFF assembly sections. AuthVariableLib acquired two more
    # libraries since the upstream runtime write-protection patch.
    for name in ('Timer', 'Usb-Bus', 'Boot-Manager', 'Auth-Service'):
        args = ['git', 'apply', '--ignore-whitespace']
        if name == 'Auth-Service':
            args.append('--include=SecurityPkg/Library/AuthVariableLib/AuthService.c')
        patch = MU / 'Resources/MuPatches' / (name + '.patch')
        if subprocess.run([*args, '--reverse', '--check', patch], cwd=BASE, stderr=subprocess.DEVNULL).returncode:
            run(*args, patch, cwd=BASE)
    edit('SecurityPkg/Library/AuthVariableLib/AuthVariableLib.inf',
         lambda s: s.replace('  VariablePolicyLib\n', '  VariablePolicyLib\n  UefiRuntimeLib\n'), BASE)

    # Replace the UniXNU / initrd path, including references to absent test
    # packages. The missing mainline Linux FDT is unrelated to the ABL DTB.
    def dsc(s):
        return ''.join(line for line in s.splitlines(True) if not any(
            x in line for x in ('UniXNU', 'DarwinBootPkg/', 'PongBootMemoryDxe/', 'pongPkg/Test/')))

    def fdf(s):
        s = s[:s.index('  # UniXNU')] + s[s.index('  # RAM Manager'):]
        return s[:s.index('  # Device Tree')] + s[s.index('  !include QcomPkg/Extra.fdf.inc'):]

    edit(PKG / 'pong.dsc', dsc)
    edit(PKG / 'pong.fdf', fdf)
    # MemoryInitPei emits an allocation HOB for SYS_MEM. Reserv keeps
    # RamManagerDxe from handing these pages back to the DXE allocator.
    region = f'  {{"HakiOS XNUP", 0x{PAYLOAD:08X}, 0x{LIMIT:08X}, AddMem, SYS_MEM, SYS_MEM_CAP, Reserv, WRITE_BACK_XN}},\n'
    edit(PKG / 'Library/MemoryMapLib/MemoryMapLib.c',
         lambda s: s.replace('  {"Display Reserved"', region + '  {"Display Reserved"'))

    def boot_manager(s):
        # Enter after GOP/console setup but before attempting any disk boot.
        marker = '#include "BootManager.h"'
        code = '\n'.join((SRC / name).read_text() for name in ('Xnup.h', 'StartLoader.h'))
        s = s.replace(marker, marker + '\n#include <Library/BaseLib.h>\n' + code)
        marker = '  DeviceBootManagerAfterConsole ();'
        return s.replace(marker, marker + f'\n  Status = StartLoader ((UINT8 *){PAYLOAD:#x}, {LIMIT:#x});\n'
                         '  DEBUG ((DEBUG_ERROR, "HakiOS loader returned %r\\n", Status));')

    edit(BDS / 'BootManager.c', boot_manager)
    edit(BDS / 'BootManagerLib.inf', lambda s: s.replace('[LibraryClasses]\n', '[LibraryClasses]\n  BaseLib\n'))


def build(uefi):
    config = tomllib.loads((MU / 'Resources/Configs/pong.toml').read_text())
    base, size = uefi['fd_base'], uefi['fd_size']
    require(config['uefi_fd'] == dict(base=base, size=size), 'Mu and board FD settings differ')
    require(uefi['header_version'] == config['boot_image']['header_version'] == 4, 'expected v4')
    require(base + size + LIMIT < PAYLOAD and PAYLOAD + LIMIT <= 0xb8000000, 'unsafe shim layout')
    run('clang', '--target=aarch64-none-elf', '-c', SRC / 'BootShim.S', '-o', OUT / 'shim.o',
        f'-DFD_BASE={base:#x}', f'-DFD_SIZE={size:#x}', f'-DXNUP_BASE={PAYLOAD:#x}', f'-DXNUP_LIMIT={LIMIT:#x}')
    run('llvm-objcopy', '-O', 'binary', OUT / 'shim.o', OUT / 'BootShim.bin')
    run('dtc', '-q', '-I', 'dts', '-O', 'dtb', '-o', OUT / 'device-tree.dtb', 'Resources/DTBs/pong.dts')
    run(sys.executable, PKG / 'DeviceBuild.py', 'TARGET=RELEASE', 'ENABLE_SECUREBOOT=0', 'DEVICE_MODEL=0',
        f'FD_BASE={base:#x}', f'FD_SIZE={size:#x}', f'FD_BLOCKS={size // 4096:#x}')
    fv = MU / 'Build/pongPkg/RELEASE_CLANGPDB/FV'
    volume = (fv / 'FVMAIN.Fv').read_bytes()
    # Check what actually made it through linking and FDF selection.
    for marker in (b'HakiOS XNUP', b'loader.efi', b'Display Reserved',
                   UUID('d9d9ce48-44b8-4f49-8e3e-2a3b927dc6c1').bytes_le,  # QCOM_USB_DEVICE_GUID
                   UUID('1c0cffce-fc8d-4e44-8c78-9c9e5b530d36').bytes_le):  # QCOM_USB_INIT_EVENT_GUID
        require(marker in volume, f'missing firmware marker {marker!r}')
    return fv / 'SILICIUM_UEFI.fd'


def main():
    os.environ['HAKIOS_DEVICES'] = str(PORT)
    found = next((p for p in boards.board_files() if p.parent.name == 'pong'), None)
    require(found and found.resolve() == PORT / 'pong/board.dts', 'a local copy shadows this package')
    board = boards.load()[1]['pong']
    OUT.mkdir(exist_ok=True)
    prepare()
    fd = build(board['uefi'])
    loader = build_loader(KERNEL)
    boot = KERNEL / 'arch/arm64/boot'
    firmware = KERNEL / 'firmware/pong/uefi'
    firmware.mkdir(parents=True, exist_ok=True)
    for path in (fd, OUT / 'BootShim.bin', OUT / 'device-tree.dtb'):
        (firmware / path.name).write_bytes(path.read_bytes())
    payload = OUT / 'pong-usb.payload'
    output = OUT / 'pong-usb.img'
    run(sys.executable, boot / 'mkpayload.py', '--usb', '-o', payload, f'loader.efi={loader}', cwd=KERNEL)
    run(sys.executable, boot / 'mkboot.py', '--board', 'pong', '-p', payload, '-o', output, cwd=KERNEL)
    data = output.read_bytes()
    require(image.boot_image_parts(data)[0] == 4, 'wrong Android header')
    front, xnup, dtb = image.boot_image_payload(data)
    require(front == (OUT / 'BootShim.bin').read_bytes() + fd.read_bytes(), 'firmware mismatch')
    require(dtb == (OUT / 'device-tree.dtb').read_bytes(), 'DTB mismatch')
    require(xnup == image.payload_pack([('loader.efi', loader.read_bytes()), ('usb', b'1\0')]),
            'unexpected loader or USB flag')
    print(f'{hashlib.sha256(data).hexdigest()}  {output}')


if __name__ == '__main__':
    main()
