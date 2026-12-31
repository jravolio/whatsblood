"""Builds and runs a throwaway WhatsBlood.app made of mock programs. Opens no window and never touches
build/ or the real data folder. Run it with packaging/tests/run.sh."""
import gzip
import hashlib
import json
import os
from pathlib import Path
import plistlib
import shutil
import signal
import socket
import sqlite3
import stat
import struct
import subprocess
import tempfile
import time
import unittest
import wave

PACKAGING = Path(__file__).resolve().parents[1]
BUSY, FAILED, NO_ENGINE, USAGE = 75, 70, 69, 64
HOLDER = BASE = None  # A fixture root with build inputs and a finished bundle. Tests copy it or use it read-only.


def run(*args, **kw):
    return subprocess.run([str(a) for a in args], text=True, capture_output=True, timeout=60, **kw)


def until(check, timeout=8.0, what='condition'):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = check()
        if value:
            return value
        time.sleep(0.01)
    raise AssertionError('timed out waiting for ' + what)


def alive(pid):
    out = run('/bin/ps', '-o', 'stat=', '-p', pid).stdout.strip()
    return bool(out) and not out.startswith('Z')


def make_seed(path, marker='seed'):
    with sqlite3.connect(path) as db:
        db.executescript('''
            CREATE TABLE chats(id INTEGER PRIMARY KEY, title TEXT);
            CREATE TABLE messages(id INTEGER PRIMARY KEY, body TEXT);
            CREATE VIRTUAL TABLE message_fts USING fts5(body);
            CREATE TABLE drafts(id INTEGER PRIMARY KEY AUTOINCREMENT, body TEXT);
            CREATE TABLE events(seq INTEGER PRIMARY KEY AUTOINCREMENT, kind TEXT);''')
        db.execute('''WITH RECURSIVE n(i) AS (SELECT 1 UNION ALL SELECT i + 1 FROM n WHERE i < 100000)
                      INSERT INTO messages SELECT i, ? FROM n''', (marker,))
    db.close()


def bodies(path):
    db = sqlite3.connect(str(path))
    try:
        return [r[0] for r in db.execute('SELECT DISTINCT body FROM messages ORDER BY id')]
    finally:
        db.close()


def move_defaults(root):
    """Points the fixture's own copy of the launcher at a default socket and a system-reported home beside
    the fixture, so that no test looks at a running WhatsBlood or the real home. The real launcher has no
    setting for either."""
    launcher, folder = root / 'packaging/src/launcher.c', root.parent / 'default'
    source, usual = launcher.read_text(), '"/tmp/wblood-demo-%u/ipc", getuid()'
    assert source.count('/tmp/wblood-demo-') == source.count(usual) == 1, 'the default socket is named in one place'
    source = source.replace(usual, '"%s", ' + json.dumps(str(folder / 'ipc')))
    account = 'getpwuid(getuid())'
    assert source.count('getpw') == source.count(account) == 2, 'home_folder() and account_home() ask for the home'
    home = '(&(struct passwd){.pw_dir = %s})' % json.dumps(str(root.parent / 'home'))
    launcher.write_text(source.replace(account, home))


def make_root(path):
    root = Path(path)
    build = root / 'build'
    build.mkdir(parents=True)
    shutil.copytree(PACKAGING, root / 'packaging')
    move_defaults(root)
    shutil.copyfile(PACKAGING.parent / 'LICENSE', root / 'LICENSE')
    notices = root / '.tools/blood/toolchains/v0.0.25'
    notices.mkdir(parents=True)
    for name in ('LICENSE', 'THIRD-PARTY-NOTICES.md', 'UNICODE-LICENSE.txt'):
        (notices / name).write_text('mock ' + name)
    for source, target in (('mock_ui', 'WhatsBloodUI'), ('mock_engine', 'wblood-engine'), ('mock_cli', 'wblood'),
                           ('mock_connector', 'wblood-connector'), ('mock_connector', 'wblood-wacli')):
        done = run('/usr/bin/clang', '-Wall', '-Wextra', '-Werror', '-mmacosx-version-min=15.0',
                   PACKAGING / 'tests' / (source + '.c'), '-framework', 'CoreFoundation', '-o', build / target)
        assert done.returncode == 0, done.stderr
    (build / 'connector-NOTICES.txt').write_text('mock connector notices')
    (build / 'connector-source.tar.gz').write_bytes(gzip.compress(b'mock connector source'))
    make_seed(build / 'seed.sqlite')
    with wave.open(str(build / 'voice.wav'), 'wb') as voice:
        voice.setparams((1, 2, 8000, 0, 'NONE', ''))
        voice.writeframes(b'\0\0' * 800)
    (root / 'fixtures').mkdir()
    pinned = hashlib.sha256((build / 'voice.wav').read_bytes()).hexdigest()
    (root / 'fixtures/seed.py').write_text('VOICE_SHA256 = "%s"\n' % pinned)
    return root


def bundle(root):
    return run(root / 'packaging/bundle.sh', cwd=root)


def setUpModule():
    global HOLDER, BASE
    # run.sh starts this in the background, where shells ignore SIGINT, and children inherit that.
    signal.signal(signal.SIGINT, signal.default_int_handler)
    HOLDER = tempfile.mkdtemp(prefix='wblood-pkg-', dir='/private/tmp')
    try:
        BASE = make_root(Path(HOLDER) / 'base')
        done = bundle(BASE)
        assert done.returncode == 0, done.stdout + done.stderr
    except BaseException:
        shutil.rmtree(HOLDER)
        raise


def tearDownModule():
    shutil.rmtree(HOLDER)


class Case(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix='wblood-t-', dir='/private/tmp'))
        self.data = self.tmp / 'data'
        self.sock = self.tmp / 's' / 'ipc'
        self.agent = Path(str(self.sock) + '.agent')
        self.lock = Path(str(self.sock) + '.lock')
        self.app = BASE / 'build/WhatsBlood.app'
        self.started = []
        self.count = 0

    def tearDown(self):
        for p in self.started:
            if p.poll() is None:
                p.kill()
            p.communicate()
        # Everything a launch creates names this test's folder in its arguments.
        left = run('/usr/bin/pgrep', '-f', self.tmp).stdout.split()
        end = time.monotonic() + 8
        while left and time.monotonic() < end:
            time.sleep(0.02)
            left = run('/usr/bin/pgrep', '-f', self.tmp).stdout.split()
        for pid in left:
            os.kill(int(pid), signal.SIGKILL)
        shutil.rmtree(self.tmp)
        self.assertEqual(left, [], 'processes were left running')

    # Launching
    def env(self, **extra):
        env = {k: v for k, v in os.environ.items() if not k.startswith('WBLOOD_')}
        self.count += 1
        env.update(WBLOOD_DATA_HOME=str(self.data), WBLOOD_SOCKET=str(self.sock),
                   WBLOOD_MOCK_REPORT=str(self.tmp / ('probe%d' % self.count)))
        env.update(extra)
        return {k: v for k, v in env.items() if v is not None}

    def start(self, *args, **extra):
        env = self.env(**extra)
        p = subprocess.Popen([str(self.app / 'Contents/MacOS/WhatsBlood'), *args], env=env, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        p.probe = Path(env['WBLOOD_MOCK_REPORT'])
        self.started.append(p)
        return p

    def open(self, **extra):
        p = self.start(**extra)
        until(lambda: p.probe.exists() or p.poll() is not None, what='the UI')
        self.assertTrue(p.probe.exists(), p.poll() is not None and p.stderr.read())
        p.report = json.loads(p.probe.read_text())
        return p

    def refuse(self, code, text, *args, **extra):
        p = self.start(*args, **extra)
        out, err = p.communicate(timeout=30)
        self.assertEqual(p.returncode, code, err)
        self.assertIn(text, err)
        self.assertFalse(p.probe.exists(), 'the UI must not start')
        return err

    def headless(self):
        p = self.start('--headless')
        line = p.stdout.readline()
        self.assertEqual(line, 'ready %s\n' % self.sock, p.poll() is not None and p.stderr.read())
        return p

    def ask(self, path=None):
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(3)
            s.connect(str(path or self.sock))
            s.sendall(b'{"op":"status"}\n')
            return json.loads(s.makefile().readline())

    def engine(self):
        return self.ask()['pid']

    def supervisor(self):
        return int(run('/usr/bin/pgrep', '-f', 'wblood-supervisor .*%s' % self.data).stdout.split()[0])

    def events(self):
        path = self.data / 'engine-events'
        return path.read_text().split('\n')[:-1] if path.exists() else []

    def mode(self, name):
        self.data.mkdir(mode=0o700, exist_ok=True)
        (self.data / 'mock-engine').write_text(name)

    def quit(self, p, sig=signal.SIGTERM):
        p.send_signal(sig)
        p.communicate(timeout=20)
        self.closed()

    def closed(self, timeout=8.0):
        until(lambda: not self.sock.exists() and not self.agent.exists() and not self.lock.exists(), timeout, 'cleanup')
        until(lambda: not run('/usr/bin/pgrep', '-f', self.data).stdout.strip(), timeout, 'engine exit')


class Bundle(Case):
    def fixture(self):
        root = self.tmp / 'root'
        shutil.copytree(BASE, root, symlinks=True)
        return root

    def rejected(self, root, text):
        before = (root / 'build/WhatsBlood.app/Contents/CodeDirectory-marker')
        before.parent.mkdir(parents=True, exist_ok=True)
        before.write_text('previous build')
        done = bundle(root)
        self.assertNotEqual(done.returncode, 0)
        self.assertIn(text, done.stderr)
        self.assertEqual(before.read_text(), 'previous build')
        self.assertEqual(list((root / 'build').glob('.bundle.*')), [])

    def test_contents_and_signatures(self):
        contents = self.app / 'Contents'
        files = sorted(str(p.relative_to(contents)) for p in contents.rglob('*') if p.is_file())
        self.assertEqual(files, sorted([
            'Info.plist', 'PkgInfo', 'MacOS/WhatsBlood', 'MacOS/WhatsBloodUI', 'Helpers/wblood', 'Helpers/wblood-engine', 'Helpers/wblood-supervisor',
            'Helpers/wblood-connector', 'Helpers/wblood-wacli', 'Resources/Notices/connector-NOTICES.txt',
            'Resources/Notices/connector-source.tar.gz',
            'Resources/WhatsBlood.icns', 'Resources/WhatsBloodDark.icns', 'Resources/Assets.car', 'Resources/Contacts.png',
            'Resources/seed.sqlite', 'Resources/voice.wav', 'Resources/Notices/LICENSE',
            'Resources/Notices/THIRD-PARTY-NOTICES.md', 'Resources/Notices/UNICODE-LICENSE.txt',
            'Resources/Notices/WhatsBlood-LICENSE.txt', '_CodeSignature/CodeResources']))
        self.assertEqual((contents / 'Resources/Notices/WhatsBlood-LICENSE.txt').read_bytes(),
                         (PACKAGING.parent / 'LICENSE').read_bytes())
        self.assertEqual(run('/usr/bin/codesign', '--verify', '--strict', '--deep', self.app).returncode, 0)
        identifiers = {}
        for name in ('MacOS/WhatsBlood', 'MacOS/WhatsBloodUI', 'Helpers/wblood', 'Helpers/wblood-engine', 'Helpers/wblood-supervisor',
                     'Helpers/wblood-connector', 'Helpers/wblood-wacli'):
            info = run('/usr/bin/codesign', '-dv', contents / name).stderr
            self.assertIn('Signature=adhoc', info)
            self.assertRegex(info, r'flags=0x\w+\(adhoc,runtime\)')
            identifiers[name] = info.split('Identifier=')[1].split('\n')[0]
            linked = run('/usr/bin/otool', '-L', contents / name).stdout.split('\n')[1:]
            for line in filter(None, linked):
                self.assertRegex(line.strip(), r'^(/usr/lib/|/System/Library/)')
                if name == 'Helpers/wblood-engine':
                    self.assertNotIn('/libsqlite3', line, 'macOS 15 SQLite rejects the search triggers')
        self.assertEqual(identifiers['MacOS/WhatsBloodUI'], identifiers['MacOS/WhatsBlood'])
        self.assertEqual(len(set(identifiers.values())), 6)

    def test_jade_appearances(self):
        contents = self.app / 'Contents'
        info = plistlib.loads((contents / 'Info.plist').read_bytes())
        self.assertEqual(info['CFBundleIconName'], 'WhatsBlood')
        self.assertEqual(info['CFBundleIconFile'], 'WhatsBlood')
        resources = contents / 'Resources'
        self.assertEqual((resources / 'Assets.car').read_bytes(), (PACKAGING / 'icon/Assets.car').read_bytes())
        self.assertNotEqual((resources / 'WhatsBlood.icns').read_bytes(), (resources / 'WhatsBloodDark.icns').read_bytes())
        for name in ('WhatsBlood', 'WhatsBloodDark'):
            folder = self.tmp / (name + '.iconset')
            result = run('/usr/bin/iconutil', '-c', 'iconset', resources / (name + '.icns'), '-o', folder)
            self.assertEqual(result.returncode, 0, result.stderr)
            for pt in (16, 32, 128, 256, 512):
                for suffix, scale in (('', 1), ('@2x', 2)):
                    png = (folder / f'icon_{pt}x{pt}{suffix}.png').read_bytes()
                    self.assertEqual(png[:8], b'\x89PNG\r\n\x1a\n')
                    self.assertEqual(struct.unpack('>II', png[16:24]), (pt * scale, pt * scale))

    def test_rebuild_replaces_only_our_bundle(self):
        root = self.fixture()
        self.assertEqual(bundle(root).returncode, 0)
        info = root / 'build/WhatsBlood.app/Contents/Info.plist'
        ours = plistlib.loads(info.read_bytes())
        info.write_bytes(plistlib.dumps(dict(ours, CFBundleIdentifier='local.renamed.offline')))
        self.assertEqual(bundle(root).returncode, 0, 'an earlier build under another identifier')
        self.assertEqual(plistlib.loads(info.read_bytes()), ours)
        shutil.rmtree(root / 'build/WhatsBlood.app')
        (root / 'build/WhatsBlood.app').mkdir()
        self.rejected(root, 'was not made by this script')

    def test_commands_never_start_another_version(self):
        shutil.copy2(PACKAGING.parent / 'wblood', self.tmp / 'wblood')
        shutil.copytree(PACKAGING.parent / 'scripts', self.tmp / 'scripts')
        app = self.tmp / 'build/WhatsBlood.app/Contents/MacOS'
        app.mkdir(parents=True)
        (app / 'WhatsBlood').write_text('#!/bin/sh\ntouch "$(dirname "$0")/started"\n')
        (app / 'WhatsBlood').chmod(0o755)
        for command in (('wblood', '--once', 'status'), ('scripts/headless',), ('scripts/window',), ('scripts/window', '2')):
            with self.subTest(command=command):
                done = run(self.tmp / command[0], *command[1:])
                self.assertFalse((app / 'started').exists())
                self.assertEqual(done.returncode, 3)
                self.assertIn('./scripts/local bundle', done.stderr)

    def test_rejects_missing_and_linked_inputs(self):
        root = self.fixture()
        (root / 'build/wblood-engine').unlink()
        self.rejected(root, 'missing build/wblood-engine')
        (root / 'build/wblood-engine').symlink_to(root / 'build/wblood')
        self.rejected(root, 'missing build/wblood-engine')

    def test_rejects_any_other_recording(self):
        root = self.fixture()
        staged = root / 'build/voice.wav'
        pinned = staged.read_bytes()
        staged.write_bytes(pinned[:-1] + b'\1')
        os.utime(staged, (4000000000, 4000000000))
        self.rejected(root, 'not the recording pinned in fixtures/seed.py')
        staged.write_bytes(pinned)
        (root / 'fixtures/seed.py').unlink()
        self.rejected(root, 'not the recording pinned in fixtures/seed.py')

    def test_rejects_incomplete_connectors(self):
        root = self.fixture()
        notices, worker = root / 'build/connector-NOTICES.txt', root / 'build/wblood-connector'
        notices.write_text('')
        self.rejected(root, 'connector-NOTICES.txt is empty')
        notices.unlink()
        self.rejected(root, 'missing build/connector-NOTICES.txt')
        notices.write_text('mock')
        source = root / 'build/connector-source.tar.gz'
        whole = source.read_bytes()
        source.write_bytes(whole[:-4])
        self.rejected(root, 'connector-source.tar.gz is damaged')
        source.unlink()
        self.rejected(root, 'missing build/connector-source.tar.gz')
        source.write_bytes(whole)
        worker.write_text('not a program')
        self.rejected(root, 'wblood-connector is not an arm64 executable')
        worker.unlink()
        worker.symlink_to(root / 'build/wblood-wacli')
        self.rejected(root, 'missing build/wblood-connector')

    def test_rejects_unsafe_seeds(self):
        root = self.fixture()
        seed = root / 'build/seed.sqlite'
        wal = root / 'build/seed.sqlite-wal'
        wal.write_text('')
        self.rejected(root, 'not closed cleanly')
        wal.unlink()
        with sqlite3.connect(str(seed)) as db:
            db.execute("INSERT INTO events(kind) VALUES ('draft')")
        db.close()
        self.rejected(root, 'has been used')
        for change, message in (('DELETE FROM events', None), ('DELETE FROM messages WHERE id = 7', '100000 messages'),
                                ('CREATE TABLE wblood_archive(id INTEGER)', 'opened by an engine'),
                                ('ALTER TABLE wblood_archive RENAME TO other_composers', 'opened by an engine')):
            with sqlite3.connect(str(seed)) as db:
                db.execute(change)
            db.close()
            if message:
                self.rejected(root, message)
        seed.write_bytes(b'not a database')
        self.rejected(root, 'integrity')

    def test_rejects_outside_libraries(self):
        root = self.fixture()
        library = root / 'libmock.dylib'
        source = root / 'x.c'
        source.write_text('int x(void){return 0;}')
        self.assertEqual(run('/usr/bin/clang', '-dynamiclib', source, '-install_name', library, '-o', library).returncode, 0)
        source.write_text('int x(void); int main(void){return x();}')
        self.assertEqual(run('/usr/bin/clang', '-mmacosx-version-min=15.0', source, library, '-o',
                             root / 'build/wblood').returncode, 0)
        self.rejected(root, 'depends on files outside macOS')

    def test_signing_failure_stops_the_build(self):
        root = self.fixture()
        with (root / 'build/WhatsBloodUI').open('ab') as f:
            f.write(b'trailing data that codesign refuses')
        self.rejected(root, 'signing failed')

    def test_rejects_missing_app_license(self):
        root = self.fixture()
        (root / 'LICENSE').unlink()
        self.rejected(root, 'missing WhatsBlood license')

    def test_rejects_missing_notices(self):
        root = self.fixture()
        (root / '.tools/blood/toolchains/v0.0.25/LICENSE').unlink()
        self.rejected(root, 'missing Blood notice')

    def test_refuses_to_replace_a_running_app(self):
        root = self.fixture()
        self.app = root / 'build/WhatsBlood.app'
        p = self.open()
        done = bundle(root)
        self.assertIn('quit WhatsBlood', done.stderr)
        self.quit(p)
        self.assertEqual(bundle(root).returncode, 0)


class Launch(Case):
    def test_first_launch(self):
        p = self.open(WBLOOD_VARIANT='3', WBLOOD_THEME='dark', WBLOOD_VOICE='/wrong.wav')
        r = p.report
        self.assertEqual(r['pid'], p.pid, 'exec must keep the pid')
        self.assertEqual(r['bundle'], 'local.whatsblood.offline')
        self.assertEqual(r['socket'], str(self.sock))
        self.assertEqual(r['voice'], str(self.app / 'Contents/Resources/voice.wav'))
        self.assertEqual((r['variant'], r['theme'], r['fds'], r['umask']), ('3', 'dark', 0, 0o022))
        self.assertTrue(r['offline'])
        self.assertIsNone(r['connector'], 'a launch with its own archive gets no connector')
        self.assertRegex(self.events()[0], r'^start \d+ offline=1 wblood_env=0 fds=2$')
        self.assertTrue(self.ask(self.agent)['agent'])
        self.assertEqual(run('/bin/ps', '-o', 'ppid=', '-p', self.supervisor()).stdout.strip(), '1')
        for path, mode in ((self.data, 0o700), (self.sock.parent, 0o700), (self.data / 'whatsblood.sqlite', 0o600),
                           (self.data / 'whatsblood-engine.log', 0o600), (self.data / 'whatsblood.lock', 0o600)):
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), mode, path)
        self.assertEqual((self.data / 'whatsblood.sqlite').read_bytes(), (BASE / 'build/seed.sqlite').read_bytes())
        self.assertEqual(list(self.data.glob('.*')), [])
        self.quit(p)
        self.assertRegex(self.events()[-1], r'^stop ')

    def test_ui_exit_code_reaches_the_caller(self):
        for code in (0, 1, 3):
            p = self.start(WBLOOD_MOCK_EXIT=str(code))
            p.communicate(timeout=20)
            self.assertEqual(p.returncode, code)
        self.closed()
        kinds = [e.split()[0] for e in self.events()]
        self.assertEqual(kinds, ['start', 'stop'] * 3, 'engines must never overlap')

    def test_arguments_reach_the_ui(self):
        p = self.start('one', 'two words')
        until(p.probe.exists)
        r = json.loads(p.probe.read_text())
        self.assertEqual((r['argc'], r['last']), (3, 'two words'))
        self.quit(p)

    def test_archive_survives_relaunch(self):
        self.quit(self.open())
        with sqlite3.connect(str(self.data / 'whatsblood.sqlite')) as db:
            db.execute("INSERT INTO messages(body) VALUES ('mine')")
        db.close()
        before = (self.data / 'whatsblood.sqlite').stat().st_ino
        self.quit(self.open())
        self.assertEqual(bodies(self.data / 'whatsblood.sqlite'), ['seed', 'mine'])
        self.assertEqual((self.data / 'whatsblood.sqlite').stat().st_ino, before)

    def test_unfinished_copy_is_left_alone(self):
        self.data.mkdir(mode=0o700)
        (self.data / '.whatsblood.sqlite.partial').write_text('half')
        self.quit(self.open())
        self.assertEqual(bodies(self.data / 'whatsblood.sqlite'), ['seed'])
        self.assertEqual((self.data / '.whatsblood.sqlite.partial').read_text(), 'half')

    def test_probe_needs_its_own_archive_and_socket(self):
        test = dict(HOME=str(self.tmp), WBLOOD_PROBE=str(self.tmp/'probe.json'))
        self.refuse(USAGE, 'WBLOOD_DATA_HOME', WBLOOD_DATA_HOME=None, **test)
        self.refuse(USAGE, 'WBLOOD_SOCKET', '--attach', WBLOOD_SOCKET=None, **test)
        default = self.tmp/'Library/Application Support/WhatsBlood Offline'
        self.refuse(USAGE, 'WBLOOD_DATA_HOME', WBLOOD_DATA_HOME=str(default), **test)
        self.assertFalse(default.exists())
        self.assertFalse(self.data.exists())

    def test_default_archive_with_private_socket(self):
        # Also test the default data location when a live app owns the default socket.
        (self.tmp / 'Library/Application Support').mkdir(parents=True)
        self.data = self.tmp / 'Library/Application Support/WhatsBlood Offline'
        p = self.open(HOME=str(self.tmp), WBLOOD_DATA_HOME=None)
        self.assertEqual(p.report['socket'], str(self.sock))
        self.assertEqual(stat.S_IMODE(self.data.stat().st_mode), 0o700)
        self.assertEqual(bodies(self.data / 'whatsblood.sqlite'), ['seed'])
        self.quit(p)

    def use_default_locations(self, home=None):
        folder = Path(HOLDER) / 'default'
        self.home = home or self.tmp
        (self.home / 'Library/Application Support').mkdir(parents=True)
        self.data = self.home / 'Library/Application Support/WhatsBlood Offline'
        self.sock = folder / 'ipc'
        self.agent, self.lock = folder / 'ipc.agent', folder / 'ipc.lock'
        return folder

    def test_default_locations(self):
        folder = self.use_default_locations()
        p = self.open(HOME=str(self.tmp), WBLOOD_DATA_HOME=None, WBLOOD_SOCKET=None)
        self.assertEqual(p.report['socket'], str(folder / 'ipc'))
        self.assertEqual(stat.S_IMODE(folder.stat().st_mode), 0o700)
        self.assertEqual(bodies(self.data / 'whatsblood.sqlite'), ['seed'])
        self.quit(p)

    def own_home(self):
        """The home that the fixture's launcher takes for the user's own. See move_defaults()."""
        home = Path(HOLDER) / 'home'
        self.addCleanup(shutil.rmtree, home, ignore_errors=True)
        return home

    def connectors(self):
        return run('/usr/bin/pgrep', '-f', self.tmp / 'WhatsBlood.app/Contents/Helpers/wblood-connector').stdout.split()

    def ordinary(self, *args, **extra):
        """A launch with no settings at all, the way Finder starts it, but with this test's HOME."""
        report = Path(str(self.sock) + '.report')
        report.unlink(missing_ok=True)
        env = {k: v for k, v in os.environ.items() if not k.startswith('WBLOOD_')}
        env = {k: v for k, v in {**env, 'HOME': str(self.home), **extra}.items() if v is not None}
        p = subprocess.Popen([str(self.app / 'Contents/MacOS/WhatsBlood'), *args], env=env, text=True,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        p.probe = report
        self.started.append(p)
        return p

    def ordinary_window(self, *args, **extra):
        p = self.ordinary(*args, **extra)
        until(lambda: p.probe.exists() or p.poll() is not None, what='the UI')
        self.assertTrue(p.probe.exists(), p.poll() is not None and p.stderr.read())
        return p, json.loads(p.probe.read_text())

    def test_connector_belongs_to_one_ordinary_window(self):
        self.use_default_locations(self.own_home())
        self.app = self.tmp / 'WhatsBlood.app'
        shutil.copytree(BASE / 'build/WhatsBlood.app', self.app)
        for sig in (signal.SIGTERM, signal.SIGKILL):
            p, report = self.ordinary_window(WBLOOD_UI_LINK='5:1', SECRET='leak')
            worker = report['connector']
            self.assertEqual((report['pid'], report['fds'], report['offline']), (p.pid, 1, True))
            self.assertEqual((worker['fds'], worker['blocked'], worker['ignored'], worker['umask']), (0, 0, 0, 0o077))
            self.assertEqual((worker['parent'], worker['leader'], worker['quiet'], worker['cwd']), (1, True, True, '/'))
            self.assertFalse(worker['offline'], 'only the connector keeps network access')
            self.assertEqual({e.split('=')[0] for e in worker['env'].split('|')} - {'__CF_USER_TEXT_ENCODING'},
                             {'HOME', 'TMPDIR', 'PATH', 'LANG'})
            self.assertIn('HOME=%s|' % self.home, worker['env'])
            self.assertRegex(self.events()[-1], r'offline=1 wblood_env=0 fds=2$')
            self.assertEqual(self.connectors(), [str(worker['pid'])])
            # A refused launch leaves no worker, and an attached window or a command never gets one.
            refused = self.ordinary()
            self.assertIn('already running', refused.communicate(timeout=30)[1])
            attached, view = self.ordinary_window('--attach')
            self.assertEqual((view['connector'], view['fds']), (None, 0))
            attached.terminate()
            attached.communicate()
            command = self.ordinary('--once', 'status')
            self.assertEqual(json.loads(command.communicate(timeout=15)[0].split('\n')[1])['fds'], 0)
            until(lambda: self.connectors() == [str(worker['pid'])], what='one connector')
            self.quit(p, sig)
            until(lambda: not self.connectors(), what='the connector to stop')
        for args, extra in ((('--headless',), {}), (('argument',), {}), ((), {'WBLOOD_OPEN_CHAT': '3'})):
            if args == ('--headless',):
                p = self.ordinary(*args)
                self.assertTrue(p.stdout.readline().startswith('ready '))
            else:
                p, report = self.ordinary_window(*args, **extra)
                self.assertEqual((report['connector'], report['fds']), (None, 0))
            self.assertEqual(self.connectors(), [])
            self.quit(p)

    def test_connector_needs_the_users_own_home(self):
        """The samples follow HOME anywhere. An account is only ever looked for in the user's own home."""
        own = self.own_home()
        self.app = self.tmp / 'WhatsBlood.app'
        shutil.copytree(BASE / 'build/WhatsBlood.app', self.app)
        (self.tmp / 'link').symlink_to(own)
        self.use_default_locations(own)
        for given, wanted in ((None, True), (str(own), True), ('', False), (str(self.tmp / 'link'), False)):
            with self.subTest(HOME=given):
                p, report = self.ordinary_window(HOME=given)
                worker = report['connector']
                self.assertEqual((worker is not None, report['fds'], len(self.connectors())), (wanted, wanted, wanted))
                if wanted:
                    self.assertIn('HOME=%s|' % own, worker['env'])
                self.assertEqual(bodies(self.data / 'whatsblood.sqlite'), ['seed'])
                self.quit(p)
                until(lambda: not self.connectors(), what='the connector to stop')
        self.use_default_locations(self.tmp)
        p, report = self.ordinary_window()
        self.assertEqual((report['connector'], report['fds'], self.connectors()), (None, 0, []))
        self.assertEqual(bodies(self.data / 'whatsblood.sqlite'), ['seed'], 'the samples still follow HOME')
        self.quit(p)

    def test_window_opens_without_its_connector(self):
        self.use_default_locations(self.own_home())
        self.app = self.tmp / 'WhatsBlood.app'
        shutil.copytree(BASE / 'build/WhatsBlood.app', self.app)
        (self.app / 'Contents/Helpers/wblood-connector').unlink()
        p, report = self.ordinary_window()
        self.assertEqual((report['connector'], report['fds'], report['offline']), (None, 0, True))
        self.quit(p)


class Supervision(Case):
    def test_ui_crash_stops_the_engine(self):
        p = self.open()
        self.quit(p, signal.SIGKILL)

    def test_leftover_sockets_are_removed(self):
        self.mode('leavesockets')
        self.quit(self.open())

    def test_stubborn_engine_is_killed(self):
        self.mode('stubborn')
        p = self.open()
        p.terminate()
        p.communicate()
        self.closed(timeout=12)
        self.assertIn('ignored TERM', (self.data / 'whatsblood-engine.log').read_text())

    def test_engine_restarts_then_gives_up(self):
        p = self.open()
        seen = {self.engine()}
        def replacement():
            try:
                pid = self.ask(self.agent)['pid']
                return pid not in seen and pid
            except (OSError, ValueError):
                return False
        for _ in range(3):
            os.kill(self.engine(), signal.SIGKILL)
            seen.add(until(replacement, what='a restarted engine'))
        os.kill(self.engine(), signal.SIGKILL)
        self.closed()
        self.assertIsNone(p.poll(), 'the UI stays open and shows its offline state')
        self.assertIn('giving up', (self.data / 'whatsblood-engine.log').read_text())

    def test_failed_start_reports_and_cleans_up(self):
        self.mode('exit3')
        self.refuse(FAILED, 'The engine stopped with code 3')
        self.closed()
        self.assertIn('mock failure', (self.data / 'whatsblood-engine.log').read_text())

    def test_exit_before_agent_socket_cleans_up_first_endpoint(self):
        self.mode('exitbound')
        self.refuse(FAILED, 'The engine stopped with code 3')
        self.closed()

    def test_supervisor_stops_on_request(self):
        p = self.open()
        os.kill(self.supervisor(), signal.SIGTERM)
        self.closed()
        self.assertIsNone(p.poll())

    def test_supervisor_refuses_to_run_alone(self):
        tool = self.app / 'Contents/Helpers/wblood-supervisor'
        done = run(tool, self.app / 'Contents/Helpers/wblood-engine', self.data / 'x', self.sock, os.getpid())
        self.assertEqual(done.returncode, USAGE)

    def test_incomplete_bundle(self):
        self.app = self.tmp / 'WhatsBlood.app'
        shutil.copytree(BASE / 'build/WhatsBlood.app', self.app)
        (self.app / 'Contents/MacOS/WhatsBloodUI').unlink()
        self.refuse(FAILED, 'MacOS/WhatsBloodUI is missing')
        self.assertFalse(self.data.exists())


class StartupLimit(Case):
    def test_engine_without_agent_port_is_refused(self):
        self.mode('noagent')
        self.refuse(FAILED, 'did not answer in time')
        self.closed()


class SingleOwner(Case):
    def test_second_launch_is_refused(self):
        p = self.open()
        engine = self.engine()
        self.refuse(BUSY, 'already running')
        self.refuse(BUSY, 'already running', WBLOOD_SOCKET=str(self.tmp / 'other' / 'ipc'))
        self.refuse(BUSY, 'already running', WBLOOD_DATA_HOME=str(self.tmp / 'other-data'))
        self.assertEqual(self.engine(), engine)
        self.quit(p)

    def test_simultaneous_launches_have_one_winner(self):
        group = [self.start() for _ in range(8)]
        until(lambda: sum(p.poll() is None for p in group) == 1, 20, 'one winner')
        for p in group:
            if p.poll() is not None:
                self.assertEqual(p.returncode, BUSY, p.stderr.read())
        winner = next(p for p in group if p.poll() is None)
        until(winner.probe.exists)
        self.assertEqual(sum(p.probe.exists() for p in group), 1)
        self.assertEqual(len([e for e in self.events() if e.startswith('start')]), 1)
        self.quit(winner)

    def test_relaunch_waits_for_the_previous_engine(self):
        self.mode('slowstop')
        p = self.open()
        p.terminate()
        p.communicate()
        self.quit(self.open())
        self.assertEqual([e.split()[0] for e in self.events()], ['start', 'stop'] * 2)

    def test_orphaned_engine_is_recovered(self):
        p = self.open()
        engine = self.engine()
        os.kill(self.supervisor(), signal.SIGKILL)
        self.refuse(BUSY, 'already running')
        p.kill()
        p.communicate()
        self.assertTrue(alive(engine), 'the orphan still holds the archive lock')
        q = self.open()
        self.assertFalse(alive(engine))
        self.assertNotEqual(self.engine(), engine)
        self.quit(q)

    def test_foreign_engine_on_the_socket_is_left_alone(self):
        self.sock.parent.mkdir(mode=0o700)
        other = self.tmp / 'foreign'
        other.mkdir(mode=0o700)
        shutil.copy(BASE / 'build/seed.sqlite', other / 'db')
        p = subprocess.Popen([str(BASE / 'build/wblood-engine'), '--db', str(other / 'db'), '--socket', str(self.sock)],
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        self.started.append(p)
        until(self.agent.exists)
        self.refuse(BUSY, 'Another engine')
        self.assertEqual(self.engine(), p.pid)


class Paths(Case):
    def private(self, path):
        path.mkdir(mode=0o700, exist_ok=True)
        return path

    def test_symlinks_are_refused(self):
        real = self.private(self.tmp / 'real')
        self.data.symlink_to(real)
        self.refuse(FAILED, 'symlink')
        self.assertEqual(list(real.iterdir()), [])
        self.data.unlink()
        self.sock.parent.symlink_to(real)
        self.refuse(FAILED, 'symlink')
        self.sock.parent.unlink()
        target = self.tmp / 'target'
        for name in ('whatsblood.sqlite', 'whatsblood.sqlite-wal', 'whatsblood.lock', 'whatsblood-engine.log'):
            target.write_text('precious')
            self.private(self.data)
            (self.data / name).symlink_to(target)
            self.refuse(FAILED, 'symlink' if name != 'whatsblood-engine.log' else name)
            self.assertEqual(target.read_text(), 'precious')
            shutil.rmtree(self.data)

    def test_hard_links_and_shared_folders_are_refused(self):
        self.private(self.data)
        target = self.tmp / 'target'
        shutil.copy(BASE / 'build/seed.sqlite', target)
        os.link(target, self.data / 'whatsblood.sqlite')
        self.refuse(FAILED, 'not a private file')
        self.data.chmod(0o750)
        self.refuse(FAILED, 'closed to other users')
        self.assertEqual(stat.S_IMODE(self.data.stat().st_mode), 0o750)

    def test_folder_under_a_shared_parent_is_refused(self):
        shared = self.tmp / 'shared'
        shared.mkdir()
        shared.chmod(0o777)
        self.refuse(FAILED, 'can be changed by other users', WBLOOD_DATA_HOME=str(shared / 'data'))

    def test_unknown_files_are_left_unchanged(self):
        self.private(self.data)
        for name, content, message in (('whatsblood.sqlite', 'letters', 'damaged'), ('whatsblood.sqlite', '', 'damaged'),
                                       ('whatsblood.sqlite-wal', 'journal', 'remains'), ('whatsblood.lock', 'other app', 'left unchanged'),
                                       ('whatsblood-engine.log', 'other app', 'left unchanged')):
            path = self.data / name
            path.write_text(content)
            path.chmod(0o640)
            self.refuse(FAILED, message)
            self.assertEqual(path.read_text(), content)
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o640)
            path.unlink()
        self.private(self.sock.parent)
        for path in (self.sock, self.agent):
            path.write_text('a document')
            self.refuse(FAILED, 'not a WhatsBlood socket')
            self.assertEqual(path.read_text(), 'a document')
            path.unlink()

    def test_stale_sockets_are_replaced(self):
        self.private(self.sock.parent)
        for path in (self.sock, self.agent):
            with socket.socket(socket.AF_UNIX) as s:
                s.bind(str(path))
        self.quit(self.open())

    def test_busy_socket_without_a_wblood_status_reply_is_left_alone(self):
        self.private(self.sock.parent)
        for path in (self.agent, self.sock):
            with self.subTest(path=path), socket.socket(socket.AF_UNIX) as listener:
                listener.bind(str(path))
                listener.listen()
                before = path.lstat()
                self.refuse(BUSY, 'Another engine')
                self.assertTrue(os.path.samestat(before, path.lstat()))
                listener.settimeout(1)
                peer, _ = listener.accept()
                with peer:
                    peer.settimeout(1)
                    self.assertEqual(peer.recv(1024), b'')
            path.unlink()

    def test_shutdown_preserves_a_replacement_endpoint_and_lock(self):
        self.mode('leavesockets')
        p = self.open()
        supervisor = self.supervisor()
        self.agent.unlink()
        self.lock.unlink()
        self.lock.write_text('new owner')
        with socket.socket(socket.AF_UNIX) as replacement:
            replacement.bind(str(self.agent))
            replacement.listen()
            before = self.agent.lstat()
            p.terminate()
            p.communicate(timeout=20)
            until(lambda: not alive(supervisor), timeout=8)
            self.assertEqual(self.lock.read_text(), 'new owner')
            self.assertTrue(os.path.samestat(before, self.agent.lstat()))

    def test_malformed_paths_are_refused(self):
        for bad in ('relative/ipc', '/tmp/' + 'x' * 100, '/tmp/wblood-none/', str(self.tmp / 'a/../ipc')):
            self.refuse(FAILED, 'WhatsBlood: ', WBLOOD_SOCKET=bad)
        self.refuse(FAILED, 'plain absolute path', WBLOOD_DATA_HOME='relative')
        self.refuse(FAILED, 'Cannot open', WBLOOD_DATA_HOME=str(self.tmp / 'none/data'))


class Attach(Case):
    def test_opens_the_ui_on_a_running_engine(self):
        host = self.headless()
        engine, before = self.engine(), sorted(p.name for p in self.data.iterdir())
        record = (self.data / 'whatsblood.lock').read_bytes()
        p = self.start('--attach', WBLOOD_DATA_HOME=str(self.tmp / 'unused'), WBLOOD_VOICE='/wrong.wav')
        until(p.probe.exists)
        r = json.loads(p.probe.read_text())
        self.assertEqual((r['pid'], r['bundle'], r['argc']), (p.pid, 'local.whatsblood.offline', 1))
        self.assertEqual((r['socket'], r['voice']),
                         (str(self.sock), str(self.app / 'Contents/Resources/voice.wav')))
        self.assertTrue(r['offline'])
        self.assertEqual((r['fds'], r['umask']), (0, 0o022))
        self.assertFalse((self.tmp / 'unused').exists(), 'attaching must not create an archive')
        p.terminate()
        p.communicate()
        self.assertEqual(self.engine(), engine, 'closing the window must not stop the engine')
        self.assertEqual((self.data / 'whatsblood.lock').read_bytes(), record)
        self.assertEqual(sorted(x.name for x in self.data.iterdir()), before)
        self.quit(host)

    def test_outlives_the_engine(self):
        host = self.headless()
        p = self.start('--attach')
        until(p.probe.exists)
        self.quit(host)
        self.assertIsNone(p.poll(), 'the UI stays open and shows its offline state')

    def test_needs_a_live_engine(self):
        self.refuse(FAILED, 'Cannot open', '--attach')
        self.assertFalse(self.sock.parent.exists() or self.data.exists(), 'nothing is created')
        self.sock.parent.mkdir(mode=0o700)
        self.refuse(NO_ENGINE, 'No engine is answering', '--attach')
        with socket.socket(socket.AF_UNIX) as s:
            s.bind(str(self.sock))
        self.refuse(NO_ENGINE, 'No engine is answering', '--attach')
        self.assertTrue(self.sock.is_socket(), 'a socket it does not own stays')
        self.refuse(USAGE, 'no other arguments', '--attach', 'x')

    def test_refuses_a_linked_socket(self):
        host = self.headless()
        other = self.tmp / 'other'
        other.mkdir(mode=0o700)
        (other / 'ipc').symlink_to(self.sock)
        self.refuse(NO_ENGINE, 'No engine is answering', '--attach', WBLOOD_SOCKET=str(other / 'ipc'))
        self.quit(host)


class Windows(Case):
    def test_engine_lives_as_long_as_the_last_window(self):
        done = run('/usr/bin/python3', '-B', PACKAGING / 'tests/test_windows.py')
        self.assertEqual(done.returncode, 0, done.stderr)


class Once(Case):
    def once(self, *args, **extra):
        env = self.env(**extra)
        p = subprocess.Popen([str(self.app / 'Contents/MacOS/WhatsBlood'), '--once', *args], env=env, text=True,
                             stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        p.probe = Path(env['WBLOOD_MOCK_REPORT'])
        self.started.append(p)
        return p

    def finish(self, p, code=0, stdin=''):
        out, err = p.communicate(stdin, timeout=15)
        self.assertEqual(p.returncode, code, err)
        self.assertFalse(p.probe.exists(), 'the UI must not start')
        return out, err

    def error(self, p, code, name, text):
        out, err = self.finish(p, code)
        self.assertEqual(out, '')
        self.assertEqual(err.count('\n'), 1)
        reply = json.loads(err)
        self.assertEqual((reply['ok'], reply['error']), (False, name))
        self.assertIn(text, reply['detail'])

    def hanging(self):
        p = self.once('hang')
        self.assertTrue(json.loads(p.stdout.readline())['ok'])
        return p

    def kinds(self):
        return [e.split()[0] for e in self.events()]

    def test_cold_command_is_the_cli_itself(self):
        text = 'Friday "works".\n\tÀs 20h?'
        p = self.once('draft', '--agent', 'two words', '', 'café', WBLOOD_VARIANT='2')
        out, err = self.finish(p, stdin=text)
        engine, about, args, body = out.split('\n', 3)
        self.assertTrue(json.loads(engine)['agent'])
        self.assertEqual(json.loads(about), {'pid': p.pid, 'offline': True, 'fds': 0, 'umask': 0o022})
        self.assertEqual((args, body, err), ('draft|--agent|two words||café|', text, 'mock stderr\n'))
        self.closed()
        self.assertEqual(self.kinds(), ['start', 'stop'])
        self.assertEqual(bodies(self.data / 'whatsblood.sqlite'), ['seed'])
        self.assertEqual(list(self.sock.parent.iterdir()), [])

    def test_exit_codes(self):
        for code in (1, 2, 3):
            self.finish(self.once('exit', str(code)), code)
        self.closed()
        self.assertEqual(self.kinds(), ['start', 'stop'] * 3)

    def test_uses_the_running_session(self):
        for host in (self.headless(), None):
            host = host or self.open()
            engine, before = self.engine(), self.kinds()
            out, _ = self.finish(self.once('draft'), stdin='hello')
            self.assertEqual(json.loads(out.split('\n')[0])['pid'], engine)
            self.assertTrue(out.endswith('hello'))
            self.finish(self.once('watch'))
            cancelled = self.hanging()
            cancelled.kill()
            cancelled.communicate()
            self.assertEqual(self.engine(), engine, 'a command must not stop a session it did not start')
            self.assertEqual(self.kinds(), before)
            self.quit(host)

    def test_joins_a_session_that_is_starting(self):
        self.mode('slowstart')
        host = self.start('--headless')
        until(lambda: self.kinds() == ['start'])
        out, _ = self.finish(self.once('status'))
        self.assertEqual(json.loads(out.split('\n')[0])['pid'], self.engine())
        self.assertEqual(self.kinds(), ['start'])
        self.quit(host)

    def test_never_mixes_archives(self):
        host = self.headless()
        engine = self.engine()
        self.error(self.once('status', WBLOOD_DATA_HOME=str(self.tmp / 'other')), BUSY, 'busy', 'already running')
        self.error(self.once('status', WBLOOD_SOCKET=str(self.tmp / 'other-s/ipc')), BUSY, 'busy', 'another socket')
        self.assertEqual(self.engine(), engine)
        self.assertFalse((self.tmp / 'other/whatsblood.sqlite').exists())
        self.quit(host)

    def test_simultaneous_cold_commands_take_turns(self):
        group = [self.once('draft', str(i)) for i in range(8)]
        for i, p in enumerate(group):
            p.stdin.write('body %d' % i)
            p.stdin.close()
            p.stdin = None
        for i, p in enumerate(group):
            out, _ = self.finish(p)
            self.assertIn('draft|%d|\nbody %d' % (i, i), out)
        self.closed()
        self.assertEqual(self.kinds(), ['start', 'stop'] * 8)

    def test_window_waits_for_a_command(self):
        p = self.hanging()
        window = self.start()
        self.refuse(NO_ENGINE, 'about to stop', '--attach')
        time.sleep(0.3)
        self.assertFalse(window.probe.exists())
        self.assertIsNone(window.poll(), 'opening the app must wait, not fail')
        p.terminate()
        until(window.probe.exists)
        self.assertEqual(self.kinds(), ['start', 'stop', 'start'])
        self.quit(window)

    def test_cancellation(self):
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP, signal.SIGKILL):
            p = self.hanging()
            p.send_signal(sig)
            self.finish(p, -sig)
            self.closed()
        self.assertEqual(self.kinds(), ['start', 'stop'] * 4)

    def test_cancellation_during_startup(self):
        self.mode('slowstart')
        p = self.once('status')
        until(lambda: self.kinds() == ['start'])
        p.terminate()
        self.assertEqual(self.finish(p, -signal.SIGTERM), ('', ''))
        self.closed()

    def test_recovers_from_a_lost_supervisor(self):
        p = self.hanging()
        os.kill(self.supervisor(), signal.SIGKILL)
        p.kill()
        p.communicate()
        self.finish(self.once('status'))
        self.closed()
        self.assertEqual(self.kinds(), ['start', 'stop'] * 2)

    def test_watch_needs_a_session(self):
        self.error(self.once('watch', '--after', '1'), NO_ENGINE, 'session_required', '--headless')
        self.assertEqual(self.kinds(), [])
        self.assertFalse((self.data / 'whatsblood.sqlite').exists())

    def test_help_needs_no_engine(self):
        for args in ((), ('--help',)):
            self.assertEqual(self.finish(self.once(*args))[0], 'mock help\n')
        self.assertFalse(self.data.exists())

    def test_startup_failure_is_json(self):
        self.mode('exit3')
        self.error(self.once('status'), FAILED, 'launch_failed', 'code 3')
        self.closed()
        shutil.rmtree(self.data)
        self.data.symlink_to(self.tmp)
        self.error(self.once('status'), FAILED, 'launch_failed', 'symlink')


class Headless(Case):
    def test_serves_agents_without_a_window(self):
        for sig in (signal.SIGTERM, signal.SIGINT, signal.SIGHUP):
            p = self.headless()
            self.assertTrue(self.ask(self.agent)['agent'])
            p.send_signal(sig)
            out, err = p.communicate(timeout=20)
            self.assertEqual((p.returncode, err), (0, ''))
            self.assertFalse(p.probe.exists(), 'the UI must not start')
            # Exit means finished: nothing to wait for afterwards.
            self.assertEqual(list(self.sock.parent.iterdir()), [])
            self.assertEqual(run('/usr/bin/pgrep', '-f', self.data).stdout, '')

    def test_owns_the_archive(self):
        p = self.headless()
        self.refuse(BUSY, 'already running')
        self.refuse(BUSY, 'already running', '--headless')
        self.quit(p)

    def test_errors_go_to_stderr(self):
        self.mode('exit3')
        self.refuse(FAILED, 'code 3', '--headless')
        self.refuse(USAGE, 'no other arguments', '--headless', 'x')

    def test_ends_when_the_engine_cannot_stay_up(self):
        p = self.headless()
        self.mode('exit3')
        os.kill(self.engine(), signal.SIGKILL)
        out, err = p.communicate(timeout=20)
        self.assertEqual(p.returncode, FAILED)
        self.assertIn('The engine stopped', err)
        self.closed()

    def test_supervisor_loss_still_stops_the_engine(self):
        p = self.headless()
        os.kill(self.supervisor(), signal.SIGKILL)
        p.communicate(timeout=20)
        self.assertEqual(p.returncode, FAILED)
        self.closed()

    def test_killed_session_is_cleaned_up(self):
        self.quit(self.headless(), signal.SIGKILL)


if __name__ == '__main__':
    unittest.main(verbosity=2)
