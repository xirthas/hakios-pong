"""Host tests for the standalone RAM disk. No phone or vendor files needed."""
from contextlib import closing
import io
import json
import os
from pathlib import Path
import struct
import subprocess
import sys
import tarfile
import tempfile
import unittest
from unittest.mock import patch

import check
import gpu_texture
import ramdisk
from mesa import image as mesa_image


class TestMotion(unittest.TestCase):
    def test_balloon_position(self):
        layer = list(struct.iter_unpack('4B', gpu_texture.overlay()))
        for right, up in ((0, 0), (124, 40), (208, 18), (240, 0)):
            centres = {(i % 96 * 7 + 3 + right, i // 96 * 7 + 3 - up): p[2::-1]
                       for i, p in enumerate(layer) if p[3] == 255}
            actual = gpu_texture._position(lambda x, y: centres.get((x, y), (0, 0, 0)), layer)
            self.assertEqual(actual, (right, up))
        with self.assertRaisesRegex(ValueError, 'balloon position'):
            gpu_texture._position(lambda x, y: (0, 0, 0), layer)


class TestRoot(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.image = self.root / 'test.img'
        self.fw = self.root / 'fw'
        self.fw.mkdir()
        (self.fw / 'network').write_bytes(b'never include')
        self.enterContext(patch.object(ramdisk, 'FW', self.fw))
        self.enterContext(patch.dict(os.environ, BENCH_KERNEL=''))

    def contents(self):
        with closing(ramdisk.apfs.Container(str(self.image))) as container:
            volume = ramdisk.apfs.pick_volume(container, 'Root')
            return {path: (node.mode, node.contents() if kind == 8 else None)
                    for path, _, oid, kind in ramdisk.apfs.walk(volume, ramdisk.apfs.ROOT_DIR_INO_NUM)
                    for node in [volume.inode(oid)]}

    def test_only_selected_files_and_original_root(self):
        ramdisk.build([], self.image)
        base = self.contents()
        self.assertIn('/dev', base)
        self.assertTrue(base['/sbin/launchd'][0] & 0o111)
        check.check_static_init(base['/sbin/launchd'][1], 'test init')
        self.assertNotIn('/fw', base)
        self.assertNotIn('/gpu', base)
        (self.fw / 'a').write_bytes(b'one')
        (self.fw / 'sensors').mkdir()
        (self.fw / 'sensors/manifest').write_bytes(b'two')
        ramdisk.build(['a', 'sensors/manifest'], self.image)
        result = self.contents()
        self.assertEqual({key: result[key] for key in base}, base)
        self.assertEqual(result.keys() - base.keys(), {'/fw', '/fw/a', '/fw/sensors', '/fw/sensors/manifest'})
        self.assertEqual(result['/fw/a'][1], b'one')
        self.assertEqual(result['/fw/sensors/manifest'][1], b'two')
        self.assertEqual(self.image.stat().st_mode & 0o777, 0o600)

    def test_reject_dynamic_or_malformed_init(self):
        for cmd, size, error in [(0xe, 8, 'static'), (0x80000028, 8, 'static'),
                                 (5, 0, 'size'), (5, 16, 'size'), (5, 8, 'thread state')]:
            with self.subTest(cmd=cmd, size=size):
                header = struct.pack('<8I', 0xfeedfacf, 0x0100000c, 0, 2, 1, 8, 1, 0)
                with self.assertRaisesRegex(SystemExit, error):
                    check.check_static_init(header + struct.pack('<II', cmd, size), 'test init')

    def test_sensor_manifest_and_mtimes_keep_empty_registry_files(self):
        identity = self.root / 'identity'
        identity.mkdir()
        for prop in ('hw_platform', 'platform_subtype', 'platform_subtype_id', 'platform_version', 'soc_id', 'revision'):
            (identity / prop).write_bytes(b'1\n')
        config = 'vendor/etc/sensors/config/chip.json'
        marker = 'mnt/vendor/persist/sensors/registry/registry/sensors_registry'
        index = json.dumps({'sns_reg_config': {'/' + config: {'data': '123456789'}}}).encode()
        with tarfile.open(self.root / 'registry.tar', 'w') as archive:
            for name, data in [(config, b'{}'), ('vendor/etc/sensors/sns_reg_config', b'version=1'),
                               ('mnt/vendor/persist/sensors/registry/sns_reg_version', b'version=1'),
                               ('mnt/vendor/persist/sensors/registry/registry/sns_reg_config', index),
                               (marker, b'')]:
                info = tarfile.TarInfo(name)
                info.size = len(data)
                info.mtime = 123456789
                archive.addfile(info, io.BytesIO(data))
        ramdisk.build([], self.image, sensor_data=self.root)
        result = self.contents()
        program = result['/sbin/launchd'][1]
        for key in (b'steps_live=1', b'auto_live=1', b'hw.backlight.auto', b'hw.backlight.als',
                    b'hw.backlight.shown', b'hw.backlight.raw'):
            self.assertIn(key, program)
        lines = result['/fw/sensors/manifest'][1].decode().splitlines()
        self.assertEqual(lines, sorted(lines))
        times = struct.unpack(f'<{len(lines)}Q', result['/fw/sensors/mtimes'][1])
        self.assertEqual(times[lines.index(config)], 123456789)
        self.assertEqual(times[lines.index('sys/devices/soc0/soc_id')], 0)
        self.assertEqual(result['/fw/sensors/' + marker][1], b'')
        self.assertNotIn('/fw/network', result)

    def test_reject_stale_sensor_snapshot(self):
        config = 'vendor/etc/sensors/config/chip.json'
        index = {'sns_reg_config': {'/' + config: {'data': '123'}}}
        for times in ({}, {config: 0}, {config: 124}, {config: 123, config + '.json': 123}):
            with self.subTest(times=times), self.assertRaises(ValueError):
                ramdisk.check_sensor_times(index, times)
        with self.assertRaises(ValueError):
            ramdisk.check_sensor_times({'sns_reg_config': {'/' + config: {'data': '0'}}}, {config: 0})

    def test_sensor_archive_rejects_escaping_paths_links_and_unrelated_files(self):
        for name, kind in (('vendor/etc/sensors/config/../../private', tarfile.REGTYPE),
                           ('vendor/etc/sensors/config/link', tarfile.SYMTYPE),
                           ('vendor/etc/sensors/config/link', tarfile.LNKTYPE),
                           ('mnt/vendor/persist/network', tarfile.REGTYPE)):
            with self.subTest(name=name, kind=kind):
                with tarfile.open(self.root / 'registry.tar', 'w') as archive:
                    info = tarfile.TarInfo(name)
                    info.type = kind
                    archive.addfile(info)
                with self.assertRaisesRegex(ValueError, 'unexpected sensor archive entry'):
                    ramdisk.sensor_files(self.root, self.root / 'stage')

    def test_split_dsp_selects_only_file_backed_load_segments(self):
        header = bytearray(52 + 4 * 32)
        header[:6] = b'\x7fELF\x01\x01'
        struct.pack_into('<I', header, 28, 52)
        struct.pack_into('<HH', header, 42, 32, 4)
        for i, (kind, size, flags) in enumerate(((0, 0, 0), (1, 3, 1 << 27), (1, 0, 0), (1, 4, 2 << 24))):
            struct.pack_into('<8I', header, 52 + i * 32, kind, 0, 0, 0, size, 4, flags, 0)
        mdt = self.fw / 'adsp.mdt'
        mdt.write_bytes(header)
        with self.assertRaises(ValueError):
            ramdisk.dsp_files('adsp')
        part = self.fw / 'adsp.b01'
        part.write_bytes(b'ab')
        with self.assertRaises(ValueError):
            ramdisk.dsp_files('adsp')
        part.write_bytes(b'abc')
        (self.fw / 'adsp.b03').write_bytes(b'hash')
        self.assertEqual(ramdisk.dsp_files('adsp'), ['adsp.mdt', 'adsp.b01'])
        mdt.write_bytes(header[:-1])
        with self.assertRaises(ValueError):
            ramdisk.dsp_files('adsp')

    def test_load_is_only_in_the_explicit_cpu_test(self):
        self.enterContext(patch.object(ramdisk, 'OUTPUT', self.image))
        ramdisk.build([])
        base = self.contents()
        normal = self.image.read_bytes()
        self.image = self.root / 'cpu-test.img'
        ramdisk.build([], cpu_test=True)
        probe = self.contents()
        self.assertEqual(base.keys(), probe.keys())
        self.assertEqual((self.root / 'test.img').read_bytes(), normal)
        self.assertNotIn(b'cpu-test:', base['/sbin/launchd'][1])
        mode, program = probe['/sbin/launchd']
        self.assertTrue(mode & 0o111)
        self.assertIn(b'cpu-test: 8 workers', program)
        self.assertIn(b'hw.thermal.hottest', program)
        self.assertIn(b'a shell on the console', program)

    def test_display_probe_is_separate(self):
        self.enterContext(patch.object(ramdisk, 'OUTPUT', self.image))
        self.image = self.root / 'display-test.img'
        ramdisk.build([], display_test=True)
        program = self.contents()['/sbin/launchd'][1]
        self.assertIn(b'hw.backlight.panel_hz', program)
        self.assertIn(b'display-test: six changes OK', program)
        self.assertIn(b'a shell on the console', program)
        self.assertNotIn(b'cpu-test:', program)
        self.assertFalse((self.root / 'test.img').exists())
        with self.assertRaises(ValueError):
            ramdisk.build([], display_test=True, cpu_test=True)

    def test_private_haptic_probe(self):
        self.enterContext(patch.object(ramdisk, 'OUTPUT', self.image))
        self.image = self.root / 'haptic-test.img'
        bank = ['haptic_ram.bin']
        (self.fw / bank[0]).write_bytes(b'test bank')
        with self.assertRaises(ValueError):
            ramdisk.build([], haptic_test=True)
        ramdisk.build(bank, haptic_test=True)
        probe = self.contents()
        self.assertEqual(probe['/fw/haptic_ram.bin'][1], b'test bank')
        self.assertIn(b'/dev/hakios-haptic', probe['/sbin/launchd'][1])
        self.assertNotIn('/fw/network', probe)
        self.assertFalse((self.root / 'test.img').exists())

    def test_torch_probe_has_no_firmware(self):
        self.enterContext(patch.object(ramdisk, 'OUTPUT', self.image))
        self.image = self.root / 'torch-test.img'
        ramdisk.build([], torch_test=True)
        probe = self.contents()
        self.assertNotIn('/fw', probe)
        self.assertIn(b'/dev/hakios-torch', probe['/sbin/launchd'][1])
        self.assertNotIn(b'/dev/hakios-haptic', probe['/sbin/launchd'][1])
        self.assertFalse((self.root / 'test.img').exists())
        with self.assertRaises(ValueError):
            ramdisk.build([], torch_test=True, display_test=True)

    def test_battery_probe(self):
        self.enterContext(patch.object(ramdisk, 'OUTPUT', self.image))
        self.image = self.root / 'battery-test.img'
        ramdisk.build([], battery_test=True)
        probe = self.contents()
        self.assertNotIn('/fw', probe)
        self.assertIn(b'kern.hakios.battery_soc_estimated', probe['/sbin/launchd'][1])
        self.assertNotIn(b'/dev/hakios-torch', probe['/sbin/launchd'][1])
        self.assertFalse((self.root / 'test.img').exists())

    def test_gpu_client(self):
        for name in ramdisk.GEN7_FILES:
            (self.fw / name).write_bytes(name.encode())
        ramdisk.build(ramdisk.GEN7_FILES, self.image, gpu_client_test=True)
        contents = self.contents()
        self.assertEqual({key for key in contents if key.startswith('/fw/')},
                         {'/fw/' + name for name in ramdisk.GEN7_FILES})
        self.assertNotIn('/gpu', contents)
        self.assertIn(b'gpu-test: PASS', contents['/sbin/launchd'][1])
        with self.assertRaises(ValueError):
            ramdisk.build([], self.image, gpu_client_test=True)
        with self.assertRaises(ValueError):
            ramdisk.build(ramdisk.GEN7_FILES, self.image, gpu_test=True, gpu_client_test=True)
        self.assertEqual(contents, self.contents())

    def test_mesa_helper_volume(self):
        source = self.root / 'base'
        for directory in ('etc', 'fw', 'sbin', 'lib', 'bin'):
            (source / directory).mkdir(parents=True)
        (source / 'fw/network').write_bytes(b'private')
        (source / 'sbin/init').write_bytes(b'original')
        (source / 'sbin/init').chmod(0o755)
        (source / 'etc/rc.jobs').write_bytes(b'old jobs')
        base = self.root / 'base.apfs'
        subprocess.run([sys.executable, ramdisk.TOOLS / 'apfs/mkapfs.py',
                        '-o', base, f'hakios={source}'], check=True)
        original = base.read_bytes()
        for name in ramdisk.GEN7_FILES:
            (self.fw / name).write_bytes(name.encode())
        (self.root / 'libOSMesa.8.dylib').write_bytes(b'library')
        (self.root / 'mesa-test').write_bytes(b'client')
        with self.assertRaises(ValueError):
            mesa_image.build(base, self.root, base)
        mesa_image.build(base, self.root, self.image)
        self.assertEqual(base.read_bytes(), original)
        with closing(ramdisk.apfs.Container(str(self.image))) as container:
            v = ramdisk.apfs.pick_volume(container, 'hakios')
            self.assertFalse(v.lookup('/fw/network'))
            for path, data in [('/sbin/init', b'original'), ('/bin/mesa-test', b'client'),
                               ('/lib/libOSMesa.8.dylib', b'library')]:
                node = v.inode(v.lookup(path)[0])
                self.assertEqual(node.contents(), data)
                self.assertTrue(node.mode & 0o111)
            self.assertEqual(v.inode(v.lookup('/etc/rc.jobs')[0]).contents(), b'/hakios/bin/mesa-test\n')
        for name in ('metal-test', 'ArcturusEngine', 'Info.plist', 'test.metallib'):
            (self.root / name).write_bytes(name.encode())
        mesa_image.build(base, self.root, self.image, 'metal-test')
        with closing(ramdisk.apfs.Container(str(self.image))) as container:
            v = ramdisk.apfs.pick_volume(container, 'hakios')
            self.assertFalse(v.lookup('/lib/libOSMesa.8.dylib'))
            self.assertFalse(v.lookup('/fw/network'))
            link = v.inode(v.lookup('/lib/HakiosMetal.bundle')[0])
            self.assertEqual(link.symlink_target_bytes(), b'ArcturusEngine.bundle')
            for path in ('/bin/metal-test', '/lib/ArcturusEngine.bundle/ArcturusEngine',
                         '/lib/ArcturusEngine.bundle/Info.plist', '/lib/test.metallib'):
                node = v.inode(v.lookup(path)[0])
                self.assertEqual(node.contents(), Path(path).name.encode())
                self.assertEqual(bool(node.mode & 0o111), not path.endswith(('.plist', '.metallib')))
            self.assertEqual(v.inode(v.lookup('/etc/rc.jobs')[0]).contents(), b'/hakios/bin/metal-test\n')
        # The compositor image must work without the probe or its library.
        (self.root / 'metal-test').unlink()
        (self.root / 'test.metallib').unlink()
        mesa_image.build(base, self.root, self.image, 'backboardd')
        with closing(ramdisk.apfs.Container(str(self.image))) as container:
            v = ramdisk.apfs.pick_volume(container, 'hakios')
            self.assertTrue(v.lookup('/lib/ArcturusEngine.bundle/ArcturusEngine'))
            self.assertEqual(v.inode(v.lookup('/lib/HakiosMetal.bundle')[0]).symlink_target_bytes(),
                             b'ArcturusEngine.bundle')
            for path in ('/bin/metal-test', '/lib/test.metallib', '/fw/network', '/lib/libOSMesa.8.dylib'):
                self.assertFalse(v.lookup(path))
            jobs = v.inode(v.lookup('/etc/rc.jobs')[0]).contents()
            self.assertFalse([line for line in jobs.splitlines() if line and not line.startswith(b'#')])
        self.assertEqual(base.read_bytes(), original)
        before = self.image.read_bytes()
        (self.fw / ramdisk.GEN7_FILES[0]).unlink()
        with self.assertRaises(ValueError):
            mesa_image.build(base, self.root, self.image)
        self.assertEqual(self.image.read_bytes(), before)

    def test_gpu_firmware_set(self):
        names = ('gmu_gen70000.bin', 'a730_sqe.fw', 'a730_zap.mdt', 'a730_zap.b01')
        for name in (*names, 'a730_zap.elf', 'a730_zap.mbn'):
            (self.fw / name).write_bytes(name.encode())
        ramdisk.build(ramdisk.GEN7_FILES, self.image, gpu_test=True)
        contents = self.contents()
        self.assertEqual({key for key in contents if key.startswith('/fw/')},
                         {'/fw/' + name for name in names})
        pixels = contents['/gpu/texture.bgra'][1]
        self.assertEqual(len(pixels), 96 * 64 * 4)
        self.assertEqual(pixels, gpu_texture.texture())
        self.assertEqual(pixels[3::4], b'\xff' * (96 * 64))
        # The sun is on the right, with a different colour at its mirror.
        self.assertNotEqual(pixels[4 * (26 * 96 + 63):][:4], pixels[4 * (26 * 96 + 32):][:4])
        layer = contents['/gpu/overlay.bgra'][1]
        self.assertEqual(len(layer), len(pixels))
        self.assertEqual(layer, gpu_texture.overlay())
        self.assertEqual(set(layer[3::4]), {0, 64, 96, 128, 192, 255})
        self.assertTrue(all(max(b, g, r) <= a for b, g, r, a in struct.iter_unpack('4B', layer)))
        (self.fw / 'a730_zap.b01').unlink()
        with self.assertRaises(ValueError):
            ramdisk.build(ramdisk.GEN7_FILES, self.image, gpu_test=True)
        self.assertEqual(contents, self.contents())

    def test_bad_input_preserves_last_image(self):
        self.image.write_bytes(b'previous image')
        (self.fw / 'link').symlink_to(self.image)
        with (self.fw / 'large').open('wb') as f:
            f.truncate(63 << 20)
        for name in ('', 'network', 'link', 'missing', '../test.img', str(self.image), 'large'):
            with self.subTest(name=name), self.assertRaises(ValueError):
                ramdisk.build([name], self.image)
        self.assertEqual(self.image.read_bytes(), b'previous image')


if __name__ == '__main__':
    unittest.main()
