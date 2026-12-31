"""Replies, new messages and older pages through the real hidden window, worker and wblood-wacli.

link_window.py plays the worker and linked_device.py plays the window. Here the two real ends share one
socket, so each side's JSON has to suit the other. The store is synthetic, and linked_fixture.Owner stands
in for its running `wacli sync`, which the worker asks for health and sends directly. The gate below is the only
helper the worker can start. It passes four --read-only commands on and refuses the rest, so that nothing can
link a phone, open a session or start a sync.

usage: python3 -B qa/link_roundtrip.py [-v] [--ui PROGRAM | --keep PROGRAM]
Needs an Apple silicon Mac, build/wblood-connector and build/wblood-wacli. See link_window.py for --ui.
"""
import argparse
import contextlib
import fcntl
import json
import os
from pathlib import Path
import pwd
import re
import select
import shutil
import socket
import sqlite3
import subprocess
import sys
import time
import unittest

sys.path.insert(0, str(Path(__file__).resolve().parent))
import link_window  # noqa: E402
import linked_fixture  # noqa: E402
from linked_fixture import ALICE, SANDBOX, START, WACLI, WORKER, Owner, add_message, until  # noqa: E402

TITLE, SAVED = 'Synthetic Alice', 'line one\nline two 👋'
REPLY = 'Olá 👋\n"quoted" \\ <b>&'
LATE = 'late "answer" \\ <b>& café 👋 \u2028end'
DRAFT = 'not sent, "só um rascunho" 👋'
# The worker reads 200 messages at a time, so the newest page starts in the middle of one second.
ROWS, PAGE, SECOND = 260, 200, 50
PAGE_UP = 0xF72C
EARLIER, NEWER, LATEST = 'Show earlier messages', 'Newer messages', 'Latest'
START_OF_CHAT = 'Earlier messages may only be on your phone'

GATE = '''#!/usr/bin/python3 -I
import json, os, stat, sys
here = os.path.dirname(os.path.abspath(__file__))
data = sys.stdin.buffer.read()
option, store, *args = json.loads(data)
command = ' '.join(a for a in args if not a.startswith('-'))
reads = ('doctor', 'chats list', 'groups list', 'messages list')
allowed = option == '--store' and '--read-only' in args and command in reads
try:
    held = stat.S_ISFIFO(os.fstat(HELD).st_mode)
except OSError:
    held = False
with open(os.path.join(here, 'calls.log'), 'a') as log:
    log.write(('' if allowed else 'refused ') + ('' if held else 'untracked ') + command + '\\n')
if not allowed:
    sys.exit(1)
again, end = os.pipe()
os.write(end, data)
os.close(end)
os.dup2(again, 0)
wacli = os.path.join(here, 'wacli')
os.execv(wacli, [wacli])
'''

PROBE = '''
import os, socket, sys
def refused(action):
    try:
        action()
    except PermissionError:
        return True
server = socket.socket(socket.AF_UNIX)
server.bind('probe.sock')
server.listen(1)
socket.socket(socket.AF_UNIX).connect('probe.sock')
os.unlink('probe.sock')
if not refused(lambda: socket.socket(socket.AF_INET, socket.SOCK_DGRAM).connect(('127.0.0.1', 9))):
    sys.exit('IP sockets work')
if not refused(lambda: os.stat(sys.argv[1])):
    sys.exit('the real home is open')
'''


def confined():
    """Unix sockets only, and on the Mac no real home, Keychain or clipboard. Children inherit it."""
    if not link_window.MAC:
        return [sys.executable, '-I', str(SANDBOX)]
    return ['/usr/bin/sandbox-exec', '-p', '(version 1)(allow default)(deny network*)'
            '(allow network* (local unix-socket) (remote unix-socket))'
            '(deny network-outbound (literal "/private/var/run/mDNSResponder"))'
            '(deny mach-lookup (global-name "com.apple.SecurityServer") (global-name "com.apple.pasteboard.1"))'
            f'(deny file* (subpath {json.dumps(real_home())}))']


def real_home():
    return os.path.realpath(pwd.getpwuid(os.getuid()).pw_dir)


class Box(linked_fixture.Box):
    """The fixture's private HOME, with the programs copied in because the checkout may be in the real one.

    Its path is resolved because /tmp is a link on the Mac, and the worker refuses a store behind one.
    """

    def __init__(self, case):
        super().__init__(case)
        self.home = self.home.resolve()
        self.env.update(HOME=str(self.home), TMPDIR=str(self.home))
        self.app = self.home / 'app'
        self.app.mkdir(mode=0o700)
        shutil.copy(WORKER, self.app / 'wblood-connector')
        shutil.copy(WACLI, self.app / 'wacli')
        self.alive, end = os.pipe()
        case.addCleanup(os.close, self.alive)
        try:
            # Go gives a child's own files the low numbers, over anything it would have inherited there.
            held = fcntl.fcntl(end, fcntl.F_DUPFD_CLOEXEC, 64)
        finally:
            os.close(end)
        # A file object, because closing it again cannot close another file that took its number.
        self.held = os.fdopen(held, 'wb', 0)
        case.addCleanup(self.held.close)
        (self.app / 'wblood-wacli').write_text(GATE.replace('HELD', str(held)))
        (self.app / 'wblood-wacli').chmod(0o700)

    def popen(self, program, *args, **options):
        program = self.app / 'wacli' if program == WACLI else program
        pipes = dict.fromkeys(('stdin', 'stdout', 'stderr'), subprocess.PIPE)
        return subprocess.Popen([*confined(), str(program), *args], env=self.env, cwd=self.home, **{**pipes, **options})

    def calls(self):
        log = self.app / 'calls.log'
        return log.read_text().splitlines() if log.exists() else []

    def start(self, **options):
        """Start the worker with the only write end of a pipe. Its guards and helpers inherit that end."""
        with self.held:
            return self.popen(self.app / 'wblood-connector', pass_fds=[self.held.fileno()], **options)

    def running(self):
        """Whether the worker, a guard or a helper still holds the pipe. No process is looked up.

        A process group would miss the helpers, because each guard starts its own. The gate logs a helper without the pipe.
        """
        return not select.select([self.alive], [], [], 0)[0]


class Taker(Owner):
    """Can say that WhatsApp took a message its own store did not keep. `taken` has the IDs it gave."""

    def __init__(self, store):
        self.warning, self.taken = '', []
        super().__init__(store)

    def reply(self, request, probe):
        reply = super().reply(request, probe)
        if not probe and reply and reply.get('id'):  # A refusal has no ID, and a lost answer is None.
            self.taken.append(reply['id'])
            reply.update({'store_warning': self.warning} if self.warning else {})
        return reply


def row_key(n):
    return f'3A5550100002AAAA{n:04d}'


def fill(store):
    """Give Alice a long chat, with SECOND messages in each second."""
    with contextlib.closing(sqlite3.connect(store / 'wacli.db')) as db, db:
        db.executemany('INSERT INTO messages(chat_jid,msg_id,sender_jid,sender_name,ts,from_me,text,display_text) '
                       'VALUES(?,?,?,?,?,0,?,?)',
                       [(ALICE, row_key(n), ALICE, TITLE, START + 10 + n // SECOND, f'row {n:03d}', f'row {n:03d}')
                        for n in range(ROWS)])


def bubbles(seen, who):
    """The words of each message from `who`, from top to bottom. The chat list has these words with a date, not a time.

    A message has them twice: its click label, and the name VoiceOver gets.
    """
    found = [re.fullmatch(rf'{who}, \d+:\d\d(?: [AP]M)?\. (.*)', c['label']) for c in seen['controls'] if c['role'] == 'click']
    return [m[1] for m in found if m]


def rows(seen):
    """The numbers of fill's messages that are laid out, from top to bottom."""
    return [int(words[4:]) for words in bubbles(seen, TITLE) if words.startswith('row ')]


def listed(seen, title):
    """The whole name of a chat's row in the list, because a bubble from that person starts the same."""
    return next(c['label'] for c in seen['controls'] if c['role'] == 'click' and c['label'].startswith(f'{title}, ')
                and not bubbles({'controls': [c]}, title))


class Roundtrip(unittest.TestCase):
    def setUp(self):
        self.box = Box(self)
        if link_window.MAC:
            probe = self.box.popen('/usr/bin/python3', '-I', '-c', PROBE, real_home())
            err = probe.communicate(timeout=60)[1]
            self.assertEqual(probe.returncode, 0, f'the sandbox does not hold: {err.decode()}')
        self.store = self.box.store('mine')
        owner = Taker(self.store)
        self.addCleanup(owner.__exit__)
        self.owner = owner
        ours, theirs = socket.socketpair()
        with ours, theirs, open(self.box.home / 'worker.log', 'wb') as errors:
            self.window = link_window.Window(self.box.home, link=theirs)
            self.addCleanup(self.kill, self.window.child)
            self.worker = self.box.start(stdin=ours, stdout=ours, stderr=errors)
            self.addCleanup(self.kill, self.worker)

    def kill(self, child):
        """Only after a failure is anything still running here."""
        if child.poll() is None:
            child.kill()
            child.wait()
        for pipe in (child.stdin, child.stdout):
            if pipe:
                with contextlib.suppress(OSError):
                    pipe.close()

    def wait(self, what, ready, timeout=30):
        end = time.monotonic() + timeout
        while True:
            seen = self.window.state()
            if ready(seen):
                return seen
            if seen['page'] == 'failed' or time.monotonic() > end:
                raise AssertionError((f'not {what}', seen['page'], seen['code'], link_window.names(seen), self.box.calls()))
            time.sleep(0.05)

    def assertWords(self, seen, words):
        """The state and the composer agree on what is written."""
        self.assertEqual((seen['draft'], seen['composer']), (words, words))

    def join(self, loaded=lambda s: link_window.shows(s, SAVED)):
        """Choose the store and open Alice's chat. `loaded` must not take the preview in the chat list for a message."""
        window, shows = self.window, link_window.shows
        first = window.state()
        self.assertEqual((first['page'], first['sample']), ('welcome', False))
        window.do('join')
        window.click(link_window.CONNECT)
        window.do('choose', str(self.store))
        seen = self.wait('online with its chats', lambda s: s['page'] == 'live' and s['online'] and shows(s, TITLE))
        self.assertFalse(seen['managed'], 'the window could unlink an account it did not link')

        window.click(TITLE)
        seen = self.wait('reading the chat', lambda s: s['writing'] and loaded(s))
        self.assertEqual(seen['selected'], ALICE)
        self.assertFalse(shows(seen, LATE))
        self.assertTrue(self.box.running())
        return seen

    def leave(self, sends):
        """Disconnect, close the window and let the worker follow. `sends` is all that WhatsApp was ever given."""
        window = self.window
        window.click(link_window.MENU)
        window.click(f'{link_window.DISCONNECT}…')
        window.click(link_window.DISCONNECT)
        last = self.wait('disconnected', lambda s: s['page'] == 'welcome')
        self.assertEqual((last['online'], last['selected'], last['jobs'], last['sample']), (False, '', 0, False))
        self.assertWords(last, '')
        if link_window.MAC:
            self.assertTrue(last['unseen'], 'the window was shown or activated')

        window.close()
        self.assertEqual(self.worker.wait(15), 0)
        until(lambda: not self.box.running(), 'a helper outlived the worker')
        self.assertEqual([(r['kind'], r['to'], r['message'], r.get('reply_to', '')) for r in self.owner.sends], sends)
        self.assertEqual(set(self.box.calls()), {'doctor', 'chats list', 'groups list', 'messages list'})
        self.assertEqual((self.box.home / 'worker.log').read_bytes(), b'')
        self.assertEqual(window.engine.calls, 0, 'the sample archive was asked')
        self.assertEqual(list(window.data.iterdir()), [])
        self.assertFalse(self.box.spawned.exists(), 'a clipboard or browser tool was started')

    def climb(self, top):
        """Read the page on screen from where it is up to `top`, with the key a person would use.

        Returns the numbers it saw. Every view has them in order, so a gap or a repeat fails on the way.
        """
        found, before = set(), None
        for _ in range(ROWS):
            seen = self.window.state()
            here = rows(seen)
            self.assertEqual(here, list(range(here[0], here[0] + len(here))) if here else [])
            found.update(here)
            # Rows just above the view are laid out too, so `top` can be clicked once the key moves nothing.
            if here == before and link_window.shows(seen, top):
                return sorted(found)
            before = here
            self.window.do('key', key=PAGE_UP)
        raise AssertionError((f'{top!r} never came', here))

    def test_a_reply_leaves_once_and_a_new_message_arrives(self):
        """LATE has U+2028 because Go escapes it. Previews flatten both texts, so only a bubble can show them.

        At the end the window goes first and the worker must follow.
        """
        window, shows = self.window, link_window.shows
        self.join()
        seen = window.write(REPLY)
        self.assertEqual((seen['draft'], seen['composer']), (REPLY, REPLY))
        self.assertEqual(self.owner.sends, [])
        window.do('key', key=link_window.RETURN)
        self.wait('told that the reply was sent', lambda s: self.owner.sends and (s['draft'], s['composer']) == ('', ''))

        add_message(self.store, '3A5550100001AAAAAA05', 9, LATE)
        self.wait('showing the new message', lambda s: shows(s, LATE))
        self.leave([('text', ALICE, REPLY, '')])

    def test_older_pages_lose_no_message_and_keep_the_reply(self):
        """The pages meet inside one second. LATE arrives while an older page is open and belongs only to the newest."""
        window, shows = self.window, link_window.shows
        fill(self.store)
        self.join(lambda s: ROWS - 1 in rows(s))
        window.write(DRAFT)
        self.assertEqual(self.climb(EARLIER), list(range(ROWS - PAGE, ROWS)))
        window.click(EARLIER)
        seen = self.wait('on the older page', lambda s: ROWS - PAGE - 1 in rows(s) and LATEST in link_window.names(s))
        self.assertWords(seen, DRAFT)
        self.assertEqual(self.climb(START_OF_CHAT), list(range(ROWS - PAGE)))

        window.click(NEWER)
        seen = self.wait('on the page after it', lambda s: ROWS - PAGE in rows(s))
        self.assertEqual(rows(seen)[0], ROWS - PAGE)
        self.assertWords(seen, DRAFT)

        add_message(self.store, '3A5550100001AAAAAA05', 90, LATE)
        seen = self.wait('showing the new message in the list', lambda s: shows(s, 'late "answer"'))
        self.assertFalse(shows(seen, LATE), 'a new message is under an older page')
        self.assertIn(ROWS - PAGE, rows(seen))
        window.click(LATEST)
        seen = self.wait('back at the new message', lambda s: shows(s, LATE))
        self.assertNotIn(LATEST, link_window.names(seen))
        self.assertWords(seen, DRAFT)

        window.click('Synthetic Group')
        seen = self.wait('in the group', lambda s: s['writing'] and bubbles(s, TITLE) == ['in the group'])
        self.assertWords(seen, '')
        window.click(listed(seen, TITLE))
        seen = self.wait('back in the chat', lambda s: s['selected'] == ALICE and shows(s, LATE))
        self.assertWords(seen, DRAFT)
        self.leave([])

    def test_a_reply_to_a_message_on_another_page_waits_for_that_page(self):
        window, shows = self.window, link_window.shows
        fill(self.store)
        self.join(lambda s: ROWS - 1 in rows(s))
        window.click(next(c['label'] for c in window.state()['controls'] if rows({'controls': [c]}) == [ROWS - 1]))
        window.click('Reply')
        window.write(DRAFT)
        self.climb(EARLIER)
        window.click(EARLIER)
        self.wait('told where the quoted message is', lambda s: shows(s, 'The quoted message isn’t on this page.'))
        window.do('key', key=link_window.RETURN)
        self.assertWords(window.state(), DRAFT)
        self.assertEqual(self.owner.sends, [])
        window.click(LATEST)
        seen = self.wait('back at the quoted message', lambda s: ROWS - 1 in rows(s) and not shows(s, 'The quoted message'))
        self.assertWords(seen, DRAFT)
        window.do('key', key=link_window.RETURN)
        self.wait('told that the reply was sent', lambda s: self.owner.sends and (s['draft'], s['composer']) == ('', ''))
        self.leave([('text', ALICE, DRAFT, row_key(ROWS - 1))])

    def test_a_message_whatsapp_took_without_a_copy_is_never_sent_again(self):
        window, shows = self.window, link_window.shows
        self.owner.warning = 'synthetic: the message was sent but not saved'
        self.join()
        window.write(DRAFT)
        window.do('key', key=link_window.RETURN)
        seen = self.wait('told that the copy may be missing', lambda s: shows(s, 'There’s no need to send it again.'))
        self.assertTrue(shows(seen, DRAFT))
        self.assertWords(seen, '')
        self.assertFalse(shows(seen, 'synthetic: '), 'the warning has private details')
        window.do('key', key=link_window.RETURN)
        self.assertWords(window.state(), '')

        add_message(self.store, self.owner.taken[0], 90, DRAFT, me=True)
        seen = self.wait('content with the copy', lambda s: not shows(s, 'There’s no need to send it again.'))
        self.assertEqual(bubbles(seen, 'You').count(DRAFT), 1)
        self.leave([('text', ALICE, DRAFT, '')])

    def test_a_refused_reply_is_told_from_an_unconfirmed_one_and_neither_repeats(self):
        """Each try has its own words, so `leave` would see any of them go out twice."""
        window, shows = self.window, link_window.shows
        refused, doubt = f'Not sent to {TITLE}. Your text is still here.', f'We couldn’t confirm your message to {TITLE} was sent.'
        words = [DRAFT, f'{DRAFT} 2', f'{DRAFT} 2 3']
        self.join()

        self.owner.send = 'refuse'
        window.write(DRAFT)
        window.do('key', key=link_window.RETURN)
        seen = self.wait('told that the reply was refused', lambda s: shows(s, refused) or shows(s, doubt))
        self.assertTrue(shows(seen, refused), 'a refusal looks unconfirmed')
        self.assertIn('Send again', link_window.names(seen))
        self.assertWords(seen, words[0])

        self.owner.send = 'lost'
        window.write(' 2')
        window.do('key', key=link_window.RETURN)
        seen = self.wait('told that the reply is unconfirmed', lambda s: len(self.owner.sends) == 2 and shows(s, doubt))
        self.assertFalse(shows(seen, refused), 'an unconfirmed reply looks refused')
        self.assertNotIn('Send again', link_window.names(seen))
        self.assertWords(seen, words[1])
        window.do('key', key=link_window.RETURN)
        self.assertWords(window.state(), words[1])
        self.assertEqual(self.owner.taken, [], 'a reply without an ID was counted as taken')

        self.owner.send = 'ok'
        window.click('It wasn’t sent')
        window.write(' 3')
        window.do('key', key=link_window.RETURN)
        self.wait('told that the reply was sent', lambda s: self.owner.taken and (s['draft'], s['composer']) == ('', ''))
        self.assertEqual(len(self.owner.taken), 1)
        self.leave([('text', ALICE, body, '') for body in words])


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument('--ui', type=Path, help='run this build of the harness')
    parser.add_argument('--keep', type=Path, help='leave the build here for --ui')
    options, rest = parser.parse_known_args()
    for program in (WORKER, WACLI):
        if not program.is_file():
            sys.exit(f'{program} is missing. Run make connector first.')
    with link_window.harness(options.ui, options.keep):
        unittest.main(argv=[sys.argv[0], *rest])
