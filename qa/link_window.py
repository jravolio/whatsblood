"""Link, read and reply in the real window, hidden, with this file as the worker.

A temporary copy of desktop/ is built with link_window.blood as its main.blood, so the real state, Stage
loop, connector_io.c, AppKit composer and GPU frame run, and the shipping app gets no test code. The
worker's end of the private socket stays here: no wblood-connector, no account, no network, no browser,
no clipboard. The QR text is made up, and only its decoded text leaves the window's memory.

usage: python3 -B qa/link_window.py [-v] [--ui PROGRAM] [TEST...]
Needs an Apple silicon Mac. PROGRAM is one that an earlier run left with --keep PROGRAM.
"""
import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import pwd
import select
import shutil
import socket
import subprocess
import sys
import tempfile
import threading
import time
import unittest

ROOT = Path(__file__).resolve().parents[1]
MAC = sys.platform == 'darwin'
RETURN = 0x0D
PRESSED, REPEATED, LET_GO = range(3)
UI = None

CONNECT, NEW, CANCEL = 'Connect WhatsApp', 'Link with a QR code', 'Cancel'
MENU, DISCONNECT, UNLINK, QUIT = 'List options', 'Disconnect', 'Unlink this Mac', 'Quit'
REOPEN, RECONNECT = 'Reopen last account', 'Reconnect'

ALICE, BRUNO, GROUP = '15550100001@s.whatsapp.net', '15550100002@s.whatsapp.net', '120363000000000001@g.us'
START = 1767225600


def chat(key, title, **fields):
    return dict({'id': key, 'title': title, 'preview': 'synthetic', 'ts': START, 'unread': 0, 'group': False,
                 'can_send': True}, **fields)


def message(key, body, **fields):
    return dict({'id': key, 'sender': 'Synthetic', 'body': body, 'ts': START, 'mine': False, 'kind': 'text',
                 'quote': ''}, **fields)


CHATS = [chat(ALICE, 'Alice Synthetic'), chat(BRUNO, 'Bruno Synthetic'), chat(GROUP, 'Synthetic Group', group=True)]
HISTORY = {ALICE: [message('A1', 'Alice wrote this')], BRUNO: [message('B1', 'Bruno wrote this')],
           GROUP: [message('G1', 'The group wrote this')]}


def build(program):
    """Build the harness. Sources and Blood's own output stay in a temporary folder."""
    with tempfile.TemporaryDirectory(prefix='wblood-link-', dir='/tmp') as tmp:
        desktop = Path(tmp) / 'desktop'
        shutil.copytree(ROOT / 'desktop', desktop, ignore=shutil.ignore_patterns('.*', '*_tests.blood'))
        shutil.copyfile(ROOT / 'qa/link_window.blood', desktop / 'main.blood')
        # In one file with native.m, whose window and composers are static.
        with (desktop / 'native.m').open('a') as native:
            native.write('\n#line 1 "link_window.m"\n' + (ROOT / 'qa/link_window.m').read_text())
        subprocess.run([ROOT / 'scripts/blood', 'build', '--release', '-o', program], cwd=desktop, check=True, timeout=900)


@contextlib.contextmanager
def harness(ui=None, keep=None):
    """Set UI to a build of the harness, made here unless `ui` names one."""
    global UI
    with tempfile.TemporaryDirectory(prefix='wblood-link-ui-', dir='/tmp') as out:
        UI = Path(ui or keep or Path(out) / 'link-window').resolve()
        if not ui:
            if not MAC:
                sys.exit('The hidden window needs an Apple silicon Mac.')
            build(UI)
        yield UI


class Silent:
    """Listens where the sample engine would. Nothing in these tests may connect."""

    def __init__(self, path):
        self.calls = 0
        self.server = socket.socket(socket.AF_UNIX)
        self.server.bind(str(path))
        self.server.listen(8)
        threading.Thread(target=self.serve, daemon=True).start()

    def serve(self):
        while True:
            try:
                self.server.accept()[0].close()
            except OSError:
                return
            self.calls += 1


class Window:
    """One hidden window and the worker's end of its link, unless `link` already joins it to a worker."""

    def __init__(self, home, link=None):
        self.data, self.input, self.gen = home / 'appdata', b'', 0
        self.data.mkdir(mode=0o700)
        self.engine = Silent(home / 'ipc')
        self.worker, theirs = (None, link) if link else socket.socketpair()
        env = {'HOME': str(home), 'CFFIXED_USER_HOME': str(home), 'TMPDIR': str(home), 'PATH': '/usr/bin:/bin',
               'LANG': 'en_US.UTF-8', 'TZ': 'UTC', 'WBLOOD_SOCKET': str(home / 'ipc'), 'WBLOOD_DATA_HOME': str(self.data)}
        if not MAC:
            env.update((k, os.environ[k]) for k in ('LD_LIBRARY_PATH', 'VK_DRIVER_FILES', 'XDG_RUNTIME_DIR') if k in os.environ)
        start = ('import os, sys\nos.environ["WBLOOD_UI_LINK"] = f"{sys.argv[1]}:{os.getpid()}"\n'
                 'os.execv(sys.argv[2], sys.argv[2:])')
        self.log = (home / 'window.log').open('w+b')
        self.child = subprocess.Popen([sys.executable, '-I', '-c', start, str(theirs.fileno()), *confined(), str(UI)],
                                      env=env, cwd=home, pass_fds=[theirs.fileno()], stdin=subprocess.PIPE,
                                      stdout=subprocess.PIPE, stderr=self.log)
        theirs.close()
        if self.worker:
            self.worker.setblocking(False)

    def close(self):
        self.child.stdin.close()
        try:
            status = self.child.wait(10)
        except subprocess.TimeoutExpired:
            self.child.kill()
            self.child.wait()
            raise AssertionError('the window did not stop')
        finally:
            self.child.stdout.close()
            if self.worker:
                self.worker.close()
            self.engine.server.close()
            self.log.close()
        if status:
            raise AssertionError(f'the window ended with {status}')


    def do(self, op, text='', key=0, length=0):
        """Run one command and return what the window holds after it."""
        self.child.stdin.write(json.dumps({'op': op, 'text': text, 'key': key, 'length': length}).encode() + b'\n')
        self.child.stdin.flush()
        line, end = b'', time.monotonic() + 20
        while not line.endswith(b'\n'):
            if not select.select([self.child.stdout], [], [], max(0, end - time.monotonic()))[0]:
                raise AssertionError(f'no answer to {op}')
            part = os.read(self.child.stdout.fileno(), 1 << 20)
            if not part:
                self.log.seek(0)
                raise AssertionError(f'the window stopped at {op}: {self.log.read()[-800:]!r}')
            line += part
        seen = json.loads(line)
        if seen['problem']:
            raise AssertionError((op, text, seen['problem'], names(seen)))
        return seen

    def state(self):
        return self.do('state')

    def click(self, name):
        self.do('click', name)
        return self.state()

    def write(self, text):
        self.do('type', text)
        return self.state()

    def strike(self, phase):
        """Return, as a real key event once the reply has the keyboard."""
        self.do('return', key=phase)
        return self.state()

    def emit(self, event, gen=None, **fields):
        self.worker.sendall(json.dumps({'event': event, 'gen': self.gen if gen is None else gen, **fields}).encode() + b'\n')

    def requests(self):
        """Every request the window has sent since the last look."""
        self.state()
        while True:
            try:
                part = self.worker.recv(1 << 20)
            except BlockingIOError:
                break
            if not part:
                break
            self.input += part
        *lines, self.input = self.input.split(b'\n')
        return [json.loads(line) for line in lines]


def confined():
    if not MAC:
        return []
    home = Path(pwd.getpwuid(os.getuid()).pw_dir)
    private = [home / 'Library/Application Support/WhatsBlood Live', home / 'Library/Application Support/WhatsBlood Offline',
               home / '.wacli', home / '.local/state/wacli']
    rules = ''.join(f'(subpath {json.dumps(str(p))})' for p in private)
    return ['/usr/bin/sandbox-exec', '-p', '(version 1)(allow default)(deny network-outbound (remote ip))'
            f'(deny network-inbound (local ip))(deny network-bind (local ip))(deny file* {rules})']


def names(seen):
    return [c['label'] for c in seen['controls'] if c['label']]


def shows(seen, text):
    return any(text in c['label'] or text in c['value'] for c in seen['controls'])


class Case(unittest.TestCase):
    joined = True

    def setUp(self):
        self.home = Path(tempfile.mkdtemp(prefix='wblk-', dir='/tmp'))
        self.addCleanup(shutil.rmtree, self.home)
        self.window = Window(self.home)
        self.addCleanup(self.finish)
        first = self.window.state()
        self.assertEqual((first['page'], first['sample']), ('welcome', False))
        if self.joined:
            self.window.do('join')

    def finish(self):
        """Whatever a test did, the samples, the disk and the screen saw none of it."""
        try:
            last = self.window.state()
            self.assertEqual((last['jobs'], last['sample']), (0, False))
            if MAC:
                self.assertTrue(last['unseen'], 'the window was shown or activated')
        finally:
            self.window.close()
        self.assertEqual(self.window.engine.calls, 0, 'the sample archive was asked')
        self.assertEqual(list(self.window.data.iterdir()), [])

    def only(self, op, **fields):
        """The one request since the last look, apart from the check for a remembered account."""
        got = [r for r in self.window.requests() if r['op'] != 'available']
        self.assertEqual([r['op'] for r in got], [op], got)
        for key, value in fields.items():
            self.assertEqual(got[0][key], value, got)
        return got[0]

    def nothing(self):
        self.assertEqual([r for r in self.window.requests() if r['op'] != 'available'], [])

    def pair(self):
        self.window.click(CONNECT)
        self.window.click(NEW)
        self.window.gen = self.only('pair')['gen']

    def link(self, folder=None):
        """Get to an open inbox, by a new code or by a folder someone chose."""
        if folder:
            self.window.do('choose', folder)
            self.window.gen = self.only('existing', path=folder)['gen']
        else:
            self.pair()
            self.window.emit('qr', qr='wblood-test:first')
        self.window.emit('offline', managed=not folder)
        self.window.emit('online', managed=not folder)
        self.window.emit('chats', chats=CHATS)
        seen = self.window.state()
        self.assertEqual((seen['page'], seen['online'], seen['managed']), ('live', True, not folder))
        self.window.requests()
        return seen

    def open(self, key):
        title = next(c['title'] for c in CHATS if c['id'] == key)
        self.window.click(title)
        self.only('open', chat=key, gen=self.window.gen)
        self.window.emit('messages', chat=key, messages=HISTORY[key])
        seen = self.window.state()
        self.assertEqual((seen['selected'], seen['writing'], seen['focused']), (key, True, True))
        self.assertTrue(shows(seen, HISTORY[key][0]['body']))
        return seen

    def assertWords(self, seen, words):
        """The state and AppKit agree on what is written."""
        self.assertEqual((seen['draft'], seen['composer']), (words, words))


class NotJoined(Case):
    joined = False

    def test_a_hidden_window_neither_writes_to_nor_reads_from_the_link(self):
        self.window.click(CONNECT)
        self.window.do('choose', '/synthetic/store')
        for gen in range(4):
            self.window.emit('online', gen=gen, managed=True)
        self.assertEqual(self.window.requests(), [])
        seen = self.window.state()
        self.assertNotEqual(seen['page'], 'live')
        self.assertFalse(seen['online'])


def made_up(size, words):
    """`size` characters that link nothing and say so, as dense as a real code: mixed case and punctuation."""
    text = f'wblood-test:{size};{words}! '
    return (text * size)[:size - 1] + '.'


class Pairing(Case):
    def assertCode(self, text):
        """Exactly this code is on screen, or none for ''. A failure says how long the texts are, never what they say."""
        if MAC:
            read = self.window.do('scan')['scan']
            self.assertTrue(read == text, f'read {len(read)} characters from the screen, not the {len(text)} expected')

    def test_a_fresh_link_draws_each_code_and_then_forgets_it(self):
        """The long ones are about as dense as WhatsApp's own. Each replaces one of another size."""
        self.pair()
        gen = self.window.gen
        for text in ('wblood-test:first,AAAA', made_up(220, 'Not a Link, NOT a key: (Made-Up)/[qA]+{x}=@,#_~'),
                     made_up(320, 'sYnThEtIc "Text" <for> a|Test; 100% fake? *Yes* & \\No^Phone$'), 'wblood-test:second,BBBB'):
            self.window.emit('qr', qr=text)
            seen = self.window.state()
            self.assertEqual(seen['page'], 'qr')
            self.assertFalse(shows(seen, 'wblood-test'), 'the code is readable as text')
            self.assertCode(text)
        self.window.emit('qr', gen=gen + 1, qr='wblood-test:stranger')
        self.window.emit('online', gen=gen + 1, managed=True)
        self.assertEqual(self.window.state()['page'], 'qr')
        self.assertCode(text)
        self.window.emit('offline', managed=True)
        seen = self.window.state()
        self.assertEqual((seen['page'], seen['online'], seen['managed']), ('live', False, True))
        self.assertCode('')

    def test_back_stops_the_attempt_and_its_late_events(self):
        self.pair()
        self.window.emit('qr', qr='wblood-test:first')
        self.window.click(CANCEL)
        self.only('cancel', gen=self.window.gen)
        self.window.emit('online', managed=True)
        self.window.emit('chats', chats=CHATS)
        seen = self.window.state()
        self.assertEqual((seen['page'], seen['online']), ('phone', False))
        self.assertFalse(shows(seen, 'Alice Synthetic'))

    def test_back_asks_for_the_last_account_only_after_the_cancel(self):
        self.pair()
        self.window.emit('qr', qr='wblood-test:first')
        self.window.click(CANCEL)
        cancel, ask = self.window.requests()
        self.assertEqual((cancel['op'], cancel['gen'], ask['op']), ('cancel', self.window.gen, 'available'))
        self.assertGreater(ask['gen'], cancel['gen'])
        self.window.emit('offline', managed=True)
        self.window.emit('closed')
        self.assertFalse(shows(self.window.state(), REOPEN))
        self.window.emit('available', gen=ask['gen'], last=True)
        seen = self.window.state()
        self.assertEqual((seen['page'], seen['online']), ('phone', False))
        self.assertTrue(shows(seen, REOPEN))
        self.assertEqual(self.window.requests(), [])

    def test_a_chosen_folder_is_used_exactly_and_never_becomes_a_new_link(self):
        folder = '/synthetic/São Paulo/store'
        self.window.do('choose', folder)
        self.window.gen = self.only('existing', path=folder)['gen']
        self.window.emit('error', code='invalid')
        seen = self.window.state()
        self.assertEqual((seen['page'], seen['code']), ('failed', 'invalid'))
        self.assertLessEqual({r['op'] for r in self.window.requests()}, {'available', 'cancel'})


class Replies(Case):
    def test_each_chat_keeps_its_own_words_and_return_sends_to_the_one_on_screen(self):
        self.link('/synthetic/store')
        self.open(ALICE)
        self.assertWords(self.window.write('for Alice 👋'), 'for Alice 👋')
        self.window.do('type', ', only')
        self.assertWords(self.open(BRUNO), '')
        self.window.do('undo')
        self.assertWords(self.window.state(), '')
        self.window.write('for Bruno')
        self.window.do('key', key=RETURN)
        sent = self.only('send', chat=BRUNO, body='for Bruno', gen=self.window.gen)
        self.assertGreater(sent['seq'], 0)
        self.window.emit('sent', chat=BRUNO, seq=sent['seq'], id='B2')
        self.assertWords(self.window.state(), '')
        self.assertWords(self.open(ALICE), 'for Alice 👋, only')
        self.nothing()

    def test_an_answer_never_removes_words_typed_after_return(self):
        self.link()
        self.open(ALICE)
        self.window.write('first')
        self.window.do('key', key=RETURN)
        self.window.do('key', key=RETURN)
        sent = self.only('send', chat=ALICE, body='first')
        self.window.emit('sent', chat=ALICE, seq=sent['seq'], id='A2')
        self.window.do('type', ' and more')
        seen = self.window.state()
        self.assertEqual(seen['draft'], seen['composer'])
        self.assertTrue(seen['composer'].endswith(' and more'), seen['composer'])
        self.nothing()

    def test_return_then_a_quick_click_never_sends_to_the_other_chat(self):
        self.link()
        self.open(BRUNO)
        self.window.write('Bruno, not yet')
        self.open(ALICE)
        self.window.write('meant for Alice')
        self.window.do('key', key=RETURN)
        self.window.do('click', 'Bruno Synthetic')
        sends = [r for r in self.window.requests() if r['op'] == 'send']
        self.assertLessEqual(len(sends), 1)
        self.assertTrue(all((r['chat'], r['body']) == (ALICE, 'meant for Alice') for r in sends), sends)
        seen = self.window.state()
        self.assertEqual(seen['selected'], BRUNO)
        self.assertWords(seen, 'Bruno, not yet')

    def press(self, words=None, key=PRESSED):
        if words is not None:
            self.window.do('type', words)
        self.window.do('return', key=key)

    def accept(self, sent, key):
        self.window.emit('sent', chat=sent['chat'], seq=sent['seq'], id=key)
        return self.window.state()

    def test_keys_after_return_in_the_same_turn_stay_out_of_the_message(self):
        self.link()
        self.open(ALICE)
        self.press('yes')
        self.window.do('type', 'no')
        sent = self.only('send', chat=ALICE, body='yes')
        self.assertWords(self.window.state(), 'yesno')
        self.assertWords(self.accept(sent, 'A2'), 'no')
        self.nothing()
        self.press()
        self.only('send', chat=ALICE, body='no')

    def test_a_paste_or_an_undo_after_return_in_the_same_turn_changes_nothing_that_was_sent(self):
        self.link()
        self.open(ALICE)
        self.press('yes 👋')
        self.window.do('paste', ' and\nmore')
        sent = self.only('send', chat=ALICE, body='yes 👋')
        self.assertWords(self.accept(sent, 'A2'), ' and\nmore')
        self.window.do('undo')
        self.assertWords(self.window.state(), ' and\nmore')
        self.window.do('caret', length=len(' and\nmore'))
        self.press('ok')
        self.window.do('undo')
        self.window.do('type', 'wait')
        sent = self.only('send', chat=ALICE, body='ok')
        seen = self.accept(sent, 'A3')
        self.assertEqual(seen['draft'], seen['composer'])
        self.assertTrue(seen['composer'].endswith('wait'), seen['composer'])
        self.nothing()

    def test_a_second_return_in_the_same_turn_sends_nothing_more(self):
        self.link()
        self.open(ALICE)
        self.press('one')
        self.press(' two')
        self.press(key=REPEATED)
        sent = self.only('send', chat=ALICE, body='one')
        self.assertWords(self.accept(sent, 'A2'), ' two')
        self.nothing()

    def clear(self):
        self.window.do('caret', length=len(self.window.state()['composer']))
        self.window.do('command', 'deleteBackward:')
        self.assertWords(self.window.state(), '')

    def test_a_click_on_send_takes_the_words_of_that_moment(self):
        """All in one turn. What came before the click goes out, and what came after it stays."""
        self.link()
        self.open(ALICE)
        again = (('caret', {'length': 2}), ('command', {'text': 'deleteBackward:'}), ('type', {'text': 'ok, leaving now'}))
        for n, (seen, before, after, sent, left) in enumerate((
                ('yes', '', (('type', {'text': 'no'}),), 'yes', 'no'),
                ('yes', '', (('command', {'text': 'deleteBackward:'}),), 'yes', 'ye'),
                ('yes', ' 👋', (), 'yes 👋', ''),
                ('yes', ' 👋', (('paste', {'text': ' and\nmore'}),), 'yes 👋', ' and\nmore'),
                ('ok', '', again, 'ok', 'ok, leaving now'),
                ('one', '', (('type', {'text': ' two'}), ('click', {'text': 'Send'})), 'one', ' two'),
                ('one', '', (('type', {'text': ' two'}), ('return', {})), 'one', ' two'),
                ('one', '!', (('type', {'text': ' two'}), ('return', {}), ('type', {'text': ' three'})), 'one!', ' two three'))):
            with self.subTest(seen=seen, before=before, after=after):
                self.window.write(seen)
                if before:
                    self.window.do('type', before)
                self.window.do('click', 'Send')
                for op, fields in after:
                    self.window.do(op, **fields)
                out = self.only('send', chat=ALICE, body=sent, gen=self.window.gen)
                self.assertWords(self.accept(out, f'A{n + 2}'), left)
                self.nothing()
                self.clear()

    def test_a_click_the_window_hears_of_late_still_takes_the_words_of_its_own_moment(self):
        """The host hands over every key of a poll before the click, whenever that came."""
        self.link()
        self.open(ALICE)
        self.window.write('yes')
        self.window.do('press')
        self.window.do('type', 'no')
        self.window.do('click', 'Send')
        self.assertWords(self.accept(self.only('send', body='yes'), 'A2'), 'no')
        self.window.do('press')
        self.window.do('type', ' way')
        self.window.do('press')
        self.window.do('click', 'Send')
        self.nothing()
        self.assertWords(self.window.state(), 'no way')
        self.window.click('Send')
        self.only('send', body='no way')

    def test_a_click_after_return_sends_nothing_more(self):
        self.link()
        self.open(ALICE)
        self.window.write('one')
        self.press()
        self.window.do('type', ' two')
        self.window.do('click', 'Send')
        self.assertWords(self.accept(self.only('send', body='one'), 'A2'), ' two')
        self.nothing()

    def test_a_click_on_send_keeps_the_selection_and_a_half_typed_accent(self):
        self.link()
        self.open(ALICE)
        self.window.write('first')
        self.window.do('click', 'Send')
        self.window.do('type', ' and more')
        self.window.do('caret', key=6, length=4)
        seen = self.accept(self.only('send', body='first'), 'A2')
        self.assertWords(seen, ' and more')
        self.assertEqual(seen['caret'], [1, 4, 0])
        self.clear()
        self.window.write('oi')
        self.window.do('click', 'Send')
        self.window.do('type', ', ol')
        self.window.do('mark', '´')
        seen = self.accept(self.only('send', body='oi'), 'A3')
        self.assertEqual((seen['draft'], seen['composer'], seen['caret'][2]), (', ol´', 'oi, ol´', 1))
        self.assertWords(self.window.write('á'), ', olá')

    def test_a_click_on_send_then_on_another_chat_sends_nothing(self):
        self.link()
        self.open(ALICE)
        self.window.write('for Alice')
        self.window.do('click', 'Send')
        self.window.do('type', ', more')
        self.window.do('click', 'Bruno Synthetic')
        self.assertEqual([r['op'] for r in self.window.requests() if r['op'] == 'send'], [])
        self.assertWords(self.window.state(), '')
        self.assertWords(self.open(ALICE), 'for Alice, more')

    def test_a_return_before_a_click_or_a_lost_account_is_never_sent_anywhere_else(self):
        self.link('/synthetic/store')
        self.open(BRUNO)
        self.window.write('Bruno, not yet')
        self.open(ALICE)
        self.press('for Alice')
        self.window.do('click', 'Bruno Synthetic')
        self.window.do('type', ', more')
        self.assertEqual([r['op'] for r in self.window.requests() if r['op'] == 'send'], [])
        self.assertWords(self.window.state(), 'Bruno, not yet')
        self.assertWords(self.open(ALICE), 'for Alice, more')
        self.press()
        self.window.emit('closed')
        self.assertEqual(self.window.state()['page'], 'welcome')
        self.window.requests()
        self.link()
        self.assertWords(self.open(BRUNO), '')
        self.assertEqual([r['op'] for r in self.window.requests() if r['op'] == 'send'], [])

    def held_back(self, words):
        """Nothing goes out, and `words` wait in the reply for another Return."""
        self.nothing()
        self.assertWords(self.window.state(), words)

    def choose(self, key, quoted):
        """Open `key` with its message chosen, or already being answered."""
        self.open(key)
        self.window.click(HISTORY[key][0]['body'])
        if quoted:
            self.window.click('Reply')

    def changes_the_quote_after(self, *how):
        """The window hears of the click before it reads the words, whichever came first."""
        self.link()
        for key, change, quote in ((ALICE, 'Reply', 'A1'), (BRUNO, 'Cancel reply', '')):
            with self.subTest(change):
                self.choose(key, quoted=not quote)
                self.window.write('yes')
                self.window.do(*how)
                self.window.do('click', change)
                self.window.do('type', ' or no')
                self.held_back('yes or no')
                self.window.do(*how)
                sent = self.only('send', chat=key, body='yes or no', reply=quote)
                self.assertWords(self.accept(sent, f'{key}-2'), '')
                self.nothing()

    def test_a_quote_changed_after_return_in_the_same_turn_is_never_in_that_message(self):
        self.changes_the_quote_after('return')

    def test_a_quote_changed_after_a_click_on_send_in_the_same_turn_is_never_in_that_message(self):
        self.changes_the_quote_after('click', 'Send')

    def test_a_quote_changed_before_a_send_in_the_same_turn_goes_with_it(self):
        """Two clicks keep their order, and so do two keys in the reply. Nothing is in doubt."""
        self.link()
        self.choose(ALICE, quoted=False)
        self.window.write('yes')
        self.window.do('click', 'Reply')
        self.window.do('click', 'Send')
        self.accept(self.only('send', chat=ALICE, body='yes', reply='A1'), 'A2')
        self.choose(BRUNO, quoted=True)
        self.window.do('command', 'cancelOperation:')
        self.press('no')
        self.accept(self.only('send', chat=BRUNO, body='no', reply=''), 'B2')
        self.nothing()

    def test_a_return_an_unconfirmed_message_held_back_is_not_sent_by_its_answer(self):
        self.link()
        self.open(ALICE)
        for n, (answer, more, left) in enumerate((('It wasn’t sent', '', 'pay 500'), ('It was sent', ' and 20', ' and 20'))):
            with self.subTest(answer):
                self.press('pay 500')
                sent = self.only('send', body='pay 500')
                self.window.emit('error', code='uncertain', chat=ALICE, seq=sent['seq'])
                self.window.state()
                self.press(more)
                self.window.do('click', answer)
                self.held_back(left)
                self.press()
                self.assertWords(self.accept(self.only('send', body=left.strip()), f'A{n + 2}'), '')
                self.nothing()

    def test_a_return_beside_the_menu_sends_nothing_before_the_question_about_leaving(self):
        """Opening the menu takes the keyboard, so no Return can come beside **Disconnect** itself."""
        self.link()
        self.open(ALICE)
        self.window.write('yes')
        self.window.do('return')
        self.window.do('click', MENU)
        self.assertFalse(self.window.state()['focused'])
        self.nothing()
        seen = self.window.click(f'{DISCONNECT}…')
        self.assertTrue(shows(seen, 'You’ll lose your draft to Alice Synthetic.'), names(seen))
        self.window.click('Cancel')
        self.held_back('yes')

    def test_a_return_never_overtakes_a_click_on_another_chat(self):
        """Keys reach the reply at once. Clicks wait in the host's queue, behind whatever a stall left there."""
        self.link()
        self.open(BRUNO)
        self.window.write('Bruno, not yet')
        self.open(ALICE)
        for scrolls in (0, 40, 250):
            with self.subTest(scrolls=scrolls):
                self.window.do('scroll', key=scrolls)
                self.window.do('tap', 'Bruno Synthetic')
                self.press('hi')
                self.assertEqual([r['op'] for r in self.window.requests() if r['op'] == 'send'], [])
                seen = self.window.state()
                self.assertEqual(seen['selected'], BRUNO)
                self.assertWords(seen, 'Bruno, not yet')
                self.assertWords(self.open(ALICE), 'hi')
                self.clear()

    def test_nothing_goes_out_while_the_host_drops_clicks(self):
        self.link()
        self.open(ALICE)
        for n, how in enumerate((('return', ''), ('click', 'Send'))):
            with self.subTest(how[0]):
                self.window.write('hi')
                self.window.do('scroll', key=300)
                self.window.do('tap', 'Bruno Synthetic')
                self.window.do(*how)
                self.held_back('hi')
                self.assertEqual(self.window.state()['selected'], ALICE)
                self.window.do('scroll', key=40)
                self.window.do(*how)
                self.assertWords(self.accept(self.only('send', chat=ALICE, body='hi'), f'A{n + 2}'), '')

    def test_a_reply_written_anew_while_the_first_is_out_stays_whole(self):
        self.link()
        self.open(ALICE)
        for n, turns in enumerate((True, False)):
            with self.subTest('a turn after each step' if turns else 'all in one turn'):
                self.press('ok')
                sent = self.only('send', chat=ALICE, body='ok')
                for op, fields in (('caret', {'length': 2}), ('command', {'text': 'deleteBackward:'}),
                                   ('type', {'text': 'ok'}), ('type', {'text': ', leaving now'})):
                    self.window.do(op, **fields)
                    if turns:
                        self.window.state()
                self.assertWords(self.accept(sent, f'A{n + 2}'), 'ok, leaving now')
                self.nothing()
                self.window.do('caret', length=len('ok, leaving now'))
                self.window.do('command', 'deleteBackward:')
                self.assertWords(self.window.state(), '')

    def test_a_return_and_a_rewrite_in_one_turn_leave_the_new_words_whole(self):
        """The window hears of every key at once. What Return took goes out once, and the rest is a new reply."""
        self.link()
        self.open(ALICE)
        ok, enter, send = ('type', {'text': 'ok'}), ('return', {}), ('click', {'text': 'Send'})
        two, new = ('type', {'text': ' two'}), 'ok, leaving now'

        def anew(length):
            return ('caret', {'length': length}), ('command', {'text': 'deleteBackward:'}), ('type', {'text': new})
        for n, (seen, keys, left) in enumerate((
                ('', (ok, enter, *anew(2)), new),
                ('', (enter, ok, enter, *anew(2)), new),
                ('', (ok, enter, two, enter, *anew(6)), new),
                ('o', (('type', {'text': 'k'}), enter, send, *anew(2)), new),
                ('o', (('type', {'text': 'k'}), send, two, enter, *anew(6)), new),
                ('', (ok, enter, two), ' two'))):
            with self.subTest(seen=seen, keys=keys):
                if seen:
                    self.window.write(seen)
                for op, fields in keys:
                    self.window.do(op, **fields)
                sent = self.only('send', chat=ALICE, body='ok', gen=self.window.gen)
                self.assertWords(self.accept(sent, f'A{n + 2}'), left)
                self.nothing()
            self.clear()

    def test_a_rewrite_in_the_turn_of_its_return_outlives_every_answer(self):
        self.link()
        self.open(ALICE)
        new, back, word = 'ok, leaving now', ('command', 'deleteBackward:'), ('command', 'deleteWordBackward:')
        every = ('caret', '')
        ways = {'select and delete': (every, back, ('type', new)), 'type over': (every, ('type', new)),
                'two deletes': (back, back, ('type', new)), 'one delete': (back, ('type', new[1:])),
                'letter by letter': (back, back, *(('type', c) for c in new)), 'delete the word': (word, ('type', new))}
        for n, (way, steps) in enumerate(ways.items()):
            for m, answer in enumerate(('sent', 'uncertain, then sent', 'sent, with another chat open')):
                with self.subTest(way, answer=answer):
                    self.press('ok')
                    for op, text in steps:
                        self.window.do(op, text, length=2 if op == 'caret' else 0)
                    sent = self.only('send', chat=ALICE, body='ok')
                    if answer.startswith('uncertain'):
                        self.window.emit('error', code='uncertain', chat=ALICE, seq=sent['seq'])
                        self.assertWords(self.window.state(), new)
                    elif answer != 'sent':
                        self.assertWords(self.open(BRUNO), '')
                    seen = self.accept(sent, f'A{n}{m}')
                    if answer.endswith('open'):
                        self.assertWords(seen, '')
                        seen = self.open(ALICE)
                    self.assertWords(seen, new)
                    self.nothing()
                self.clear()

    def test_a_return_and_a_rewrite_in_one_turn_never_send_accepted_words_again(self):
        self.link()
        self.open(ALICE)
        self.press('oi')
        sent = self.only('send', body='oi')
        self.window.do('mark', '´')
        self.accept(sent, 'A2')
        self.press('é')
        self.window.do('caret', length=len('oié'))
        self.window.do('command', 'deleteBackward:')
        self.window.do('type', 'oi, sim')
        self.assertWords(self.accept(self.only('send', body='é'), 'A3'), 'oi, sim')
        self.nothing()

    def test_an_answer_leaves_the_caret_and_the_selection_where_they_were(self):
        self.link()
        self.open(ALICE)
        for n, (at, length, left) in enumerate(((8, 0, (3, 0)), (6, 4, (1, 4)), (2, 5, (0, 2)), (1, 0, (0, 0)))):
            with self.subTest(at=at, length=length):
                self.press('first')
                self.window.do('type', ' and more')
                sent = self.only('send', body='first')
                self.window.do('caret', key=at, length=length)
                seen = self.accept(sent, f'A{n + 2}')
                self.assertWords(seen, ' and more')
                self.assertEqual(tuple(seen['caret'][:2]), left)
                self.window.do('caret', length=len(' and more'))
                self.window.do('command', 'deleteBackward:')
                self.window.state()

    def test_an_answer_waits_for_a_half_typed_accent(self):
        self.link()
        self.open(ALICE)
        self.press('oi')
        sent = self.only('send', body='oi')
        self.window.do('type', ', ol')
        self.window.do('mark', '´')
        seen = self.accept(sent, 'A2')
        self.assertEqual((seen['draft'], seen['composer'], seen['caret'][2]), (', ol´', 'oi, ol´', 1))
        self.assertWords(self.window.write('á'), ', olá')
        self.assertEqual(self.window.state()['caret'], [5, 0, 0])
        self.press(' Ana')
        self.only('send', body=', olá Ana')

    def test_return_right_after_an_accent_leaves_the_last_message_out(self):
        self.link()
        self.open(ALICE)
        self.press('oi')
        sent = self.only('send', body='oi')
        self.window.do('mark', '´')
        self.accept(sent, 'A2')
        self.window.do('type', 'é')
        self.press()
        self.window.do('type', ' sim')
        sent = self.only('send', body='é')
        self.assertWords(self.accept(sent, 'A3'), ' sim')

    def test_a_click_on_send_waits_until_the_letters_are_composed(self):
        """Pressed as VoiceOver does, with the keyboard still in the reply. The next click sends the finished word once."""
        self.link()
        self.open(ALICE)
        n = 1
        for marks, word in ((('´',), 'á'), (('に', 'にほ', 'にほn', 'にほん', '日本'), '日本')):
            for turns in (True, False):
                with self.subTest(word=word, how='a turn after each step' if turns else 'all in one turn'):
                    self.window.write('oi ')
                    for mark in marks:
                        self.window.do('mark', mark)
                        if turns:
                            self.window.state()
                        self.window.do('click', 'Send')
                        if turns:
                            self.nothing()
                            seen = self.window.state()
                            self.assertWords(seen, 'oi ' + mark)
                            self.assertEqual((seen['caret'], seen['focused']), ([3 + len(mark), 0, 1], True))
                    self.window.do('type', word)
                    self.nothing()
                    self.assertWords(self.window.state(), 'oi ' + word)
                    self.window.do('click', 'Send')
                    self.window.do('type', ' tchau')
                    n += 1
                    sent = self.only('send', chat=ALICE, body='oi ' + word, gen=self.window.gen)
                    self.assertWords(self.accept(sent, f'A{n}'), ' tchau')
                    self.nothing()
                    self.clear()

    def test_a_click_the_window_hears_of_late_counts_the_letters_composed_by_then(self):
        self.link()
        self.open(ALICE)
        for n, (before, after, sent, left) in enumerate((
                ((), (('mark', '´'),), 'oi', '´'),
                ((('mark', '´'),), (('type', 'á'),), None, 'oiá'),
                ((('mark', '´'), ('type', 'á')), (('mark', '~'),), 'oiá', '~'),
                ((('mark', 'に'), ('type', '日'), ('mark', 'ほ')), (('type', '本'),), None, 'oi日本'))):
            with self.subTest(before=before, after=after):
                self.window.write('oi')
                for op, text in before:
                    self.window.do(op, text)
                self.window.do('press')
                for op, text in after:
                    self.window.do(op, text)
                self.window.do('click', 'Send')
                if sent:
                    seen = self.accept(self.only('send', body=sent), f'A{n + 2}')
                    self.assertEqual((seen['draft'], seen['composer'], seen['caret'][2]), (left, sent + left, 1))
                    self.assertWords(self.window.write('ã'), 'ã')
                else:
                    self.nothing()
                    self.assertWords(self.window.state(), left)
                self.window.click('Send')
                self.assertWords(self.accept(self.only('send', body='ã' if sent else left), f'B{n + 2}'), '')
                self.nothing()

    def test_send_works_again_once_an_accent_is_taken_back_or_left_alone(self):
        self.link()
        self.open(ALICE)
        n = 1
        for (op, text), body in ((('mark', ''), 'oi'), (('command', 'deleteBackward:'), 'oi'), (('command', 'unmarkText'), 'oi´')):
            for turns in (True, False):
                with self.subTest(op=op, text=text, turns=turns):
                    self.window.write('oi')
                    self.window.do('mark', '´')
                    if turns:
                        self.window.state()
                    self.window.do(op, text)
                    if turns:
                        self.assertWords(self.window.state(), body)
                    self.window.do('click', 'Send')
                    n += 1
                    self.assertWords(self.accept(self.only('send', body=body), f'A{n}'), '')
                    self.nothing()

    def test_deleted_words_come_back_only_in_the_chat_they_were_deleted_in(self):
        self.link()
        for command in ('deleteToMark:', 'deleteToBeginningOfLine:', 'deleteToBeginningOfParagraph:', 'deleteWordBackward:'):
            with self.subTest(command):
                self.open(ALICE)
                self.window.do('command', 'setMark:')
                self.window.do('type', 'secret')
                self.window.do('command', command)
                self.assertWords(self.window.state(), '')
                self.assertEqual(self.window.do('sample_yank')['yanked'], '')
                self.window.do('command', 'yank:')
                self.assertWords(self.window.state(), 'secret')
                self.window.do('command', command)
                self.open(BRUNO)
                self.window.do('command', 'yank:')
                self.assertWords(self.window.state(), '')
                self.assertEqual(self.window.do('sample_yank')['yanked'], '')

    def test_deletions_in_a_row_come_back_together(self):
        self.link()
        self.open(ALICE)
        self.window.write('one\ntwo\nthree')
        self.window.do('caret')
        for _ in range(3):
            self.window.do('command', 'deleteToEndOfParagraph:')
        self.assertWords(self.window.state(), '\nthree')
        self.window.do('command', 'yank:')
        self.assertWords(self.window.state(), 'one\ntwo\nthree')
        self.window.do('undo')
        self.assertWords(self.window.state(), '\nthree')

    def held(self, words):
        """Return stays down over a reply that says `words`, then is let go. The reply gets every repeat."""
        before = self.window.state()
        self.assertEqual((before['writing'], before['focused']), (True, True))
        self.assertWords(before, words)
        for n in range(1, 13):
            seen = self.window.strike(REPEATED)
            self.assertEqual(seen['returns'], before['returns'] + n)
            self.nothing()
            self.assertWords(seen, words)
        self.window.strike(LET_GO)
        self.assertWords(self.window.state(), words)
        self.nothing()

    def test_a_return_held_since_the_search_never_sends_the_reply_it_opens(self):
        self.link('/synthetic/store')
        self.open(ALICE)
        self.window.write('Alice, not yet')
        self.open(BRUNO)
        self.assertFalse(self.window.click('Search chats')['focused'])
        self.assertEqual(self.window.strike(PRESSED)['selected'], ALICE)
        self.only('open', chat=ALICE)
        self.held('Alice, not yet')
        self.window.strike(PRESSED)
        sent = self.only('send', chat=ALICE, body='Alice, not yet', gen=self.window.gen)
        self.held('Alice, not yet')
        self.window.emit('sent', chat=ALICE, seq=sent['seq'], id='A2')
        self.assertWords(self.window.state(), '')
        self.nothing()

    def test_a_return_held_since_a_send_never_sends_the_next_chats_reply(self):
        self.link('/synthetic/store')
        self.open(ALICE)
        self.window.write('Alice, not yet')
        self.open(BRUNO)
        self.window.write('for Bruno')
        self.window.strike(PRESSED)
        self.only('send', chat=BRUNO, body='for Bruno')
        self.open(ALICE)
        self.held('Alice, not yet')
        self.window.strike(PRESSED)
        self.window.strike(LET_GO)
        self.only('send', chat=ALICE, body='Alice, not yet')

    def test_a_failed_send_keeps_the_words_and_is_not_repeated(self):
        self.link()
        self.open(ALICE)
        for code in ('send_failed', 'uncertain'):
            with self.subTest(code):
                if not self.window.state()['draft']:
                    self.window.write('please keep')
                self.window.do('key', key=RETURN)
                sent = self.only('send', body='please keep')
                self.window.emit('error', code=code, chat=ALICE, seq=sent['seq'])
                self.assertWords(self.window.state(), 'please keep')
                self.nothing()
        self.window.do('key', key=RETURN)
        self.nothing()


class Connection(Case):
    def test_offline_holds_the_reply_until_the_person_sends_it_again(self):
        self.link()
        self.open(ALICE)
        self.window.write('waits here')
        self.window.emit('offline', managed=True)
        seen = self.window.state()
        self.assertEqual((seen['page'], seen['online']), ('live', False))
        self.assertTrue(shows(seen, 'Alice wrote this'))
        self.window.do('key', key=RETURN)
        self.nothing()
        self.assertNotIn('Send', names(self.window.state()))
        self.window.emit('online', managed=True)
        self.assertWords(self.window.state(), 'waits here')
        self.nothing()
        self.window.click('Send')
        self.only('send', chat=ALICE, body='waits here')

    def test_a_session_in_use_says_so_and_reconnects_when_asked(self):
        self.window.do('choose', '/synthetic/store')
        self.window.gen = self.only('existing')['gen']
        self.window.emit('offline', managed=False)
        self.window.emit('chats', chats=CHATS)
        self.window.emit('error', code='busy')
        seen = self.window.state()
        self.assertEqual((seen['page'], seen['code'], seen['online']), ('live', 'busy', False))
        self.assertTrue(shows(seen, 'Session in use') and not shows(seen, 'Connecting to WhatsApp'), names(seen))
        self.window.click(RECONNECT)
        self.only('reconnect', gen=self.window.gen)
        self.window.emit('offline', managed=False)
        self.window.emit('online', managed=False)
        seen = self.window.state()
        self.assertEqual((seen['code'], seen['online']), ('', True))
        self.assertFalse(shows(seen, 'Session in use'))

    def test_events_of_another_connection_change_nothing(self):
        before = self.link()
        self.open(ALICE)
        self.window.write('still here')
        for gen in (self.window.gen - 1, self.window.gen + 1):
            self.window.emit('chats', gen=gen, chats=[chat('x@s.whatsapp.net', 'Stranger')])
            self.window.emit('messages', gen=gen, chat=ALICE, messages=[message('X', 'Not yours')])
            self.window.emit('offline', gen=gen, managed=False)
            self.window.emit('closed', gen=gen)
        seen = self.window.state()
        self.assertEqual((seen['page'], seen['online'], seen['managed'], seen['gen']), ('live', True, True, before['gen']))
        self.assertFalse(shows(seen, 'Stranger') or shows(seen, 'Not yours'))
        self.assertWords(seen, 'still here')


class Leaving(Case):
    def ask(self, name):
        """Choose `name` from the menu, which only opens a question. Its button has the same name."""
        offered = names(self.window.click(MENU))
        self.assertEqual(f'{UNLINK}…' in offered, self.window.state()['managed'], offered)
        seen = self.window.click(f'{name}…')
        self.assertFalse(seen['writing'], 'the reply can be written behind the question')
        self.nothing()

    def assertForgotten(self, seen):
        self.assertEqual((seen['page'], seen['online'], seen['selected']), ('welcome', False, ''))
        self.assertWords(seen, '')
        self.assertFalse(seen['writing'] or shows(seen, 'Alice'), names(seen))

    def leaves_with_messages_out(self, name, op, now):
        """The worker sends one at a time, so the second is still waiting when it is told to leave."""
        phone, draft = 'Check your phone before sending again.', 'You’ll lose your draft to Synthetic Group.'
        self.link()
        sent = {}
        for key in (ALICE, BRUNO):
            self.open(key)
            self.window.write('on my way')
            self.window.do('return')
            sent[key] = self.only('send', chat=key, body='on my way', gen=self.window.gen)['seq']
        self.ask(name)
        self.assertIn(f'2 messages are still being sent. {now} may stop them. {phone}', names(self.window.state()))
        self.window.click('Cancel')
        self.open(GROUP)
        self.window.write('not yet')
        self.ask(name)
        for key, warning in (
                (None, f'2 messages are still being sent. {now} may stop them.'),
                (ALICE, f'A message to Bruno Synthetic is still being sent. {now} may stop it. '
                        'A message to Alice Synthetic was never confirmed. It may already have been sent.'),
                (BRUNO, '2 messages were never confirmed. They may already have been sent.')):
            if key:
                self.window.emit('error', code='uncertain', chat=key, seq=sent[key])
            self.assertIn(f'{warning} {phone} {draft}', names(self.window.state()))
        self.assertWords(self.window.click('Cancel'), 'not yet')
        self.ask(name)
        self.window.click(name)
        self.only(op, gen=self.window.gen)
        self.window.emit('closed')
        self.assertForgotten(self.window.state())
        self.nothing()

    def test_disconnecting_warns_about_messages_still_out_and_sends_none_again(self):
        self.leaves_with_messages_out(DISCONNECT, 'disconnect', 'Disconnecting now')

    def test_unlinking_warns_about_messages_still_out_and_sends_none_again(self):
        self.leaves_with_messages_out(UNLINK, 'logout', 'Unlinking now')

    def test_disconnect_clears_the_reply_and_the_next_account_starts_empty(self):
        self.link('/synthetic/store')
        self.open(ALICE)
        self.window.write('private words')
        self.ask(DISCONNECT)
        self.window.click(DISCONNECT)
        self.only('disconnect', gen=self.window.gen)
        old = self.window.gen
        self.window.emit('closed')
        self.assertForgotten(self.window.state())
        self.link()
        self.assertGreater(self.window.gen, old)
        self.window.emit('messages', gen=old, chat=ALICE, messages=[message('OLD', 'From the last account')])
        seen = self.open(ALICE)
        self.assertWords(seen, '')
        self.assertFalse(shows(seen, 'From the last account'))
        self.window.do('undo')
        self.assertWords(self.window.state(), '')

    def test_sign_out_waits_for_whatsapp_and_a_refusal_keeps_the_account(self):
        self.link()
        self.open(ALICE)
        self.window.write('not lost yet')
        self.ask(UNLINK)
        self.window.click(UNLINK)
        self.only('logout', gen=self.window.gen)
        self.assertEqual(self.window.state()['page'], 'live')
        self.window.emit('error', code='logout_failed')
        seen = self.window.state()
        self.assertEqual((seen['page'], seen['online']), ('live', True))
        self.assertWords(seen, 'not lost yet')
        self.ask(UNLINK)
        self.window.click(UNLINK)
        self.only('logout', gen=self.window.gen)
        self.window.emit('closed')
        self.assertForgotten(self.window.state())

    def test_a_revoked_account_leaves_nothing_on_screen(self):
        self.link()
        self.open(ALICE)
        self.window.write('private words')
        self.window.emit('error', code='revoked')
        seen = self.window.state()
        self.assertEqual((seen['page'], seen['code'], seen['online']), ('failed', 'revoked', False))
        self.assertWords(seen, '')
        self.assertFalse(shows(seen, 'Alice') or shows(seen, 'private words'))
        self.assertTrue(shows(seen, 'Unsent drafts were cleared'), names(seen))

    def test_a_dead_worker_stops_sending_and_leaves_the_words(self):
        self.link()
        self.open(ALICE)
        self.window.write('still mine')
        self.window.worker.shutdown(socket.SHUT_RDWR)
        self.window.do('key', key=RETURN)
        seen = self.window.state()
        self.assertEqual((seen['page'], seen['online'], seen['code']), ('live', False, 'unavailable'))
        self.assertTrue(shows(seen, 'Alice wrote this'))
        self.assertWords(seen, 'still mine')


class StartPage(Case):
    """What linking does to the settings file. Only these tests give the hidden window one."""
    SAVED = {'launch': 'sample', 'landscape': 4, 'name': 'Lucia', 'theme': 'dark', 'language': 'en', 'read': False}
    UNSAVED = 'Settings couldn’t be saved'

    def setUp(self):
        super().setUp()
        self.file, self.lock = self.window.data / 'preferences.json', self.window.data / 'preferences.lock'
        self.write(json.dumps(self.SAVED).encode())
        # Runs before the look at an empty folder that ends every test.
        self.addCleanup(lambda: [p.unlink() for p in (self.file, self.lock) if p.exists()])
        self.window.do('settings')

    def write(self, raw):
        self.file.write_bytes(raw)
        self.file.chmod(0o600)

    def leave(self):
        self.window.click(MENU)
        self.window.click(f'{DISCONNECT}…')
        self.window.click(DISCONNECT)
        self.only('disconnect')
        self.window.emit('closed')
        seen = self.window.state()
        self.assertEqual(seen['page'], 'welcome')
        return seen

    def assertSaved(self, launch):
        """The start page is `launch`, every other choice is as it was and nothing is about the account."""
        raw = self.file.read_bytes()
        saved = json.loads(raw)
        self.assertEqual({k: saved[k] for k in self.SAVED}, dict(self.SAVED, launch=launch))
        self.assertEqual(self.file.stat().st_mode & 0o777, 0o600)
        for word in (b'Synthetic', b'1555', b'wblood-test', b'/synthetic', b'pair', b'resume', b'existing'):
            self.assertNotIn(word, raw)

    def test_a_confirmed_account_takes_the_samples_off_the_start_page(self):
        before = self.file.read_bytes()
        self.pair()
        self.window.emit('qr', qr='wblood-test:first')
        self.window.state()
        self.assertEqual(self.file.read_bytes(), before)
        self.window.emit('offline', managed=True, account='1555')
        self.assertEqual(self.window.state()['page'], 'live')
        self.assertSaved('')
        inode = self.file.stat().st_ino
        for event in ('online', 'offline', 'online'):
            self.window.emit(event, managed=True)
            self.window.state()
        self.assertEqual(self.file.stat().st_ino, inode, 'the same choice was saved again')
        self.assertFalse(shows(self.leave(), self.UNSAVED))

    def test_a_link_left_or_refused_saves_nothing(self):
        before, inode = self.file.read_bytes(), self.file.stat().st_ino
        self.pair()
        self.window.emit('qr', qr='wblood-test:first')
        self.window.click(CANCEL)
        self.window.emit('online', managed=True)
        self.assertEqual(self.window.state()['page'], 'phone')
        self.window.requests()
        self.window.do('choose', '/synthetic/store')
        self.window.gen = self.only('existing')['gen']
        self.window.emit('error', code='invalid')
        self.assertEqual(self.window.state()['page'], 'failed')
        self.assertEqual((self.file.read_bytes(), self.file.stat().st_ino), (before, inode))

    def test_settings_that_cannot_be_saved_stay_whole_and_the_next_link_tries_again(self):
        """Another window has the lock, then the file is damaged. The account opens all the same."""
        before = self.file.read_bytes()
        self.lock.touch(0o600)
        with self.lock.open('rb') as held:
            fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
            self.link()
        self.assertEqual(self.file.read_bytes(), before)
        self.assertTrue(shows(self.leave(), self.UNSAVED))
        damaged = b'{"name":"incomplete"'
        self.write(damaged)
        self.link('/synthetic/store')
        self.assertEqual(self.file.read_bytes(), damaged)
        self.assertTrue(shows(self.leave(), self.UNSAVED))
        self.write(before)
        self.window.do('settings')
        self.link()
        self.assertSaved('')
        self.assertFalse(shows(self.leave(), self.UNSAVED))


class Quitting(Case):
    """⌘Q, ⌘W, the close button and Quit in the Dock all reach the window as one request."""
    LOST = 'You’ll lose your draft to Alice Synthetic.'

    def asked(self, *words):
        """The window stays, and its question says `words`."""
        seen = self.window.state()
        self.assertFalse(seen['closed'], 'the window closed without asking')
        self.assertFalse(seen['writing'], 'the reply can be written behind the question')
        for text in ('Quit WhatsBlood?', *words):
            self.assertTrue(shows(seen, text), (text, names(seen)))
        return seen

    def assertClosed(self, seen, secret=None):
        """The worker hears nothing more, only the end of its link, and no file has the words."""
        self.assertTrue(seen['closed'], names(seen))
        self.nothing()
        self.assertEqual(self.window.worker.recv(1), b'')
        for path in self.home.rglob('*'):
            if secret and path.is_file():
                self.assertNotIn(secret.encode(), path.read_bytes(), path)

    def test_words_typed_right_before_the_quit_are_asked_about_and_kept(self):
        self.link()
        self.open(ALICE)
        before = self.window.write('not yet')['caret']
        self.window.do('type', ', wait')
        self.window.do('quit')
        self.asked(self.LOST)
        seen = self.window.click('Cancel')
        self.assertWords(seen, 'not yet, wait')
        self.assertEqual((seen['writing'], seen['focused'], seen['caret'][1:]), (True, True, before[1:]))
        self.window.do('undo')
        self.assertNotEqual(self.window.state()['composer'], 'not yet, wait')
        self.nothing()

    def test_the_first_words_of_a_reply_are_asked_about_before_any_frame_shows_them(self):
        self.link()
        self.open(ALICE)
        self.window.do('type', 'one')
        self.window.do('quit')
        self.asked(self.LOST)
        self.assertWords(self.window.click('Cancel'), 'one')
        self.nothing()

    def test_a_held_quit_or_return_never_says_yes(self):
        self.link()
        self.open(ALICE)
        self.window.write('not yet')
        for _ in range(8):
            self.window.do('quit')
            self.asked(self.LOST)
        self.window.strike(PRESSED)
        for _ in range(8):
            self.window.strike(REPEATED)
        self.window.do('quit')
        self.asked(self.LOST)
        self.nothing()
        self.assertClosed(self.window.click(QUIT), 'not yet')

    def test_with_nothing_to_lose_the_window_just_closes(self):
        self.link()
        self.open(ALICE)
        self.window.do('type', '  ')
        self.window.do('quit')
        self.assertClosed(self.window.state())

    def test_a_send_right_before_the_quit_goes_out_once_and_is_asked_about(self):
        self.link()
        self.open(ALICE)
        for n, how in enumerate((('return', ''), ('click', 'Send'))):
            with self.subTest(how[0]):
                self.window.write('on my way')
                self.window.do(*how)
                self.window.do('quit')
                sent = self.only('send', chat=ALICE, body='on my way', gen=self.window.gen)
                seen = self.asked('is still being sent. Quitting now may stop it. Check your phone before sending again.')
                self.assertFalse(shows(seen, 'lose your draft'))
                self.window.do('quit')
                self.asked()
                self.nothing()
                self.window.emit('sent', chat=ALICE, seq=sent['seq'], id=f'A{n + 2}')
                self.assertFalse(shows(self.asked(), 'being sent'))
                self.assertWords(self.window.click('Cancel'), '')
                self.nothing()
        self.window.do('quit')
        self.assertClosed(self.window.state())

    def test_a_return_behind_the_quit_sends_nothing(self):
        self.link()
        self.open(ALICE)
        self.window.write('not yet')
        for back in (True, False):
            with self.subTest(cancelled=back):
                self.window.do('quit')
                self.window.do('return')
                self.asked(self.LOST)
                self.nothing()
                if back:
                    self.assertWords(self.window.click('Cancel'), 'not yet')
                    self.nothing()
        self.assertClosed(self.window.click(QUIT), 'not yet')

    def test_an_unconfirmed_message_is_asked_about_and_never_sent_again(self):
        self.link()
        self.open(ALICE)
        self.window.write('on my way')
        self.window.do('return')
        sent = self.only('send', body='on my way')
        self.window.emit('error', code='uncertain', chat=ALICE, seq=sent['seq'])
        self.window.do('quit')
        self.asked('A message to Alice Synthetic was never confirmed. It may already have been sent. Check your phone before sending again.')
        self.assertClosed(self.window.click(QUIT), 'on my way')

    def test_losing_the_worker_behind_the_question_answers_nothing(self):
        self.link()
        self.open(ALICE)
        self.window.write('still mine')
        self.window.do('quit')
        self.asked(self.LOST)
        for event in (('offline', {}), ('error', {'code': 'failed'}), ('online', {})):
            self.window.emit(event[0], managed=True, **event[1])
            self.asked(self.LOST)
        self.window.worker.shutdown(socket.SHUT_RDWR)
        self.asked(self.LOST)
        self.assertWords(self.window.click('Cancel'), 'still mine')

    def test_a_disconnect_already_confirmed_is_not_asked_about_again(self):
        self.link()
        self.open(ALICE)
        self.window.write('gone anyway')
        self.window.click(MENU)
        self.window.click(f'{DISCONNECT}…')
        self.window.click(DISCONNECT)
        self.only('disconnect')
        self.window.do('quit')
        self.assertClosed(self.window.state(), 'gone anyway')

    def test_cancel_gives_the_keyboard_back_to_an_open_search(self):
        self.link()
        self.open(ALICE)
        self.window.write('not yet')
        self.assertFalse(self.window.click('Search chats')['focused'])
        self.window.do('quit')
        self.asked(self.LOST)
        seen = self.window.click('Cancel')
        self.assertEqual((seen['writing'], seen['focused']), (True, False))
        self.assertWords(seen, 'not yet')

    @unittest.skipUnless(MAC, 'only AppKit composes accents')
    def test_a_half_typed_accent_counts_as_a_draft(self):
        self.link()
        self.open(ALICE)
        self.window.do('mark', '´')
        self.window.do('quit')
        self.asked(self.LOST)
        self.assertWords(self.window.click('Cancel'), '´')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--ui', type=Path, help='run this build of the harness')
    parser.add_argument('--keep', type=Path, help='leave the build here for --ui')
    options, rest = parser.parse_known_args()
    with harness(options.ui, options.keep):
        unittest.main(argv=[sys.argv[0], *rest])
