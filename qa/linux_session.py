"""Linux x86_64 entry points: ./wblood --once and ./scripts/headless on the release wblood and wblood-engine.

Every case runs in a fresh private folder from mkdtemp. Nothing reads the default data folder.
"""
import concurrent.futures
import hashlib
import json
import os
from pathlib import Path
import shutil
import signal
import socket
import sqlite3
import subprocess
import sys
import tempfile
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build'
WBLOOD = ROOT / 'wblood'
HEADLESS = ROOT / 'scripts' / 'headless'


def wait_until(predicate, timeout=10.0, fail='timed out'):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        value = predicate()
        if value:
            return value
        time.sleep(0.02)
    raise AssertionError(fail)


def digest(path):
    with open(path, 'rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()


def mentions(text):
    """Find test engines and watcher processes without reading unrelated environments."""
    found = []
    for entry in os.listdir('/proc'):
        if not entry.isdigit() or int(entry) == os.getpid():
            continue
        try:
            proc = Path('/proc', entry)
            if proc.joinpath('comm').read_text().strip() not in ('wblood', 'wblood-engine', 'python3'):
                continue
            raw = proc.joinpath('cmdline').read_bytes()
            if str(ROOT).encode() not in raw:
                continue
            stat = proc.joinpath('stat').read_text()
            if text.encode() not in raw:
                raw = b'\0'.join(os.fsencode(os.readlink(fd)) for fd in proc.joinpath('fd').iterdir())
        except OSError:
            continue
        if stat.rsplit(')', 1)[1].split()[0] == 'Z':
            continue
        if text.encode() in raw:
            found.append(int(entry))
    return found


def ask(path, payload):
    with socket.socket(socket.AF_UNIX) as s:
        s.settimeout(4)
        s.connect(path)
        s.sendall(json.dumps(payload).encode() + b'\n')
        with s.makefile('rb') as reply:
            return json.loads(reply.readline())


class Box:
    """One private folder holding the data folder and the socket."""

    def __init__(self, case):
        self.tmp = tempfile.mkdtemp(prefix='wblood-linux-', dir='/tmp')
        case.addCleanup(self.close)
        self.data = Path(self.tmp, 'data')
        self.socket = self.tmp + '/run/ipc'
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('WBLOOD_')}
        self.env.update(WBLOOD_DATA_HOME=str(self.data), WBLOOD_SOCKET=self.socket)
        self.children = []

    def close(self):
        for p in self.children:
            if p.poll() is None:
                p.terminate()
                try:
                    p.wait(10)
                except subprocess.TimeoutExpired:
                    p.kill()
                    p.wait()
            for pipe in (p.stdin, p.stdout, p.stderr):
                if pipe:
                    pipe.close()
        try:
            wait_until(lambda: not mentions(self.tmp), fail='processes outlived the test')
        finally:
            shutil.rmtree(self.tmp)

    def once(self, *args, body='', code=0, env=None, timeout=45):
        p = subprocess.run([WBLOOD, '--once', *map(str, args)], env=env or self.env, input=body,
                           capture_output=True, text=True, timeout=timeout)
        assert p.returncode == code, (args, p.returncode, p.stdout[:300], p.stderr[:300])
        raw, other = (p.stderr, p.stdout) if code else (p.stdout, p.stderr)
        assert raw.count('\n') == 1 and not other, (args, p.stdout[:300], p.stderr[:300])
        data = json.loads(raw)
        assert data['ok'] is (code == 0), data
        return data

    def wblood(self, *args, body=''):
        """A bare ./wblood client against a running session."""
        p = subprocess.run([WBLOOD, *map(str, args)], env=self.env, input=body,
                           capture_output=True, text=True, timeout=20)
        assert p.returncode == 0, (args, p.returncode, p.stderr[:300])
        return json.loads(p.stdout)

    def closed(self):
        return not any(os.path.lexists(self.socket + s) for s in ('', '.agent', '.lock'))

    def record(self):
        cols = (self.data / 'whatsblood.lock').read_text().split()
        return dict(ui=int(cols[1]), supervisor=int(cols[4]), engine=int(cols[7]), once=int(cols[10]))

    def headless(self):
        p = subprocess.Popen([HEADLESS], env=self.env, stdin=subprocess.DEVNULL,
                             stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        self.children.append(p)
        line = p.stdout.readline()
        assert line == 'ready %s\n' % self.socket, (line, p.poll(), p.stderr.read()[-500:] if p.poll() is not None else '')
        return p

    def engines(self):
        found = []
        for pid in mentions(self.tmp):
            try:
                if Path('/proc', str(pid), 'cmdline').read_bytes().split(b'\0')[0] == str(BUILD / 'wblood-engine').encode():
                    found.append(pid)
            except OSError:
                pass
        return found

    def crash(self, pid, watcher=False):
        handle = os.pidfd_open(pid)
        try:
            proc = Path('/proc', str(pid))
            args = proc.joinpath('cmdline').read_bytes().split(b'\0')
            if watcher:
                assert str(ROOT / 'scripts' / 'linux_session.py').encode() in args
                assert pid in mentions(self.tmp)
            else:
                assert args[0] == str(BUILD / 'wblood-engine').encode() and self.socket.encode() in args
            signal.pidfd_send_signal(handle, signal.SIGKILL)
        finally:
            os.close(handle)


class Once(unittest.TestCase):
    def test_status_and_search(self):
        box = Box(self)
        first = box.once('status')
        self.assertEqual(first['messages'], 100000)
        hits = box.once('search', 'bottom bell', '--limit', '3')['messages']
        self.assertEqual([m['id'] for m in hits], [100000, 99996])
        self.assertIn('Ring the bottom bell twice', hits[1]['body'])
        wait_until(box.closed)

    def test_empty_files_are_not_claimed_as_locks_or_logs(self):
        for location in ('data/whatsblood.lock', 'data/whatsblood-engine.log', 'run/ipc.lock'):
            with self.subTest(name=location):
                box = Box(self)
                path = Path(box.tmp, location)
                path.parent.mkdir(mode=0o700)
                path.touch(mode=0o600)
                before = path.lstat()
                box.once('status', code=70)
                self.assertEqual(path.read_bytes(), b'')
                self.assertTrue(os.path.samestat(before, path.lstat()))

    def test_default_home_and_help(self):
        box = Box(self)
        env = dict(box.env, HOME=box.tmp)
        env.pop('WBLOOD_DATA_HOME')
        usage = subprocess.run([WBLOOD, '--help'], env=env, capture_output=True, text=True, timeout=10, check=True)
        self.assertIn('wblood --once', usage.stdout)
        self.assertIn('Usage: wblood', usage.stdout)
        default = Path(box.tmp, '.whatsblood-offline')
        self.assertFalse(default.exists())
        self.assertTrue(box.once('status', env=env)['synthetic'])
        wait_until(box.closed)
        self.assertTrue((default / 'whatsblood.sqlite').is_file())
        self.assertEqual(default.stat().st_mode & 0o777, 0o700)

    def test_existing_listener_survives_a_launch(self):
        for suffix in ('', '.agent'):
            with self.subTest(suffix=suffix), socket.socket(socket.AF_UNIX) as listener:
                box = Box(self)
                path = Path(box.socket + suffix)
                path.parent.mkdir(mode=0o700)
                listener.bind(str(path))
                listener.listen()
                before = path.lstat()
                box.once('status', code=75)
                self.assertTrue(os.path.samestat(before, path.lstat()))
                self.assertFalse(box.engines())

    def test_foreign_archive_and_partial_survive(self):
        box = Box(self)
        box.data.mkdir(mode=0o700)
        partial = box.data / '.whatsblood.sqlite.partial'
        partial.write_bytes(b'keep me')
        box.once('status')
        wait_until(box.closed)
        self.assertEqual(partial.read_bytes(), b'keep me')
        box = Box(self)
        box.data.mkdir(mode=0o700)
        other = box.data / 'whatsblood.sqlite'
        with sqlite3.connect(other) as db:
            db.execute('CREATE TABLE notes(id INTEGER PRIMARY KEY)')
        db.close()
        before = digest(other)
        box.once('status', code=70)
        self.assertEqual(digest(other), before)
        self.assertFalse(box.engines())

    def test_status_search_drafts_and_shutdown(self):
        seed = digest(BUILD / 'seed.sqlite')
        box = Box(self)
        status = box.once('status')
        self.assertTrue(status['synthetic'])
        self.assertEqual(status['messages'], 100000)
        self.assertEqual(status['seq'], 0)
        wait_until(box.closed, fail='sockets left after --once')
        self.assertFalse(box.engines())

        archive = box.data / 'whatsblood.sqlite'
        self.assertEqual(box.data.stat().st_mode & 0o777, 0o700)
        self.assertEqual(archive.stat().st_mode & 0o777, 0o600)
        self.assertNotEqual(archive.stat().st_ino, (BUILD / 'seed.sqlite').stat().st_ino)
        self.assertEqual(Path(box.socket).parent.stat().st_mode & 0o777, 0o700)

        found = box.once('search', 'café aurora', '--limit', '3')
        self.assertTrue(found['messages'])
        self.assertTrue(all('aurora' in m['body'].lower() for m in found['messages']))
        hit = box.once('search', 'silkneedle')['messages'][0]
        self.assertEqual(hit['id'], 39592)
        page = box.once('messages', '--chat', hit['chat'], '--around', hit['id'])
        self.assertEqual(page['anchor'], 39592)
        names = box.once('chats', '--query', 'marina costa', '--all')
        self.assertGreaterEqual(len(names['chats']), 2)

        revision = page['revision']
        def propose(i):
            return box.once('draft', '--chat', hit['chat'], '--revision', revision, '--agent', 'Travel',
                            '--key', 'trial%d' % i, body='Amanhã às 17h? %d' % i)
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            many = list(pool.map(propose, [0, 1, 2, 2, 0, 1, 1, 0]))
        self.assertEqual(len({d['id'] for d in many}), 3)
        self.assertEqual(many[:3], [many[4], many[5], many[3]])
        latest = box.once('proposal', '--agent', 'Travel', '--key', 'trial1')
        self.assertEqual((latest['state'], latest['body']), ('pending', 'Amanhã às 17h? 1'))

        again = box.once('status')
        self.assertEqual((again['store'], again['seq']), (status['store'], 3))
        wait_until(box.closed, fail='sockets left after --once')
        self.assertFalse(box.engines())
        self.assertEqual(digest(BUILD / 'seed.sqlite'), seed)
        self.assertEqual(sorted(p.name for p in box.data.iterdir()),
                         ['whatsblood-engine.log', 'whatsblood.lock', 'whatsblood.sqlite', 'whatsblood.sqlite.lock'])

    def test_refusals_and_failures_leave_nothing_running(self):
        box = Box(self)
        self.assertEqual(box.once('watch', '--timeout', '1', code=69)['error'], 'session_required')
        self.assertEqual(box.once('messages', '--chat', '3', code=1)['error'], 'restricted')
        self.assertEqual(box.once('messages', '--chat', '99999', code=1)['error'], 'not_found')
        self.assertEqual(box.once('send', '--chat', '1', code=2)['error'], 'bad_args')
        wait_until(box.closed, fail='sockets left after a failed command')
        self.assertFalse(box.engines())
        usage = subprocess.run([WBLOOD, '--once', '--help'], env=box.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(usage.returncode, 0)
        self.assertIn('Usage: wblood', usage.stdout)
        self.assertEqual(box.once('status')['messages'], 100000)

    def test_signals_stop_the_engine(self):
        box = Box(self)
        args = [WBLOOD, '--once', 'draft', '--chat', '1', '--revision', '1', '--agent', 'A', '--key', 'k']
        for how in (signal.SIGTERM, signal.SIGINT, signal.SIGKILL):
            p = subprocess.Popen(args, env=box.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                 stderr=subprocess.PIPE, text=True)
            box.children.append(p)
            wait_until(lambda: os.path.exists(box.socket + '.agent') and box.engines(), fail='no engine')
            wait_until(lambda: Path('/proc', str(p.pid), 'exe').resolve() == (BUILD / 'wblood').resolve(),
                       fail='the command did not become the CLI')
            self.assertEqual(box.record()['ui'], p.pid)
            p.send_signal(how)
            self.assertNotEqual(p.wait(10), 0)
            wait_until(box.closed, fail='sockets left after %s' % how)
            wait_until(lambda: not box.engines(), fail='engine left after %s' % how)

        p = subprocess.Popen(args, env=box.env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE, text=True)
        box.children.append(p)
        wait_until(lambda: box.engines(), fail='no engine')
        watcher = box.record()['supervisor']
        self.assertNotEqual(watcher, p.pid)
        box.crash(watcher, watcher=True)
        wait_until(lambda: not box.engines(), fail='engine outlived its owner')
        p.communicate('late', timeout=10)
        self.assertNotEqual(p.returncode, 0)
        self.assertEqual(box.once('status')['seq'], 0)
        wait_until(box.closed)

    def test_unsafe_paths_are_refused_and_left_alone(self):
        box = Box(self)
        def refused(env, why):
            result = box.once('status', code=70, env=dict(box.env, **env))
            self.assertEqual(result['error'], 'launch_failed')
            self.assertIn(why, result['detail'])

        refused(dict(WBLOOD_SOCKET='relative/ipc'), 'absolute')
        refused(dict(WBLOOD_SOCKET='/' + 'x' * 100), 'shorter')
        refused(dict(WBLOOD_DATA_HOME='data'), 'plain absolute')

        target = Path(box.tmp, 'target')
        target.mkdir(mode=0o700)
        Path(box.tmp, 'linked').symlink_to(target)
        refused(dict(WBLOOD_DATA_HOME=box.tmp + '/linked'), 'symlink')
        self.assertEqual(list(target.iterdir()), [])

        shared = Path(box.tmp, 'shared')
        shared.mkdir()
        shared.chmod(0o755)
        refused(dict(WBLOOD_DATA_HOME=str(shared)), 'mode 700')
        self.assertEqual(list(shared.iterdir()), [])
        refused(dict(WBLOOD_SOCKET=str(shared) + '/ipc'), 'mode 700')
        self.assertEqual(list(shared.iterdir()), [])

        open_dir = Path(box.tmp, 'open')
        open_dir.mkdir()
        open_dir.chmod(0o777)
        refused(dict(WBLOOD_DATA_HOME=str(open_dir) + '/data'), 'changed by other users')
        self.assertEqual(list(open_dir.iterdir()), [])

        home = Path(box.tmp, 'home')
        mac = home / 'Library' / 'Application Support' / 'WhatsBlood Offline'
        mac.mkdir(parents=True, mode=0o700)
        for d in (home, home / 'Library', home / 'Library' / 'Application Support'):
            d.chmod(0o700)
        refused(dict(HOME=str(home), WBLOOD_DATA_HOME=str(mac)), 'Mac')
        self.assertEqual(list(mac.iterdir()), [])
        refused(dict(WBLOOD_DATA_HOME=str(BUILD.resolve())), 'seed')

        foreign = Path(box.tmp, 'foreign')
        foreign.mkdir(mode=0o700)
        (foreign / 'whatsblood.lock').write_text('not ours\n')
        refused(dict(WBLOOD_DATA_HOME=str(foreign)), 'not written by WhatsBlood')
        self.assertEqual((foreign / 'whatsblood.lock').read_text(), 'not ours\n')
        (foreign / 'whatsblood.lock').unlink()

        decoy = Path(box.tmp, 'decoy.sqlite')
        shutil.copyfile(BUILD / 'seed.sqlite', decoy)
        before = digest(decoy)
        (foreign / 'whatsblood.sqlite').symlink_to(decoy)
        refused(dict(WBLOOD_DATA_HOME=str(foreign)), 'symlink')
        (foreign / 'whatsblood.sqlite').unlink()
        os.link(decoy, foreign / 'whatsblood.sqlite')
        refused(dict(WBLOOD_DATA_HOME=str(foreign)), 'not a private file')
        (foreign / 'whatsblood.sqlite').unlink()
        self.assertEqual(digest(decoy), before)
        (foreign / 'whatsblood.sqlite-wal').write_bytes(b'old')
        refused(dict(WBLOOD_DATA_HOME=str(foreign)), 'remains')
        self.assertEqual((foreign / 'whatsblood.sqlite-wal').read_bytes(), b'old')
        self.assertFalse((foreign / 'whatsblood.sqlite').exists())

        sockets = Path(box.tmp, 'sockets')
        sockets.mkdir(mode=0o700)
        (sockets / 'ipc').write_text('a file, not a socket')
        refused(dict(WBLOOD_SOCKET=str(sockets / 'ipc')), 'not a WhatsBlood socket')
        self.assertEqual((sockets / 'ipc').read_text(), 'a file, not a socket')
        self.assertFalse(box.engines())


class Headless(unittest.TestCase):
    def test_idle_launcher_sleeps(self):
        box = Box(self)
        launcher = box.headless()
        stat = Path('/proc', str(launcher.pid), 'stat')
        def ticks():
            return sum(map(int, stat.read_text().rsplit(')', 1)[1].split()[11:13]))
        before = ticks()
        time.sleep(0.5)
        elapsed = (ticks() - before) / os.sysconf('SC_CLK_TCK')
        self.assertLess(elapsed, 0.06, 'idle launcher used %.3f CPU seconds in half a second' % elapsed)
        launcher.terminate()
        self.assertEqual(launcher.wait(10), 0)

    def test_socket_replacement_survives_shutdown(self):
        box = Box(self)
        launcher = box.headless()
        path = Path(box.socket + '.agent')
        path.unlink()
        with socket.socket(socket.AF_UNIX) as replacement:
            replacement.bind(str(path))
            replacement.listen()
            before = path.lstat()
            launcher.terminate()
            self.assertEqual(launcher.wait(15), 0)
            self.assertTrue(os.path.samestat(before, path.lstat()))

    def test_three_clients_share_one_session(self):
        box = Box(self)
        first = box.once('status')
        launcher = box.headless()
        record = box.record()
        self.assertEqual((record['ui'], record['once']), (launcher.pid, 0))
        engine = record['engine']
        self.assertEqual(box.engines(), [engine])
        for path in (box.socket, box.socket + '.agent'):
            self.assertEqual(os.stat(path).st_mode & 0o077, 0)

        def client(i):
            out = []
            for _ in range(5):
                out.append(box.wblood('status')['store'])
                out.append(len(box.wblood('search', 'café aurora', '--limit', '2')['messages']))
                out.append(len(box.wblood('chats', '--all')['chats']))
            d = box.wblood('draft', '--chat', '1', '--revision', '1', '--agent', 'Agent%d' % i,
                           '--key', 'k', body='Chego quinta %d' % i)
            out.append(box.wblood('proposal', '--agent', 'Agent%d' % i, '--key', 'k')['id'] == d['id'])
            return out
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            results = list(pool.map(client, range(3)))
        for r in results:
            self.assertEqual(set(r[0:15:3]), {first['store']})
            self.assertTrue(r[-1])
        self.assertEqual(results[0][:-1], results[1][:-1])

        self.assertEqual(box.once('status')['seq'], 3)
        self.assertEqual(box.engines(), [engine])
        second = subprocess.run([HEADLESS], env=box.env, capture_output=True, text=True, timeout=20)
        self.assertEqual(second.returncode, 75, second.stderr)
        other = Box(self)
        self.assertEqual(other.once('status', code=75, env=dict(other.env, WBLOOD_SOCKET=box.socket))['error'], 'busy')
        self.assertEqual(box.wblood('status')['store'], first['store'])
        self.assertEqual(box.record()['engine'], engine)

        launcher.send_signal(signal.SIGINT)
        self.assertEqual(launcher.wait(15), 0)
        self.assertTrue(box.closed())
        self.assertFalse(box.engines())
        bare = subprocess.run([WBLOOD, 'status'], env=box.env, capture_output=True, text=True, timeout=10)
        self.assertNotEqual(bare.returncode, 0)

    def test_stops_and_restarts(self):
        box = Box(self)
        for how in (signal.SIGTERM, signal.SIGHUP):
            launcher = box.headless()
            self.assertEqual(box.wblood('status')['messages'], 100000)
            launcher.send_signal(how)
            self.assertEqual(launcher.wait(15), 0)
            self.assertTrue(box.closed())
            self.assertFalse(box.engines())

        launcher = box.headless()
        launcher.kill()
        launcher.wait()
        wait_until(lambda: not box.engines(), fail='engine outlived the launcher')
        launcher = box.headless()
        self.assertEqual(box.wblood('status')['messages'], 100000)
        launcher.terminate()
        self.assertEqual(launcher.wait(15), 0)

        launcher = box.headless()
        for attempt in range(4):
            old = box.record()['engine']
            box.crash(old)
            if attempt < 3:
                wait_until(lambda: box.record()['engine'] not in (0, old) and Path(box.socket + '.agent').is_socket(),
                           fail='no new engine')
                self.assertEqual(box.once('status')['messages'], 100000)
        self.assertEqual(launcher.wait(15), 70)
        self.assertIn('engine stopped', launcher.stderr.read())
        self.assertTrue(box.closed())

        args = subprocess.run([HEADLESS, 'extra'], env=box.env, capture_output=True, text=True, timeout=10)
        self.assertEqual(args.returncode, 64)

    def test_once_waits_for_a_starting_session(self):
        box = Box(self)
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            stores = {d['store'] for d in pool.map(lambda _: box.once('status'), range(6))}
        self.assertEqual(len(stores), 1)
        launcher = box.headless()
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            self.assertEqual({d['store'] for d in pool.map(lambda _: box.once('status'), range(6))}, stores)
        launcher.terminate()
        self.assertEqual(launcher.wait(15), 0)


if __name__ == '__main__':
    if sys.platform != 'linux':
        sys.exit('qa/linux_session.py covers the Linux entry points only.')
    unittest.main()
