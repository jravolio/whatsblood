"""Find messages by when they were sent, through the agent CLI and the real engine."""
from contextlib import closing
import json
import sqlite3
import subprocess
import time
import unittest

from harness import isolated

MARINA, LISBON, SEALED, LUKASZ = 1, 2, 3, 12
LAST = 253402300799
SAID = 'deleted=0 AND chat NOT IN (SELECT id FROM chats WHERE restricted)'
CAPTIONED = ('ab' * 16, 'Plano 7.pdf', 'Quintal çedilha\nhttps://wblood.example/a "x" $(id)')


def ids(reply):
    return [m['id'] for m in reply['messages']]


class Dates(unittest.TestCase):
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

    def revision(self, chat):
        return next(c for c in self.ok('directory')['chats'] if c['id'] == chat)['revision']

    def write(self, op, chat, **fields):
        return self.ok(op, store=self.store, chat=chat, revision=self.revision(chat), **fields)

    def manage(self, action, chat, **fields):
        self.write('manage', chat, action=action, **fields)

    def search(self, *args):
        return self.app.cli('search', *args)

    def refused(self, code, error, *args):
        p = self.app.cli(*args, ok=False)
        self.assertEqual((p.returncode, p.stdout, json.loads(p.stderr)['error']), (code, '', error), args)

    def walk(self, *args, limit=100):
        """Read every page and return the rows, checking that none repeats and each page says the same first."""
        found, firsts = [], set()
        while True:
            page = self.search(*args, '--limit', limit, *(['--before', found[-1]['id']] if found else []))
            found += page['messages']
            firsts.add(page.get('first'))
            if not page['has_more']:
                break
            self.assertEqual(len(page['messages']), limit)
        order = [m['id'] for m in found]
        self.assertEqual(order, sorted(set(order), reverse=True))
        self.assertEqual(len(firsts), 1)
        return found, firsts.pop()

    def said(self, chat, since, until):
        return [row[0] for row in self.app.sql(
            f'SELECT id FROM messages WHERE {SAID} AND chat=? AND ts>=? AND ts<? ORDER BY id DESC', chat, since, until)]

    def test_a_time_includes_its_start_and_not_its_end(self):
        times = [t for t, in self.app.sql('SELECT DISTINCT ts FROM messages WHERE chat=? AND deleted=0 ORDER BY ts', LISBON)]
        start, end = times[-40], times[-10]
        inside = self.said(LISBON, start, end)
        last = self.said(LISBON, end, end + 1)
        self.assertTrue(inside and last)
        for since, until in ((start, end), (start, end + 1), (start + 1, end), (start - 1, end - 1), (end, end + 1),
                             (end + 1, end + 2)):
            with self.subTest(since=since - start, until=until - end):
                reply = self.search('--chat', LISBON, '--since', since, '--until', until, '--limit', 100)
                want = self.said(LISBON, since, until)
                self.assertEqual((ids(reply), reply.get('first')), (want, want[-1] if want else None))
        at_end = ids(self.search('--chat', LISBON, '--since', start, '--until', end + 1, '--limit', 100))
        self.assertEqual(at_end, last + inside)
        # One bound is enough, and the end of time is allowed.
        self.assertEqual(ids(self.search('--chat', LISBON, '--since', end, '--limit', 100)), self.said(LISBON, end, LAST))
        self.assertEqual(ids(self.search('--chat', LISBON, '--since', end, '--until', LAST, '--limit', 100)),
                         self.said(LISBON, end, LAST))
        oldest = self.search('--chat', LISBON, '--until', times[1])
        self.assertEqual(ids(oldest), self.said(LISBON, 1, times[1]))

    def test_a_long_time_is_read_page_by_page(self):
        since, until = 1782864000, 1790812800
        want = self.said(LISBON, since, until)
        self.assertGreater(len(want), 300)
        found, first = self.walk('--chat', LISBON, '--since', since, '--until', until)
        self.assertEqual(([m['id'] for m in found], first), (want, want[-1]))
        self.assertTrue(all(since <= m['ts'] < until and m['chat'] == LISBON for m in found))
        # A page past the last one is empty and still names the first message.
        done = self.search('--chat', LISBON, '--since', since, '--until', until, '--before', want[-1])
        self.assertEqual((done['messages'], done['has_more'], done['first']), ([], False, want[-1]))
        # From a day to the conversation.
        around = self.app.cli('messages', '--chat', LISBON, '--around', first, '--limit', 2)
        self.assertEqual(around['anchor'], first)
        self.assertEqual([m for m in around['messages'] if m['id'] == first], [found[-1]])

    def test_words_and_a_time_narrow_each_other(self):
        for query, chat in (('café aurora', ()), ('taxi', ()), ('lunch', ('--chat', LISBON))):
            everything, first = self.walk(query, *chat)
            self.assertIsNone(first)
            self.assertGreater(len(everything), 4)
            middle = everything[len(everything) // 2]['ts']
            late = everything[1]['ts']
            for times, keeps in ((('--since', middle), lambda t: t >= middle), (('--until', middle), lambda t: t < middle),
                                 (('--since', middle, '--until', late), lambda t: middle <= t < late)):
                with self.subTest(query=query, times=times):
                    found, first = self.walk(query, *chat, *times, limit=3)
                    self.assertIsNone(first)
                    self.assertEqual(found, [m for m in everything if keeps(m['ts'])])

    def test_bad_times_are_refused_before_the_engine_is_asked(self):
        wrong = [(), ('--chat', LISBON), ('--since', 5), ('--since', 5, '--until', 9), ('', '--chat', LISBON, '--since', 5),
                 ('lunch', '--since', 9, '--until', 9), ('lunch', '--since', 9, '--until', 5)]
        wrong += [('lunch', name, value) for name in ('--since', '--until')
                  for value in ('', 0, -5, '1.5', 'today', '2026-12-24', LAST + 1, 1798070400000, 2**64)]
        for args in wrong:
            with self.subTest(args=args):
                self.refused(2, 'bad_args', 'search', *args)
        self.app.close()
        self.refused(2, 'bad_args', 'search', '--since', 5)
        self.refused(3, 'engine_unavailable', 'search', '--chat', LISBON, '--since', 5)
        self.app.start()

    def test_a_time_shows_nothing_that_is_hidden(self):
        day = ('--since', 1797552000)
        self.assertEqual(self.search('--chat', SEALED, '--since', 1), {'ok': True, 'messages': [], 'has_more': False})
        self.refused(1, 'not_found', 'search', '--chat', 9999, *day)
        word = self.write('send', LUKASZ, body='A quillfern ficou pronta')['id']
        self.assertEqual(ids(self.search('quillfern', *day)), [word])
        found, first = self.walk('--chat', LUKASZ, *day)
        self.assertEqual(found[0]['id'], word)
        self.manage('deleteMessage', LUKASZ, id=first)
        after, second = self.walk('--chat', LUKASZ, *day)
        self.assertEqual((after, second), (found[:-1], found[-2]['id']))
        self.manage('lock', LUKASZ)
        self.refused(1, 'not_found', 'search', '--chat', LUKASZ, *day)
        self.assertEqual(self.search('quillfern', *day)['messages'], [])
        self.manage('unlock', LUKASZ)
        self.assertEqual(self.walk('--chat', LUKASZ, *day), (after, second))
        self.manage('clear', LUKASZ)
        self.assertEqual(self.search('quillfern', *day)['messages'], [])
        self.assertEqual(self.search('--chat', LUKASZ, *day), {'ok': True, 'messages': [], 'has_more': False})

    def test_every_field_survives_and_no_file_token_appears(self):
        now = int(time.time()) - 1
        token, name, caption = CAPTIONED
        clip = 'cd' * 16
        file = self.write('attach', LISBON, key=token, body=name, caption=caption)['id']
        voice = self.write('attach', LISBON, key=clip, body='🎙 0:05', duration=5)['id']
        reply = self.write('send', LISBON, body='Está bom', reply_to=file)['id']
        poll = self.write('createPoll', LISBON, key='e1' * 16, body='Onde jantamos?', options=['Tasca', 'Em casa'])['id']
        event = self.write('createEvent', LISBON, key='e2' * 16, body='Jantar', starts=now + 86400, place='Alfama')['id']
        self.manage('vote', LISBON, id=poll, choices=[1])
        self.manage('respond', LISBON, id=event, body='maybe')
        self.manage('cancelEvent', LISBON, id=event)
        self.manage('star', LISBON, id=file)
        self.manage('react', LISBON, id=file, body='👍')
        self.manage('pinMessage', LISBON, id=file, until=LAST)

        sent = self.search('--chat', LISBON, '--since', now)
        self.assertEqual((ids(sent), sent['first']), ([event, poll, reply, voice, file], file))
        rows = {m['id']: m for m in sent['messages']}
        self.assertEqual((rows[file]['body'], rows[file]['caption'], rows[file]['file']), (name, caption, True))
        self.assertEqual((rows[file]['starred'], rows[file]['reaction'], rows[file]['pinned_until']), (True, '👍', LAST))
        self.assertEqual((rows[voice]['kind'], rows[voice]['file'], rows[voice]['duration']), ('voice', True, 5))
        self.assertNotIn('caption', rows[voice])
        self.assertEqual((rows[reply]['reply_to'], rows[reply]['quote']), (file, name))
        self.assertTrue(rows[reply]['quote_caption'].startswith('Quintal çedilha'))
        self.assertNotIn('file', rows[reply])
        self.assertEqual(rows[poll]['poll'], {'options': ['Tasca', 'Em casa'], 'multiple': False, 'choices': [1]})
        self.assertEqual(rows[event]['event'], {'starts': now + 86400, 'ends': 0, 'place': 'Alfama', 'details': '',
                                                'response': 'maybe', 'cancelled': True})

        # Every way to reach a message gives an agent the same row, and only the window's token is missing.
        window = {m['id']: m for m in self.ok('messages', chat=LISBON, limit=5)['messages']}
        for message, row in rows.items():
            shown = {k: v for k, v in window[message].items() if k != 'attachment'}
            self.assertEqual(row, dict(shown, file=True) if 'attachment' in window[message] else shown)
        reads = [('messages', '--chat', LISBON, '--limit', 5), ('messages', '--chat', LISBON, '--around', reply, '--limit', 2),
                 ('search', 'cedilha', '--since', now), ('search', 'plano quintal', '--since', now, '--until', LAST),
                 ('search', 'jantamos', '--since', now), ('search', 'jantar', '--chat', LISBON, '--since', now),
                 ('stars', '--chat', LISBON), ('pins', '--chat', LISBON), ('media', '--chat', LISBON, '--limit', 5)]
        found = []
        for args in reads:
            page = self.app.cli(*args)
            found.append([m['id'] for m in page['messages'] if m['id'] in rows])
            self.assertTrue(found[-1], args)
            for m in page['messages']:
                self.assertEqual(m, rows.get(m['id'], m), args)
        self.assertEqual(found[2:6], [[file], [file], [poll], [event]])
        # A name or a caption from before the time is not found.
        self.assertEqual(self.search('cedilha', '--until', now)['messages'], [])

        self.manage('deleteMessage', LISBON, id=event)
        self.manage('deleteMessage', LISBON, id=poll)
        self.manage('deleteMessage', LISBON, id=reply)
        self.manage('deleteMessage', LISBON, id=voice)
        chat = next(c for c in self.app.cli('chats', '--all')['chats'] if c['id'] == LISBON)
        self.assertEqual((chat['preview'], chat['preview_caption']), (name, caption))

        printed = ''
        for args in (*reads, ('chats', '--all'), ('changes', '--limit', 100), ('search', token), ('search', clip),
                     ('search', '--chat', LISBON, '--since', now)):
            p = subprocess.run([*self.app.client, *map(str, args)], env=self.app.env, timeout=7, text=True, capture_output=True)
            printed += p.stdout + p.stderr
        for hidden in ('attachment', token, clip, str(self.app.home)):
            self.assertNotIn(hidden, printed)
        # Nothing opens a file, and the engine refuses agents the window's own lists.
        for op in ('media', 'stars', 'attach', 'directory', 'resume'):
            self.assertEqual(self.app.req(op, agent_port=True, store=self.store, chat=LISBON)['error'], 'forbidden')
        for command in ('open', 'export', 'attach', 'file', 'clip'):
            self.refused(2, 'bad_args', command)
        for option in ('--file', '--output', '--attachment'):
            self.refused(2, 'bad_args', 'media', option, 'x')

    def test_reading_by_time_changes_nothing(self):
        def everything():
            with closing(sqlite3.connect(self.app.db.as_uri() + '?mode=ro', uri=True)) as db:
                return [db.execute(f'SELECT * FROM {t} ORDER BY 1').fetchall() for t in ('chats', 'drafts', 'events')]
        before = everything(), self.ok('status')
        self.search('--chat', LISBON, '--since', 1798070400, '--until', 1798156800)
        self.search('lunch', '--since', 1)
        self.assertEqual((everything(), self.ok('status')), before)


if __name__ == '__main__':
    unittest.main()
