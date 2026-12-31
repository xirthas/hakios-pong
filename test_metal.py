"""Validate the MTLB sections and AIR payloads without an iOS SDK."""
import hashlib
from pathlib import Path
import struct
import tempfile
import unittest

from metal.library import library, STAGES


class TestMetalLibrary(unittest.TestCase):
    def test_shader_table(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            modules = []
            for name, kind in STAGES:
                data = b'\xde\xc0\x17\x0b' + bytes(16) + b'BC\xc0\xde' + name.encode()
                modules.append(data)
                initializer = ', '.join(f'0x{x:02x}' for x in data)
                (root / f'{name}_bc.hpp').write_text(f'{name}_bc[] = {{{initializer}}};')
            blob = library(root)
            (root / 'fill_id_bc.hpp').write_text('fill_id_bc[] = {0x00};')
            with self.assertRaises(ValueError):
                library(root)
        self.assertEqual(blob[:4], b'MTLB')
        size, table, length, pub, pub_size, priv, priv_size, code, code_size = struct.unpack_from('<9Q', blob, 16)
        self.assertEqual((size, table, pub, priv, code, code_size),
                         (len(blob), 88, table + length + 8, pub + pub_size, priv + priv_size, size - code))
        self.assertEqual(struct.unpack_from('<I', blob, table)[0], 4)
        pos = table + 4
        for (name, kind), module in zip(STAGES, modules):
            end = pos + struct.unpack_from('<I', blob, pos)[0]
            pos += 4
            tags = {}
            while pos < end - 4:
                key, n = struct.unpack_from('<4sH', blob, pos)
                tags[key] = blob[pos+6:pos+6+n]
                pos += 6 + n
            self.assertEqual(blob[pos:end], b'ENDT')
            self.assertEqual(tags[b'NAME'], name.encode() + b'\0')
            self.assertEqual(tags[b'TYPE'], bytes([kind]))
            self.assertEqual(tags[b'HASH'], hashlib.sha256(module).digest())
            a, b, offset = struct.unpack('<3Q', tags[b'OFFT'])
            self.assertEqual(blob[pub+a:pub+a+8], b'\x08\0\0\0ENDT')
            self.assertEqual(blob[priv+b:priv+b+8], b'\x08\0\0\0ENDT')
            n, = struct.unpack('<Q', tags[b'MDSZ'])
            self.assertEqual(blob[code+offset:code+offset+n], module)
            pos = end
        self.assertEqual(blob[pos:pub], b'ENDT')
