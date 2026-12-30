"""Private per-run state for the real Blood executables. No user's data here."""
import contextlib
import json
import os
from pathlib import Path
import shutil
import socket
import sqlite3
import subprocess
import tempfile
import time

ROOT = Path(__file__).resolve().parents[1]
BUILD = ROOT / 'build'
ART = ROOT / 'artifacts'


def wait_until(predicate, timeout=5.0, fail='timed out'):
    end = time.monotonic() + timeout
    while time.monotonic() < end:
        v = predicate()
        if v:
            return v
        time.sleep(0.01)
    raise AssertionError(fail)


def stop(p):
    if p is None:
        return
    if p.poll() is None:
        p.terminate()
    try:
        p.wait(timeout=3)
    except subprocess.TimeoutExpired:
        p.kill()
        p.wait()
        raise AssertionError('subprocess ignored termination')
    finally:
        for pipe in (p.stdout, p.stderr, p.stdin):
            if pipe:
                pipe.close()


def exchange(path, payload):
    """Send down a Unix socket without running the CLI (independent verifier)."""
    with socket.socket(socket.AF_UNIX) as sock:
        sock.settimeout(4)
        sock.connect(str(path))
        sock.sendall(payload + b'\n')
        with sock.makefile('rb') as reply:
            line = reply.readline(4 * 1024 * 1024)
            assert line.endswith(b'\n'), repr(line[:150])
            return json.loads(line)


class Instance:
    def __init__(self, path):
        self.home = Path(path)
        self.socket = path + '/ipc'
        self.db = self.home / 'qa.sqlite'
        self.client = (BUILD / 'wblood',)
        self.env = {k: v for k, v in os.environ.items() if not k.startswith('WBLOOD_')}
        # An older build ignores these settings. A disposable HOME keeps it off the owner's archive.
        self.env.update(HOME=str(self.home), WBLOOD_SOCKET=self.socket, WBLOOD_VOICE=str(BUILD / 'voice.wav'),
                        WBLOOD_DATA_HOME=str(self.home / 'appdata'))
        self.daemon = None

    def start(self):
        if not self.db.exists():
            shutil.copyfile(BUILD / 'seed.sqlite', self.db)
        with (self.home / 'daemon.log').open('ab') as log:
            self.daemon = subprocess.Popen([BUILD / 'wblood-engine', '--db', self.db, '--socket', self.socket],
                                           env=self.env, stdout=subprocess.DEVNULL, stderr=log)
        def ready():
            if self.daemon.poll() is not None:
                raise RuntimeError('engine stopped: ' + (self.home / 'daemon.log').read_text()[-500:])
            if not Path(self.socket + '.agent').is_socket():
                return False
            try:
                return self.req('status', agent_port=True).get('ok')
            except (FileNotFoundError, ConnectionRefusedError):
                return False
        wait_until(ready, fail='agent endpoint failed to start')
        return self

    def close(self):
        stop(self.daemon)
        self.daemon = None

    def req(self, op, agent_port=False, **fields):
        payload = json.dumps(dict(op=op, **fields), ensure_ascii=False).encode()
        return exchange(self.socket + ('.agent' if agent_port else ''), payload)

    def cli(self, *args, stdin='', ok=True):
        p = subprocess.run([*self.client, *map(str, args)], input=stdin, env=self.env,
                           timeout=7, text=True, capture_output=True)
        if ok:
            if p.returncode:
                raise AssertionError((args, p.returncode, p.stdout[:200], p.stderr[:200]))
            obj = json.loads(p.stdout)
            assert obj.get('ok') is True, obj
            return obj
        assert p.returncode != 0, (args, p.stdout[:200])
        return p

    def sql(self, stmt, *values):
        with contextlib.closing(sqlite3.connect(self.db.as_uri() + '?mode=ro', uri=True,
                                              timeout=2)) as con:
            return con.execute(stmt, values).fetchall()


@contextlib.contextmanager
def isolated(launch=True):
    with tempfile.TemporaryDirectory(prefix='wblood-', dir='/tmp') as tmp:
        app = Instance(tmp)
        try:
            if launch:
                app.start()
            yield app
        finally:
            app.close()
