"""Build the Mac download and test a drag-install from the mounted disk image."""
import hashlib
import os
from pathlib import Path
import shutil
import subprocess
import tempfile

from harness import BUILD, ROOT, isolated, wait_until

APP = 'WhatsBlood.app'
IMAGE = 'WhatsBlood.dmg'


def stage(app, folder):
    folder.mkdir()
    shutil.copytree(app, folder / APP, symlinks=True)
    (folder / 'Applications').symlink_to('/Applications')


def check_layout(folder):
    visible = {p.name for p in folder.iterdir() if not p.name.startswith('.')}
    if visible != {APP, 'Applications'} or os.readlink(folder / 'Applications') != '/Applications':
        raise ValueError('Expected WhatsBlood.app and a shortcut to /Applications')
    if (folder / APP).is_symlink() or not (folder / APP / 'Contents/MacOS/WhatsBlood').is_file():
        raise ValueError('Missing standalone WhatsBlood app')


def run(*args):
    subprocess.run(args, check=True, timeout=120)


def verify_image(image, work):
    run('/usr/bin/hdiutil', 'verify', image)
    mount = work / 'mounted'
    mount.mkdir()
    installed = work / 'Test Applications' / APP
    run('/usr/bin/hdiutil', 'attach', '-nobrowse', '-readonly', '-mountpoint', mount, image)
    try:
        check_layout(mount)
        installed.parent.mkdir()
        run('/usr/bin/ditto', mount / APP, installed)
    finally:
        run('/usr/bin/hdiutil', 'detach', mount)

    run('/usr/bin/codesign', '--verify', '--strict', '--deep', installed)
    notice = installed / 'Contents/Resources/Notices/WhatsBlood-LICENSE.txt'
    assert notice.read_bytes() == (ROOT / 'LICENSE').read_bytes()
    with isolated(launch=False) as app:
        app.client = (installed / 'Contents/MacOS/WhatsBlood', '--once')
        app.env.pop('FIO_VOICE', None)
        status = app.cli('status')
        assert status['synthetic'] and status['messages'] == 100_000 and status['chats'] == 64
        assert status['seq'] == 0
        wait_until(lambda: not os.path.lexists(app.socket))


def main():
    with tempfile.TemporaryDirectory(dir=BUILD, prefix='.dmg-') as tmp:
        work = Path(tmp)
        folder, image = work / 'volume', work / IMAGE
        stage(BUILD / APP, folder)
        run('/usr/bin/hdiutil', 'create', '-fs', 'HFS+', '-volname', 'WhatsBlood',
            '-format', 'UDZO', '-srcfolder', folder, image)
        verify_image(image, work)
        digest = hashlib.sha256(image.read_bytes()).hexdigest()
        checksum = work / (IMAGE + '.sha256')
        checksum.write_text(f'{digest}  {IMAGE}\n')
        image.replace(BUILD / IMAGE)
        checksum.replace(BUILD / checksum.name)
        print(f'Verified {IMAGE} after copying to Applications and ejecting. SHA-256 {digest}')


if __name__ == '__main__':
    main()
