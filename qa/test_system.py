"""Black-box checks spanning the compiled Blood commands and an independent SQLite reader."""
import concurrent.futures
import contextlib
import sqlite3
import json
import os
import selectors
import socket
import stat
import subprocess
import sys
import time
import unittest

from harness import BUILD, exchange, isolated, stop


class Integration(unittest.TestCase):
    def setUp(self):
        ctx = isolated()
        self.app = ctx.__enter__()
        self.addCleanup(ctx.__exit__, None, None, None)

    def test_seed_and_every_page(self):
        a = self.app
        status = a.cli('status')
        self.assertIs(status['synthetic'], True)
        self.assertEqual(status['messages'], 100000)
        self.assertEqual(status['seq'], 0)
        self.assertEqual(status['chats'], a.sql('SELECT count(*) FROM chats')[0][0])
        chats = a.cli('chats', '--limit', 100)['chats']
        self.assertEqual(len(chats), status['chats'])
        self.assertEqual(chats[0]['id'], 1)
        self.assertEqual(chats[0]['title'], 'Marina Costa')
        self.assertEqual(chats[0]['title'], next(c['title'] for c in chats if c['id'] == 5))
        self.assertTrue(a.cli('messages', '--chat', 4)['has_gap'])
        history = a.cli('messages', '--chat', 1)['messages']
        self.assertTrue(any(m['kind'] == 'voice' and m['duration'] > 0 for m in history[-5:]))
        if sys.platform == 'darwin':
            self.assertGreater((BUILD / 'voice.wav').stat().st_size, 10000)
        expected = [r[0] for r in a.sql('SELECT id FROM messages WHERE chat=2 AND deleted=0 ORDER BY id DESC')]
        ids = []
        before = 0
        for _ in range(1100):
            page = a.req('messages', agent_port=True, chat=2, before=before, limit=100)
            chunk = [m['id'] for m in reversed(page['messages'])]
            self.assertTrue(0 < len(chunk) <= 100)
            ids.extend(chunk)
            if not page['has_more']:
                break
            before = chunk[-1]
        self.assertEqual(ids, expected, 'missing, repeated, or reordered message across pages')
        self.assertEqual(a.cli('chats', '--limit', 100)['chats'], chats)
        self.assertEqual(a.cli('changes', '--after', 0)['events'], [])

    def test_forward_history_and_jump(self):
        a = self.app
        # A match can sit thousands of messages away from either end. Neither
        # the user nor an agent should have to estimate the global ID stride.
        ids = [r[0] for r in a.sql(
            'SELECT id FROM messages WHERE chat=2 AND deleted=0 ORDER BY id')]
        self.assertGreater(len(ids), 19000)
        pivot = len(ids) // 2
        match = ids[pivot]
        part = a.cli('messages','--chat',2,'--before',match+1,'--limit',5)
        self.assertEqual([m['id'] for m in part['messages']], ids[pivot-4:pivot+1])
        more = a.cli('messages','--chat',2,'--after',match,'--limit',5)
        self.assertEqual([m['id'] for m in more['messages']], ids[pivot+1:pivot+6])
        self.assertTrue(more['has_more'])
        self.assertEqual(part['revision'], more['revision'])
        # Walk the whole group forwards on the agent port, even when the
        # anchor itself is missing, from another chat, or in a gap.
        after = ids[0]
        seen = [after]
        for _ in range(1100):
            more = a.req('messages',agent_port=True,chat=2,after=after,limit=97)
            chunk = [m['id'] for m in more['messages']]
            self.assertTrue(0 < len(chunk) <= 97)
            self.assertGreater(chunk[0],after)
            after = chunk[-1]
            seen.extend(chunk)
            if not more['has_more']:
                break
        self.assertEqual(seen,ids)
        self.assertEqual(a.cli('messages','--chat',2,'--after',ids[-1])['messages'],[])
        absent = next(left+1 for left,right in zip(ids,ids[1:]) if right-left>1)
        self.assertEqual(a.cli('messages','--chat',2,'--after',absent,'--limit',1)['messages'][0]['id'],
                         next(i for i in ids if i>absent))
        self.assertFalse(a.req('messages',agent_port=True,chat=2,after=10,before=400)['ok'])
        self.assertEqual(a.req('status')['seq'],0)

    def test_restricted_and_unavailable(self):
        a = self.app
        locked = next(c for c in a.cli('chats', '--limit', 100)['chats'] if c['id'] == 3)
        self.assertIs(locked['restricted'], True)
        self.assertEqual((locked['preview'], locked['ts']), ('', 0))
        for op in ('read', 'incoming', 'send', 'draft', 'drafts', 'messages'):
            with self.subTest(op=op):
                r = a.req(op, chat=3, revision=1, sender='A', agent='A', body='abc')
                self.assertIs(r['ok'], False)
                self.assertEqual(r['error'], 'restricted')
                self.assertNotIn('quietlock', json.dumps(r))
        a.cli('messages', '--chat', 3, ok=False)
        self.assertFalse(a.req('messages', chat=999999)['ok'])
        for phrase in ('quietlock', 'vanishedink'):
            self.assertEqual(a.cli('search', phrase)['messages'], [])
        self.assertEqual(a.req('status')['seq'], 0)

    def test_literal_search_and_new_content(self):
        a = self.app
        hits = a.cli('search', 'CAFE aurora', '--limit', 18)
        self.assertEqual(len(hits['messages']), 18)
        self.assertTrue(hits['has_more'])
        newest = [m['id'] for m in hits['messages']]
        self.assertEqual(newest, sorted(newest, reverse=True))
        older = a.cli('search', 'café aurora', '--limit', 18, '--before', min(newest))
        self.assertLess(max(m['id'] for m in older['messages']), min(newest))
        self.assertEqual(len(a.cli('search', 'silkneedle')['messages']), 1)
        body = 'Você já viu "bambuazul"? 👩🏽‍💻\nAmanhã às 17h — não às 18h.'
        made = a.req('incoming', chat=2, sender='Bia', body=body)
        self.assertTrue(made['ok'])
        self.assertEqual(a.cli('search', 'bambuazul', '--chat', 1)['messages'], [])
        found = a.cli('search', 'bambuazul', '--chat', 2)['messages'][0]
        self.assertEqual((found['id'], found['body'], found['sender']), (made['id'], body, 'Bia'))
        self.assertIs(found['mine'], False)
        self.assertFalse(a.req('search', query='  ')['ok'])
        for literal in ('" OR *', 'café" NEAR(', 'O’Connor', 'a + b', 'é 🔎', '\\', 'cafe OR quietlock'):
            response = a.req('search', query=literal, limit=3)
            self.assertTrue(response['ok'] or response['error'] == 'bad_query', response)
            self.assertNotIn('quietlock', json.dumps(response))
        self.assertTrue(a.req('status')['ok'])

    def test_agent_access_and_malformed_requests(self):
        a = self.app
        self.assertEqual(stat.S_IMODE(os.stat(a.home).st_mode), 0o700)
        for op in ('read','incoming','send','approve','dismiss','drafts','unknown'):
            self.assertFalse(a.req(op, agent_port=True, chat=2, id=1, revision=1,
                                   body='Not authorized', sender='QA', role='ui')['ok'])
        for invalid in (b'{', b'[]', b'{"op":"send","body":"\xff"}', b'null', b'{}'):
            try:
                self.assertFalse(exchange(a.socket + '.agent', invalid)['ok'])
            except (BrokenPipeError, ConnectionResetError):
                pass
            self.assertTrue(a.req('status')['ok'])
        for body in ('', ' \n ', 'é' * 2001):
            self.assertFalse(a.req('draft', agent_port=True, chat=1, revision=1, agent='A', body=body)['ok'])
        self.assertFalse(a.req('send', chat=1, body='duplicate', revision=200)['ok'])
        a.cli('send', '--chat', 1, ok=False)
        self.assertEqual(a.req('status')['seq'], 0)
        self.assertEqual(a.sql('SELECT count(*) FROM drafts'), [(0,)])

    def test_unseen_arrival_stays_unread(self):
        a = self.app
        last_frame = a.cli('messages', '--chat', 1)['revision']
        new = a.req('incoming', chat=1, sender='Marina Costa', body='Another thought…')
        self.assertTrue(new['ok'])
        self.assertEqual(a.req('read', chat=1, revision=last_frame),
                         {'ok': False, 'error': 'stale'})
        self.assertEqual(a.sql('SELECT unread FROM chats WHERE id=1'), [(1,)])
        self.assertEqual([x['kind'] for x in a.cli('changes', '--after', 0)['events']],
                         ['message'])
        self.assertTrue(a.req('read', chat=1, revision=new['revision'])['ok'])
        self.assertEqual(a.sql('SELECT unread FROM chats WHERE id=1'), [(0,)])

    def test_private_editor_state(self):
        a = self.app
        store = a.cli('status')['store']
        text = '  Na estação…\n\nCheguei! 👋🏾  '
        req = dict(chat=1, store=store, revision=0, body=text)
        self.assertEqual(a.req('resume'), dict(ok=True, store=store, chat=0, composers=[]))
        for op in ('resume', 'remember', 'compose'):
            self.assertEqual(a.req(op, agent_port=True, **req), dict(ok=False, error='forbidden'))
        for op in ('remember', 'compose'):
            for identity in ('', '0'*32):
                self.assertEqual(a.req(op, chat=1, store=identity), dict(ok=False, error='store_changed'))
            for chat, error in ((3, 'restricted'), (9999, 'not_found')):
                self.assertEqual(a.req(op, chat=chat, store=store), dict(ok=False, error=error))
        self.assertEqual(a.req('remember', chat=1, store=store), {'ok': True})
        self.assertEqual(a.req('compose', **req), dict(ok=True, revision=1))
        self.assertEqual(a.req('compose', **req), dict(ok=True, revision=1))
        self.assertEqual(a.req('compose', **dict(req, body='Other text')), dict(ok=False, error='stale'))
        self.assertEqual(a.req('compose', chat=2, store=store, body='ç'*4001), dict(ok=False, error='bad_body'))
        self.assertEqual(a.req('compose', chat=2, store=store, body='ç'*4000), dict(ok=True, revision=1))
        a.close()
        a.start()
        expected = [dict(chat=1, revision=1, body=text), dict(chat=2, revision=1, body='ç'*4000)]
        self.assertEqual(a.req('resume'), dict(ok=True, store=store, chat=1, composers=expected))
        self.assertEqual(a.cli('changes', '--after', 0)['events'], [])
        self.assertEqual(a.cli('status')['seq'], 0)
        self.assertEqual(a.cli('messages', '--chat', 1)['revision'], 1)
        self.assertEqual(a.req('drafts', chat=1)['drafts'], [])
        self.assertEqual(a.req('compose', chat=1, store=store, revision=1), dict(ok=True, revision=2))
        self.assertEqual(a.req('compose', **req), dict(ok=False, error='stale'))
        self.assertEqual(a.req('resume')['composers'][0], dict(chat=1, revision=2, body=''))

    def test_two_windows_cannot_overwrite_a_newer_draft(self):
        a = self.app
        store = a.cli('status')['store']
        def save(body):
            return a.req('compose', store=store, chat=12, revision=0, body=body)
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            results = list(pool.map(save, ['text-'+str(i) for i in range(8)]))
        self.assertEqual(sum(r['ok'] for r in results), 1)
        self.assertEqual(sum(r.get('error') == 'stale' for r in results), 7)
        index = results.index(dict(ok=True, revision=1))
        self.assertEqual(a.req('resume')['composers'][0]['body'], 'text-'+str(index))
        self.assertEqual(a.cli('status')['seq'], 0)

    def test_composer_is_private_when_restricted_and_during_agent_edits(self):
        a = self.app
        store = a.cli('status')['store']
        before = a.cli('chats', '--limit', 100)
        secret = "madrugadasecreta"
        self.assertTrue(a.req('compose', store=store, chat=1, body=secret)['ok'])
        self.assertTrue(a.req('remember', store=store, chat=1)['ok'])
        self.assertEqual(a.cli('chats', '--limit', 100), before)
        self.assertEqual(a.cli('search', secret)['messages'], [])
        a.cli('draft', '--agent', 'Opus', '--chat', 1, '--revision', 1, stdin='A different thought')
        self.assertEqual(a.req('resume')['composers'][0]['body'], secret)
        self.assertTrue(a.req('incoming', chat=1, sender='Rui', body='Another update')['ok'])
        self.assertEqual(a.req('resume')['composers'][0]['body'], secret)
        # A lock added later must hide previously saved text and the last open chat.
        with contextlib.closing(sqlite3.connect(a.db)) as db:
            db.execute("UPDATE chats SET restricted=1 WHERE id=1")
            db.commit()
        self.assertEqual(a.req('resume'), dict(ok=True, store=store, chat=0, composers=[]))
        self.assertEqual(a.req('compose', chat=1, store=store, body=secret)['error'], 'restricted')

    def test_saved_reply_and_send_commit_together(self):
        a = self.app
        store = a.cli('status')['store']
        prior = 'Meet at eight'
        message = prior + ' by the river.'
        self.assertEqual(a.req('compose', chat=1, store=store, body=prior)['revision'], 1)
        send = dict(chat=1, revision=1, editor_revision=1, store=store, body=message)
        self.assertEqual(a.req('send', **dict(send, store='a different archive'))['error'], 'store_changed')
        # Force the final part of the write to fail, even after the message insert.
        with contextlib.closing(sqlite3.connect(a.db)) as db:
            db.execute("CREATE TRIGGER reject_clear BEFORE UPDATE ON wblood_composers "
                       "WHEN NEW.body='' BEGIN SELECT RAISE(ABORT,'test'); END")
            db.commit()
            self.assertEqual(a.req('send', **send)['error'], 'storage')
            self.assertEqual(a.cli('status')['messages'], 100000)
            self.assertEqual(a.cli('status')['seq'], 0)
            self.assertEqual(a.req('resume')['composers'], [dict(chat=1, revision=1, body=prior)])
            self.assertEqual(a.sql('SELECT * FROM wblood_sent_editors'), [])
            db.execute('DROP TRIGGER reject_clear')
            db.commit()
        sent = a.req('send', **send)
        self.assertEqual(sent['editor_revision'], 2)
        # No compose/clear from the UI after the send. Simulate an interrupted app.
        a.close()
        a.start()
        self.assertEqual(a.req('resume')['composers'], [dict(chat=1, revision=2, body='', sent_revision=1)])
        self.assertEqual(a.cli('status')['messages'], 100001)
        self.assertEqual(a.req('send', **send)['error'], 'stale')

    def test_send_never_clears_another_edit(self):
        a = self.app
        store = a.cli('status')['store']
        for chat in [1, 5]:
            self.assertTrue(a.req('compose', chat=chat, store=store, body='own words')['ok'])
        self.assertTrue(a.req('compose', chat=5, store=store, revision=1, body='other edit')['ok'])
        for chat in [1, 5]:
            result = a.req('send', chat=chat, revision=1, store=store,
                           body='own words plus more', editor_revision=1)
            self.assertTrue(result['ok'])
            self.assertEqual(result.get('editor_revision', 0), 2 if chat == 1 else 0)
        self.assertEqual(a.req('resume')['composers'], [
            dict(chat=1, revision=2, body='', sent_revision=1), dict(chat=5, revision=2, body='other edit')])
        self.assertTrue(a.req('compose', chat=1, store=store, revision=2, body='next')['ok'])
        self.assertTrue(a.req('send', chat=1, revision=2, body='legacy', editor_revision=3)['ok'])
        self.assertEqual(a.req('resume')['composers'][0],
                         dict(chat=1, revision=3, body='next', sent_revision=1))

    def test_only_a_send_marks_the_reply_it_used_up(self):
        a = self.app
        store = a.cli('status')['store']
        def reply():
            return next(r for r in a.req('resume')['composers'] if r['chat'] == 1)
        def save(body, after):
            self.assertEqual(a.req('compose', chat=1, store=store, revision=after, body=body)['revision'], after+1)
        words = 'Chego às 19h'
        save(words, 0)
        # The same words reach the chat as an approved proposal. The reply was not sent.
        made = a.cli('draft', '--chat', 1, '--revision', 1, '--agent', 'Compass', stdin=words)
        self.assertTrue(a.req('approve', id=made['id'], revision=1)['ok'])
        self.assertEqual(reply(), dict(chat=1, revision=1, body=words))
        self.assertEqual(a.sql('SELECT * FROM wblood_sent_editors'), [])
        # Another window changes the reply, sends it and types on. Only numbers are kept.
        save('Chego às 20h', 1)
        self.assertEqual(a.req('send', chat=1, store=store, revision=2, editor_revision=2,
                               body='Chego às 20h30')['editor_revision'], 3)
        save('Levo o vinho', 3)
        after = dict(chat=1, revision=4, body='Levo o vinho', sent_revision=2)
        self.assertEqual(reply(), after)
        self.assertEqual(a.sql('SELECT chat, revision FROM wblood_sent_editors'), [(1, 2)])
        self.assertEqual([c[1] for c in a.sql('PRAGMA table_info(wblood_sent_editors)')], ['chat', 'revision'])
        a.close()
        a.start()
        self.assertEqual(reply(), after)
        # Agents are told nothing of it, by any operation, on either way in.
        for op in ('resume', 'chats', 'messages', 'search', 'changes', 'status', 'proposal', 'drafts'):
            told = a.req(op, agent_port=True, chat=1, query='Chego', agent='Compass', key='none')
            self.assertNotIn('sent_revision', json.dumps(told), op)
        for args in (['chats', '--limit', 100], ['messages', '--chat', 1], ['changes', '--after', 0], ['status']):
            self.assertNotIn('sent_revision', json.dumps(a.cli(*args)))
        for action, seen in (('lock', []), ('unlock', [after])):
            revision = a.sql('SELECT revision FROM chats WHERE id=1')[0][0]
            self.assertTrue(a.req('manage', action=action, chat=1, store=store, revision=revision)['ok'])
            self.assertEqual(a.req('resume')['composers'], seen)

    def test_interleaving_incoming_and_user_send(self):
        a = self.app
        chat = 2
        text = 'Um café? \nSaída às 12:45. 👋'
        before = a.req('messages', chat=chat)
        rev = before['revision']
        unread, = a.sql('SELECT unread FROM chats WHERE id=?', chat)[0]
        self.assertGreater(unread, 0)
        draft = a.cli('draft','--chat',chat,'--revision',rev,'--agent','Compass',stdin=text)
        self.assertEqual(a.req('drafts', chat=chat)['drafts'][0]['body'], text)
        self.assertEqual(a.req('messages', chat=chat), before)
        new = a.req('incoming', chat=chat, sender='Rui', body='Already booked.')
        self.assertEqual(new['revision'], rev + 1)
        self.assertEqual(a.req('drafts', chat=chat)['drafts'], [])
        for approval in (rev, rev+1):
            self.assertFalse(a.req('approve', id=draft['id'], revision=approval)['ok'])
        self.assertFalse(a.req('send', chat=chat, body='old', revision=rev)['ok'])
        a.cli('draft','--chat',chat,'--revision',rev,'--agent','Compass',stdin=text,ok=False)
        self.assertEqual(a.sql('SELECT unread FROM chats WHERE id=?', chat), [(unread+1,)])
        self.assertTrue(a.req('read', chat=chat)['ok'])
        self.assertEqual(a.sql('SELECT unread FROM chats WHERE id=?', chat), [(0,)])
        rev = new['revision']
        self.assertTrue(a.req('send', chat=chat, body=text, revision=rev)['ok'])
        self.assertFalse(a.req('send', chat=chat, body=text, revision=rev)['ok'])
        self.assertEqual(a.sql('SELECT sender,body FROM messages WHERE id>100000 ORDER BY id'),
                         [('Rui','Already booked.'),('You',text)])
        journal = a.cli('changes','--after',0)['events']
        self.assertEqual([e['kind'] for e in journal],['draft','message','read','message'])
        self.assertTrue(all('body' not in e for e in journal))

    def test_simultaneous_reviews_dismiss_and_restart(self):
        a = self.app
        def propose(n):
            return a.cli('draft','--chat',1,'--agent',f'Team {n}','--revision',1,
                         stdin=f'Option {n}')['id']
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            ids = list(pool.map(propose, [1,2,3]))
            self.assertEqual(len(set(ids)), 3)
            self.assertTrue(a.req('dismiss', id=ids[0])['ok'])
            self.assertFalse(a.req('approve', id=ids[0], revision=1)['ok'])
            results = list(pool.map(lambda i: a.req('approve', id=i, revision=1), ids[1:]))
        self.assertEqual(sum(r['ok'] for r in results), 1)
        self.assertEqual(a.sql('SELECT count(*) FROM messages'), [(100001,)])
        winner = ids[1 + next(i for i, r in enumerate(results) if r['ok'])]
        self.assertEqual(a.sql('SELECT state FROM drafts WHERE id=?', winner), [('accepted',)])
        self.assertEqual(a.req('drafts', chat=1)['drafts'], [])
        last = a.cli('messages','--chat',1,'--limit',1)
        seq = a.cli('status')['seq']
        self.assertEqual(last['revision'], 2)
        self.assertTrue(last['messages'][0]['mine'])
        self.assertEqual(last['messages'][0]['body'], f'Option {ids.index(winner)+1}')
        a.close()
        a.start()
        self.assertEqual(a.cli('messages','--chat',1,'--limit',1), last)
        self.assertEqual(a.cli('status')['seq'], seq)
        self.assertFalse(a.req('approve', id=winner, revision=1)['ok'])
        self.assertEqual(a.sql('PRAGMA quick_check'), [('ok',)])

    def test_draft_retry_deduplicates_before_and_after_restart(self):
        a = self.app
        key = 'qa-review-abc'
        cmd = ('draft','--chat',1,'--agent','Compass','--revision',1,'--key',key)
        body = 'Chego quinta! 👋'
        def retry(_):
            return a.cli(*cmd, stdin=body)['id']
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            submitted = list(pool.map(retry, range(3)))
        self.assertEqual(len(set(submitted)), 1)
        self.assertEqual(a.req('status')['seq'], 1)
        self.assertIn('key_conflict', a.cli(*cmd,stdin='Other content',ok=False).stderr)
        other = a.cli('draft','--chat',1,'--agent','Other','--revision',1,'--key',key,stdin=body)
        self.assertNotEqual(other['id'], submitted[0])
        self.assertTrue(a.req('approve', id=submitted[0], revision=1)['ok'])
        store = a.cli('status')['store']
        a.close()
        a.start()
        self.assertEqual(store, a.cli('status')['store'])
        self.assertEqual(retry(0),submitted[0])
        self.assertEqual(a.req('status')['seq'], 3)
        self.assertEqual(a.sql('SELECT count(*) FROM messages WHERE body=?', body), [(1,)])
        self.assertEqual(a.req('drafts', chat=1)['drafts'], [])

    def test_archive_replacement_fails_closed(self):
        a = self.app
        a.req('incoming',chat=2,sender='Inês',body='Friday')
        checkpoint = a.home / 'qa.seq'
        output = subprocess.run([BUILD/'wblood','watch','--checkpoint',checkpoint,'--timeout','1'],
                                capture_output=True,env=a.env,text=True,timeout=4,check=True)
        self.assertEqual(json.loads(output.stdout)['seq'], 1)
        saved = json.loads(checkpoint.read_text())
        self.assertEqual(saved, dict(store=a.cli('status')['store'],seq=1))
        with isolated() as other:
            for body in ['First','Second']:
                other.req('incoming',chat=2,sender='Inês',body=body)
            self.assertNotEqual(other.cli('status')['store'], saved['store'])
            self.assertEqual(other.req('changes',agent_port=True,after=1,store=saved['store'])['error'],
                             'store_changed')
            p = other.cli('watch','--checkpoint',checkpoint,'--timeout',1,ok=False)
            self.assertEqual(p.stdout,'')
            self.assertIn('store_changed',p.stderr)
            self.assertEqual(json.loads(checkpoint.read_text()), saved)

    def test_mid_transaction_error_rolls_back_every_side_effect(self):
        # A controlled SQLite abort on a disposable DB, after the message and chat write.
        a = self.app
        d = a.cli('draft','--chat',1,'--agent','QA','--revision',1,stdin='atrás do balcão')
        a.close()
        with contextlib.closing(sqlite3.connect(a.db)) as db:
            db.execute("CREATE TRIGGER reject_event BEFORE INSERT ON events "
                       "BEGIN SELECT RAISE(ABORT, 'qa rollback'); END")
        a.start()
        self.assertEqual(a.req('approve',id=d['id'],revision=1)['error'],'storage')
        self.assertEqual(a.req('drafts',chat=1)['drafts'][0]['id'],d['id'])
        self.assertEqual(a.req('status')['seq'],1)
        self.assertEqual(a.req('messages',chat=1)['revision'],1)
        self.assertEqual(a.sql('SELECT COUNT(*) FROM messages'),[(100000,)])
        self.assertEqual(a.sql('SELECT COUNT(*) FROM message_fts WHERE message_fts MATCH ?',
                                '"atrás do balcão"'), [(0,)])

    def test_watch_resume_after_disconnection(self):
        a = self.app
        for i in range(3):
            self.assertTrue(a.req('incoming', chat=1, sender='Marina', body='Follow-up %d'%i)['ok'])
        watch = subprocess.Popen([BUILD / 'wblood','watch','--after','2'],
                                 stdout=subprocess.PIPE, stderr=subprocess.PIPE, env=a.env, bufsize=0)
        self.addCleanup(stop,watch)
        with selectors.DefaultSelector() as select:
            select.register(watch.stdout,selectors.EVENT_READ)
            for seq in [3,4]:
                self.assertTrue(select.select(timeout=4), 'watch did not flush')
                msg = json.loads(watch.stdout.readline())
                self.assertEqual(msg['seq'], seq)
                self.assertEqual(msg['kind'], 'message')
                if seq == 3:
                    a.req('incoming', chat=1, sender='Marina', body='Live, no popup')
        self.assertEqual(a.cli('changes','--after',4)['events'],[])

    def test_three_watchers_resume_independent_checkpoints_after_restart(self):
        a = self.app
        store = a.cli('status')['store']
        paths = [a.home / f'worker-{i}.seq' for i in range(3)]

        def follow(path, first, last):
            result = subprocess.run([BUILD/'wblood', 'watch', '--checkpoint', path,
                                     '--timeout', '1', '--limit', '1'],
                                    env=a.env, capture_output=True, text=True, check=True, timeout=6)
            events = [json.loads(line) for line in result.stdout.splitlines()]
            self.assertEqual([event['seq'] for event in events], list(range(first, last + 1)))
            self.assertEqual([event['kind'] for event in events],
                             ['message' if i <= 3 else 'draft' for i in range(first, last + 1)])
            self.assertNotIn('PrivateMarker', result.stdout)
            self.assertEqual(json.loads(path.read_text()), dict(store=store, seq=last))
            self.assertEqual(stat.S_IMODE(path.stat().st_mode), 0o600)

        self.assertTrue(a.req('compose', store=store, chat=1, body='PrivateMarker editor')['ok'])
        for i, chat in enumerate((1, 2, 12), 1):
            self.assertTrue(a.req('incoming', chat=chat, sender='Sample', body='PrivateMarker reply')['ok'])
            if i < 3:
                follow(paths[i-1], 1, i)
        # Two clients stopped at different events. The third has never connected.
        a.close()
        a.start()
        for chat in (1, 2, 12):
            revision = a.cli('messages', '--chat', chat, '--limit', 1)['revision']
            args = ('draft', '--agent', f'Worker{chat}', '--chat', chat,
                    '--revision', revision, '--key', 'retry')
            draft = a.cli(*args, stdin='PrivateMarker suggestion')
            self.assertEqual(a.cli(*args, stdin='PrivateMarker suggestion'), draft)
        with concurrent.futures.ThreadPoolExecutor(3) as pool:
            jobs = [pool.submit(follow, path, first, 6) for path, first in zip(paths, (2, 3, 1))]
            for job in jobs:
                job.result()
        self.assertEqual(a.cli('status')['seq'], 6)
        self.assertEqual(a.cli('status')['messages'], 100003)

    def test_stalled_reader_and_disconnected_cli(self):
        a = self.app
        with socket.socket(socket.AF_UNIX) as stalled:
            stalled.connect(a.socket + '.agent')
            stalled.sendall(b'{"op":"sta')
            t = time.monotonic()
            self.assertTrue(a.req('status')['ok'])
            self.assertLess(time.monotonic() - t, 1, 'stalled request held up UI')
        a.close()
        failed = a.cli('status', ok=False)
        self.assertTrue(failed.stderr or failed.stdout)


if __name__ == '__main__':
    unittest.main()
