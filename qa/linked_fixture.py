"""Synthetic wacli stores and an in-process stand-in for `wacli sync --follow`.

The stand-in holds the store's lock and answers on its Unix socket. It has no WhatsApp code.
session.db is a one-row table with a reserved 555-01xx number. It holds no keys.
"""
import contextlib
import fcntl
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
import threading
import time

ROOT = Path(__file__).resolve().parents[1]
WACLI = ROOT / 'build' / 'wblood-wacli'
WORKER = ROOT / 'build' / 'wblood-connector'
QA = Path(__file__).resolve().parent
SANDBOX = QA / 'linked_sandbox.py'
OWN = '15550100000'
ALICE, GROUP = '15550100001@s.whatsapp.net', '120363000000000001@g.us'
FIRST, REPLY, LAST, IN_GROUP = '3A5550100001AAAAAA01', '3EB05550100000AAAAAA02', '3A5550100001AAAAAA03', '3A5550100001AAAAAA04'
START = 1767225600  # 2026-01-01T00:00:00Z
CLIPBOARD = ('pbcopy', 'pbpaste', 'osascript', 'open', 'xclip', 'xsel', 'wl-copy', 'wl-paste', 'xdg-open')


class Box:
    """A private HOME. Programs run in it without IP sockets or the caller's environment."""

    def __init__(self, case):
        self.home = Path(tempfile.mkdtemp(prefix='wbl-', dir='/tmp'))
        case.addCleanup(shutil.rmtree, self.home)
        self.spawned = self.home / 'spawned.log'
        tools = self.home / 'bin'
        tools.mkdir()
        for name in CLIPBOARD:
            tool = tools / name
            tool.write_text(f'#!/bin/sh\necho {name} >> "{self.spawned}"\n')
            tool.chmod(0o700)
        # Go's own resolver uses IP sockets, which the sandbox kills. The system one could ask a local daemon.
        self.env = {'HOME': str(self.home), 'PATH': str(tools), 'TMPDIR': str(self.home), 'TZ': 'UTC',
                    'LANG': 'C.UTF-8', 'GODEBUG': 'netdns=go'}

    def popen(self, program, *args, **options):
        return subprocess.Popen([sys.executable, '-I', SANDBOX, program, *args], env=self.env, cwd=self.home,
                                stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE, **options)

    def wacli_start(self, *args):
        child = self.popen(WACLI)
        child.stdin.write(json.dumps([str(a) for a in args]).encode())
        child.stdin.close()
        child.stdin = None  # communicate() would flush it again.
        return child

    def wacli(self, *args):
        """Return (exit status, data or None, stderr text). Stdout must be one success envelope or empty."""
        return finish(self.wacli_start(*args))

    def read(self, store, *args):
        status, data, err = self.wacli('--read-only', '--json', '--store', store, *args)
        if status:
            raise AssertionError((args, status, err))
        return data

    def store(self, name, *, linked=True):
        """Let the real binary create the schema, then add a few synthetic rows."""
        path = self.home / name
        status, _, err = self.wacli('--json', '--store', path, 'store', 'stats')
        if status:
            raise AssertionError((status, err))
        with contextlib.closing(sqlite3.connect(path / 'wacli.db')) as db, db:
            db.executemany('INSERT INTO chats(jid,kind,name,last_message_ts) VALUES(?,?,?,?)',
                           [(ALICE, 'dm', 'Synthetic Alice', START + 2), (GROUP, 'group', 'Synthetic Group', START + 3)])
            db.execute('INSERT INTO groups(jid,name,created_ts,updated_at) VALUES(?,?,?,?)',
                       (GROUP, 'Synthetic Group', START, START))
        add_message(path, FIRST, 0, f'first in {name}')
        add_message(path, REPLY, 1, 'an answer', me=True, quoting=FIRST)
        add_message(path, LAST, 2, 'line one\nline two 👋')
        add_message(path, IN_GROUP, 3, 'in the group', chat=GROUP)
        if linked:
            with contextlib.closing(sqlite3.connect(path / 'session.db')) as db, db:
                db.execute('CREATE TABLE whatsmeow_device(jid TEXT)')
                db.execute('INSERT INTO whatsmeow_device VALUES(?)', (f'{OWN}:1@s.whatsapp.net',))
            (path / 'session.db').chmod(0o600)
        return path

    def files_with(self, text):
        return [str(p.relative_to(self.home)) for p in self.home.rglob('*')
                if p.is_file() and text.encode() in p.read_bytes()]


def finish(child, timeout=20):
    try:
        out, err = child.communicate(timeout=timeout)
    except subprocess.TimeoutExpired:
        child.kill()
        child.communicate()
        raise
    data = None
    if out:
        reply = json.loads(out)
        if reply['success'] is not True or reply['error'] is not None:
            raise AssertionError(reply)
        data = reply['data']
    return child.returncode, data, err.decode()


def add_message(store, key, offset, text, *, chat=ALICE, me=False, quoting=None):
    with contextlib.closing(sqlite3.connect(store / 'wacli.db')) as db, db:
        db.execute('INSERT INTO messages(chat_jid,msg_id,sender_jid,sender_name,ts,from_me,text,display_text,'
                   'quoted_msg_id,quoted_sender_jid) VALUES(?,?,?,?,?,?,?,?,?,?)',
                   (chat, key, '' if me else ALICE, 'me' if me else 'Synthetic Alice', START + offset, int(me),
                    text, text, quoting, ALICE if quoting else None))


def lock_held(store):
    if not (store / 'LOCK').exists():
        return False
    with open(store / 'LOCK', 'r+') as lock:
        try:
            fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            return True
    return False


class Owner:
    """Own one synthetic store the way a running sync does. `requests` holds every line received.

    send and health are ok, refuse, unsupported, lost (close without a reply) or hang (never reply).
    health can also be offline or stranger, another sync's reply. A deaf owner has no socket.
    """

    def __init__(self, store, send='ok', health='ok', *, deaf=False):
        self.path, self.send, self.health = store / '.send.sock', send, health
        self.requests, self.held, self.received = [], [], threading.Event()
        self.server = None
        self.lock = open(store / 'LOCK', 'a+')
        try:
            os.chmod(self.lock.name, 0o600)
            fcntl.flock(self.lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.lock.truncate(0)
            self.lock.write(f'pid={os.getpid()}\nacquired_at=2026-01-01T00:00:00Z\n')
            self.lock.flush()
            if not deaf:
                self.path.unlink(missing_ok=True)
                self.server = socket.socket(socket.AF_UNIX)
                self.server.bind(str(self.path))
                os.chmod(self.path, 0o600)
                self.server.listen(8)
                self.thread = threading.Thread(target=self.serve, daemon=True)
                self.thread.start()
        except BaseException:
            if self.server:
                self.server.close()
            self.lock.close()
            raise

    def __enter__(self):
        return self

    def __exit__(self, *_):
        self.crash()
        self.path.unlink(missing_ok=True)

    def crash(self):
        """Stop like a killed process: the lock goes and the socket file stays."""
        if self.server:
            with contextlib.suppress(OSError):
                self.server.shutdown(socket.SHUT_RDWR)
            self.server.close()
            self.thread.join(5)
            if self.thread.is_alive():
                raise AssertionError('the stand-in did not stop')
            self.server = None
        while self.held:
            self.held.pop().close()
        self.lock.close()

    @property
    def sends(self):
        return [r for r in self.requests if r.get('kind') != 'sync_health']

    def serve(self):
        while True:
            try:
                conn, _ = self.server.accept()
            except OSError:
                return
            conn.settimeout(5)
            with contextlib.suppress(OSError), conn.makefile('rb') as lines:
                line = lines.readline()
                if line:  # An empty connection is a probe.
                    request = json.loads(line)
                    probe = request['kind'] == 'sync_health'
                    self.requests.append(request)
                    if not probe:
                        self.received.set()
                    if (self.health if probe else self.send) == 'hang':
                        self.held.append(conn)
                        continue
                    reply = self.reply(request, probe)
                    if reply:
                        conn.sendall(json.dumps(reply).encode() + b'\n')
            conn.close()

    def reply(self, request, probe):
        mode = self.health if probe else self.send
        if mode == 'lost':
            return None
        if mode == 'refuse':
            return {'ok': False, 'error': 'request timed out in the send queue before dispatch; it was not sent'}
        if mode == 'unsupported':
            return {'ok': False, 'error': f'unsupported send kind "{request["kind"]}"'}
        if probe:
            if mode == 'offline':
                return {'ok': False, 'error': 'sync transport health failed: not connected'}
            nonce = '0' * 32 if mode == 'stranger' else request['health_nonce']
            return {'ok': True, 'health': {'version': 1, 'nonce': nonce, 'connection_generation': 7,
                                           'scope': 'transport'}}
        if request['version'] != 1 or request['deadline_unix_ms'] <= time.time() * 1000:
            return {'ok': False, 'error': 'the request does not match protocol version 1; it was not sent'}
        return {'ok': True, 'sent': True, 'to': request['to'], 'id': f'3EB0555010000000{len(self.requests):04X}'}


class Worker:
    """The real worker on one socket as stdin and stdout, in a folder with linked_helper.py beside it."""

    def __init__(self, case, box, **plan):
        self.app = Path(tempfile.mkdtemp(prefix='wba-', dir='/tmp'))
        case.addCleanup(shutil.rmtree, self.app)
        shutil.copy(WORKER, self.app / 'wblood-connector')
        shutil.copyfile(QA / 'linked_helper.py', self.app / 'wblood-wacli')
        (self.app / 'wblood-wacli').chmod(0o700)
        (self.app / 'plan.json').write_text(json.dumps(
            {'qa': str(QA), 'wacli': str(WACLI), 'codes': [], 'code_seconds': 0.2, 'scanned': True, **plan}))
        self.root = box.home / 'Library' / 'Application Support' / 'WhatsBlood Live'
        self.box, self.gen, self.seen, self.buffer = box, 0, [], b''
        self.start()
        case.addCleanup(self.close)

    def start(self):
        self.socket, theirs = socket.socketpair()
        self.errors = open(self.app / 'stderr', 'ab')
        self.child = subprocess.Popen([sys.executable, '-I', SANDBOX, self.app / 'wblood-connector'], env=self.box.env,
                                      cwd=self.box.home, stdin=theirs, stdout=theirs, stderr=self.errors,
                                      start_new_session=True)
        theirs.close()

    def close(self):
        """Close the window's end. The worker must leave by itself, with its helpers."""
        if not self.socket:
            return
        self.socket.close()
        self.socket = None
        self.errors.close()
        try:
            # WNOWAIT leaves the exited worker unreaped, so its session ID cannot go to a stranger yet.
            until(lambda: os.waitid(os.P_PID, self.child.pid, os.WEXITED | os.WNOHANG | os.WNOWAIT),
                  'the worker outlived its window', 15)
            until(lambda: not self.helpers(), 'a helper outlived the worker')
        finally:
            for pid in self.helpers():
                with contextlib.suppress(ProcessLookupError):
                    os.kill(pid, signal.SIGKILL)
            self.child.kill()
            status = self.child.wait()
        problems = (status, (self.app / 'stderr').read_text(), self.log('refused.log'))
        if problems != (0, '', []):
            raise AssertionError(problems)

    def log(self, name):
        path = self.app / name
        return path.read_text().splitlines() if path.exists() else []

    def processes(self):
        """The worker, its guards and its helpers as {pid: (command line, environment)}.

        They share the session that start() made. Nothing is opened for any other process.
        """
        session, found = self.child.pid, {}
        if self.child.returncode is not None:
            raise AssertionError('the worker was reaped, so its session ID may be reused')
        for name in os.listdir('/proc'):
            if name.isdigit() and in_session(int(name), session):
                with contextlib.suppress(OSError):
                    folder = os.open(f'/proc/{name}', os.O_RDONLY | os.O_DIRECTORY)
                    try:
                        # The folder stays with one process. Look again in case the ID changed hands.
                        if in_session(int(name), session):
                            found[int(name)] = read_at(folder, 'cmdline'), read_at(folder, 'environ')
                    finally:
                        os.close(folder)
        return found

    def helpers(self):
        return self.processes().keys() - {self.child.pid}

    def ask(self, op, **fields):
        if op in ('pair', 'existing', 'resume', 'reconnect'):
            self.gen += 1
        self.socket.sendall(json.dumps({'op': op, 'gen': self.gen, **fields}).encode() + b'\n')

    def next(self, timeout):
        self.socket.settimeout(max(timeout, 0.01))
        while b'\n' not in self.buffer:
            data = self.socket.recv(1 << 16)
            if not data:
                raise AssertionError('the worker closed its socket')
            self.buffer += data
        line, _, self.buffer = self.buffer.partition(b'\n')
        event = json.loads(line)
        self.seen.append(event)
        return event

    def wait(self, name, timeout=15, **fields):
        """Return the next event with this name and these fields. Any other error event is a failure."""
        wanted, end = {'event': name, 'gen': self.gen, **fields}, time.monotonic() + timeout
        while True:
            try:
                event = self.next(end - time.monotonic())
            except TimeoutError:
                raise AssertionError(f'no {wanted} in {self.names()}') from None
            if wanted.items() <= event.items():
                return event
            if event['event'] == 'error':
                raise AssertionError((wanted, event))

    def names(self):
        """Event names in order, without repeats."""
        return [e['event'] for i, e in enumerate(self.seen) if not i or self.seen[i - 1]['event'] != e['event']]


def in_session(pid, session):
    try:
        return os.getsid(pid) == session
    except OSError:
        return False


def read_at(folder, name):
    with open(os.open(name, os.O_RDONLY, dir_fd=folder), 'rb') as file:
        return file.read()


def until(check, problem, timeout=10):
    end = time.monotonic() + timeout
    while not check():
        if time.monotonic() > end:
            raise AssertionError(problem)
        time.sleep(0.02)
