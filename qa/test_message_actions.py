"""Edit, react, pin, rename, reply, poll and plan in the real engine while agents read through the CLI."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import contextlib
import json
import sqlite3
import subprocess
import threading
import time
import unittest

from harness import isolated, wait_until

CHAT_CHANGED = 4503599627370496
MESSAGE_CHANGED = 4503599627370497
FOREVER = 253402300799

MARINA, LISBON, SEALED, LUKASZ = 1, 2, 3, 12
TAXI, SLICE, VOICE, LUNCH, NEEDLE = 100000, 99999, 99996, 99977, 39592
NOWHERE = 900000000

LISTS = {'pins': ('pins', 'pinnedMessages'), 'stars': ('stars', 'starredMessages'),
         'media': ('media', 'sharedMedia')}
QUOTE = ('quote', 'quote_sender', 'quote_mine')
ON_A_MESSAGE = (('react', {'body': '👍'}), ('edit', {'body': 'Changed'}), ('pinMessage', {'until': FOREVER}),
                ('unpinMessage', {}))


def ids(reply):
    return [m['id'] for m in reply['messages']]


def for_agents(row):
    """What an agent may see of a row in the window: that there is a file, never which one."""
    seen = {name: value for name, value in row.items() if name != 'attachment'}
    return dict(seen, file=True) if row.get('attachment') else seen


class Archive(unittest.TestCase):
    maxDiff = 3000

    def setUp(self):
        context = isolated()
        self.app = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)
        self.store = self.ok('resume')['store']

    def tearDown(self):
        self.assertIsNone(self.app.daemon.poll(), 'the engine stopped')
        self.assertEqual(self.app.sql('PRAGMA quick_check'), [('ok',)])

    def ok(self, op, **fields):
        reply = self.app.req(op, **fields)
        self.assertTrue(reply.get('ok'), (op, fields, reply))
        return reply

    def refused(self, op, code, **fields):
        reply = self.app.req(op, **fields)
        self.assertEqual(reply, {'ok': False, 'error': code}, (op, fields))

    def chat(self, chat):
        return next(row for row in self.ok('directory')['chats'] if row['id'] == chat)

    def revision(self, chat):
        return self.chat(chat)['revision']

    def change(self, action, chat, **fields):
        request = dict(dict(store=self.store, action=action, chat=chat), **fields)
        if 'revision' not in request:
            request['revision'] = self.revision(chat)
        return request

    def manage(self, action, chat, **fields):
        return self.ok('manage', **self.change(action, chat, **fields))['revision']

    def denied(self, action, chat, code, **fields):
        self.refused('manage', code, **self.change(action, chat, **fields))

    def send(self, chat, body, **fields):
        return self.ok('send', chat=chat, revision=self.revision(chat), body=body, **fields)['id']

    def attach(self, chat, key, name, **fields):
        return self.ok('attach', store=self.store, chat=chat, revision=self.revision(chat), key=key, body=name,
                       **fields)['id']

    def row(self, chat, message):
        around = self.ok('messages', chat=chat, around=message, limit=1)
        return next(m for m in around['messages'] if m['id'] == message)

    def agent(self, *args, stdin=''):
        """Run the agent CLI and return its exit code and everything it printed."""
        p = subprocess.run([*self.app.client, *map(str, args)], input=stdin, env=self.app.env,
                           timeout=7, text=True, capture_output=True)
        return p.returncode, p.stdout + p.stderr

    def propose(self, chat, key, body):
        revision = self.app.cli('messages', '--chat', chat, '--limit', 1)['revision']
        return self.app.cli('draft', '--chat', chat, '--revision', revision, '--agent', 'scout',
                            '--key', key, stdin=body)['id']

    def proposal(self, key):
        return self.app.cli('proposal', '--agent', 'scout', '--key', key)

    def seq(self):
        return self.ok('status')['seq']

    def targets(self, after):
        events = self.ok('changes', after=after, limit=100)['events']
        return [(e['chat'], e['target']) for e in events if e['kind'] == 'read']

    @contextlib.contextmanager
    def unchanged(self):
        before = self.ok('directory'), self.ok('status')
        yield
        self.assertEqual((self.ok('directory'), self.ok('status')), before)

    def walk(self, *args):
        """Read a whole agent list two rows at a time."""
        found = []
        while True:
            page = self.app.cli(*args, '--limit', 2, *(['--before', found[-1]['id']] if found else []))
            found.extend(page['messages'])
            self.assertLess(len(found), 100, 'the list never ends')
            if not page['has_more']:
                break
            self.assertEqual(len(page['messages']), 2)
        order = [m['id'] for m in found]
        self.assertEqual(order, sorted(set(order), reverse=True))
        return found

    def restart(self):
        self.app.close()
        self.app.start()

    def age(self, message, seconds):
        """Move a message into the past in this test's private archive."""
        self.app.close()
        with contextlib.closing(sqlite3.connect(str(self.app.db))) as db:
            db.execute('UPDATE messages SET ts=? WHERE id=?', (int(time.time()) - seconds, message))
            db.commit()
        self.app.start()


class MessageActions(Archive):
    def test_a_reaction_is_one_emoji_on_any_visible_message(self):
        a = self.app
        self.propose(MARINA, 'react-1', 'Shall I call a taxi?')
        before, cursor = self.chat(MARINA), self.seq()
        self.assertNotIn('reaction', self.row(MARINA, SLICE))
        for emoji in ('👍', '❤️', '😂', '😮', '😢', '🙏', '👎', '🔥', '🎉', '😍', '✅', '👍🏽', '🇵🇹', '👩‍👩‍👧'):
            with self.subTest(emoji=emoji):
                self.assertEqual(self.manage('react', MARINA, id=SLICE, body=emoji), before['revision'])
                self.assertEqual(self.row(MARINA, SLICE)['reaction'], emoji)
        self.manage('react', MARINA, id=TAXI, body='😂')
        self.assertEqual(set(self.targets(cursor)), {(MARINA, MESSAGE_CHANGED)})
        self.assertEqual(self.chat(MARINA), before)
        self.assertEqual(self.proposal('react-1')['state'], 'pending')
        shown = {m['id']: m.get('reaction') for m in a.cli('messages', '--chat', MARINA, '--limit', 3)['messages']}
        self.assertEqual((shown[TAXI], shown[SLICE]), ('😂', '👩‍👩‍👧'))
        self.assertEqual(a.cli('search', 'one slice', '--chat', MARINA)['messages'][0]['reaction'], '👩‍👩‍👧')

        gone = a.sql('SELECT id FROM messages WHERE chat=? AND deleted=1 LIMIT 1', MARINA)[0][0]
        with self.unchanged():
            self.manage('react', MARINA, id=TAXI, body='😂')
            for body in ('ok', 'a👍', '👍👍', '👍 ', ' ', '1️⃣', '👍' * 500):
                self.denied('react', MARINA, 'bad_body', id=TAXI, body=body)
            for message in (LUNCH, gone, NOWHERE, 0):
                self.denied('react', MARINA, 'not_found', id=message, body='👍')
        self.assertEqual(self.row(MARINA, TAXI)['reaction'], '😂')
        self.manage('react', MARINA, id=TAXI, body='')
        self.assertNotIn('reaction', self.row(MARINA, TAXI))
        with self.unchanged():
            self.manage('react', MARINA, id=TAXI, body='')

    def test_an_edit_leaves_no_trace_of_the_old_words(self):
        a = self.app
        old, new = 'Dinner at the marmalade bar', 'Dinner at the licorice bar'
        approved = self.propose(LISBON, 'edit-1', old)
        message = self.ok('approve', id=approved, revision=self.revision(LISBON))['id']
        answer = self.send(LISBON, 'Booked for eight', reply_to=message)
        self.manage('star', LISBON, id=message)
        self.manage('react', LISBON, id=message, body='🎉')
        self.manage('pinMessage', LISBON, id=message, until=FOREVER)
        waiting = self.propose(LISBON, 'edit-2', 'Shall I tell the others?')
        original, revision, cursor = self.row(LISBON, message), self.revision(LISBON), self.seq()
        self.assertNotIn('edited_at', original)
        self.assertEqual(self.row(LISBON, answer)['quote'], old)

        began = int(time.time())
        edited = self.manage('edit', LISBON, id=message, body=new)
        self.assertGreater(edited, revision)
        self.assertEqual(self.revision(LISBON), edited)
        self.assertEqual(set(self.targets(cursor)), {(LISBON, MESSAGE_CHANGED)})
        row = self.row(LISBON, message)
        self.assertTrue(began - 1 <= row['edited_at'] <= time.time() + 1, row)
        self.assertEqual(row, dict(original, body=new, edited_at=row['edited_at']))
        self.assertEqual(self.row(LISBON, answer)['quote'], new)
        self.assertEqual(self.proposal('edit-2')['state'], 'stale')
        self.refused('approve', 'stale', id=waiting, revision=edited)

        for lookup in (lambda *words: self.ok('search', query=words[0]), lambda *words: a.cli('search', *words)):
            self.assertEqual(ids(lookup('marmalade')), [])
            self.assertEqual(ids(lookup('licorice')), [message])
        printed = [self.agent(*args) for args in (
            ('messages', '--chat', LISBON), ('messages', '--chat', LISBON, '--around', message), ('pins',),
            ('stars',), ('chats', '--all'), ('proposal', '--agent', 'scout', '--key', 'edit-1'))]
        for code, text in printed:
            self.assertEqual(code, 0, text)
            self.assertNotIn('marmalade', text)

        with self.unchanged():
            self.manage('edit', LISBON, id=message, body=new)
        self.manage('deleteMessage', LISBON, id=answer)
        self.assertEqual(self.chat(LISBON)['preview'], new)
        kept = self.row(LISBON, message)
        a.close()
        with contextlib.closing(sqlite3.connect(str(a.db))) as db:
            db.execute("INSERT INTO message_fts(message_fts) VALUES('integrity-check')")
            db.rollback()
        a.start()
        self.assertEqual(self.row(LISBON, message), kept)
        self.assertEqual(ids(a.cli('search', 'marmalade')), [])

    def test_only_recent_text_of_ones_own_can_be_edited(self):
        a = self.app
        mine = self.send(MARINA, 'On my way')
        theirs = self.ok('incoming', chat=MARINA, sender='Marina Costa', body='Take your time')['id']
        document = self.attach(MARINA, 'ab' * 16, 'Boarding pass.pdf')
        recording = self.attach(MARINA, 'cd' * 16, '🎙 0:05', duration=5)
        gone = self.send(MARINA, 'Never mind')
        self.manage('deleteMessage', MARINA, id=gone)
        with self.unchanged():
            for message, code in ((theirs, 'not_editable'), (document, 'not_editable'), (recording, 'not_editable'),
                                  (TAXI, 'edit_expired'), (gone, 'not_found'), (LUNCH, 'not_found'),
                                  (NOWHERE, 'not_found')):
                with self.subTest(message=message, code=code):
                    self.denied('edit', MARINA, code, id=message, body='Changed')
            for body in ('', ' \n ', 'x' * 4001, 'é' * 2001):
                self.denied('edit', MARINA, 'bad_body', id=mine, body=body)
        self.manage('edit', MARINA, id=mine, body='é' * 2000)
        self.assertEqual(self.row(MARINA, mine)['body'], 'é' * 2000)

        self.age(mine, 14 * 60)
        self.manage('edit', MARINA, id=mine, body='Nearly there')
        self.age(mine, 16 * 60)
        with self.unchanged():
            self.denied('edit', MARINA, 'edit_expired', id=mine, body='Too late')
        self.assertEqual(self.row(MARINA, mine)['body'], 'Nearly there')
        self.assertEqual(ids(a.cli('search', 'nearly there', '--chat', MARINA)), [mine])

    def test_pins_expire_and_stop_at_three_in_each_chat(self):
        self.propose(MARINA, 'pin-1', 'Shall I bring bread?')
        before, cursor = self.chat(MARINA), self.seq()
        for message in (TAXI, SLICE, VOICE):
            self.assertEqual(self.manage('pinMessage', MARINA, id=message, until=FOREVER), before['revision'])
        self.assertEqual(ids(self.ok('pins')), [TAXI, SLICE, VOICE])
        self.assertEqual(self.row(MARINA, VOICE)['pinned_until'], FOREVER)
        self.assertEqual(set(self.targets(cursor)), {(MARINA, MESSAGE_CHANGED)})
        self.assertEqual(self.chat(MARINA), before)
        self.assertEqual(self.proposal('pin-1')['state'], 'pending')

        fourth = self.row(MARINA, 99998)['id']
        with self.unchanged():
            self.denied('pinMessage', MARINA, 'pin_limit', id=fourth, until=FOREVER)
            self.manage('pinMessage', MARINA, id=TAXI, until=FOREVER)
            self.manage('unpinMessage', MARINA, id=fourth)
            for until in (0, 1, int(time.time()) - 60):
                self.denied('pinMessage', MARINA, 'bad_request', id=TAXI, until=until)
            for message in (LUNCH, NOWHERE):
                self.denied('pinMessage', MARINA, 'not_found', id=message, until=FOREVER)
        self.manage('pinMessage', MARINA, id=TAXI, until=FOREVER - 1)
        self.assertEqual(self.row(MARINA, TAXI)['pinned_until'], FOREVER - 1)
        self.manage('pinMessage', LISBON, id=LUNCH, until=FOREVER)
        self.assertEqual(ids(self.ok('pins', chat=LISBON)), [LUNCH])

        soon = int(time.time()) + 2
        self.manage('pinMessage', MARINA, id=VOICE, until=soon)
        wait_until(lambda: VOICE not in ids(self.ok('pins')), timeout=8, fail='the pin never ended')
        self.assertGreaterEqual(time.time(), soon)
        self.assertEqual(ids(self.app.cli('pins', '--chat', MARINA)), [TAXI, SLICE])
        self.manage('pinMessage', MARINA, id=fourth, until=FOREVER)
        self.manage('unpinMessage', MARINA, id=SLICE)
        self.assertNotIn('pinned_until', self.row(MARINA, SLICE))
        self.assertEqual([m['id'] for m in self.walk('pins')], [TAXI, fourth, LUNCH])
        self.manage('deleteMessage', MARINA, id=TAXI)
        self.manage('clear', LISBON)
        self.restart()
        self.assertEqual(ids(self.ok('pins')), [fourth])
        self.assertEqual(ids(self.app.cli('pins')), [fourth])

    def test_a_new_name_is_found_and_the_old_one_is_not(self):
        a = self.app
        self.propose(LUKASZ, 'name-1', 'Shall I call?')
        before, cursor = self.ok('directory')['chats'], self.seq()
        revision = self.manage('rename', LUKASZ, body='Wujek Łukasz')
        self.assertEqual(self.ok('directory')['chats'],
                         [dict(row, title='Wujek Łukasz') if row['id'] == LUKASZ else row for row in before])
        self.assertEqual(self.targets(cursor), [(LUKASZ, CHAT_CHANGED)])
        self.assertEqual(self.proposal('name-1')['state'], 'pending')
        self.assertEqual([r['id'] for r in a.cli('chats', '--query', 'wujek')['chats']], [LUKASZ])
        self.assertEqual(a.cli('chats', '--query', 'Łukasz Nowak')['chats'], [])
        self.assertEqual(a.cli('search', 'silkneedle')['messages'][0]['title'], 'Wujek Łukasz')
        with self.unchanged():
            self.manage('rename', LUKASZ, body='Wujek Łukasz')
            for title in ('', '  ', 'x' * 129, 'é' * 65):
                self.denied('rename', LUKASZ, 'bad_body', body=title)
            self.denied('rename', SEALED, 'restricted', body='Open')
        self.manage('rename', LISBON, body='é' * 64)
        self.assertEqual(self.chat(LISBON)['title'], 'é' * 64)
        self.manage('rename', LISBON, body='Marina Costa')
        self.assertEqual(len(a.cli('chats', '--query', 'marina costa')['chats']), 3)
        self.manage('lock', LUKASZ, revision=revision)
        self.assertEqual(a.cli('chats', '--query', 'wujek')['chats'], [])
        self.restart()
        self.assertEqual((self.chat(LUKASZ)['title'], self.chat(LISBON)['title']), ('Wujek Łukasz', 'Marina Costa'))

    def test_a_reply_quotes_its_source_until_that_is_deleted(self):
        a = self.app
        to_theirs = self.send(MARINA, 'Impossible', reply_to=SLICE)
        to_mine = self.send(MARINA, 'And tip the driver', reply_to=TAXI)
        nested = self.send(MARINA, 'I will', reply_to=to_mine)
        long = self.send(MARINA, 'Uma lista:\nlaranjas\n' + 'pão de ló, ' * 60)
        to_long = self.send(MARINA, 'That is a lot', reply_to=long)
        to_voice = self.send(MARINA, 'Got it', reply_to=VOICE)
        for source in (lambda m: self.row(MARINA, m), lambda m: next(
                row for row in a.cli('messages', '--chat', MARINA)['messages'] if row['id'] == m)):
            row = source(to_theirs)
            self.assertEqual((row['reply_to'], row['quote'], row['quote_sender'], bool(row.get('quote_mine'))),
                             (SLICE, 'One. Slice.', 'Marina Costa', False))
            row = source(to_mine)
            self.assertEqual((row['reply_to'], row['quote_mine']), (TAXI, True))
            self.assertIn('Taxi up the hill', row['quote'])
            self.assertEqual(source(nested)['quote'], 'And tip the driver')
            for message in (to_long, to_voice):
                quote = source(message)['quote']
                self.assertTrue(quote and '\n' not in quote and len(quote.encode()) <= 200, quote)
            for name in ('reply_to', *QUOTE):
                self.assertNotIn(name, source(TAXI))
        self.assertEqual(ids(a.cli('search', 'one slice', '--chat', MARINA)),
                         ids(self.ok('search', query='one slice', chat=MARINA)))
        self.assertNotIn(to_theirs, ids(a.cli('search', 'one slice', '--chat', MARINA)))

        self.manage('deleteMessage', MARINA, id=SLICE)
        for restarted in (False, True):
            if restarted:
                self.restart()
            for row in (self.row(MARINA, to_theirs),
                        a.cli('messages', '--chat', MARINA, '--around', to_theirs)['messages'][-6]):
                self.assertEqual((row['id'], row['reply_to']), (to_theirs, SLICE))
                self.assertFalse(set(QUOTE) & set(row), row)
            self.assertNotIn('One. Slice.', self.agent('messages', '--chat', MARINA)[1])

    def test_a_reply_needs_a_visible_source_in_its_own_chat(self):
        gone = self.app.sql('SELECT id FROM messages WHERE chat=? AND deleted=1 LIMIT 1', MARINA)[0][0]
        inside = self.app.sql('SELECT id FROM messages WHERE chat=? AND deleted=0 LIMIT 1', SEALED)[0][0]
        saved = self.ok('compose', store=self.store, chat=MARINA, revision=0, body='Half a reply')['revision']
        fields = dict(store=self.store, chat=MARINA, revision=self.revision(MARINA))
        with self.unchanged():
            for source in (LUNCH, gone, inside, NOWHERE):
                with self.subTest(source=source):
                    self.refused('send', 'reply_gone', body='Yes', reply_to=source, editor_revision=saved, **fields)
                    self.refused('attach', 'reply_gone', body='Map.pdf', key='ab' * 16, reply_to=source, **fields)
        self.assertEqual(self.ok('resume')['composers'], [{'chat': MARINA, 'body': 'Half a reply', 'revision': saved}])

        request = dict(fields, body='Map.pdf', key='ab' * 16, reply_to=TAXI)
        sent = self.ok('attach', **request)
        self.assertEqual(self.row(MARINA, sent['id'])['reply_to'], TAXI)
        self.assertEqual(self.ok('attach', **request)['id'], sent['id'])
        self.refused('attach', 'key_conflict', **dict(request, reply_to=SLICE))
        self.refused('attach', 'key_conflict', **dict(request, reply_to=0))

    def test_agent_lists_match_the_window_without_file_tokens(self):
        a = self.app
        tokens = ['ab' * 16, 'cd' * 16, 'ef' * 16]
        typed = self.send(MARINA, 'Boarding pass.pdf')
        document = self.attach(MARINA, tokens[0], 'Boarding pass.pdf')
        recording = self.attach(LISBON, tokens[1], '🎙 0:05', duration=5)
        photo = self.attach(LUKASZ, tokens[2], 'Terraço.jpg', reply_to=NEEDLE)
        link = self.send(LISBON, 'Menu: https://example.org/menu')
        for chat, message in ((MARINA, document), (MARINA, VOICE), (LISBON, recording), (LUKASZ, photo), (MARINA, typed)):
            self.manage('star', chat, id=message)
        for chat, message in ((MARINA, document), (LISBON, recording), (LISBON, link), (LUKASZ, photo)):
            self.manage('pinMessage', chat, id=message, until=FOREVER)

        found = {}
        for command, (window, op) in LISTS.items():
            for chat in (0, MARINA, LISBON, LUKASZ):
                with self.subTest(command=command, chat=chat):
                    shown = [for_agents(m) for m in self.ok(window, chat=chat, limit=100)['messages']]
                    self.assertGreater(len(shown), 0)
                    self.assertEqual(self.walk(command, '--chat', chat), shown)
                    self.assertEqual(a.req(op, agent_port=True, chat=chat, limit=100),
                                     {'ok': True, 'messages': shown, 'has_more': False})
                    found.update({m['id']: m for m in shown})
        self.assertLessEqual({document, recording, photo, link, VOICE}, set(ids(a.cli('media', '--limit', 100))))
        self.assertNotIn(typed, ids(a.cli('media', '--limit', 100)))

        kinds = {m: (found[m]['kind'], found[m].get('file')) for m in (typed, document, recording, photo, link, VOICE)}
        self.assertEqual(kinds, {typed: ('text', None), document: ('text', True), recording: ('voice', True),
                                 photo: ('text', True), link: ('text', None), VOICE: ('voice', None)})
        for message, chat, words in ((document, MARINA, 'boarding pass'), (recording, LISBON, None),
                                     (photo, LUKASZ, 'terraço')):
            near = a.cli('messages', '--chat', chat, '--around', message)['messages']
            self.assertEqual(next(m for m in near if m['id'] == message), found[message])
            if words:
                hits = a.cli('search', words, '--chat', chat)['messages']
                self.assertEqual(next(m for m in hits if m['id'] == message), found[message])
        self.assertEqual(self.row(MARINA, document)['attachment'], tokens[0])

        printed = ''.join(self.agent(*args)[1] for args in (
            ('chats', '--all'), ('pins',), ('stars',), ('media',), ('search', 'boarding'), ('changes',),
            *(('messages', '--chat', chat) for chat in (MARINA, LISBON, LUKASZ))))
        for hidden in ('"attachment"', *tokens):
            self.assertNotIn(hidden, printed)

        self.manage('edit', LISBON, id=link, body='The menu is on the fridge')
        self.assertNotIn(link, ids(a.cli('media', '--limit', 100)))
        self.manage('edit', LISBON, id=link, body='Menu again: www.example.org')
        self.assertIn(link, ids(a.cli('media', '--limit', 100)))

    def test_agent_lists_hide_locked_deleted_and_restricted_chats(self):
        a = self.app
        words = 'The spare key is under the fig tree'
        message = self.send(LUKASZ, words + ' https://example.org')
        kept = {'pins': LUNCH, 'stars': LUNCH, 'media': VOICE}
        for chat, target in ((LUKASZ, message), (LISBON, LUNCH)):
            self.manage('star', chat, id=target)
            self.manage('pinMessage', chat, id=target, until=FOREVER)
        for command in LISTS:
            self.assertEqual(ids(a.cli(command))[:2], [message, kept[command]])
            self.assertEqual(a.cli(command, '--chat', SEALED)['messages'], [])

        def assert_hidden():
            for command, (window, op) in LISTS.items():
                with self.subTest(command=command):
                    self.assertEqual(ids(self.ok(window)), [kept[command]])
                    self.assertEqual(ids(a.cli(command)), [kept[command]])
                    hidden, missing = (self.agent(command, '--chat', chat) for chat in (LUKASZ, 999999))
                    self.assertEqual(hidden, missing)
                    self.assertEqual((hidden[0], json.loads(hidden[1])['error']), (1, 'not_found'))
                    self.assertNotIn(words, self.agent(command, '--before', message + 1)[1])

        self.manage('lock', LUKASZ)
        assert_hidden()
        with self.unchanged():
            for chat, target in ((LUKASZ, message), (SEALED, 1)):
                for action, fields in ON_A_MESSAGE:
                    self.denied(action, chat, 'restricted', id=target, **fields)
                self.denied('rename', chat, 'restricted', body='Open')
                self.refused('send', 'restricted', chat=chat, revision=self.revision(chat), body='Hi', reply_to=target)
        self.manage('unlock', LUKASZ)
        for command in LISTS:
            self.assertEqual(ids(a.cli(command))[:2], [message, kept[command]])
        last = self.manage('delete', LUKASZ)
        assert_hidden()
        self.restart()
        assert_hidden()
        for action, fields in ON_A_MESSAGE:
            self.denied(action, LUKASZ, 'not_found', revision=last, id=message, **fields)

    def test_a_blocked_chat_can_only_be_unpinned_and_renamed(self):
        message = self.send(LUKASZ, 'See you at noon')
        self.manage('pinMessage', LUKASZ, id=message, until=FOREVER)
        self.manage('block', LUKASZ)
        with self.unchanged():
            for action, fields in ON_A_MESSAGE[:3]:
                self.denied(action, LUKASZ, 'blocked', id=message, **fields)
            self.refused('send', 'blocked', chat=LUKASZ, revision=self.revision(LUKASZ), body='Hi', reply_to=message)
        self.assertEqual(ids(self.app.cli('pins')), [message])
        self.manage('unpinMessage', LUKASZ, id=message)
        self.manage('rename', LUKASZ, body='Do not answer')
        self.assertEqual(ids(self.app.cli('pins')), [])
        self.assertEqual([r['id'] for r in self.app.cli('chats', '--query', 'do not answer')['chats']], [LUKASZ])
        self.manage('unblock', LUKASZ)
        self.manage('edit', LUKASZ, id=message, body='See you at one')
        self.assertEqual(self.row(LUKASZ, message)['body'], 'See you at one')

    def test_guards_and_agents_change_nothing(self):
        a = self.app
        message = self.send(MARINA, 'One more thing')
        actions = [(action, dict(fields, id=message)) for action, fields in ON_A_MESSAGE]
        actions.append(('rename', {'body': 'Changed'}))
        current = self.revision(MARINA)
        with self.unchanged():
            for action, fields in actions:
                with self.subTest(action=action):
                    self.denied(action, MARINA, 'store_changed', store='f' * 32, **fields)
                    self.denied(action, MARINA, 'store_changed', store='', **fields)
                    for revision in (0, current - 1, current + 1):
                        self.denied(action, MARINA, 'stale', revision=revision, **fields)
                    self.denied(action, 999999, 'not_found', revision=1, **fields)
                    self.refused('manage', 'forbidden', agent_port=True, **self.change(action, MARINA, **fields))
                    self.assertEqual(self.agent(action)[0], 2)
            for window, _ in LISTS.values():
                self.refused(window, 'forbidden', agent_port=True)
            for op, fields in (('send', {}), ('attach', {'key': 'ab' * 16})):
                self.refused(op, 'forbidden', agent_port=True, store=self.store, chat=MARINA, revision=current,
                             body='Hi', reply_to=message, **fields)
            for command in LISTS:
                for args in (['--limit', 101], ['--limit', 0], ['--chat', -1], ['--after', 1], ['words']):
                    self.assertEqual(self.agent(command, *args)[0], 2, (command, args))
        self.assertEqual(self.row(MARINA, message)['body'], 'One more thing')

    def test_three_agents_never_read_half_an_edit(self):
        a = self.app
        message = self.send(LISBON, 'Meet at the marmalade bar')
        answer = self.send(LISBON, 'I will be there', reply_to=message)
        ready, done, rounds = threading.Barrier(4, timeout=5), threading.Event(), Counter()

        def find(word):
            for m in a.cli('search', word, '--chat', LISBON)['messages']:
                if word not in m['body']:
                    raise AssertionError((word, m['body']))

        def read():
            page = {m['id']: m for m in a.cli('messages', '--chat', LISBON, '--limit', 5)['messages']}
            if page[answer]['quote'] != page[message]['body']:
                raise AssertionError((page[answer]['quote'], page[message]['body']))

        jobs = {'old': lambda: find('marmalade'), 'new': lambda: find('licorice'), 'read': read}

        def work(name):
            ready.wait()
            while not done.is_set():
                jobs[name]()
                rounds[name] += 1

        with ThreadPoolExecutor(3) as pool:
            futures = [pool.submit(work, name) for name in jobs]

            def busy():
                for future in futures:
                    if future.done():
                        future.result()
                return all(rounds[name] >= 10 for name in jobs)

            try:
                ready.wait()
                revision = self.revision(LISBON)
                for n in range(60):
                    word = ('licorice', 'marmalade')[n % 2]
                    revision = self.manage('edit', LISBON, revision=revision, id=message, body=f'Meet at the {word} bar')
                wait_until(busy, fail='an agent stalled')
            finally:
                done.set()
            for future in futures:
                future.result()
        self.assertEqual(ids(a.cli('search', 'marmalade')), [message])
        self.assertEqual(ids(a.cli('search', 'licorice')), [])


class PollsAndEvents(Archive):
    def request(self, chat, body, key, **fields):
        return dict(dict(store=self.store, chat=chat, revision=self.revision(chat), key=key, body=body), **fields)

    def poll(self, chat, question, options, key='a1' * 16, **fields):
        return self.ok('createPoll', **self.request(chat, question, key, options=options, **fields))['id']

    def event(self, chat, title, key='b2' * 16, **fields):
        fields.setdefault('starts', int(time.time()) + 86400)
        return self.ok('createEvent', **self.request(chat, title, key, **fields))['id']

    def seen_by_agent(self, chat, message):
        page = self.app.cli('messages', '--chat', chat, '--around', message)
        return next(m for m in page['messages'] if m['id'] == message)

    def test_a_poll_holds_only_the_persons_own_vote(self):
        a = self.app
        self.propose(LISBON, 'poll-1', 'Shall I ask everyone?')
        revision = self.revision(LISBON)
        poll = self.poll(LISBON, 'Where do we eat?', ['Tasca do Zé', 'Marisqueira', 'Em casa'])
        self.assertGreater(self.revision(LISBON), revision)
        self.assertEqual(self.proposal('poll-1')['state'], 'stale')
        many = self.poll(LISBON, 'Which days work?', ['Friday', 'Saturday', 'Sunday'], key='a2' * 16, multiple=True)
        fresh = {'options': ['Tasca do Zé', 'Marisqueira', 'Em casa'], 'multiple': False, 'choices': []}
        row = self.row(LISBON, poll)
        self.assertEqual((row['kind'], row['body'], row['mine'], row['poll']), ('text', 'Where do we eat?', True, fresh))
        self.assertNotIn('event', row)
        self.assertNotIn('poll', self.row(LISBON, LUNCH))

        self.propose(LISBON, 'poll-2', 'Shall I book?')
        before, cursor = self.chat(LISBON), self.seq()
        for choices in ([1], [0], [2]):
            self.assertEqual(self.manage('vote', LISBON, id=poll, choices=choices), before['revision'])
            self.assertEqual(self.row(LISBON, poll)['poll'], dict(fresh, choices=choices))
        self.manage('vote', LISBON, id=many, choices=[0, 2])
        self.assertEqual(sorted(self.row(LISBON, many)['poll']['choices']), [0, 2])
        self.assertEqual(set(self.targets(cursor)), {(LISBON, MESSAGE_CHANGED)})
        self.assertEqual(self.chat(LISBON), before)
        self.assertEqual(self.proposal('poll-2')['state'], 'pending')

        event = self.event(LISBON, 'Dinner')
        with self.unchanged():
            self.manage('vote', LISBON, id=poll, choices=[2])
            for message, choices in ((poll, [3]), (poll, [0, 1]), (poll, [1, 1]), (many, [0, 0]), (many, [0, 3])):
                self.denied('vote', LISBON, 'bad_request', id=message, choices=choices)
            for message in (LUNCH, event):
                self.denied('vote', LISBON, 'wrong_kind', id=message, choices=[0])
            for message in (TAXI, NOWHERE):
                self.denied('vote', LISBON, 'not_found', id=message, choices=[0])
            self.denied('edit', LISBON, 'not_editable', id=poll, body='Where do we drink?')
            self.denied('respond', LISBON, 'wrong_kind', id=poll, body='going')
            self.denied('cancelEvent', LISBON, 'wrong_kind', id=poll)
        self.manage('vote', LISBON, id=many, choices=[])
        self.assertEqual(self.row(LISBON, many)['poll']['choices'], [])

        answer = self.send(LISBON, 'Anywhere', reply_to=poll)
        self.assertEqual(self.row(LISBON, answer)['quote'], 'Where do we eat?')
        self.manage('star', LISBON, id=poll)
        shown = self.row(LISBON, poll)
        for reply in (a.cli('stars'), a.cli('search', 'where do we eat')):
            self.assertEqual(reply['messages'], [shown])
        self.assertEqual(self.seen_by_agent(LISBON, poll), shown)
        self.assertNotIn(poll, ids(a.cli('search', 'marisqueira', '--chat', LISBON)))
        self.restart()
        self.assertEqual(self.row(LISBON, poll), shown)
        self.manage('deleteMessage', LISBON, id=poll)
        self.assertNotIn('Tasca do Zé', self.agent('messages', '--chat', LISBON)[1])
        self.assertNotIn('quote', self.row(LISBON, answer))

    def test_an_event_can_be_answered_until_it_is_cancelled(self):
        a = self.app
        starts = int(time.time()) + 86400
        plain = self.event(LISBON, 'Dinner', starts=starts)
        full = self.event(LISBON, 'Quince supper', key='b3' * 16, starts=starts, ends=starts + 7200,
                          place='Rua da Saudade 4', details='Bring a coat', reply_to=LUNCH)
        blank = {'starts': starts, 'ends': 0, 'place': '', 'details': '', 'response': '', 'cancelled': False}
        row = self.row(LISBON, plain)
        self.assertEqual((row['kind'], row['body'], row['event']), ('text', 'Dinner', blank))
        self.assertNotIn('poll', row)
        rich = dict(blank, ends=starts + 7200, place='Rua da Saudade 4', details='Bring a coat')
        row = self.row(LISBON, full)
        self.assertEqual((row['event'], row['reply_to']), (rich, LUNCH))
        self.assertEqual(self.chat(LISBON)['preview'], 'Quince supper')

        self.propose(LISBON, 'event-1', 'Shall I say we are coming?')
        before, cursor = self.chat(LISBON), self.seq()
        for response in ('going', 'maybe', 'declined', '', 'going'):
            self.assertEqual(self.manage('respond', LISBON, id=full, body=response), before['revision'])
            self.assertEqual(self.row(LISBON, full)['event'], dict(rich, response=response))
        self.assertEqual(set(self.targets(cursor)), {(LISBON, MESSAGE_CHANGED)})
        self.assertEqual(self.chat(LISBON), before)
        self.assertEqual(self.proposal('event-1')['state'], 'pending')
        with self.unchanged():
            self.manage('respond', LISBON, id=full, body='going')
            for body in ('Going', 'perhaps', ' '):
                self.assertIs(a.req('manage', **self.change('respond', LISBON, id=full, body=body))['ok'], False)
            for action, fields in (('respond', {'body': 'going'}), ('cancelEvent', {})):
                self.denied(action, LISBON, 'wrong_kind', id=LUNCH, **fields)
                self.denied(action, LISBON, 'not_found', id=TAXI, **fields)
            self.denied('vote', LISBON, 'wrong_kind', id=full, choices=[0])
            self.denied('edit', LISBON, 'not_editable', id=full, body='Jazz night')

        cursor = self.seq()
        cancelled = self.manage('cancelEvent', LISBON, id=full)
        self.assertGreater(cancelled, before['revision'])
        self.assertEqual(set(self.targets(cursor)), {(LISBON, MESSAGE_CHANGED)})
        self.assertEqual(self.proposal('event-1')['state'], 'stale')
        self.assertIs(self.row(LISBON, full)['event']['cancelled'], True)
        with self.unchanged():
            self.denied('respond', LISBON, 'event_cancelled', id=full, body='maybe')
            a.req('manage', **self.change('cancelEvent', LISBON, id=full))
        self.assertEqual(self.row(LISBON, plain)['event'], blank)
        shown = self.row(LISBON, full)
        self.assertEqual(self.seen_by_agent(LISBON, full), shown)
        self.assertEqual(ids(a.cli('search', 'quince supper')), [full])
        for words in ('rua da saudade 4', 'bring a coat'):
            self.assertNotIn(full, ids(a.cli('search', words)))

        a.close()
        with contextlib.closing(sqlite3.connect(str(a.db))) as db:
            db.execute('UPDATE messages SET mine=0 WHERE id=?', (plain,))
            db.commit()
        a.start()
        self.assertEqual(self.row(LISBON, full), shown)
        with self.unchanged():
            self.denied('cancelEvent', LISBON, 'not_editable', id=plain)
        self.manage('respond', LISBON, id=plain, body='maybe')
        self.assertEqual(self.seen_by_agent(LISBON, plain)['event'], dict(blank, response='maybe'))

    def test_polls_and_events_are_checked_and_made_once(self):
        now = int(time.time())
        poll = self.request(MARINA, 'Lunch?', 'a1' * 16, options=['Yes', 'No'])
        event = self.request(MARINA, 'Lunch', 'b2' * 16, starts=now + 3600)
        with self.unchanged():
            for op, good, code, wrong in (
                    ('createPoll', poll, 'bad_request', [{'options': []}, {'options': ['Yes']},
                                                         {'options': [str(n) for n in range(13)]}]),
                    ('createPoll', poll, 'bad_body', [{'body': ''}, {'body': ' '}, {'options': ['Yes', ' ']},
                                                      {'options': ['Yes', 'Yes']}, {'options': ['Yes', 'x' * 401]},
                                                      {'options': [chr(97 + n) * 400 for n in range(12)]},
                                                      {'body': 'x' * 4000}]),
                    ('createEvent', event, 'bad_request', [{'starts': 0}, {'starts': now - 60}, {'ends': now + 3600},
                                                           {'ends': now + 60}]),
                    ('createEvent', event, 'bad_body', [{'body': ''}, {'body': ' '}, {'details': 'x' * 4000}]),
                    *((op, good, code, wrong) for op, good in (('createPoll', poll), ('createEvent', event))
                      for code, wrong in (
                          ('bad_key', [{'key': ''}, {'key': 'AB' * 16}, {'key': 'ab' * 15}]),
                          ('reply_gone', [{'reply_to': LUNCH}, {'reply_to': NOWHERE}]),
                          ('store_changed', [{'store': ''}, {'store': 'f' * 32}]),
                          ('stale', [{'revision': 0}, {'revision': good['revision'] + 1}]),
                          ('restricted', [{'chat': SEALED}]), ('not_found', [{'chat': 999999}])))):
                for fields in wrong:
                    with self.subTest(op=op, code=code, fields=str(fields)[:60]):
                        self.refused(op, code, **dict(good, **fields))

        made = {}
        for op, good in (('createPoll', poll), ('createEvent', event)):
            good['revision'] = self.revision(MARINA)
            made[op] = self.ok(op, **good)['id']
        self.manage('vote', MARINA, id=made['createPoll'], choices=[1])
        self.send(MARINA, 'Either is fine')
        with self.unchanged():
            for op, good, others in (
                    ('createPoll', poll, [{'body': 'Dinner?'}, {'options': ['No', 'Yes']}, {'multiple': True},
                                          {'reply_to': TAXI}]),
                    ('createEvent', event, [{'body': 'Dinner'}, {'starts': now + 7200}, {'ends': now + 7200},
                                            {'place': 'Home'}, {'details': 'Bread'}, {'reply_to': TAXI}])):
                self.assertEqual(self.ok(op, **good)['id'], made[op])
                for fields in others:
                    with self.subTest(op=op, fields=fields):
                        self.refused(op, 'key_conflict', **dict(good, **fields))
        self.assertEqual(self.row(MARINA, made['createPoll'])['poll']['choices'], [1])
        longest = [chr(97 + n) * 320 for n in range(12)]
        widest = self.poll(MARINA, 'Which one?', longest, key='c3' * 16)
        self.assertEqual(self.seen_by_agent(MARINA, widest)['poll']['options'], longest)

    def test_agents_only_read_polls_and_events_in_visible_chats(self):
        a = self.app
        poll = self.poll(LUKASZ, 'Which gate?', ['The garden gate', 'The front door'])
        event = self.event(LUKASZ, 'Hand over the keys', place='Under the fig tree')
        self.manage('vote', LUKASZ, id=poll, choices=[0])
        self.manage('respond', LUKASZ, id=event, body='going')
        for message in (poll, event):
            self.assertEqual(self.seen_by_agent(LUKASZ, message), self.row(LUKASZ, message))
        changes = (('vote', {'id': poll, 'choices': [1]}), ('respond', {'id': event, 'body': 'maybe'}),
                   ('cancelEvent', {'id': event}))
        creations = (('createPoll', self.request(LUKASZ, 'Again?', 'c1' * 16, options=['Yes', 'No'])),
                     ('createEvent', self.request(LUKASZ, 'Again', 'c2' * 16, starts=int(time.time()) + 3600)))
        with self.unchanged():
            for action, fields in changes:
                self.refused('manage', 'forbidden', agent_port=True, **self.change(action, LUKASZ, **fields))
                self.denied(action, LUKASZ, 'stale', revision=1, **fields)
                self.denied(action, LUKASZ, 'store_changed', store='f' * 32, **fields)
                self.assertEqual(self.agent(action)[0], 2)
            for op, fields in creations:
                self.refused(op, 'forbidden', agent_port=True, **fields)
                self.assertEqual(self.agent(op)[0], 2)

        for action, undo, code in (('block', 'unblock', 'blocked'), ('lock', 'unlock', 'restricted')):
            self.manage(action, LUKASZ)
            with self.unchanged(), self.subTest(action=action):
                for change, fields in changes:
                    self.denied(change, LUKASZ, code, **fields)
                for op, fields in creations:
                    self.refused(op, code, **dict(fields, revision=self.revision(LUKASZ)))
            if action == 'lock':
                printed = ''.join(self.agent(*args)[1] for args in (
                    ('messages', '--chat', LUKASZ), ('search', 'which gate'), ('search', 'hand over the keys'),
                    ('chats', '--all'), ('stars',), ('pins',), ('media',)))
                for words in ('garden gate', 'Which gate', 'fig tree', 'Hand over'):
                    self.assertNotIn(words, printed)
            self.manage(undo, LUKASZ)
        self.assertEqual(self.seen_by_agent(LUKASZ, poll)['poll']['choices'], [0])
        self.assertEqual(self.seen_by_agent(LUKASZ, event)['event']['response'], 'going')
        self.manage('clear', LUKASZ)
        self.assertEqual(a.cli('messages', '--chat', LUKASZ)['messages'], [])

    def test_three_agents_always_read_one_whole_vote(self):
        poll = self.poll(LISBON, 'Tea or coffee?', ['Tea', 'Coffee', 'Neither'], multiple=True)
        ready, done, rounds = threading.Barrier(4, timeout=5), threading.Event(), Counter()

        def work(name):
            ready.wait()
            while not done.is_set():
                choices = sorted(self.seen_by_agent(LISBON, poll)['poll']['choices'])
                if choices not in ([], [0, 1], [2]):
                    raise AssertionError((name, choices))
                rounds[name] += 1

        with ThreadPoolExecutor(3) as pool:
            futures = [pool.submit(work, name) for name in range(3)]

            def busy():
                for future in futures:
                    if future.done():
                        future.result()
                return all(rounds[name] >= 10 for name in range(3))

            try:
                ready.wait()
                revision = self.revision(LISBON)
                for n in range(60):
                    self.manage('vote', LISBON, revision=revision, id=poll, choices=([0, 1], [2])[n % 2])
                wait_until(busy, fail='an agent stalled')
            finally:
                done.set()
            for future in futures:
                future.result()
        self.assertEqual(self.seen_by_agent(LISBON, poll)['poll']['choices'], [2])


if __name__ == '__main__':
    unittest.main()
