"""Linux source launcher for `wblood --once` and `scripts/headless` on build/wblood and build/wblood-engine.

Follows packaging/src/launcher.c and supervisor.c with the same lock records, crash limit
and exit codes. Linux uses a separate archive and has no Mac window or network sandbox.
"""
import ctypes
import errno
import fcntl
import json
import os
from pathlib import Path
import pwd
import select
import signal
import socket
import sqlite3
import stat
import struct
import subprocess
import sys
import time

ROOT = Path(__file__).resolve().parents[1]
CLI, ENGINE, SEED = ROOT / 'build' / 'wblood', ROOT / 'build' / 'wblood-engine', ROOT / 'build' / 'seed.sqlite'
EXIT_USAGE, EXIT_NO_ENGINE, EXIT_LAUNCH, EXIT_BUSY = 64, 69, 70, 75
STARTUP, HANDOVER, QUEUE, STOP = 20, 12, 30, 5
SOCKET_MAX = 96
ARCHIVE, DATA_LOCK, LOG = 'whatsblood.sqlite', 'whatsblood.lock', 'whatsblood-engine.log'
LOG_HEAD, LOG_LIMIT = b'wblood engine log\n', 1 << 20
PR_SET_PDEATHSIG, RENAME_NOREPLACE = 1, 1
libc = ctypes.CDLL(None, use_errno=True)
mode = None
stop_requested = False
caller_umask = 0o022


class Refuse(Exception):
    def __init__(self, code, message):
        super().__init__(message)
        self.code = code


def report(code, message):
    if mode == 'once':
        name = {EXIT_BUSY: 'busy', EXIT_NO_ENGINE: 'session_required'}.get(code, 'launch_failed')
        line = json.dumps(dict(ok=False, error=name, detail=message), ensure_ascii=False)
    else:
        line = 'WhatsBlood: ' + message
    try:
        os.write(2, (line + '\n').encode())
    except OSError:
        pass


def now():
    return time.monotonic()


def proc_start(pid):
    if pid <= 0:
        return None
    try:
        fields = Path('/proc', str(pid), 'stat').read_text().rsplit(')', 1)[1].split()
    except (OSError, IndexError):
        return None
    return None if fields[0] in 'ZXx' else int(fields[19])


class Proc:
    def __init__(self, pid=0, start=0):
        self.pid, self.start = pid, start

    @classmethod
    def of(cls, pid):
        return cls(pid, proc_start(pid) or 0)

    def alive(self):
        return self.pid > 0 and proc_start(self.pid) == self.start

    def __eq__(self, other):
        return (self.pid, self.start) == (other.pid, other.start)


class Session:
    def __init__(self):
        self.ui, self.supervisor, self.engine, self.once = Proc(), Proc(), Proc(), 0

    def write(self, *fds):
        text = 'wblood1 %d %d 0 %d %d 0 %d %d 0 %d' % (self.ui.pid, self.ui.start, self.supervisor.pid,
                                                   self.supervisor.start, self.engine.pid, self.engine.start, self.once)
        for fd in fds:
            if os.pwrite(fd, (text.ljust(255) + '\n').encode(), 0) != 256:
                raise Refuse(EXIT_LAUNCH, 'Cannot save the session record.')

    @classmethod
    def read(cls, fd):
        cols = os.pread(fd, 256, 0).decode('ascii', 'replace').split()
        if len(cols) != 11 or cols[0] != 'wblood1' or not all(c.isdigit() for c in cols[1:]):
            return None
        n = [int(c) for c in cols[1:]]
        s = cls()
        s.ui, s.supervisor, s.engine, s.once = Proc(n[0], n[1]), Proc(n[3], n[4]), Proc(n[6], n[7]), n[9]
        return s


def plain_absolute(path, label):
    leaf = path.rsplit('/', 1)[-1]
    if (not path.startswith('/') or len(path) < 2 or path.endswith('/') or '//' in path or '/../' in path
            or '/./' in path or leaf in ('.', '..')):
        raise Refuse(EXIT_LAUNCH, '%s %s is not a plain absolute path.' % (label, path))


def choose_paths():
    home = os.environ.get('HOME', '')
    if not home.startswith('/'):
        home = pwd.getpwuid(os.getuid()).pw_dir
    data = os.environ.get('WBLOOD_DATA_HOME') or home + '/.whatsblood-offline'
    sock = os.environ.get('WBLOOD_SOCKET') or '/tmp/wblood-demo-%d/ipc' % os.getuid()
    if len(sock.encode()) >= SOCKET_MAX:
        raise Refuse(EXIT_LAUNCH, 'WBLOOD_SOCKET must be shorter than %d bytes.' % SOCKET_MAX)
    if not sock.startswith('/') or sock.endswith('/'):
        raise Refuse(EXIT_LAUNCH, 'WBLOOD_SOCKET must be an absolute path to a socket.')
    plain_absolute(data, 'WBLOOD_DATA_HOME')
    return home, data, sock


def resolved(path):
    parent, leaf = path.rsplit('/', 1)
    return os.path.join(os.path.realpath(parent or '/'), leaf)


def trusted_ancestors(real):
    parts = real.split('/')
    for i in range(1, len(parts) + 1):
        prefix = '/'.join(parts[:i]) or '/'
        try:
            st = os.lstat(prefix)
        except OSError as e:
            raise Refuse(EXIT_LAUNCH, 'Cannot inspect %s: %s.' % (prefix, e.strerror))
        if (not stat.S_ISDIR(st.st_mode) or st.st_uid not in (0, os.getuid())
                or (st.st_mode & 0o022 and not st.st_mode & stat.S_ISVTX)):
            raise Refuse(EXIT_LAUNCH, '%s can be changed by other users.' % prefix)


def open_private_dir(path, create):
    plain_absolute(path, 'The folder')
    parent, leaf = path.rsplit('/', 1)
    real = os.path.realpath(parent or '/')
    trusted_ancestors(real)
    parent_fd = os.open(real, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC)
    try:
        if create:
            try:
                os.mkdir(leaf, 0o700, dir_fd=parent_fd)
            except FileExistsError:
                pass
        try:
            fd = os.open(leaf, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=parent_fd)
        except OSError as e:
            if e.errno in (errno.ELOOP, errno.ENOTDIR):
                raise Refuse(EXIT_LAUNCH, '%s is a symlink or not a folder.' % path)
            raise Refuse(EXIT_LAUNCH, 'Cannot open %s: %s.' % (path, e.strerror))
    finally:
        os.close(parent_fd)
    st = os.fstat(fd)
    if st.st_uid != os.getuid() or st.st_mode & 0o077:
        os.close(fd)
        raise Refuse(EXIT_LAUNCH, '%s must belong to you and be closed to other users (mode 700).' % path)
    return fd


def open_private_file(dirfd, name, flags):
    try:
        fd = os.open(name, flags | os.O_NOFOLLOW | os.O_NONBLOCK | os.O_CLOEXEC, 0o600, dir_fd=dirfd)
    except FileNotFoundError:
        raise
    except FileExistsError:
        raise
    except OSError as e:
        raise Refuse(EXIT_LAUNCH, '%s is a symlink.' % name if e.errno == errno.ELOOP
                     else 'Cannot open %s: %s.' % (name, e.strerror))
    st = os.fstat(fd)
    if not stat.S_ISREG(st.st_mode) or st.st_uid != os.getuid() or st.st_nlink > 1:
        os.close(fd)
        raise Refuse(EXIT_LAUNCH, '%s is not a private file.' % name)
    return fd


def same_file(fd, dirfd, name):
    try:
        named = os.stat(name, dir_fd=dirfd, follow_symlinks=False)
    except FileNotFoundError:
        return False
    held = os.fstat(fd)
    return (held.st_dev, held.st_ino) == (named.st_dev, named.st_ino)


def install(dirfd, fd, partial, name):
    if not same_file(fd, dirfd, partial):
        raise Refuse(EXIT_LAUNCH, 'The temporary file changed. Stopping.')
    if libc.renameat2(dirfd, partial.encode(), dirfd, name.encode(), ctypes.c_uint(RENAME_NOREPLACE)):
        code = ctypes.get_errno()
        raise OSError(code, os.strerror(code))


def new_lock(dirfd, name):
    # Publish the complete record in one step. A simultaneous opener can
    # distinguish our lock from an empty file that happens to share the name.
    pending = '.wblood.%s.lock' % os.urandom(12).hex()
    fd = open_private_file(dirfd, pending, os.O_RDWR | os.O_CREAT | os.O_EXCL)
    try:
        Session().write(fd)
        install(dirfd, fd, pending, name)
    except FileExistsError:
        pass
    finally:
        if same_file(fd, dirfd, pending):
            os.unlink(pending, dir_fd=dirfd)
        os.close(fd)


def lock_file(dirfd, name):
    """The held descriptor, or None while another process holds it."""
    for _ in range(100):
        try:
            fd = open_private_file(dirfd, name, os.O_RDWR)
        except FileNotFoundError:
            new_lock(dirfd, name)
            continue
        try:
            fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
        except BlockingIOError:
            os.close(fd)
            return None
        if same_file(fd, dirfd, name):
            if os.fstat(fd).st_size == 256 and Session.read(fd) is not None:
                return fd
            os.close(fd)
            raise Refuse(EXIT_LAUNCH, '%s was not written by WhatsBlood. It was left unchanged.' % name)
        os.close(fd)
    raise Refuse(EXIT_LAUNCH, 'Cannot lock %s.' % name)


def peek(dirfd, name):
    try:
        fd = open_private_file(dirfd, name, os.O_RDONLY)
    except (FileNotFoundError, Refuse):
        return None
    try:
        return Session.read(fd)
    finally:
        os.close(fd)


def take_lock(dirfd, name, join, limit):
    """Waits out a closing or one-command session. A lasting one is returned, or refused."""
    start = now()
    while True:
        fd = lock_file(dirfd, name)
        if fd is not None:
            return fd, None
        other = peek(dirfd, name)
        in_use = other is not None and other.ui.alive()
        if in_use and not other.once:
            if not join:
                raise Refuse(EXIT_BUSY, 'WhatsBlood is already running with this archive or socket.')
            return None, other
        if now() - start > limit:
            raise Refuse(EXIT_BUSY, 'An agent command is still using this archive or socket.' if in_use
                         else 'The previous WhatsBlood session has not closed yet.')
        time.sleep(0.02)


def answers(path, pid):
    try:
        with socket.socket(socket.AF_UNIX) as s:
            s.settimeout(1)
            s.connect(path)
            peer, uid, _ = struct.unpack('3i', s.getsockopt(socket.SOL_SOCKET, socket.SO_PEERCRED, 12))
            if uid != os.getuid() or peer != pid:
                return False
            s.sendall(b'{"op":"status"}\n')
            reply = b''
            while not reply.endswith(b'\n') and len(reply) < 4096:
                chunk = s.recv(4096)
                if not chunk:
                    break
                reply += chunk
        result = json.loads(reply)
        return isinstance(result, dict) and result.get('ok') is True
    except (OSError, ValueError):
        return False


def check_socket_paths(dirfd, sock, previous):
    # Only the engine may replace a stale endpoint. Never send a command to
    # an unknown listener, even one with the same owner.
    for path in (sock, sock + '.agent'):
        name = os.path.basename(path)
        try:
            st = os.stat(name, dir_fd=dirfd, follow_symlinks=False)
        except FileNotFoundError:
            continue
        if not stat.S_ISSOCK(st.st_mode) or st.st_uid != os.getuid():
            raise Refuse(EXIT_LAUNCH, '%s exists and is not a WhatsBlood socket.' % name)
        if previous and previous.engine.pid and not previous.engine.alive():
            with socket.socket(socket.AF_UNIX) as probe:
                probe.settimeout(0.25)
                if probe.connect_ex(path) == errno.ECONNREFUSED:
                    continue
        raise Refuse(EXIT_BUSY, '%s already exists. Choose another WBLOOD_SOCKET.' % path)


def is_archive(fd):
    # All supported seeds already have these tables in the main file. An
    # immutable connection cannot create a journal alongside a foreign DB.
    if os.pread(fd, 16, 0) != b'SQLite format 3\0':
        return False
    try:
        db = sqlite3.connect('file:/proc/self/fd/%d?immutable=1&mode=ro' % fd, uri=True)
        try:
            names = {name for name, in db.execute("SELECT name FROM sqlite_master WHERE type='table'")}
            return {'messages', 'chats', 'drafts', 'events', 'message_fts'} <= names
        finally:
            db.close()
    except sqlite3.Error:
        return False


def prepare_archive(dirfd):
    """Creates the archive from the seed once. An existing archive is only ever checked."""
    leftover = None
    for name in (ARCHIVE + '-wal', ARCHIVE + '-shm', ARCHIVE + '-journal'):
        try:
            os.close(open_private_file(dirfd, name, os.O_RDONLY))
            leftover = name
        except FileNotFoundError:
            pass
    try:
        fd = open_private_file(dirfd, ARCHIVE, os.O_RDONLY)
    except FileNotFoundError:
        fd = None
    if fd is not None:
        try:
            if not is_archive(fd):
                raise Refuse(EXIT_LAUNCH, '%s is damaged or is not a WhatsBlood archive. It was left unchanged.' % ARCHIVE)
            os.fchmod(fd, 0o600)
        finally:
            os.close(fd)
        return
    if leftover:
        raise Refuse(EXIT_LAUNCH, '%s is missing but %s remains. Nothing was changed.' % (ARCHIVE, leftover))
    try:
        seed = os.open(SEED, os.O_RDONLY | os.O_CLOEXEC)
    except OSError:
        raise Refuse(EXIT_LAUNCH, 'build/seed.sqlite is missing. Build it with make seed.')
    try:
        if not stat.S_ISREG(os.fstat(seed).st_mode) or not is_archive(seed):
            raise Refuse(EXIT_LAUNCH, 'build/seed.sqlite is damaged.')
        partial = '.whatsblood.sqlite.%s.partial' % os.urandom(12).hex()
        fd = open_private_file(dirfd, partial, os.O_RDWR | os.O_CREAT | os.O_EXCL)
        size = os.fstat(seed).st_size
        try:
            copied = 0
            while copied < size:
                n = os.sendfile(fd, seed, copied, size - copied)
                if n == 0:
                    break
                copied += n
            os.fsync(fd)
            if os.fstat(fd).st_size != size:
                raise OSError(errno.EIO, 'short copy')
            install(dirfd, fd, partial, ARCHIVE)
        except OSError as e:
            if same_file(fd, dirfd, partial):
                os.unlink(partial, dir_fd=dirfd)
            raise Refuse(EXIT_LAUNCH, 'Could not create the sample archive: %s.' % (e.strerror or e))
        finally:
            os.close(fd)
        os.fsync(dirfd)
    finally:
        os.close(seed)


def open_log(dirfd):
    try:
        log = open_private_file(dirfd, LOG, os.O_RDWR | os.O_APPEND | os.O_CREAT | os.O_EXCL)
    except FileExistsError:
        log = open_private_file(dirfd, LOG, os.O_RDWR | os.O_APPEND)
        if os.pread(log, len(LOG_HEAD), 0) != LOG_HEAD:
            os.close(log)
            raise Refuse(EXIT_LAUNCH, '%s was not written by WhatsBlood. It was left unchanged.' % LOG)
    if os.fstat(log).st_size > LOG_LIMIT:
        os.ftruncate(log, 0)
    if os.fstat(log).st_size == 0:
        os.write(log, LOG_HEAD)
    return log


class Owner:
    """Holds both locks, owns one engine and cleans up after it."""

    def __init__(self, data_dir, socket_dir, sock, lock_name, data_lock, socket_lock, session):
        self.data_dir, self.socket_dir, self.sock, self.lock_name = data_dir, socket_dir, sock, lock_name
        self.data_lock, self.socket_lock, self.session = data_lock, socket_lock, session
        self.engine = None
        self.endpoints = {}

    def record(self):
        self.session.write(self.socket_lock, self.data_lock)

    def start_engine(self, log, watched=None):
        parent = os.getpid()

        def die_with_parent():
            libc.prctl(PR_SET_PDEATHSIG, ctypes.c_ulong(signal.SIGTERM), 0, 0, 0)
            if os.getppid() != parent:
                os._exit(1)
        env = dict(HOME=os.environ.get('HOME', '/'), PATH='/usr/bin:/bin', LANG='C.UTF-8')
        archive = os.path.join(os.readlink('/proc/self/fd/%d' % self.data_dir), ARCHIVE)
        self.engine = subprocess.Popen([str(ENGINE), '--db', archive, '--socket', self.sock], env=env,
                                       stdin=subprocess.DEVNULL, stdout=log, stderr=log,
                                       pass_fds=(self.data_lock, self.socket_lock), start_new_session=True,
                                       preexec_fn=die_with_parent)
        self.session.engine = Proc.of(self.engine.pid)
        self.record()
        limit = now() + STARTUP
        while len(self.endpoints) < 2:
            if stop_requested or (watched and not watched.alive()):
                raise Refuse(EXIT_LAUNCH, 'Stopped before the engine was ready.')
            if self.engine.poll() is not None:
                raise Refuse(EXIT_LAUNCH, 'The engine did not start. Details are in %s next to the archive.' % LOG)
            if now() > limit:
                raise Refuse(EXIT_LAUNCH, 'The engine did not answer in time.')
            for path in (self.sock, self.sock + '.agent'):
                name = os.path.basename(path)
                if name in self.endpoints:
                    continue
                try:
                    fd = os.open(name, os.O_PATH | os.O_NOFOLLOW | os.O_CLOEXEC, dir_fd=self.socket_dir)
                except FileNotFoundError:
                    break
                if stat.S_ISSOCK(os.fstat(fd).st_mode) and answers(path, self.engine.pid) and same_file(fd, self.socket_dir, name):
                    self.endpoints[name] = fd
                else:
                    os.close(fd)
            if len(self.endpoints) == 2:
                break
            time.sleep(0.02)

    def stop_engine(self):
        if self.engine and self.engine.poll() is None:
            self.engine.terminate()
            try:
                self.engine.wait(STOP)
            except subprocess.TimeoutExpired:
                self.engine.kill()
                self.engine.wait()
        for name, fd in self.endpoints.items():
            try:
                if same_file(fd, self.socket_dir, name):
                    os.unlink(name, dir_fd=self.socket_dir)
            except FileNotFoundError:
                pass
            finally:
                os.close(fd)
        self.endpoints.clear()

    def close(self):
        self.stop_engine()
        self.session = Session()
        self.record()
        if same_file(self.socket_lock, self.socket_dir, self.lock_name):
            os.unlink(self.lock_name, dir_fd=self.socket_dir)
        os.close(self.socket_lock)
        os.close(self.data_lock)


def wait_any(fds, timeout=None):
    while True:
        try:
            return select.select(fds, [], [], timeout)[0]
        except InterruptedError:
            continue


def on_stop(signals):
    wake_r, wake_w = socket.socketpair()
    wake_w.setblocking(False)
    signal.set_wakeup_fd(wake_w.fileno(), warn_on_full_buffer=False)

    def handler(signum, frame):
        global stop_requested
        stop_requested = True
    for s in signals:
        signal.signal(s, handler)
    return wake_r, wake_w


def exec_cli(sock, args):
    env = dict(os.environ, WBLOOD_SOCKET=sock)
    os.umask(caller_umask)
    os.execve(CLI, [str(CLI), *args], env)


def watch_once(owner, ui, status_w):
    """The forked process that outlives the command, then stops its engine."""
    code = 0
    try:
        os.setsid()
        wake_r, wake_w = on_stop((signal.SIGTERM, signal.SIGINT, signal.SIGHUP))
        null = os.open('/dev/null', os.O_RDWR)
        log = open_log(owner.data_dir)
        os.dup2(null, 0)
        os.dup2(null, 1)
        os.dup2(log, 2)
        ui_fd = os.pidfd_open(ui.pid)
        if not ui.alive():
            raise Refuse(EXIT_LAUNCH, 'The command stopped first.')
        owner.session.supervisor = Proc.of(os.getpid())
        owner.start_engine(log, watched=ui)
        os.write(status_w, b'ready\n')
        os.close(status_w)
        status_w = None
        engine_fd = os.pidfd_open(owner.engine.pid)
        while not stop_requested:
            ready = wait_any([ui_fd, engine_fd, wake_r])
            if ui_fd in ready:
                break
            if engine_fd in ready:
                os.close(engine_fd)
                owner.engine.wait()
                owner.stop_engine()
                # Keep both locks until the original command exits, even if
                # it's still reading stdin. It must never reach the next archive.
                wait_any([ui_fd, wake_r])
                break
    except Refuse as e:
        if status_w is not None:
            os.write(status_w, (str(e) + '\n').encode())
        code = 1
    except BaseException as e:
        if status_w is not None:
            os.write(status_w, ('The engine watcher failed: %r\n' % e).encode())
        code = 1
    finally:
        try:
            owner.close()
        finally:
            os._exit(code)


def once(args, sock, data_dir, socket_dir, lock_name):
    agent = sock + '.agent'
    start = now()
    while True:
        data_lock, host = take_lock(data_dir, DATA_LOCK, True, QUEUE)
        if data_lock is not None:
            break
        other = peek(socket_dir, lock_name)
        if other is not None and other.ui == host.ui:
            if host.engine.pid and answers(agent, host.engine.pid):
                exec_cli(sock, args)
        else:
            again = peek(data_dir, DATA_LOCK)
            if again is not None and again.ui == host.ui:
                raise Refuse(EXIT_BUSY, 'This archive is open in a WhatsBlood session on another socket.')
        if now() - start > STARTUP:
            raise Refuse(EXIT_BUSY, 'The running WhatsBlood session is not answering.')
        time.sleep(0.02)
    if args[0] == 'watch':
        os.close(data_lock)
        raise Refuse(EXIT_NO_ENGINE, 'watch needs a running session. Start one with ./scripts/headless.')
    owner = claim(data_dir, socket_dir, sock, lock_name, data_lock, once=1)
    status_r, status_w = os.pipe()
    ui = owner.session.ui
    if os.fork() == 0:
        os.close(status_r)
        watch_once(owner, ui, status_w)
    os.close(status_w)
    os.close(owner.data_lock)
    os.close(owner.socket_lock)
    reply = b''
    limit = now() + STARTUP + STOP
    while not reply.endswith(b'\n') and now() < limit:
        if not wait_any([status_r], limit - now()):
            break
        chunk = os.read(status_r, 1024)
        if not chunk:
            break
        reply += chunk
    os.close(status_r)
    if reply != b'ready\n':
        text = reply.decode(errors='replace').strip() or 'The engine did not start.'
        raise Refuse(EXIT_LAUNCH, text)
    exec_cli(sock, args)


def claim(data_dir, socket_dir, sock, lock_name, data_lock, once):
    """With the archive lock held, takes the socket and prepares the archive."""
    try:
        socket_lock, _ = take_lock(socket_dir, lock_name, False, QUEUE if once else HANDOVER)
    except BaseException:
        os.close(data_lock)
        raise
    session = Session()
    session.ui, session.once = Proc.of(os.getpid()), once
    owner = Owner(data_dir, socket_dir, sock, lock_name, data_lock, socket_lock, session)
    try:
        check_socket_paths(socket_dir, sock, Session.read(socket_lock))
        owner.record()
        prepare_archive(data_dir)
    except BaseException:
        owner.close()
        raise
    return owner


def headless(sock, data_dir, socket_dir, lock_name):
    # signal.set_wakeup_fd only borrows a descriptor. Losing the writer
    # makes the other end report EOF continuously, spinning an idle launcher.
    wake_r, wake_w = on_stop((signal.SIGTERM, signal.SIGINT, signal.SIGHUP))
    data_lock, _ = take_lock(data_dir, DATA_LOCK, False, HANDOVER)
    owner = claim(data_dir, socket_dir, sock, lock_name, data_lock, once=0)
    crashes = []
    archive = None
    try:
        owner.session.supervisor = owner.session.ui
        archive = open_private_file(data_dir, ARCHIVE, os.O_RDONLY)
        first = True
        while not stop_requested:
            if not first:
                if not same_file(archive, data_dir, ARCHIVE):
                    raise Refuse(EXIT_LAUNCH, 'The archive changed during recovery. Stopping.')
                check_socket_paths(socket_dir, sock, None)
                prepare_archive(data_dir)
            log = open_log(data_dir)
            try:
                owner.start_engine(log)
            finally:
                os.close(log)
            if first and not stop_requested:
                first = False
                try:
                    print('ready ' + sock, flush=True)
                except OSError:
                    pass
            engine_fd = os.pidfd_open(owner.engine.pid)
            try:
                while not stop_requested and engine_fd not in wait_any([engine_fd, wake_r]):
                    pass
            finally:
                os.close(engine_fd)
            if stop_requested:
                break
            owner.engine.wait()
            owner.stop_engine()
            # Match the packaged supervisor's recovery budget.
            stamp = now()
            crashes = [t for t in crashes if stamp - t < 60]
            if len(crashes) >= 3:
                raise Refuse(EXIT_LAUNCH, 'The engine stopped repeatedly. Details are in %s.' % LOG)
            crashes.append(stamp)
            wait_any([wake_r], 0.2)
    finally:
        signal.set_wakeup_fd(-1)
        wake_w.close()
        wake_r.close()
        if archive is not None:
            os.close(archive)
        owner.close()


def main(argv):
    global mode, caller_umask
    if len(argv) < 2 or argv[1] not in ('--once', '--headless'):
        raise Refuse(EXIT_USAGE, 'usage: linux_session.py --once COMMAND ... | --headless')
    mode = argv[1][2:]
    if mode == 'headless' and len(argv) != 2:
        raise Refuse(EXIT_USAGE, '--headless takes no other arguments.')
    caller_umask = os.umask(0o077)
    home, data, sock = choose_paths()
    args = argv[2:]
    if mode == 'once' and (not args or args[0].startswith('-')):
        exec_cli(sock, args)
    for path, what in ((CLI, 'build/wblood'), (ENGINE, 'build/wblood-engine')):
        if not os.path.isfile(path) or not os.access(path, os.X_OK):
            raise Refuse(EXIT_LAUNCH, '%s is missing. Build it with make %s.' % (what, 'cli' if path == CLI else 'engine'))
    real = resolved(data)
    if real in (resolved(home + '/Library/Application Support/WhatsBlood Offline'),):
        raise Refuse(EXIT_LAUNCH, '%s is the Mac app\'s data folder. Use another WBLOOD_DATA_HOME on Linux.' % data)
    if real in (os.path.realpath(ROOT / 'build'), os.path.dirname(os.path.realpath(SEED))):
        raise Refuse(EXIT_LAUNCH, '%s holds the sample seed. Use another WBLOOD_DATA_HOME.' % data)
    data_dir = open_private_dir(data, True)
    socket_dir = open_private_dir(sock.rsplit('/', 1)[0], True)
    lock_name = sock.rsplit('/', 1)[1] + '.lock'
    if mode == 'headless':
        headless(sock, data_dir, socket_dir, lock_name)
        return 0
    once(args, sock, data_dir, socket_dir, lock_name)


if __name__ == '__main__':
    try:
        sys.exit(main(sys.argv))
    except Refuse as e:
        report(e.code, str(e))
        sys.exit(e.code)
    except OSError as e:
        report(EXIT_LAUNCH, 'Cannot run the local session. %s' % e)
        sys.exit(EXIT_LAUNCH)
    except KeyboardInterrupt:
        sys.exit(130)
