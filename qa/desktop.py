"""Render real Blood scenes through the app and check the self-contained Mac bundle."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import contextlib
import hashlib
import itertools
import json
from pathlib import Path
import plistlib
import socket
import sqlite3
import struct
import subprocess
import time

from harness import BUILD, ART, ROOT, isolated, wait_until

SCENES = ('setup-welcome','setup-tour','setup-phone','setup-android','setup-loading','setup-failed','setup-live','setup-offline',
          'inbox','picker','unread','groups','group','history','search','voice','draft',
          'restricted','gap','offline','help','nav','row','settings','moreSettings',
          'settingsSearch','profile','privacy','appearance','contact','new','media',
          'chats','account','display','animations','language','helpPage','notificationsOff','banner','banners',
          'archiveAll','clearAll','deleteAll','sweepAgain',
          'chat','message','muteMenu','emoji','attach','mic','communities','notifications','calls',
          'picture','pictureZoom','groupPicture','myPicture','reviewVoice','holdVoice','noMic',
          'poll','event','eventDays','cards','pollCard','eventCard','eventCancel',
          'chatTheme','chatBubble','chatWall','chatThemeHere','days','daysYear','daysEmpty')
# setup-qr stays out, so no picture of a pairing page is ever kept.
SETUP_PAGES = ('setup-phone','setup-android','setup-loading','setup-failed','setup-live','setup-offline')
# These cover the landscape, so they have no shader clock to set.
SETUP_CHATS = ('setup-live','setup-offline')
PNG = b'\x89PNG\r\n\x1a\n'
SETUP_LOOP_MS = 24000
SETUP_STEP_MS = 100
# Two frames on each side of the wrap, then one a quarter of the way round.
SETUP_CLOCKS = (SETUP_LOOP_MS - 2*SETUP_STEP_MS, SETUP_LOOP_MS - SETUP_STEP_MS, 0, SETUP_STEP_MS, SETUP_LOOP_MS // 4)
# At 1180x760, 10-point cells as (left, right, top, bottom). They miss the bar, emblem, words, buttons and swatches.
SETUP_GRID = (118,76)
SETUP_REGIONS = {'left sky':(0,30,6,40), 'right sky':(88,118,6,40),
                 'left ground':(0,30,42,76), 'right ground':(88,118,42,76)}
# Lagoon, Dunes, Summit, Orbit and Blood. Only setup scenes take 5, so --variant stops at 4.
LANDSCAPES = range(1,6)
# Points right, points along the other axis, then milliseconds since the drag began. It moves for 320 ms.
SETUP_DRAGS = ('280,0,160','-280,0,160','0,180,160')
SETUP_SETTLED = '280,0,10000'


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


def snapshot(app, folder, variant, theme, scene, size='1180x760', language='pt', setup_ms=None, drag=None):
    # Timed, dragged and default-variant frames get their own names, so they never replace a regular scene.
    suffix = '' if setup_ms is None else f'-at{setup_ms}ms'
    if drag is not None:
        suffix += '-drag' + drag.replace(',','_')
    path = folder / f'{variant or "default"}-{theme}-{scene}-{size}{suffix}.png'
    env = dict(app.env,WBLOOD_THEME=theme,WBLOOD_SCENE=scene,
               WBLOOD_LANGUAGE=language,WBLOOD_SIZE=size,WBLOOD_SNAPSHOT=str(path))
    if variant is not None:
        env.update(WBLOOD_VARIANT=str(variant))
    if setup_ms is not None:
        env.update(WBLOOD_SETUP_MS=str(setup_ms))
    if drag is not None:
        env.update(WBLOOD_SETUP_DRAG=drag)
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
    for theme in ('light','dark'):
        for scene in ('setup-welcome','setup-phone','setup-live'):
            hashes.add(setup_page(folder,theme,scene,language='en'))
    assert len(hashes) == 22, 'two identical windows across four variants, themes, states and setup pages'


def readme():
    folder = ART / 'readme'
    folder.mkdir(exist_ok=True, parents=True)
    hashes = set()
    for scene in ('setup-welcome', 'draft', 'search', 'daysYear', 'reviewVoice', 'picture', 'appearance'):
        for theme in ('light', 'dark'):
            with isolated() as app:
                # A timed frame fails without the shader, so the still sky never stands in for it.
                digest = snapshot(app, folder, 1, theme, scene, language='en',
                                  setup_ms=0 if scene == 'setup-welcome' else None)
            assert digest not in hashes, ('duplicate README screenshot', theme, scene)
            hashes.add(digest)


def setup_snapshot(folder, variant, theme, scene='setup-welcome', **options):
    """Setup needs no engine. A socket that only listens shows the page never asked for the archive."""
    with isolated(launch=False) as app, socket.socket(socket.AF_UNIX) as archive:
        archive.bind(app.socket)
        archive.listen()
        archive.setblocking(False)
        digest = snapshot(app,folder,variant,theme,scene,**options)
        try:
            archive.accept()[0].close()
        except BlockingIOError:
            return digest
        raise AssertionError(('setup contacted the archive', variant, theme, scene))


def setup_page(folder, theme, scene, **options):
    """Lagoon behind one page, or made-up live chats. A timed frame fails without the shader, so the still sky never stands in."""
    return setup_snapshot(folder,1,theme,scene,setup_ms=None if scene in SETUP_CHATS else 0,**options)


def cells_tool(folder):
    tool = folder / 'cells'
    subprocess.run(['/usr/bin/clang','-fobjc-arc','-O2','-Wall','-Wextra','-Werror','-framework','AppKit',
                    ROOT/'qa/cells.m','-o',tool], check=True)
    return tool


def cells(tool, path):
    out = subprocess.check_output([tool,path,*map(str,SETUP_GRID)], text=True, timeout=60)
    grid = [tuple(map(float,line.split())) for line in out.splitlines()]
    assert len(grid) == SETUP_GRID[0]*SETUP_GRID[1], (path,len(grid))
    return grid


def region_deltas(a, b):
    """Mean change per region, from 0 to 255. Averaged cells hide the fixed grain and 8-bit rounding."""
    result = {}
    for name,(left,right,top,bottom) in SETUP_REGIONS.items():
        at = [y*SETUP_GRID[0]+x for y in range(top,bottom) for x in range(left,right)]
        result[name] = sum(max(abs(p-q) for p,q in zip(a[i],b[i])) for i in at) / len(at)
    return result


def check_loop(frames, label):
    """The step across the wrap may be no bigger than its neighbours, and the ground has to move."""
    before, last, first, after, quarter = (frames[ms] for ms in SETUP_CLOCKS)
    wrap, left, right = region_deltas(last,first), region_deltas(before,last), region_deltas(first,after)
    for name in SETUP_REGIONS:
        assert wrap[name] <= 1.25*max(left[name],right[name]) + 0.15, ('seam in the setup loop', label, name, wrap, left, right)
    moved = region_deltas(first,quarter)
    assert min(moved['left ground'],moved['right ground']) > 5, ('setup backdrop did not move', label, moved)


def check_distinct(starts, label):
    for (a,one),(b,two) in itertools.combinations(starts.items(),2):
        change = region_deltas(one,two)
        assert min(change.values()) > 12, ('two landscapes share a backdrop', label, a, b, change)


def setup_motion(folder, tool, pool, variant, theme):
    """Setting the clock also fails a run whose Metal shader did not register. Returns the file hash and cells at 0 ms."""
    digests = dict(zip(SETUP_CLOCKS, pool.map(lambda ms: setup_snapshot(folder,variant,theme,setup_ms=ms), SETUP_CLOCKS)))
    frames = {ms: cells(tool, folder/f'{variant}-{theme}-setup-welcome-1180x760-at{ms}ms.png') for ms in SETUP_CLOCKS}
    check_loop(frames, (variant,theme))
    return digests[0], frames[0]


def setup_drag(folder, pool, variant, theme, rest):
    """Moving the hidden window stirs the water, and long after it stops the resting frame is back."""
    drags = (*SETUP_DRAGS, SETUP_SETTLED)
    frames = dict(zip(drags, pool.map(lambda drag: setup_snapshot(folder,variant,theme,setup_ms=0,drag=drag), drags)))
    frames['at rest'] = rest
    settled = frames.pop(SETUP_SETTLED)
    assert len(set(frames.values())) == len(frames), ('a drag looks like another or like rest', variant, theme, frames)
    assert settled == rest, ('the water did not settle', variant, theme)


def tour_facts(seed=BUILD / 'seed.sqlite'):
    """The tour names these parts of the starter sample, so they have to be in it."""
    with contextlib.closing(sqlite3.connect(f'{seed.resolve().as_uri()}?mode=ro',uri=True)) as db:
        assert db.execute('SELECT count(*) FROM chats').fetchone()[0] == 64
        group = db.execute("SELECT id, kind FROM chats WHERE title='Lisbon weekend'").fetchall()
        assert len(group) == 1 and group[0][1] == 'group', group
        people = db.execute('SELECT count(DISTINCT sender) FROM messages WHERE chat=? AND mine=0',(group[0][0],)).fetchone()[0]
        assert people == 7, ('the tour says eight friends, you included', people)
        found = db.execute("SELECT c.title, m.kind FROM message_fts f JOIN messages m ON m.id=f.rowid JOIN chats c ON c.id=m.chat "
                           "WHERE message_fts MATCH '\"soft cheese\"'").fetchall()
        assert found == [('Marina Costa','voice')], found


def setup():
    """The welcome loop for every landscape, no variant, drags in Lagoon and Blood, then the other pages and the smallest window."""
    folder = ART / 'setup'
    folder.mkdir(exist_ok=True,parents=True)
    tour_facts()
    tool = cells_tool(folder)
    with ThreadPoolExecutor(4) as pool:
        for theme in ('light','dark'):
            starts = {variant: setup_motion(folder,tool,pool,variant,theme) for variant in LANDSCAPES}
            check_distinct({variant: grid for variant,(_,grid) in starts.items()}, theme)
            assert setup_snapshot(folder,None,theme,setup_ms=0) == starts[1][0], ('no variant does not open on Lagoon', theme)
            for variant in (1,5):
                setup_drag(folder,pool,variant,theme,starts[variant][0])
            # Evidence only. Nothing compares these.
            for scene in SETUP_PAGES:
                setup_page(folder,theme,scene)
            for scene, size, language in (('setup-tour','1180x760','en'),('setup-welcome','820x520','pt'),('setup-tour','820x520','pt')):
                setup_page(folder,theme,scene,size=size,language=language)


def setup_smoke():
    """Two timed frames for CI, one of water and one of ridges. Each fails without the Metal shader."""
    folder = ART / 'setup-smoke'
    folder.mkdir(exist_ok=True,parents=True)
    tool = cells_tool(folder)
    starts = {}
    for variant in (1,2):
        setup_snapshot(folder,variant,'light',setup_ms=0)
        starts[variant] = cells(tool, folder/f'{variant}-light-setup-welcome-1180x760-at0ms.png')
    check_distinct(starts, 'light')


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
    for binary in ('MacOS/WhatsBlood','MacOS/WhatsBloodUI','Helpers/wblood','Helpers/wblood-engine','Helpers/wblood-supervisor',
                   'Helpers/wblood-connector','Helpers/wblood-wacli'):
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
    parser.add_argument('mode', choices=['gallery','scenes','setup','setup-smoke','verify','matrix','readme'])
    parser.add_argument('--variant', type=int, choices=range(1,5), default=1)
    args = parser.parse_args()
    if args.mode == 'gallery':
        gallery()
    elif args.mode == 'readme':
        readme()
    elif args.mode == 'setup':
        setup()
    elif args.mode == 'setup-smoke':
        setup_smoke()
    elif args.mode == 'matrix':
        matrix()
    elif args.mode == 'scenes':
        scenes(args.variant)
    else:
        verify(args.variant)
