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


class TestCompositor(unittest.TestCase):
    def test_require_swapped_gpu_surfaces_and_clean_stop(self):
        from metal.verify_ca import verify
        log = """cmdline: gpu=1 metal=1 metal_only=backboardd metal_fps=1 cpus=7
== KERNEL LOG ==
ArcturusEngine[backboardd 39]: device: Adreno 730v3 (chip 0x7030002)
ArcturusEngine[backboardd 39]: a render target over surface 12: 828x1792, format 80
ArcturusEngine[backboardd 39]: linked VS+FS
ArcturusEngine[backboardd 39]: fps: ... passes timed by the GPU: 10 ms in all, draw 828x1792
MiniIOMobileFramebuffer: the last swap's surface 12: its last GPU submission 5
MiniIOMobileFramebuffer: the last swap's surface 12: its last GPU submission 9
--- loader_return_after expired ---
adreno7: shutdown PASS fence 10/10 idle 1 global fault 0 reset 1 detached 6
== END OF LOG ==
"""
        self.assertEqual(verify(log), ('backboardd 39', 2, 10))
        for before, after in [('submission 9', 'submission 5'), ('submission 9', 'submission 11'),
                              ('surface 12: 828', 'surface 7: 828'), ('10/10', '9/10'),
                              ('linked VS+FS', 'refused: pipeline'), ('global fault 0', 'global fault 1'),
                              ('== END OF LOG ==', ''), ('metal_only=backboardd', 'metal_all=1'),
                              ('linked VS+FS', 'linked VS+FS\nhakios: crash backboardd[39] signal 6'),
                              ('linked VS+FS', 'linked VS+FS\nArcturusEngine[other 38]: device: Adreno')]:
            with self.subTest(after=after), self.assertRaises(ValueError):
                verify(log.replace(before, after))

    def test_motion_samples_exclude_short_bursts_and_replayed_lines(self):
        from metal.verify_ca import motion_samples
        frame = 'fps: 2.001: 20 frames, 19.8 a second while moving (19 in 960 ms)\n'
        short = 'fps: 1.001: 3 frames, 10.0 a second while moving (2 in 200 ms)\n'
        text = frame + '== KERNEL LOG ==\n' + short + frame + '--- loader_return_after expired ---\n' + frame
        self.assertEqual(motion_samples(text), [19.8])
