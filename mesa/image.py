"""Make a private Darwin helper volume with one graphics test."""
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


def build(base, objects, output, client='mesa-test'):
    # backboardd is started by Darwin. It needs the plug-in, with no
    # separate GPU client competing for the device or running demo jobs.
    compositor = client == 'backboardd'
    plugin = compositor or client == 'metal-test'
    files = [] if compositor else [('bin', client)]
    if client == 'mesa-test':
        files.append(('lib', 'libOSMesa.8.dylib'))
    if plugin:
        files.extend([('lib/ArcturusEngine.bundle', 'ArcturusEngine'),
                      ('lib/ArcturusEngine.bundle', 'Info.plist')])
    if client == 'metal-test':
        files.append(('lib', 'test.metallib'))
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
        for directory, name in files:
            (root / directory).mkdir(exist_ok=True, parents=True)
            shutil.copyfile(objects / name, root / directory / name)
            mode = 0o644 if name.endswith(('.plist', '.metallib')) else 0o755
            (root / directory / name).chmod(mode)
        if plugin:
            # IOAcceleratorES advertises HakiosMetal for existing System volumes.
            (root / 'lib/HakiosMetal.bundle').symlink_to('ArcturusEngine.bundle')
        jobs = root / 'etc/rc.jobs'
        if not jobs.is_file() or not (root / 'sbin/init').is_file():
            raise ValueError('expected a Darwin helper volume with init and rc.jobs')
        jobs.write_text('# CoreAnimation runs in backboardd\n' if compositor else f'/hakios/bin/{client}\n')
        image = Path(tmp) / 'mesa.apfs'
        subprocess.run([sys.executable, ramdisk.TOOLS / 'apfs/mkapfs.py',
                        '-o', image, f'hakios={root}'], check=True)
        kernel = os.environ.get('BENCH_KERNEL')
        if image.stat().st_size + (Path(kernel).stat().st_size if kernel else 0) >= 63 << 20:
            raise ValueError('graphics helper volume too large for the loader')
        with closing(ramdisk.apfs.Container(str(image))) as container:
            volume = ramdisk.apfs.pick_volume(container, 'hakios')
            if plugin:
                link = volume.lookup('/lib/HakiosMetal.bundle')
                if not link or volume.inode(link[0]).symlink_target_bytes() != b'ArcturusEngine.bundle':
                    raise ValueError('missing Metal bundle alias')
            for path in ('/sbin/init', '/etc/rc.jobs', *(f'/{d}/{name}' for d, name in files),
                         *('/fw/' + name for name in ramdisk.GEN7_FILES)):
                entry = volume.lookup(path)
                if not entry or volume.inode(entry[0]).contents() != (root / path[1:]).read_bytes():
                    raise ValueError(f'image verification failed for {path}')
        image.replace(output)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--client', choices=['mesa-test', 'arc-test', 'metal-test', 'backboardd'], default='mesa-test')
    parser.add_argument('base', type=Path)
    parser.add_argument('objects', type=Path)
    parser.add_argument('output', type=Path)
    args = parser.parse_args()
    build(args.base, args.objects, args.output, args.client)
