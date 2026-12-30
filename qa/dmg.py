"""Build the Mac download and test a drag-install from the mounted disk image."""
import hashlib
import os
from pathlib import Path
import subprocess
import tempfile

from ds_store import DSStore
from mac_alias import Alias

from harness import BUILD, ROOT, isolated, wait_until
from headless import closed

APP = 'WhatsBlood.app'
IMAGE = 'WhatsBlood.dmg'
ICON = ROOT / 'packaging/icon/WhatsBlood.icns'
WINDOW = ((180, 140), (600, 360))
LOCATIONS = {APP: (154, 166), 'Applications': (446, 166)}
ICON_SIZE = 120


def build_image(image, work):
    from dmgbuild import build_dmg

    renderer = work / 'draw'
    run('/usr/bin/clang', '-fobjc-arc', '-Wall', '-Wextra', '-Werror', '-O2',
        ROOT / 'packaging/dmg/background.m', '-framework', 'AppKit', '-framework', 'CoreImage',
        '-o', renderer)
    run(renderer, work / 'background.png', work / 'background@2x.png')
    background = work / 'background.tiff'
    run('/usr/bin/tiffutil', '-cathidpicheck', work / 'background.png',
        work / 'background@2x.png', '-out', background)

    # Write Finder metadata on the actual volume so the background alias survives moving the DMG.
    build_dmg(str(image), 'WhatsBlood', settings={
        'format': 'UDZO',
        'files': [str(BUILD / APP)],
        'symlinks': {'Applications': '/Applications'},
        'icon': str(ICON),
        'background': str(background),
        'window_rect': WINDOW,
        'icon_locations': LOCATIONS,
        'icon_size': ICON_SIZE,
        'text_size': 13,
    })


def check_layout(folder, background):
    visible = {p.name for p in folder.iterdir() if not p.name.startswith('.')}
    if visible != {APP, 'Applications'} or os.readlink(folder / 'Applications') != '/Applications':
        raise ValueError('Expected WhatsBlood.app and a shortcut to /Applications')
    if (folder / APP).is_symlink() or not (folder / APP / 'Contents/MacOS/WhatsBlood').is_file():
        raise ValueError('Missing standalone WhatsBlood app')
    if (folder / '.VolumeIcon.icns').read_bytes() != ICON.read_bytes():
        raise ValueError('Unexpected disk icon')
    if (folder / '.background.tiff').read_bytes() != background.read_bytes():
        raise ValueError('Unexpected Finder background')

    with DSStore.open(str(folder / '.DS_Store'), 'r') as store:
        window = store['.']['bwsp']
        view = store['.']['icvp']
        alias = Alias.from_bytes(view['backgroundImageAlias'])
        if (view['backgroundType'] != 2 or alias.volume.name != 'WhatsBlood'
                or alias.target.posix_path != '/.background.tiff'):
            raise ValueError('Finder background must resolve inside the disk image')
        bounds = '{{%d, %d}, {%d, %d}}' % (WINDOW[0] + WINDOW[1])
        if (window['WindowBounds'] != bounds or window['ShowToolbar'] or window['ShowSidebar']
                or window['ShowStatusBar'] or window['ShowPathbar'] or window['ShowTabView']
                or store['.']['icvl'] != (b'type', b'icnv') or view['arrangeBy'] != 'none'
                or view['iconSize'] != ICON_SIZE or not view['labelOnBottom']):
            raise ValueError('Unexpected Finder window or icon settings')
        for name, position in LOCATIONS.items():
            if store[name]['Iloc'] != position:
                raise ValueError(f'Misplaced {name} in Finder')


def run(*args):
    subprocess.run(args, check=True, timeout=120)


def verify_image(image, work):
    run('/usr/bin/hdiutil', 'verify', image)
    mount = work / 'mounted'
    mount.mkdir()
    installed = work / 'Test Applications' / APP
    run('/usr/bin/hdiutil', 'attach', '-nobrowse', '-readonly', '-mountpoint', mount, image)
    try:
        check_layout(mount, work / 'background.tiff')
        installed.parent.mkdir()
        run('/usr/bin/ditto', mount / APP, installed)
    finally:
        run('/usr/bin/hdiutil', 'detach', mount)

    run('/usr/bin/codesign', '--verify', '--strict', '--deep', installed)
    notice = installed / 'Contents/Resources/Notices/WhatsBlood-LICENSE.txt'
    assert notice.read_bytes() == (ROOT / 'LICENSE').read_bytes()
    with isolated(launch=False) as app:
        app.client = (installed / 'Contents/MacOS/WhatsBlood', '--once')
        app.env.pop('WBLOOD_VOICE', None)
        status = app.cli('status')
        assert status['synthetic'] and status['messages'] == 100_000 and status['chats'] == 64
        assert status['seq'] == 0
        wait_until(lambda: closed(app))


def main():
    with tempfile.TemporaryDirectory(dir=BUILD, prefix='.dmg-') as tmp:
        work = Path(tmp)
        image = work / IMAGE
        build_image(image, work)
        verify_image(image, work)
        digest = hashlib.sha256(image.read_bytes()).hexdigest()
        checksum = work / (IMAGE + '.sha256')
        checksum.write_text(f'{digest}  {IMAGE}\n')
        image.replace(BUILD / IMAGE)
        checksum.replace(BUILD / checksum.name)
        print(f'Verified {IMAGE} after copying to Applications and ejecting. SHA-256 {digest}')


if __name__ == '__main__':
    main()
