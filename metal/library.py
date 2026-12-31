"""Pack the engine's own AIR fixtures as a small iOS Metal shader library."""
import argparse
import hashlib
from pathlib import Path
import re
from struct import pack

STAGES = (('tri_color_vs', 0), ('tri_color_fs', 1), ('tri_tex_fs', 1), ('fill_id', 2))


def tag(name, data):
    return name + pack('<H', len(data)) + data


def library(fixtures):
    # The fixture headers are the exact inputs used by the direct Arcturus test.
    # Preserve the LLVM wrapper. Metal extracts it again via MTLFunction.
    entries = bytearray()
    code = bytearray()
    metadata = bytearray()
    for name, kind in STAGES:
        source = (fixtures / f'{name}_bc.hpp').read_text()
        body = source.split(f'{name}_bc[] = {{', 1)[1].split('};', 1)[0]
        module = bytes(int(x, 16) for x in re.findall(r'0x[0-9a-fA-F]{2}', body))
        if not module.startswith(b'\xde\xc0\x17\x0b') or module[20:24] != b'BC\xc0\xde':
            raise ValueError(f'expected wrapped AIR for {name}')
        record = (tag(b'NAME', name.encode() + b'\0') + tag(b'TYPE', bytes([kind])) +
                  tag(b'HASH', hashlib.sha256(module).digest()) +
                  tag(b'OFFT', pack('<QQQ', len(metadata), len(metadata), len(code))) +
                  tag(b'VERS', pack('<4H', 2, 5, 3, 0)) +
                  tag(b'MDSZ', pack('<Q', len(module))) + b'ENDT')
        entries.extend(pack('<I', len(record) + 4) + record)
        metadata.extend(pack('<I4s', 8, b'ENDT'))
        code.extend(module)

    # Function entries, public and private metadata, then AIR. Section zero
    # measures only the entries, excluding the count and trailing ENDT.
    table = pack('<I', len(STAGES)) + entries + b'ENDT'
    public = 88 + len(table)
    private = public + len(metadata)
    modules = private + len(metadata)
    header = pack('<4sHHHBBHH9Q', b'MTLB', 1, 2, 5, 0, 0x82, 16, 5,
                  modules + len(code), 88, len(entries), public, len(metadata),
                  private, len(metadata), modules, len(code))
    return header + table + metadata + metadata + code


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('fixtures', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    args.output.write_bytes(library(args.fixtures))
