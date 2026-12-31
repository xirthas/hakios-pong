"""Make a private Darwin helper volume with a Mesa test instead of the usual demo jobs."""
import argparse
from contextlib import closing
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile

PORT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PORT))
import ramdisk


def build(base, objects, output):
    if base.resolve() == output.resolve():
        raise ValueError('keep the original Darwin helper volume')
    output.parent.mkdir(exist_ok=True, parents=True)
    with tempfile.TemporaryDirectory(dir=output.parent) as tmp:
        root = Path(tmp) / 'root'
        root.mkdir()
        # Never inherit network credentials or unrelated vendor files.
        ramdisk.unpack_base(base, root, volume_name='hakios', skip=('fw',))
        (root / 'fw').mkdir()
        for path, src in ramdisk.firmware_files(ramdisk.GEN7_FILES):
            shutil.copyfile(src, root / 'fw' / path)
        for directory, name in [('bin', 'mesa-test'), ('lib', 'libOSMesa.8.dylib')]:
            shutil.copyfile(objects / name, root / directory / name)
            (root / directory / name).chmod(0o755)
        jobs = root / 'etc/rc.jobs'
        if not jobs.is_file() or not (root / 'sbin/init').is_file():
            raise ValueError('expected a Darwin helper volume with init and rc.jobs')
        jobs.write_text('/hakios/bin/mesa-test\n')
        image = Path(tmp) / 'mesa.apfs'
        subprocess.run([sys.executable, ramdisk.TOOLS / 'apfs/mkapfs.py',
                        '-o', image, f'hakios={root}'], check=True)
        kernel = os.environ.get('BENCH_KERNEL')
        if image.stat().st_size + (Path(kernel).stat().st_size if kernel else 0) >= 63 << 20:
            raise ValueError('Mesa helper volume too large for the loader')
        with closing(ramdisk.apfs.Container(str(image))) as container:
            volume = ramdisk.apfs.pick_volume(container, 'hakios')
            for path in ('/sbin/init', '/etc/rc.jobs', '/bin/mesa-test', '/lib/libOSMesa.8.dylib',
                         *('/fw/' + name for name in ramdisk.GEN7_FILES)):
                entry = volume.lookup(path)
                if not entry or volume.inode(entry[0]).contents() != (root / path[1:]).read_bytes():
                    raise ValueError(f'Mesa image verification failed for {path}')
        image.replace(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('base', type=Path)
    parser.add_argument('objects', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    build(args.base, args.objects, args.output)
