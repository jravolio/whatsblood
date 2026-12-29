"""Manage chats through the real engine while agents work through the compiled CLI."""
from collections import Counter
from concurrent.futures import ThreadPoolExecutor
import contextlib
import json
import sqlite3
import subprocess
import threading
import unittest

from harness import isolated, wait_until

CHAT_CHANGED = 4503599627370496
HISTORY_CHANGED = 4503599627370497
ACCESS_CHANGED = 4503599627370498
STAR_CHANGED = 4503599627370499
FOREVER = 253402300799

MARINA, LISBON, SEALED, TOMAS, HARBOUR, LUKASZ = 1, 2, 3, 6, 9, 12
TAXI, SLICE, VOICE, LUNCH, NEEDLE = 100000, 99999, 99996, 99977, 39819

FLAGS = ('pinned', 'archived', 'blocked', 'locked', 'favorite', 'manual')
NEW_OPS = ('manage', 'stars', 'media', 'create', 'attach', 'directory')
WINDOW_OPS = NEW_OPS + ('drafts', 'approve', 'dismiss', 'send', 'read', 'incoming', 'resume', 'compose', 'remember')


def ids(reply):
    return [m['id'] for m in reply['messages']]


def marks(row):
    """The optional fields of a chat, where an absent one means off."""
    return dict({name: bool(row.get(name)) for name in FLAGS}, muted_until=row.get('muted_until') or 0)


class Management(unittest.TestCase):
    maxDiff = 2000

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

    def refused(self, op, code=None, **fields):
        reply = self.app.req(op, **fields)
        self.assertIs(reply.get('ok'), False, (op, fields, reply))
        self.assertTrue(reply.get('error'), (op, fields, reply))
        self.assertNotIn('messages', reply)
        if code:
            self.assertEqual(reply['error'], code, (op, fields))
        return reply

    def rows(self):
        return self.ok('chats', limit=100)['chats']

    def chat(self, chat):
        return next(row for row in self.rows() if row['id'] == chat)

    def change(self, action, chat, **fields):
        request = dict(dict(store=self.store, action=action, chat=chat), **fields)
        if 'revision' not in request:
            request['revision'] = self.chat(chat)['revision']
        return request

    def manage(self, action, chat, **fields):
        reply = self.ok('manage', **self.change(action, chat, **fields))
        self.assertIn('revision', reply)
        return reply['revision']

    def denied(self, action, chat, code=None, **fields):
        return self.refused('manage', code, **self.change(action, chat, **fields))

    def send(self, chat, body):
        return self.ok('send', chat=chat, revision=self.chat(chat)['revision'], body=body)

    def attach(self, chat, key, name):
        return self.ok('attach', store=self.store, chat=chat, revision=self.chat(chat)['revision'],
                       key=key, body=name)

    def agent(self, *args, stdin=''):
        """Run the agent CLI and return its exit code and everything it printed."""
        p = subprocess.run([*self.app.client, *map(str, args)], input=stdin, env=self.app.env,
                           timeout=7, text=True, capture_output=True)
        return p.returncode, p.stdout + p.stderr

    def propose(self, chat, agent, key, body):
        revision = self.app.cli('messages', '--chat', chat, '--limit', 1)['revision']
        return self.app.cli('draft', '--chat', chat, '--revision', revision, '--agent', agent,
                            '--key', key, stdin=body)['id']

    def state(self, agent, key):
        return self.app.cli('proposal', '--agent', agent, '--key', key)['state']

    def targets(self, after):
        events = self.ok('changes', after=after, limit=100)['events']
        return {(e['chat'], e['target']) for e in events if e['kind'] == 'read'}

    def stored(self, chat):
        return self.app.sql('SELECT count(*) FROM messages WHERE chat=?', chat)[0][0]

    def walk(self, op, **fields):
        """Read a whole collection two rows at a time."""
        found, before = [], 0
        while True:
            page = self.ok(op, limit=2, **dict(fields, **({'before': before} if before else {})))
            self.assertLessEqual(len(page['messages']), 2)
            found.extend(page['messages'])
            self.assertLess(len(found), 100, 'the collection never ends')
            if not page['has_more']:
                break
            self.assertEqual(len(page['messages']), 2)
            before = found[-1]['id']
        order = [m['id'] for m in found]
        self.assertEqual(order, sorted(set(order), reverse=True))
        return found

    def assert_hidden_from_agents(self, chat, title, anchor, query, secrets):
        a = self.app
        listed = a.cli('chats', '--limit', 100)['chats'] + a.cli('chats', '--query', title)['chats']
        self.assertNotIn(chat, [row['id'] for row in listed])
        self.assertNotIn(chat, [m['chat'] for m in a.cli('search', query, '--limit', 100)['messages']])
        self.assertNotIn(chat, [e['chat'] for e in a.cli('changes', '--limit', 100)['events']])
        code, text = self.agent('search', query, '--chat', chat)
        self.assertIn(code, (0, 1), text)
        if code == 0:
            self.assertEqual(json.loads(text)['messages'], [])
        printed = [text]
        for args in (['--limit', 5], ['--before', anchor + 1], ['--after', 1], ['--around', anchor]):
            code, text = self.agent('messages', '--chat', chat, *args)
            self.assertEqual((code, json.loads(text)['error']), (1, 'not_found'), args)
            printed.append(text)
        code, text = self.agent('draft', '--chat', chat, '--revision', 1, '--agent', 'latecomer',
                                stdin='Are you around?')
        self.assertEqual((code, json.loads(text)['error']), (1, 'not_found'))
        printed.append(text)
        for op, fields in (('messages', {}), ('messages', {'around': anchor}), ('search', {'query': query}),
                           ('draft', {'agent': 'latecomer', 'revision': 1, 'body': 'Are you around?'})):
            hidden, unknown = (a.req(op, agent_port=True, chat=target, **fields) for target in (chat, 999999))
            self.assertEqual(hidden, unknown, 'an agent can tell a hidden chat from a missing one')
        printed.append(json.dumps(listed, ensure_ascii=False))
        for secret in secrets:
            self.assertNotIn(secret, ''.join(printed))

    def test_three_agents_keep_searching_while_flags_change(self):
        a = self.app
        jobs = {'scout': ('silkneedle', LUKASZ), 'courier': ('bottom bell', MARINA),
                'planner': ('Friday lunch', LISBON)}
        expected = {name: ids(a.cli('search', query, '--chat', chat, '--limit', 100))
                    for name, (query, chat) in jobs.items()}
        self.assertTrue(all(expected.values()), expected)
        before = {row['id']: row for row in self.rows()}
        order = list(before)
        cursor = a.cli('status')['seq']
        ready, done, rounds = threading.Barrier(4, timeout=5), threading.Event(), Counter()

        def work(name):
            query, chat = jobs[name]
            proposal = self.propose(chat, name, 'plan-1', f'{name}: shall I confirm it?')
            ready.wait()
            while not done.is_set():
                found = ids(a.cli('search', query, '--chat', chat, '--limit', 100))
                if found != expected[name]:
                    raise AssertionError((name, found))
                rounds[name] += 1
            return proposal

        with ThreadPoolExecutor(3) as pool:
            futures = {name: pool.submit(work, name) for name in jobs}

            def searched_since(seen):
                for future in futures.values():
                    if future.done():
                        future.result()
                return all(rounds[name] >= seen[name] + 2 for name in jobs)

            try:
                ready.wait()
                for action, chat, extra in (
                        ('pin', LUKASZ, {}), ('archive', LUKASZ, {}), ('mute', LISBON, {'until': FOREVER}),
                        ('unread', LISBON, {}), ('unread', MARINA, {}), ('favorite', MARINA, {}),
                        ('pin', HARBOUR, {})):
                    self.manage(action, chat, **extra)
                    seen = Counter(rounds)
                    wait_until(lambda: searched_since(seen), fail='an agent stalled after ' + action)
            finally:
                done.set()
            proposals = {name: future.result() for name, future in futures.items()}

        rows = self.rows()
        after = {row['id']: row for row in rows}
        off = marks({})
        self.assertEqual(marks(after[LUKASZ]), dict(off, pinned=True, archived=True))
        self.assertEqual(marks(after[LISBON]), dict(off, manual=True, muted_until=FOREVER))
        self.assertEqual(marks(after[MARINA]), dict(off, manual=True, favorite=True))
        self.assertEqual(marks(after[HARBOUR]), dict(off, pinned=True))
        for chat, row in before.items():
            self.assertEqual(after[chat]['unread'], row['unread'], row['title'])
            if chat not in (LUKASZ, LISBON, MARINA, HARBOUR):
                self.assertEqual(after[chat], row)
        pinned = {LUKASZ, HARBOUR}
        self.assertEqual({row['id'] for row in rows[:2]}, pinned)
        self.assertEqual([row['id'] for row in rows[2:]], [chat for chat in order if chat not in pinned])

        flagged = {(chat, CHAT_CHANGED) for chat in (LUKASZ, LISBON, MARINA, HARBOUR)}
        self.assertLessEqual(flagged, self.targets(cursor))
        polled = a.cli('changes', '--after', cursor, '--limit', 100)['events']
        self.assertLessEqual(flagged, {(e['chat'], e['target']) for e in polled if e['kind'] == 'read'})

        for name, proposal in proposals.items():
            self.assertEqual(self.state(name, 'plan-1'), 'pending')
            self.ok('approve', id=proposal, revision=self.chat(jobs[name][1])['revision'])
            self.assertEqual(self.state(name, 'plan-1'), 'accepted')

    def test_flags_reverse_and_manual_unread_waits_for_an_explicit_read(self):
        for on, off, field in (('pin', 'unpin', 'pinned'), ('archive', 'unarchive', 'archived'),
                               ('favorite', 'unfavorite', 'favorite'), ('block', 'unblock', 'blocked'),
                               ('lock', 'unlock', 'locked'), ('unread', 'read', 'manual')):
            with self.subTest(action=on):
                self.manage(on, TOMAS)
                self.assertEqual(marks(self.chat(TOMAS)), dict(marks({}), **{field: True}))
                self.manage(off, TOMAS)
                self.assertEqual(marks(self.chat(TOMAS)), marks({}))
        self.manage('mute', TOMAS, until=FOREVER)
        self.assertEqual(marks(self.chat(TOMAS))['muted_until'], FOREVER)
        self.manage('unmute', TOMAS)
        self.assertEqual(marks(self.chat(TOMAS)), marks({}))

        count = self.chat(HARBOUR)['unread']
        self.assertGreater(count, 0)
        self.manage('unread', HARBOUR)
        row = self.chat(HARBOUR)
        self.assertEqual((row['unread'], marks(row)['manual']), (count, True))
        cursor = self.ok('status')['seq']
        self.ok('read', chat=HARBOUR, revision=row['revision'])
        row = self.chat(HARBOUR)
        self.assertEqual((row['unread'], marks(row)['manual']), (0, True))
        self.assertTrue(all(target < CHAT_CHANGED for _, target in self.targets(cursor)))
        self.manage('read', HARBOUR)
        self.assertEqual(marks(self.chat(HARBOUR)), marks({}))

        self.assertGreater(self.chat(LISBON)['unread'], 0)
        self.manage('unread', LISBON)
        self.manage('read', LISBON)
        row = self.chat(LISBON)
        self.assertEqual((row['unread'], marks(row)['manual']), (0, False))

    def test_choices_survive_an_engine_restart(self):
        a = self.app
        self.manage('pin', HARBOUR)
        self.manage('archive', TOMAS)
        self.manage('mute', LISBON, until=FOREVER)
        self.manage('unread', LISBON)
        self.manage('favorite', MARINA)
        self.manage('block', MARINA)
        self.manage('star', LISBON, id=LUNCH)
        self.attach(LISBON, '0123456789abcdef' * 2, 'Tram map.pdf')
        made = self.ok('create', store=self.store, action='group', body='Rooftop repairs')['chat']
        self.ok('compose', store=self.store, chat=LUKASZ, revision=0, body='Half a reply')
        self.manage('star', LUKASZ, id=NEEDLE)
        self.manage('lock', LUKASZ)

        def view():
            return {'chats': self.rows(), 'stars': self.ok('stars'), 'media': self.ok('media'),
                    'resume': self.ok('resume'), 'status': self.ok('status')}

        before = view()
        a.close()
        a.start()
        self.assertEqual(view(), before)
        self.assertIn(made, [row['id'] for row in before['chats']])
        self.assertEqual(ids(before['stars']), [LUNCH])
        self.assert_hidden_from_agents(LUKASZ, 'Łukasz Nowak', NEEDLE, 'silkneedle', ['Half a reply'])
        self.refused('send', chat=MARINA, revision=self.chat(MARINA)['revision'], body='Still blocked?')
        self.manage('unlock', LUKASZ)
        self.assertEqual(self.ok('resume')['composers'],
                         [{'chat': LUKASZ, 'body': 'Half a reply', 'revision': 1}])
        self.assertEqual(ids(self.ok('stars')), [LUNCH, NEEDLE])

    def test_lock_covers_every_path_and_keeps_the_saved_draft(self):
        a = self.app
        plan, reply = 'The spare key is under the fig tree', 'I will bring the ladder'
        proposal = self.propose(LUKASZ, 'scout', 'fig-1', plan)
        original = self.chat(LUKASZ)['revision']
        self.ok('compose', store=self.store, chat=LUKASZ, revision=0, body=reply)
        self.ok('remember', store=self.store, chat=LUKASZ)
        self.manage('star', LUKASZ, id=NEEDLE)
        opened = self.ok('resume')
        self.assertEqual(opened['chat'], LUKASZ)
        history = self.ok('messages', chat=LUKASZ, limit=5)['messages']
        totals = self.ok('status')
        cursor = totals['seq']

        locked = self.manage('lock', LUKASZ)
        self.assertGreater(locked, original)
        self.assertIn((LUKASZ, ACCESS_CHANGED), self.targets(cursor))
        row = self.chat(LUKASZ)
        self.assertEqual((row['restricted'], marks(row)['locked'], row['preview']), (True, True, ''))
        for op, fields in (('messages', {}), ('messages', {'around': NEEDLE}), ('drafts', {}),
                           ('send', {'revision': locked, 'body': 'Hello?'}),
                           ('compose', {'store': self.store, 'revision': 1, 'body': 'Overwritten'}),
                           ('attach', {'store': self.store, 'revision': locked, 'key': 'ab' * 16,
                                       'body': 'Key.jpg'})):
            with self.subTest(op=op, fields=fields):
                self.refused(op, chat=LUKASZ, **fields)
        self.refused('approve', id=proposal, revision=locked)
        self.denied('clear', LUKASZ)
        self.denied('deleteMessage', LUKASZ, id=NEEDLE)
        self.assertEqual(ids(self.ok('search', query='silkneedle')), [])
        self.assertEqual(ids(self.ok('stars')), [])
        hidden = self.ok('resume')
        self.assertEqual((hidden['chat'], hidden['composers']), (0, []))
        for status in (self.ok('status'), a.cli('status')):
            self.assertEqual((status['chats'], status['messages']), (totals['chats'], totals['messages']))

        self.assert_hidden_from_agents(LUKASZ, 'Łukasz Nowak', NEEDLE, 'silkneedle', [plan, reply])
        for args, stdin in ((['proposal', '--agent', 'scout', '--key', 'fig-1'], ''),
                            (['draft', '--chat', LUKASZ, '--revision', original, '--agent', 'scout',
                              '--key', 'fig-1'], plan)):
            code, text = self.agent(*args, stdin=stdin)
            self.assertEqual(code, 1, text)
            self.assertNotIn(plan, text)
            self.assertNotIn('"id"', text)

        self.manage('unlock', LUKASZ)
        row = self.chat(LUKASZ)
        self.assertEqual((row['restricted'], marks(row)), (False, marks({})))
        self.assertEqual(self.ok('resume')['composers'], opened['composers'])
        self.assertEqual(self.ok('messages', chat=LUKASZ, limit=5)['messages'], history)
        self.assertEqual(ids(a.cli('search', 'silkneedle')), [NEEDLE])
        self.assertEqual(ids(self.ok('stars')), [NEEDLE])
        self.assertNotEqual(self.state('scout', 'fig-1'), 'pending')
        self.assertEqual(self.ok('drafts', chat=LUKASZ)['drafts'], [])
        self.refused('approve', id=proposal, revision=row['revision'])

    def test_lock_lands_while_three_agents_are_reading(self):
        a = self.app
        plan = 'Tell them the gate code changed'
        self.propose(LUKASZ, 'scout', 'gate-1', plan)
        jobs = {'search': (['search', 'silkneedle'], 'Silkneedle'),
                'read': (['messages', '--chat', LUKASZ, '--around', NEEDLE], 'Silkneedle'),
                'proposal': (['proposal', '--agent', 'scout', '--key', 'gate-1'], plan)}
        ready, sealed, done = threading.Barrier(4, timeout=5), threading.Event(), threading.Event()
        shown, blind = Counter(), Counter()

        def work(name):
            args, secret = jobs[name]
            ready.wait()
            while not done.is_set():
                after = sealed.is_set()
                code, text = self.agent(*args)
                if code not in (0, 1):
                    raise AssertionError((name, code, text))
                if after and secret in text:
                    raise AssertionError(name + ' read a locked chat')
                if after:
                    blind[name] += 1
                elif secret in text:
                    shown[name] += 1

        with ThreadPoolExecutor(3) as pool:
            futures = [pool.submit(work, name) for name in jobs]

            def every(counter):
                for future in futures:
                    if future.done():
                        future.result()
                return all(counter[name] >= 2 for name in jobs)

            try:
                ready.wait()
                wait_until(lambda: every(shown), fail='an agent never saw the open chat')
                self.manage('lock', LUKASZ)
                sealed.set()
                wait_until(lambda: every(blind), fail='an agent stalled after the lock')
            finally:
                done.set()
            for future in futures:
                future.result()

    def test_the_original_restricted_chat_cannot_be_opened(self):
        before = self.chat(SEALED)
        inside = self.app.sql('SELECT id FROM messages WHERE chat=? AND deleted=0 LIMIT 1', SEALED)[0][0]
        kept = self.app.sql('SELECT count(*) FROM messages WHERE chat=? AND deleted=0', SEALED)
        for action, fields in (('unlock', {}), ('clear', {}), ('delete', {}),
                               ('star', {'id': inside}), ('deleteMessage', {'id': inside})):
            with self.subTest(action=action):
                self.denied(action, SEALED, **fields)
                self.assertEqual(self.chat(SEALED), before)
        self.app.req('manage', **self.change('lock', SEALED))
        self.app.req('manage', **self.change('unlock', SEALED))
        self.assertTrue(self.chat(SEALED)['restricted'])
        self.refused('messages', chat=SEALED)
        self.assertEqual(self.app.sql('SELECT count(*) FROM messages WHERE chat=? AND deleted=0', SEALED), kept)
        self.assertEqual(ids(self.ok('search', query='quietlock')), [])
        for op in ('stars', 'media'):
            self.assertNotIn(SEALED, [m['chat'] for m in self.ok(op, limit=100)['messages']])
        for args, stdin in ((['chats', '--limit', 100], ''), (['search', 'quietlock'], ''),
                            (['search', 'quietlock', '--chat', SEALED], ''),
                            (['messages', '--chat', SEALED], ''),
                            (['messages', '--chat', SEALED, '--around', inside], ''),
                            (['draft', '--chat', SEALED, '--revision', 1, '--agent', 'scout'], 'Hello')):
            with self.subTest(args=args):
                code, text = self.agent(*args, stdin=stdin)
                self.assertEqual(code, 0 if args[0] in ('chats', 'search') else 1, text)
                self.assertNotIn('"body"', text)
        for row in self.app.cli('chats', '--limit', 100)['chats']:
            if row['id'] == SEALED:
                self.assertEqual((row['restricted'], row['preview'], row['ts']), (True, '', 0))

    def test_block_refuses_writes_even_at_the_current_revision(self):
        a = self.app
        proposal = self.propose(LUKASZ, 'scout', 'block-1', 'Shall I book the table?')
        original = self.chat(LUKASZ)['revision']
        cursor = self.ok('status')['seq']
        blocked = self.manage('block', LUKASZ)
        self.assertGreater(blocked, original)
        self.assertEqual(self.chat(LUKASZ)['revision'], blocked)
        self.assertIn((LUKASZ, ACCESS_CHANGED), self.targets(cursor))
        self.assertNotEqual(self.state('scout', 'block-1'), 'pending')
        self.assertEqual(self.ok('drafts', chat=LUKASZ)['drafts'], [])
        count = self.stored(LUKASZ)
        for revision in (original, blocked):
            self.refused('approve', id=proposal, revision=revision)
            self.refused('send', chat=LUKASZ, revision=revision, body='Are you there?')
        self.refused('send', 'blocked', chat=LUKASZ, revision=blocked, body='Are you there?')
        self.refused('incoming', 'blocked', chat=LUKASZ, sender='Łukasz Nowak', body='Hello?')
        self.refused('attach', 'blocked', store=self.store, chat=LUKASZ, revision=blocked, key='cd' * 16,
                     body='Menu.pdf')
        code, text = self.agent('draft', '--chat', LUKASZ, '--revision', blocked, '--agent', 'scout',
                                '--key', 'block-3', stdin='Trying again')
        self.assertEqual((code, json.loads(text)['error']), (1, 'restricted'))
        self.assertEqual(self.stored(LUKASZ), count)
        self.assertEqual(self.chat(LUKASZ)['revision'], blocked)

        self.manage('unblock', LUKASZ)
        self.refused('approve', id=proposal, revision=self.chat(LUKASZ)['revision'])
        self.ok('incoming', chat=LUKASZ, sender='Łukasz Nowak', body='Back again')
        fresh = self.propose(LUKASZ, 'scout', 'block-2', 'Welcome back')
        self.ok('approve', id=fresh, revision=self.chat(LUKASZ)['revision'])
        self.assertEqual([m['body'] for m in a.cli('messages', '--chat', LUKASZ, '--limit', 2)['messages']],
                         ['Back again', 'Welcome back'])

    def test_stars_page_newest_first_and_follow_their_chats(self):
        picked = [(MARINA, TAXI), (MARINA, SLICE), (MARINA, VOICE), (LISBON, LUNCH), (LUKASZ, NEEDLE)]
        pending = self.propose(MARINA, 'courier', 'star-1', 'Shall I call a taxi?')
        cursor = self.ok('status')['seq']
        for chat, message in reversed(picked):
            self.manage('star', chat, id=message)
        self.assertLessEqual({(chat, STAR_CHANGED + message * 2 + 1) for chat, message in picked},
                             self.targets(cursor))
        everything = self.walk('stars')
        self.assertEqual([(m['chat'], m['id']) for m in everything], picked)
        self.assertTrue(all(m.get('starred') is True for m in everything))
        self.assertEqual([m['id'] for m in self.walk('stars', chat=MARINA)], [TAXI, SLICE, VOICE])
        shown = {m['id']: bool(m.get('starred')) for m in self.ok('messages', chat=MARINA, limit=5)['messages']}
        self.assertEqual({i for i, starred in shown.items() if starred}, {TAXI, SLICE, VOICE})
        self.assertIn(False, shown.values())
        self.assertEqual(self.state('courier', 'star-1'), 'pending')
        self.ok('dismiss', id=pending)

        removed = self.app.sql('SELECT id FROM messages WHERE chat=? AND deleted=1 LIMIT 1', MARINA)[0][0]
        for message in (LUNCH, removed, 900000000):
            self.denied('star', MARINA, id=message)
        self.manage('lock', MARINA)
        self.assertEqual([m['id'] for m in self.walk('stars')], [LUNCH, NEEDLE])
        self.manage('unlock', MARINA)
        cursor = self.ok('status')['seq']
        self.manage('unstar', MARINA, id=SLICE)
        self.assertIn((MARINA, STAR_CHANGED + SLICE * 2), self.targets(cursor))
        self.assertEqual([m['id'] for m in self.walk('stars')], [TAXI, VOICE, LUNCH, NEEDLE])

    def test_media_lists_voice_notes_and_attachments(self):
        voice = self.ok('media')['messages']
        self.assertEqual([(m['id'], m['chat'], m['kind'], m['duration']) for m in voice],
                         [(VOICE, MARINA, 'voice', 23)])
        files = [(MARINA, 'Boarding pass.pdf'), (LISBON, 'Tram map.pdf'), (LISBON, 'Terraço ao pôr do sol.jpg')]
        keys = [f'{n + 10:032x}' for n in range(len(files))]
        for key, (chat, name) in zip(keys, files):
            revision = self.chat(chat)['revision']
            self.attach(chat, key, name)
            self.assertGreater(self.chat(chat)['revision'], revision)
        self.send(LISBON, 'Tram map.pdf')
        found = self.walk('media')
        self.assertEqual([m['chat'] for m in found], [LISBON, LISBON, MARINA, MARINA])
        for m, (chat, name) in zip(found, reversed(files)):
            self.assertIn(name, m['body'])
        self.assertEqual([m.get('attachment') or '' for m in found], keys[::-1] + [''])
        self.assertEqual(found[-1]['id'], VOICE)
        self.assertEqual([m['id'] for m in self.walk('media', chat=MARINA)],
                         [m['id'] for m in found if m['chat'] == MARINA])

        count = self.stored(MARINA)
        good = dict(store=self.store, chat=MARINA, revision=self.chat(MARINA)['revision'], key='ef' * 16,
                    body='Invoice.pdf')
        for wrong in ({'key': ''}, {'key': 'ef' * 15}, {'key': 'EF' * 16}, {'key': '../' + 'e' * 29},
                      {'body': ''}, {'chat': 999999}, {'chat': SEALED}):
            with self.subTest(wrong=wrong):
                self.refused('attach', **dict(good, **wrong))
        self.refused('attach', 'store_changed', **dict(good, store='f' * 32))
        self.refused('attach', 'stale', **dict(good, revision=good['revision'] - 1))
        self.assertEqual(self.stored(MARINA), count)

        self.manage('lock', MARINA)
        self.assertEqual({m['chat'] for m in self.walk('media')}, {LISBON})
        self.manage('unlock', MARINA)
        self.manage('deleteMessage', MARINA, id=VOICE)
        self.assertNotIn(VOICE, [m['id'] for m in self.walk('media')])

    def test_deleting_a_message_removes_every_trace_of_it(self):
        a = self.app
        proposal = self.propose(MARINA, 'courier', 'bell-1', 'I will ring twice')
        self.manage('star', MARINA, id=TAXI)
        original, count = self.chat(MARINA)['revision'], self.stored(MARINA)
        cursor = self.ok('status')['seq']
        self.denied('deleteMessage', MARINA, id=LUNCH)
        self.assertIn(LUNCH, ids(a.cli('search', 'Friday lunch')))

        revision = self.manage('deleteMessage', MARINA, id=TAXI)
        self.assertGreater(revision, original)
        self.assertIn((MARINA, HISTORY_CHANGED), self.targets(cursor))
        self.assertEqual(self.chat(MARINA)['preview'], 'One. Slice.')
        for reply in (self.ok('messages', chat=MARINA, limit=5), a.cli('messages', '--chat', MARINA, '--limit', 5)):
            self.assertEqual(ids(reply)[-1], SLICE)
        for reply in (self.ok('search', query='bottom bell', chat=MARINA),
                      a.cli('search', 'bottom bell', '--chat', MARINA)):
            self.assertEqual(ids(reply), [VOICE])
        code, text = self.agent('messages', '--chat', MARINA, '--around', TAXI)
        self.assertEqual((code, json.loads(text)['error']), (1, 'not_found'))
        self.assertEqual(ids(self.ok('stars')), [])
        self.assertNotEqual(self.state('courier', 'bell-1'), 'pending')
        self.refused('approve', id=proposal, revision=revision)
        self.denied('deleteMessage', MARINA, id=TAXI)
        self.denied('star', MARINA, id=TAXI)
        self.assertEqual(self.chat(MARINA)['revision'], revision)
        self.assertEqual(self.stored(MARINA), count)

        words = 'The lift code is on the fridge'
        said = self.ok('approve', id=self.propose(MARINA, 'courier', 'bell-2', words), revision=revision)
        self.manage('deleteMessage', MARINA, id=said['id'])
        self.assertNotIn(words, self.agent('proposal', '--agent', 'courier', '--key', 'bell-2')[1])

    def test_clearing_a_large_group_leaves_a_usable_empty_chat(self):
        a = self.app
        proposal = self.propose(LISBON, 'planner', 'lunch-1', 'Friday lunch at one?')
        self.manage('star', LISBON, id=LUNCH)
        others = a.cli('search', 'bottom bell', '--chat', MARINA)
        original, count = self.chat(LISBON)['revision'], self.stored(LISBON)
        self.assertGreater(count, 20000)
        cursor = self.ok('status')['seq']

        revision = self.manage('clear', LISBON)
        self.assertGreater(revision, original)
        self.assertIn((LISBON, HISTORY_CHANGED), self.targets(cursor))
        self.assertEqual(self.chat(LISBON)['preview'], '')
        for reply in (self.ok('messages', chat=LISBON), a.cli('messages', '--chat', LISBON)):
            self.assertEqual((reply['messages'], reply['has_more']), ([], False))
        self.assertNotIn(LISBON, [m['chat'] for m in a.cli('search', 'taxi', '--limit', 100)['messages']])
        self.assertEqual(ids(a.cli('search', 'Friday lunch', '--chat', LISBON)), [])
        self.assertEqual(ids(self.ok('stars')), [])
        self.assertEqual(a.cli('search', 'bottom bell', '--chat', MARINA), others)
        self.assertNotEqual(self.state('planner', 'lunch-1'), 'pending')
        self.refused('approve', id=proposal, revision=revision)
        self.assertNotIn('Friday lunch', self.agent('proposal', '--agent', 'planner', '--key', 'lunch-1')[1])
        self.assertEqual(self.stored(LISBON), count)

        sent = self.send(LISBON, 'Fresh start, lunch on Saturday')
        for reply in (self.ok('messages', chat=LISBON), a.cli('messages', '--chat', LISBON)):
            self.assertEqual(ids(reply), [sent['id']])
        self.assertEqual(ids(a.cli('search', 'fresh start', '--chat', LISBON)), [sent['id']])
        self.assertEqual(self.chat(LISBON)['preview'], 'Fresh start, lunch on Saturday')

        a.close()
        with contextlib.closing(sqlite3.connect(str(a.db))) as con:
            con.execute("INSERT INTO message_fts(message_fts) VALUES('integrity-check')")
            con.rollback()
        a.start()
        self.assertEqual(ids(a.cli('messages', '--chat', LISBON)), [sent['id']])

    def test_a_deleted_chat_stays_gone_after_a_restart(self):
        a = self.app
        plan = 'Bring the green notebook'
        proposal = self.propose(LUKASZ, 'scout', 'gone-1', plan)
        self.ok('remember', store=self.store, chat=LUKASZ)
        self.manage('star', LUKASZ, id=NEEDLE)
        count, revision = self.stored(LUKASZ), self.chat(LUKASZ)['revision']
        totals = self.ok('status')
        cursor = totals['seq']
        removed = self.manage('delete', LUKASZ)
        self.assertGreater(removed, revision)
        self.assertIn(LUKASZ, {chat for chat, target in self.targets(cursor) if target >= CHAT_CHANGED})

        for restarted in (False, True):
            with self.subTest(restarted=restarted):
                if restarted:
                    a.close()
                    a.start()
                self.assertNotIn(LUKASZ, [row['id'] for row in self.rows()])
                self.assertEqual(self.ok('chats', query='Łukasz Nowak')['chats'], [])
                self.refused('messages', chat=LUKASZ)
                self.refused('send', chat=LUKASZ, revision=removed, body='Anyone here?')
                self.refused('approve', id=proposal, revision=removed)
                self.assertEqual(ids(self.ok('search', query='silkneedle')), [])
                self.assertEqual(ids(self.ok('stars')), [])
                self.assertEqual(self.ok('resume')['chat'], 0)
                self.assertNotIn(LUKASZ, [row['id'] for row in self.ok('directory')['chats']])
                self.assertEqual(self.ok('status')['chats'], totals['chats'])
                for action in ('unlock', 'pin', 'delete'):
                    self.denied(action, LUKASZ, revision=removed)
                self.assert_hidden_from_agents(LUKASZ, 'Łukasz Nowak', NEEDLE, 'silkneedle', [plan])
                code, text = self.agent('proposal', '--agent', 'scout', '--key', 'gone-1')
                self.assertEqual(code, 1, text)
                self.assertNotIn(plan, text)
        self.assertEqual(self.stored(LUKASZ), count)

    def test_a_saved_draft_blocks_clear_and_delete_until_it_is_named(self):
        for action, chat in (('clear', TOMAS), ('delete', LUKASZ)):
            with self.subTest(action=action):
                body = 'Not sent yet, about ' + action
                saved = self.ok('compose', store=self.store, chat=chat, revision=0, body=body)['revision']
                newest = ids(self.ok('messages', chat=chat, limit=5))
                self.denied(action, chat, 'draft')
                self.denied(action, chat, editor_revision=saved + 1)
                self.assertEqual(ids(self.ok('messages', chat=chat, limit=5)), newest)
                self.assertIn({'chat': chat, 'body': body, 'revision': saved}, self.ok('resume')['composers'])
                self.manage(action, chat, editor_revision=saved)
        self.assertEqual(self.ok('messages', chat=TOMAS)['messages'], [])
        self.assertNotIn(LUKASZ, [row['id'] for row in self.rows()])
        self.assertNotIn(LUKASZ, [c['chat'] for c in self.ok('resume')['composers']])

        self.ok('compose', store=self.store, chat=HARBOUR, revision=0, body='Never mind')
        self.ok('compose', store=self.store, chat=HARBOUR, revision=1, body='')
        self.manage('clear', HARBOUR)
        self.assertEqual(self.ok('messages', chat=HARBOUR)['messages'], [])

    def test_guards_refuse_without_changing_anything(self):
        self.ok('incoming', chat=MARINA, sender='Marina Costa', body='One more thing')
        rows, seq = self.rows(), self.ok('status')['seq']
        current = self.chat(MARINA)['revision']
        actions = [('pin', {}), ('archive', {}), ('unread', {}), ('mute', {'until': FOREVER}), ('favorite', {}),
                   ('block', {}), ('lock', {}), ('star', {'id': TAXI}), ('clear', {}), ('delete', {}),
                   ('deleteMessage', {'id': TAXI})]
        for action, fields in actions:
            with self.subTest(action=action):
                self.denied(action, MARINA, 'store_changed', store='f' * 32, **fields)
                self.denied(action, MARINA, store='', **fields)
                self.denied(action, MARINA, 'stale', revision=current - 1, **fields)
                self.denied(action, MARINA, revision=current + 1, **fields)
                self.denied(action, 999999, 'not_found', revision=1, **fields)
        for action in ('', 'PIN', 'explode', 'pin; delete'):
            self.denied(action, MARINA)
        for fields in ({'store': 'f' * 32}, {'store': ''}, {'action': 'broadcast'}, {'action': ''}, {'body': ''},
                       {'body': ' \n '}):
            with self.subTest(create=fields):
                self.refused('create', **dict(dict(store=self.store, action='direct', body='Nadia'), **fields))
        self.assertEqual(self.rows(), rows)
        self.assertEqual(self.ok('status')['seq'], seq)
        self.assertEqual(ids(self.ok('stars')), [])

    def test_agents_cannot_reach_window_operations(self):
        a = self.app
        proposal = self.propose(MARINA, 'courier', 'mine-1', 'Shall I call a taxi?')
        self.manage('lock', LUKASZ)
        rows, seq = self.rows(), self.ok('status')['seq']
        stolen = dict(self.change('pin', MARINA), id=proposal, sender='Marina Costa', body='Approved',
                      key='ab' * 16)
        for op in WINDOW_OPS:
            with self.subTest(op=op):
                self.refused(op, 'forbidden', agent_port=True, **stolen)
                self.assertEqual(self.agent(op)[0], 0 if op in ('stars', 'media') else 2)
        for action in ('unlock', 'delete'):
            self.refused('manage', 'forbidden', agent_port=True, **self.change(action, LUKASZ))
        self.assertEqual(self.rows(), rows)
        self.assertEqual(self.ok('status')['seq'], seq)
        self.assertEqual(self.state('courier', 'mine-1'), 'pending')
        self.assertIn(LUKASZ, [row['id'] for row in rows])
        self.assertNotIn(LUKASZ, [row['id'] for row in a.cli('chats', '--limit', 100)['chats']])

    def test_directory_lists_more_chats_than_one_page(self):
        rows = self.rows()
        self.assertEqual(self.ok('directory')['chats'], rows)
        made = [self.ok('create', store=self.store, action='group', body=f'Walking group {n}')['chat']
                for n in range(105 - len(rows))]
        self.manage('pin', made[0])
        everyone = self.ok('directory')['chats']
        self.assertEqual({row['id'] for row in everyone}, {row['id'] for row in rows} | set(made))
        self.assertEqual(len(everyone), 105)
        self.assertEqual(everyone[0]['id'], made[0])
        for page in (self.ok('chats', limit=500), self.app.cli('chats', '--limit', 100)):
            self.assertEqual((len(page['chats']), page['has_more']), (100, True))

    def test_all_finds_every_namesake_an_agent_may_see(self):
        a = self.app
        title, secret = 'Marina Costa', 'Only for the locked room'
        made = [self.ok('create', store=self.store, action='direct', body=title)['chat'] for _ in range(120)]
        locked, deleted = made[3:6], made[50:52]
        for action, chats in (('lock', locked), ('delete', deleted)):
            for chat in chats:
                revision = self.ok('send', chat=chat, revision=1, body=secret)['revision']
                hidden_at = self.manage(action, chat, revision=revision)
        self.manage('pin', made[80], revision=1)
        self.manage('archive', made[81], revision=1)

        page = a.cli('chats', '--query', title, '--limit', 100)
        self.assertEqual((len(page['chats']), page['has_more']), (100, True))
        named, everyone = a.cli('chats', '--all', '--query', title), a.cli('chats', '--all')
        visible = {MARINA, 5, *made} - {*locked, *deleted}
        self.assertEqual(sorted(row['id'] for row in named['chats']), sorted(visible))
        self.assertEqual((named['has_more'], everyone['has_more']), (False, False))
        self.assertEqual(everyone['chats'],
                         [row for row in self.ok('directory')['chats'] if row['id'] not in locked])
        self.assertEqual(named['chats'], [row for row in everyone['chats'] if row['title'] == title])
        self.assertEqual(everyone['chats'][0]['id'], made[80])
        printed = json.dumps([named, everyone], ensure_ascii=False)
        for hidden in (secret, '"locked"', 'quietlock'):
            self.assertNotIn(hidden, printed)
        for row in everyone['chats']:
            if row['id'] == SEALED:
                self.assertEqual((row['restricted'], row['preview'], row['ts']), (True, '', 0))

        self.assertEqual(a.req('chats', agent_port=True, all=True), everyone)
        self.assertEqual(len(a.req('chats', agent_port=True, limit=500)['chats']), 100)
        self.refused('chats', 'bad_request', agent_port=True, all=True, limit=100)
        self.refused('directory', 'forbidden', agent_port=True, all=True)
        for args in (['--limit', 101], ['--all', '--limit', 101], ['--all', '--limit', 50]):
            self.assertEqual(self.agent('chats', *args)[0], 2, args)
        self.manage('unlock', locked[0], revision=hidden_at)
        self.assertIn(locked[0], [row['id'] for row in a.cli('chats', '--all', '--query', title)['chats']])

    def test_all_stays_whole_at_full_size_while_chats_move(self):
        a = self.app
        title, body = 'x' + '\x01' * 127, 'y' + '\x01' * 3999
        made = []
        for _ in range(500 - len(self.rows())):
            made.append(self.ok('create', store=self.store, action='group', body=title)['chat'])
            self.ok('send', chat=made[-1], revision=1, body=body)
        self.refused('create', store=self.store, action='group', body='One too many')
        expected = sorted(row['id'] for row in self.ok('directory')['chats'])
        self.assertEqual(len(expected), 500)
        code, text = self.agent('chats', '--all')
        self.assertEqual(code, 0, text[:200])
        self.assertGreater(len(text.encode()), 500000)
        self.assertLess(len(text.encode()), 2 * 1024 * 1024)
        ready, done, rounds = threading.Barrier(4, timeout=5), threading.Event(), Counter()

        def work(name):
            ready.wait()
            while not done.is_set():
                reply = a.cli('chats', '--all')
                if reply['has_more'] or sorted(row['id'] for row in reply['chats']) != expected:
                    raise AssertionError((name, 'an incomplete list', len(reply['chats'])))
                rounds[name] += 1

        with ThreadPoolExecutor(3) as pool:
            futures = [pool.submit(work, name) for name in range(3)]

            def listed():
                for future in futures:
                    if future.done():
                        future.result()
                return all(rounds[name] >= 3 for name in range(3))

            try:
                ready.wait()
                for chat in made[:60]:
                    self.ok('incoming', chat=chat, sender='Nadia', body='Moving up')
                    self.manage('pin', chat, revision=3)
                wait_until(listed, fail='an agent stalled')
            finally:
                done.set()
            for future in futures:
                future.result()
        self.manage('lock', made[0], revision=3)
        self.assertEqual(sorted(row['id'] for row in a.cli('chats', '--all')['chats']),
                         [chat for chat in expected if chat != made[0]])

    def test_created_chats_start_empty_and_accept_messages(self):
        a = self.app
        cursor, known = self.ok('status')['seq'], {row['id'] for row in self.rows()}
        for action, title in (('direct', 'Inês Prata'), ('group', 'Rooftop repairs')):
            with self.subTest(action=action):
                chat = self.ok('create', store=self.store, action=action, body=title)['chat']
                self.assertNotIn(chat, known)
                known.add(chat)
                row = self.chat(chat)
                self.assertEqual((row['title'], row['kind'], row['unread'], row['restricted'], row['preview']),
                                 (title, action, 0, False, ''))
                self.assertEqual(marks(row), marks({}))
                self.assertIn((chat, CHAT_CHANGED), self.targets(cursor))
                self.assertEqual([r['id'] for r in a.cli('chats', '--query', title)['chats']], [chat])
                self.assertEqual(a.cli('messages', '--chat', chat)['messages'], [])
                first = self.send(chat, 'Olá from ' + title)
                self.assertIs(self.chat(chat).get('preview_mine'), True)
                proposal = self.propose(chat, 'scout', 'hello-' + action, 'Shall I introduce everyone?')
                self.ok('incoming', chat=chat, sender=title, body='Hi there')
                self.assertFalse(self.chat(chat).get('preview_mine'))
                self.assertEqual(self.state('scout', 'hello-' + action), 'stale')
                self.refused('approve', id=proposal, revision=self.chat(chat)['revision'])
                self.assertEqual(ids(a.cli('messages', '--chat', chat))[0], first['id'])
                self.assertEqual(ids(a.cli('search', 'Olá from', '--chat', chat)), [first['id']])


if __name__ == '__main__':
    unittest.main()
