"""Run one add-on command and answer its calls through the wblood CLI.

The add-on never receives a socket path. Every call is checked here against the grants for
this run, then becomes one ordinary CLI command.
"""
import json
import os
from pathlib import Path
import select
import signal
import subprocess
import time

from manifest import API, Refusal, search_path, strict_json

SDK = Path(__file__).resolve().parent
LINE_BYTES = 4 * 1024 * 1024
LOG_BYTES = 8192
MAX_CALLS = 1000
MAX_PROPOSALS = 20
GRACE = 5
KEPT_ENV = ('HOME', 'USER', 'LOGNAME', 'TMPDIR', 'TZ', 'LANG', 'LC_ALL', 'LC_CTYPE')

PAGE = dict(chat=int, before=int, limit=int)
METHODS = {
    'status': ('status', {}, ()),
    'chats': ('chats', dict(query=str, limit=int, all=bool), ()),
    'messages': ('messages', dict(PAGE, after=int, around=int), ('chat',)),
    'search': ('search', dict(PAGE, query=str, since=int, until=int), ()),
    'pins': ('pins', PAGE, ()),
    'stars': ('stars', PAGE, ()),
    'media': ('media', PAGE, ()),
    'changes': ('changes', dict(after=int, limit=int), ()),
    'voice': ('voice', {'chat': int, 'global': bool}, ()),
    'propose': ('propose', dict(chat=int, revision=int, key=str, body=str), ('chat', 'revision', 'key', 'body')),
    'proposal': ('propose', dict(key=str), ('key',)),
}
# After any other refusal the CLI guarantees that no draft was saved.
UNSURE = {'timeout', 'bad_response', 'output_failed'}


class Interrupted(BaseException):
    def __init__(self, signum):
        super().__init__(signum)
        self.signum = signum


class CallRefused(Exception):
    def __init__(self, error, detail=''):
        super().__init__(error, detail)
        self.error, self.detail = error, detail


class Expired(Exception):
    pass


class BadOutput(Exception):
    pass


def printable(text):
    """Chat text can hold terminal escapes. Keep only newlines and tabs."""
    return ''.join(c for c in text if c in '\n\t' or not (c < ' ' or '\x7f' <= c <= '\x9f'))


class Broker:
    def __init__(self, client, plugin, permissions, chats, deadline):
        self.client, self.permissions, self.chats, self.deadline = client, permissions, chats, deadline
        self.agent = '%s (%s)' % (plugin.name, plugin.id)
        self.calls = 0
        self.proposals = {}
        self.outages = set()

    def answer(self, method, params):
        self.calls += 1
        if self.calls > MAX_CALLS:
            raise CallRefused('limit_reached', 'one run can make %d calls' % MAX_CALLS)
        self.check(method, params)
        if method == 'propose':
            return self.propose(params)
        if method == 'proposal':
            found = self.cli(['proposal', '--agent=' + self.agent, '--key=' + params['key']])
            self.in_scope(found.get('chat'))
            return found
        if method == 'chats' and self.chats is not None:
            return self.chosen_chats(params)
        args = [method]
        for name, value in params.items():
            if name == 'query' and method == 'search':
                continue
            if value is not False:
                args.append('--' + name if value is True else '--%s=%s' % (name, value))
        if method == 'search' and 'query' in params:
            args += ['--', params['query']]
        found = self.cli(args)
        if method == 'changes' and self.chats is not None:
            found['events'] = [e for e in found['events'] if e.get('chat') in self.chats]
        return found

    def check(self, method, params):
        if method not in METHODS:
            raise CallRefused('unknown_method', 'API %d has %s' % (API, ', '.join(METHODS)))
        permission, allowed, required = METHODS[method]
        if permission not in self.permissions:
            raise CallRefused('not_granted', '%s needs the %s permission' % (method, permission))
        for name, value in params.items():
            if name not in allowed:
                raise CallRefused('bad_args', '%s does not take %s' % (method, ascii(name)[:80]))
            if type(value) is not allowed[name] or (type(value) is int and value < 0):
                kind = {int: 'a positive whole number', str: 'text', bool: 'true or false'}[allowed[name]]
                raise CallRefused('bad_args', '%s must be %s' % (name, kind))
            if type(value) is str and name != 'body' and ('\0' in value or len(value.encode()) > 4000):
                raise CallRefused('bad_args', '%s is too long or not plain text' % name)
        missing = [name for name in required if name not in params]
        if missing:
            raise CallRefused('bad_args', '%s needs %s' % (method, missing[0]))
        if method == 'voice' and params != {'global': True} and (set(params) != {'chat'} or not params['chat']):
            raise CallRefused('bad_args', 'voice takes either a positive chat or global as true')
        if 'chat' in allowed:
            self.in_scope(params.get('chat'))

    def in_scope(self, chat):
        if self.chats is not None and chat not in self.chats:
            raise CallRefused('out_of_scope', 'this run covers only chat %s' % ', '.join(map(str, self.chats)))

    def chosen_chats(self, params):
        limit = params.get('limit', 50)
        if not 1 <= limit <= 100 or ('limit' in params and params.get('all')):
            raise CallRefused('bad_args', 'use either all, or a limit from 1 to 100')
        query = ['--query=' + params['query']] if 'query' in params else []
        found = self.cli(['chats', '--all', *query])
        kept = [c for c in found['chats'] if c['id'] in self.chats]
        if params.get('all'):
            limit = len(kept)
        return dict(found, chats=kept[:limit], has_more=len(kept) > limit)

    def propose(self, params):
        key = params['key']
        earlier = self.proposals.get(key)
        if earlier is None and len(self.proposals) >= MAX_PROPOSALS:
            raise CallRefused('limit_reached', 'one run can propose %d replies' % MAX_PROPOSALS)
        entry = dict(chat=params['chat'], revision=params['revision'], agent=self.agent, key=key)
        # Until the CLI answers, an interrupted run must report that a draft may exist.
        self.proposals[key] = earlier or dict(entry, state='unconfirmed')
        try:
            found = self.cli(['draft', '--chat=%d' % params['chat'], '--revision=%d' % params['revision'],
                              '--agent=' + self.agent, '--key=' + key], params['body'])
        except CallRefused as e:
            if earlier is None and e.error not in UNSURE:
                del self.proposals[key]
            raise
        self.proposals[key] = dict(entry, id=found['id'], state='proposed')
        return found

    def cli(self, args, body=''):
        left = self.deadline - time.monotonic()
        if left <= 0:
            raise Expired
        p = subprocess.Popen([*self.client, *args], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                             stderr=subprocess.PIPE)
        try:
            out, err = p.communicate(body.encode(), timeout=left)
        except subprocess.TimeoutExpired:
            raise Expired
        finally:
            # Ask first: a --once launcher closes its temporary engine on the way out.
            end(p, p.terminate, p.kill)
        try:
            found = strict_json(err if p.returncode else out)
            if p.returncode == 0 and found['ok'] is True:
                del found['ok']
                return found
            error, detail = str(found['error']), str(found.get('detail', ''))
        except (ValueError, KeyError, TypeError):
            error, detail = 'bad_response', 'wblood exited with %d and no valid reply' % p.returncode
        if p.returncode not in (1, 2):
            self.outages.add(error)
        raise CallRefused(error, detail)


def end(p, ask, force):
    """Stop a child that is still running, then collect it and its pipes."""
    try:
        if p.poll() is None:
            ask()
            try:
                p.wait(timeout=GRACE)
            except subprocess.TimeoutExpired:
                force()
                p.wait()
    finally:
        for pipe in (p.stdin, p.stdout, p.stderr):
            try:
                pipe.close()
            except OSError:
                pass


def encoded(message):
    return json.dumps(message, ensure_ascii=False, allow_nan=False).encode() + b'\n'


class Session:
    """The add-on's process, its three pipes and the one message that ends the run."""

    def __init__(self, plugin, broker):
        self.broker = broker
        self.inbox, self.outbox, self.log = bytearray(), bytearray(), bytearray()
        self.final = None
        env = {k: os.environ[k] for k in KEPT_ENV if k in os.environ}
        env.update(PATH=search_path(), WBLOOD_PLUGIN_API=str(API), PYTHONPATH=str(SDK / 'python'),
                   PYTHONDONTWRITEBYTECODE='1')
        try:
            # Its own process group, so a timeout also stops whatever it started.
            self.p = subprocess.Popen(plugin.argv, cwd=plugin.folder, env=env, bufsize=0, start_new_session=True,
                                      stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE)
        except OSError as e:
            raise Refusal('plugin_failed', 'the add-on could not start: %s' % e.strerror, 3)
        self.open = [self.p.stdout, self.p.stderr]
        for pipe in (self.p.stdin, *self.open):
            os.set_blocking(pipe.fileno(), False)

    def signal_group(self, signum):
        try:
            os.killpg(self.p.pid, signum)
        except (ProcessLookupError, PermissionError):
            pass

    def close(self):
        try:
            end(self.p, lambda: self.signal_group(signal.SIGTERM), lambda: self.signal_group(signal.SIGKILL))
        finally:
            self.signal_group(signal.SIGKILL)

    def read(self, pipe):
        try:
            chunk = os.read(pipe.fileno(), 65536)
        except BlockingIOError:
            return False
        if not chunk:
            self.open.remove(pipe)
        elif pipe is self.p.stderr:
            self.log = (self.log + chunk)[-LOG_BYTES:]
        else:
            self.inbox += chunk
        return bool(chunk)

    def write(self):
        try:
            del self.outbox[:os.write(self.p.stdin.fileno(), self.outbox)]
        except BlockingIOError:
            pass
        except BrokenPipeError:
            if self.broker.calls:
                raise BadOutput('it stopped reading before its calls were answered')
            self.outbox.clear()

    def take(self, exited=False):
        """Handle one complete line, if there is one."""
        cut = self.inbox.find(b'\n')
        if cut > LINE_BYTES or (cut < 0 and len(self.inbox) > LINE_BYTES):
            raise BadOutput('one line is larger than %d bytes' % LINE_BYTES)
        if cut < 0:
            return False
        raw = bytes(self.inbox[:cut])
        del self.inbox[:cut + 1]
        if self.final:
            raise BadOutput('it wrote more after its result')
        try:
            message = strict_json(raw)
        except ValueError as e:
            raise BadOutput('stdout must hold one JSON message per line: %s' % e)
        kind = message.get('type') if isinstance(message, dict) else None
        if kind == 'call':
            if exited:
                raise BadOutput('it exited before its calls were answered')
            self.outbox += encoded(self.reply(message))
        elif kind == 'result':
            if set(message) - {'type', 'data', 'text'} or not isinstance(message.get('data'), dict) \
                    or not isinstance(message.get('text', ''), str):
                raise BadOutput('a result has an object in data and optional text')
            self.final = message
        elif kind == 'error':
            if set(message) - {'type', 'error', 'detail'} or not isinstance(message.get('error'), str) \
                    or not message['error'] or not isinstance(message.get('detail', ''), str):
                raise BadOutput('an error has a name in error and optional text in detail')
            self.final = message
        else:
            raise BadOutput('a message type must be call, result or error')
        return True

    def reply(self, message):
        if set(message) - {'type', 'id', 'method', 'params'} or type(message.get('id')) is not int \
                or not isinstance(message.get('method'), str) or not isinstance(message.get('params', {}), dict):
            raise BadOutput('a call has a whole number in id, a method and an object in params')
        reply = dict(type='reply', id=message['id'])
        try:
            return dict(reply, ok=True, result=self.broker.answer(message['method'], message.get('params', {})))
        except CallRefused as e:
            return dict(reply, ok=False, error=e.error, detail=e.detail)

    def follow(self, start):
        self.outbox += encoded(start)
        deadline = self.broker.deadline
        while True:
            # Answer in order, and only once the last answer was read, so memory stays bounded.
            while not self.outbox and self.take():
                if self.final:
                    self.p.stdin.close()
                    deadline = min(deadline, time.monotonic() + GRACE)
            if self.p.poll() is not None:
                if self.outbox and self.broker.calls:
                    raise BadOutput('it exited before its calls were answered')
                break
            left = deadline - time.monotonic()
            if left <= 0:
                raise Expired
            readers = [f for f in self.open if f is self.p.stderr or b'\n' not in self.inbox]
            # A process can exit while something it started keeps its pipes open.
            ready, writable, _ = select.select(readers, [self.p.stdin] if self.outbox else [], [], min(left, 0.1))
            for pipe in ready:
                self.read(pipe)
            if writable:
                self.write()
        for pipe in list(self.open):
            while len(self.inbox) <= 2 * LINE_BYTES and self.read(pipe):
                if time.monotonic() > deadline:
                    raise Expired
        while self.take(exited=True):
            pass
        if self.inbox:
            raise BadOutput('its last line has no newline')


def run(plugin, command, args, client, permissions, chats, seconds):
    broker = Broker(client, plugin, permissions, chats, time.monotonic() + seconds)
    session = Session(plugin, broker)

    def facts():
        found = {}
        if broker.proposals:
            found['proposals'] = list(broker.proposals.values())
        log = printable(session.log.decode('utf-8', 'replace')).strip()
        if log:
            found['log'] = log
        return found

    try:
        try:
            session.follow(dict(type='start', api=API, plugin=plugin.id, command=command, args=args,
                                permissions=permissions, chats=chats))
        finally:
            session.close()
    except Expired:
        late = 'it kept running after its result' if session.final else 'it did not finish in %d seconds' % seconds
        raise Refusal('plugin_timeout', late, 3, **facts())
    except BadOutput as e:
        raise Refusal('bad_plugin_output', str(e), 3, **facts())
    except Interrupted as e:
        raise Refusal('interrupted', 'the add-on was stopped', 128 + e.signum, **facts())
    final, status = session.final, session.p.returncode
    if final and final['type'] == 'error':
        raise Refusal(final['error'][:64], final.get('detail', '')[:2000],
                      3 if final['error'] in broker.outages else 1, **facts())
    if status or not final:
        how = 'signal %d' % -status if status < 0 else 'exit code %d' % status
        raise Refusal('plugin_failed', 'it ended with %s%s' % (how, '' if final else ' and no result'), 3, **facts())
    return dict(final, **facts())
