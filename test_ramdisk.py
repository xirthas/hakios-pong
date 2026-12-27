"""Host tests for the standalone RAM disk. No phone or vendor files needed."""
from contextlib import closing
import os
from pathlib import Path
import tempfile
import unittest
from unittest.mock import patch

import ramdisk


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
        self.assertNotIn('/fw', base)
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
