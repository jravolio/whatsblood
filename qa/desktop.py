"""Render real Blood scenes through the app and check the self-contained Mac bundle."""
import argparse
import hashlib
import json
from pathlib import Path
import plistlib
import struct
import subprocess
import time

from harness import BUILD, ART, ROOT, isolated, wait_until

SCENES = ('inbox','picker','unread','groups','group','history','search','voice','draft',
          'restricted','gap','offline','help','nav','row','settings','moreSettings',
          'settingsSearch','profile','privacy','appearance','contact','new','media',
          'chats','account','display','animations','language','helpPage','notificationsOff','banner','banners',
          'archiveAll','clearAll','deleteAll','sweepAgain',
          'chat','message','muteMenu','emoji','attach','mic','communities','notifications','calls',
          'picture','pictureZoom','groupPicture','myPicture','reviewVoice','holdVoice','noMic',
          'poll','event','eventDays','cards','pollCard','eventCard','eventCancel',
          'chatTheme','chatBubble','chatWall','chatThemeHere','days','daysYear','daysEmpty')
PNG = b'\x89PNG\r\n\x1a\n'


def invoke(binary, env):
    proc = subprocess.run([binary], env=env, text=True, capture_output=True, timeout=100)
    if proc.returncode:
        raise AssertionError((str(binary),proc.returncode,proc.stdout[-400:],proc.stderr[-500:]))


def verify_png(path, size):
    with path.open('rb') as f:
        assert f.read(8) == PNG, path
        f.read(8)
        width, height = struct.unpack('>II',f.read(8))
    w,h = map(int,size.split('x'))
    assert (width,height) in ((w,h),(2*w,2*h)), (path,width,height)
    assert path.stat().st_size > 12000, ('empty screenshot?',path)
    return hashlib.sha256(path.read_bytes()).hexdigest()


def snapshot(app, folder, variant, theme, scene, size='1180x760', language='pt'):
    path = folder / f'{variant}-{theme}-{scene}-{size}.png'
    env = dict(app.env,WBLOOD_THEME=theme,WBLOOD_VARIANT=str(variant),WBLOOD_SCENE=scene,
               WBLOOD_LANGUAGE=language,WBLOOD_SIZE=size,WBLOOD_SNAPSHOT=str(path))
    if scene == 'offline':
        env.update(WBLOOD_SOCKET=str(app.home / 'absent'))
    if scene.startswith('storage'):
        # The storage pages measure the data folder, which the launcher always makes.
        Path(env['WBLOOD_DATA_HOME']).mkdir(mode=0o700, exist_ok=True)
    # A previous run's screenshot must never count as a successful render.
    t = time.time_ns()
    invoke(BUILD / 'WhatsBloodUI',env)
    assert path.stat().st_mtime_ns >= t, path
    digest = verify_png(path,size)
    print(path, flush=True)
    return digest


def gallery():
    folder = ART / 'designs'
    folder.mkdir(exist_ok=True,parents=True)
    hashes = set()
    for i in range(1,5):
        for theme in ('light','dark'):
            for scene in ('inbox','draft'):
                with isolated() as app:
                    hashes.add(snapshot(app,folder,i,theme,scene))
    assert len(hashes) == 16, 'two identical windows across four variants, themes and states'


def readme():
    folder = ART / 'readme'
    folder.mkdir(exist_ok=True, parents=True)
    hashes = set()
    for scene in ('draft', 'search', 'daysYear', 'reviewVoice', 'picture', 'appearance'):
        for theme in ('light', 'dark'):
            with isolated() as app:
                digest = snapshot(app, folder, 1, theme, scene, language='en')
            assert digest not in hashes, ('duplicate README screenshot', theme, scene)
            hashes.add(digest)


def scenes(variant):
    folder = ART / 'scenes'
    folder.mkdir(exist_ok=True,parents=True)
    for theme in ('light','dark'):
        hashes = {}
        for scene in SCENES:
            with isolated() as app:
                image = snapshot(app,folder,variant,theme,scene)
                assert image not in hashes, ('identical scenes', theme, hashes.get(image), scene)
                hashes[image] = scene
        with isolated() as app:
            for size in ('820x520','880x640','1440x900'):
                snapshot(app,folder,variant,theme,'inbox',size)
            snapshot(app,folder,variant,theme,'draft','820x520')


def bundle_executable():
    bundle = BUILD/'WhatsBlood.app'/'Contents'
    plist = plistlib.loads((bundle/'Info.plist').read_bytes())
    return bundle/'MacOS'/plist['CFBundleExecutable']


def check_entitlements():
    contents = BUILD / 'WhatsBlood.app' / 'Contents'
    info = plistlib.loads((contents/'Info.plist').read_bytes())
    assert info['CFBundleDisplayName'] == info['CFBundleName'] == 'WhatsBlood'
    assert info['CFBundleExecutable'] == 'WhatsBlood'
    assert info['NSMicrophoneUsageDescription']
    version = info['CFBundleShortVersionString']
    for package in ('cli', 'engine', 'desktop'):
        manifest = (ROOT / package / 'package.blood').read_text()
        assert f'version: "{version}"' in manifest, (package, version)
    assert (contents/'Resources/Contacts.png').read_bytes().startswith(PNG)
    for binary in ('MacOS/WhatsBlood','MacOS/WhatsBloodUI','Helpers/wblood','Helpers/wblood-engine','Helpers/wblood-supervisor'):
        info = subprocess.run(['/usr/bin/codesign','--display','--entitlements','-','--xml',
                               contents/binary], check=True, capture_output=True, timeout=10)
        actual = plistlib.loads(info.stdout) if info.stdout else {}
        expected = {'com.apple.security.device.audio-input': True} if binary.startswith('MacOS/') else {}
        assert actual == expected, (binary,actual)


def probe(executable,env,out):
    log = dict(env,WBLOOD_PROBE=str(out))
    if out.exists():
        raise FileExistsError(out)
    result = subprocess.run([executable], env=log, text=True, capture_output=True, timeout=100)
    if not out.is_file():
        raise AssertionError((str(executable), result.returncode, result.stderr[-400:]))
    data = json.loads(out.read_text())
    failed = [row for row in data['checks'] if not row['ok']]
    if result.returncode or not data.get('ok') or failed or not data['checks']:
        raise AssertionError((result.returncode, failed, result.stderr[-400:]))
    print(f'{out.name} passed {len(data["checks"])} interactions', flush=True)
    return data


def matrix():
    """Test both ends of the supported density range, with all Portuguese labels visible."""
    folder = ART/'matrix'
    folder.mkdir(exist_ok=True,parents=True)
    runs = []
    failures = []
    for variant in range(1,5):
        for theme in ('light','dark'):
            for size in ('820x520','1180x760'):
                name = f'{variant}-{theme}-{size}.json'
                with isolated() as app:
                    out = app.home / name
                    env = dict(app.env,WBLOOD_VARIANT=str(variant),WBLOOD_THEME=theme,
                               WBLOOD_LANGUAGE='pt',WBLOOD_SIZE=size)
                    try:
                        data = probe(BUILD/'WhatsBloodUI',env,out)
                        assert data['size'] == list(map(int,size.split('x'))), (name, data['size'])
                        assert data['variant'] == variant and data['theme'] == theme, (name, data['variant'], data['theme'])
                        assert app.sql('PRAGMA quick_check') == [('ok',)]
                        runs.append(dict(name=name, checks=len(data['checks'])))
                    except (AssertionError, subprocess.TimeoutExpired) as e:
                        failures.append((name,str(e)))
                        print('FAIL',name,str(e)[:600],flush=True)
                    finally:
                        if out.is_file():
                            (folder/name).write_bytes(out.read_bytes())
    report = dict(sha256=hashlib.sha256((BUILD/'WhatsBloodUI').read_bytes()).hexdigest(),
                  runs=runs, failures=failures)
    (folder/'results.json').write_text(json.dumps(report,indent=2)+'\n')
    assert not failures, failures
    print(f"{len(runs)} configurations passed {sum(r['checks'] for r in runs)} checks")


def check_test_isolation():
    # Even on the unpatched launcher this test can only touch our throwaway HOME.
    with isolated(launch=False) as app:
        dummy = app.home / 'Library/Application Support'
        dummy.mkdir(parents=True)
        out = app.home / 'unsafe.png'
        env = dict(app.env, HOME=str(app.home), WBLOOD_SNAPSHOT=str(out), WBLOOD_SCENE='draft')
        env.pop('WBLOOD_DATA_HOME')
        run = subprocess.run([bundle_executable()], env=env, text=True, capture_output=True, timeout=20)
        assert run.returncode == 64 and 'WBLOOD_DATA_HOME' in run.stderr, ('unsafe QA launch', run.returncode)
        assert not out.exists() and not (dummy/'WhatsBlood Offline').exists()
        assert not Path(app.socket).exists()


def verify(variant):
    ART.mkdir(exist_ok=True)
    check_test_isolation()
    check_entitlements()
    # First run the actual executable against our test daemon.
    with isolated() as app:
        out = app.home / 'probe.json'
        data = probe(BUILD/'WhatsBloodUI',dict(app.env,WBLOOD_VARIANT=str(variant)),out)
        (ART/'native.json').write_text(out.read_text())
        assert app.req('status')['seq'] > 0, 'UI probe never used engine'
        assert app.sql('PRAGMA quick_check') == [('ok',)]
    # Then cold-start the full app. No external service, template or loose asset.
    with isolated(launch=False) as app:
        exe = bundle_executable()
        env = dict(app.env,WBLOOD_VARIANT=str(variant),WBLOOD_THEME='dark',WBLOOD_LANGUAGE='pt')
        env.pop('WBLOOD_VOICE')
        cold = probe(exe,env,app.home/'probe-bundle.json')
        assert len(cold['checks']) == len(data['checks'])
        wait_until(lambda: all(not Path(app.socket+s).exists() for s in ('','.agent','.lock')),
                   fail='the bundled app left a socket open')
        png = app.home / 'second.png'
        invoke(exe, dict(env,WBLOOD_SNAPSHOT=str(png),WBLOOD_SCENE='inbox',WBLOOD_SIZE='1180x760'))
        verify_png(png,'1180x760')
        wait_until(lambda: all(not Path(app.socket+s).exists() for s in ('','.agent','.lock')),
                   fail='second launch left a socket open')
        print('Packaged native executable started its own engine, reopened and quit cleanly.')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('mode', choices=['gallery','scenes','verify','matrix','readme'])
    parser.add_argument('--variant', type=int, choices=range(1,5), default=1)
    args = parser.parse_args()
    if args.mode == 'gallery':
        gallery()
    elif args.mode == 'readme':
        readme()
    elif args.mode == 'matrix':
        matrix()
    elif args.mode == 'scenes':
        scenes(args.variant)
    else:
        verify(args.variant)
