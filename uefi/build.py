#!/usr/bin/env python3
"""Build the USB loader and package the firmware exported by uefi-pong."""
import argparse
import hashlib
import os
from pathlib import Path
import subprocess
import sys
import tomllib

SRC = Path(__file__).resolve().parent
PORT = SRC.parent
MU = PORT.parent / 'uefi-pong'
KERNEL = PORT.parent / 'hakios-xnu-kernel'
FV = MU / 'Build/pongPkg/RELEASE_CLANGPDB/FV'

sys.path[:0] = [str(PORT), str(KERNEL / 'tools'), str(KERNEL / 'boot/opencore')]
from check import OUT, PAYLOAD, build_loader, check_reboot_reason, require
from Library import OcDeviceTreeLib, OcDuetLib
import boards
import image


def build_firmware(uefi):
    # Check the contract before compiling the loader. Its default payload
    # address overlaps TZApps on Pong.
    config = tomllib.loads((MU / 'Resources/Configs/pong.toml').read_text())
    require(config.get('xnup') == dict(base=PAYLOAD, size=OcDuetLib.PAYLOAD_MAX),
            'Mu and loader XNUP settings differ. Check the uefi-pong revision')
    require(config['uefi_fd'] == dict(base=uefi['fd_base'], size=uefi['fd_size']),
            'Mu and board FD settings differ')
    require(uefi['header_version'] == config['boot_image']['header_version'] == 4, 'expected v4')
    subprocess.run([sys.executable, 'build_uefi.py', '-d', 'pong', '--firmware-only'], cwd=MU, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--large-memory', action='store_true',
                        help='allow up to 12 GiB of contiguous RAM, requires rebuilt XNU with 28 bootstrap pages')
    args = parser.parse_args()
    os.environ['HAKIOS_DEVICES'] = str(PORT)
    found = next((p for p in boards.board_files() if p.parent.name == 'pong'), None)
    require(found and found.resolve() == PORT / 'pong/board.dts', 'a local copy shadows this package')
    socs, devices = boards.load()
    board = devices['pong']
    OUT.mkdir(exist_ok=True)
    build_firmware(board['uefi'])
    loader = build_loader(KERNEL, large_memory=args.large_memory)
    boot = KERNEL / 'arch/arm64/boot'
    firmware = KERNEL / 'firmware/pong/uefi'
    firmware.mkdir(parents=True, exist_ok=True)
    fd, shim, tree = (FV / name for name in ('SILICIUM_UEFI.fd', 'BootShim.bin', 'device-tree.dtb'))
    check_reboot_reason(OcDeviceTreeLib.parse_dtb(tree.read_bytes()), socs['pong']['spmi'])
    for path in (fd, shim, tree):
        (firmware / path.name).write_bytes(path.read_bytes())
    payload = loader.parent / 'pong-usb.payload'
    output = loader.parent / 'pong-usb.img'
    subprocess.run([sys.executable, boot / 'mkpayload.py', '--usb', '-o', payload, f'loader.efi={loader}'],
                   cwd=KERNEL, check=True)
    subprocess.run([sys.executable, boot / 'mkboot.py', '--board', 'pong', '-p', payload, '-o', output],
                   cwd=KERNEL, check=True)
    data = output.read_bytes()
    require(image.boot_image_parts(data)[0] == 4, 'wrong Android header')
    front, xnup, dtb = image.boot_image_payload(data)
    require(front == shim.read_bytes() + fd.read_bytes(), 'firmware mismatch')
    require(dtb == tree.read_bytes(), 'DTB mismatch')
    require(xnup == image.payload_pack([('loader.efi', loader.read_bytes()), ('usb', b'1\0')]),
            'unexpected loader or USB flag')
    print(f'{hashlib.sha256(data).hexdigest()}  {output}')


if __name__ == '__main__':
    main()
