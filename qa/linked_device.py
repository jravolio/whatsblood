"""Linked-device tests on the built worker and wblood-wacli, with synthetic stores and a stand-in for sync.

Nothing here can reach WhatsApp. See linked_sandbox.py. Never add a send to a store whose lock
is free, or any `auth` that gets past its flag checks: upstream would create device keys.
usage: python3 -B qa/linked_device.py [-v]
"""
import contextlib
import json
import os
from pathlib import Path
import signal
import socket
import sqlite3
import subprocess
import sys
import threading
import unittest

# `python3 -I` leaves this folder off the path.
sys.path.insert(0, str(Path(__file__).resolve().parent))
from linked_fixture import (ALICE, FIRST, GROUP, IN_GROUP, LAST, REPLY, START, WACLI, WORKER, Box, Owner,  # noqa: E402
                            Worker, add_message, finish, lock_held, until)


def setUpModule():
    if not sys.platform.startswith('linux'):
        raise unittest.SkipTest('the IP sandbox needs Linux')
    if not WACLI.is_file():
        raise RuntimeError('build/wblood-wacli is missing. Run ./scripts/connector-build first.')


def upgrade(store):
    """Leave the mark of a wacli release that does not exist yet."""
    with contextlib.closing(sqlite3.connect(store / 'wacli.db')) as db, db:
        db.execute("INSERT INTO schema_migrations VALUES(53,'synthetic',1)")


def alter(store, change):
    with contextlib.closing(sqlite3.connect(store / 'wacli.db')) as db, db:
        db.execute(change)


class Case(unittest.TestCase):
    def setUp(self):
        self.box = Box(self)
        self.addCleanup(self.check_spawned)

    def check_spawned(self):
        self.assertFalse(self.box.spawned.exists(), 'a clipboard or browser tool was started')

    def send(self, store, body, *extra, reply_to=FIRST):
        return self.box.wacli_start('--json', '--store', store, *extra, 'send', 'text', '--to', ALICE,
                                    '--message', body, '--reply-to', reply_to, '--no-preview')


class Sandbox(Case):
    def test_ip_sockets_kill_the_program_and_its_children(self):
        python = '/usr/bin/python3'
        for family in ('AF_INET', 'AF_INET6', 'AF_NETLINK'):
            with self.subTest(family):
                opening = f'import socket; socket.socket(socket.{family}, socket.SOCK_DGRAM)'
                for code in (opening, f'import os, subprocess; os.kill(os.getpid(), -subprocess.run(["{python}", '
                                      f'"-c", "{opening}"]).returncode)'):
                    child = self.box.popen(python, '-I', '-c', code)
                    child.communicate(timeout=10)
                    self.assertEqual(child.returncode, -signal.SIGSYS)
        child = self.box.popen(python, '-I', '-c', 'import socket; socket.socket(socket.AF_UNIX)')
        child.communicate(timeout=10)
        self.assertEqual(child.returncode, 0)


class Arguments(Case):
    def test_only_a_json_array_on_stdin_is_accepted(self):
        for argv, stdin in ((['SYNTHETIC-SECRET'], b'["--version"]'), ([], b''), ([], b'{"a":"SYNTHETIC-SECRET"}'),
                            ([], b'["SYNTHETIC-SECRET"')):
            with self.subTest(argv=argv, stdin=stdin):
                child = self.box.popen(WACLI, *argv)
                out, err = child.communicate(stdin, timeout=10)
                self.assertEqual((child.returncode, out), (64, b''))
                self.assertNotIn(b'SECRET', err)

    def test_a_waiting_send_shows_nothing_to_other_processes(self):
        store = self.box.store('mine')
        body = 'SYNTHETIC-SECRET-' + os.urandom(4).hex()
        with Owner(store, 'hang') as owner:
            child = self.send(store, body, '--timeout', '2s')
            try:
                self.assertTrue(owner.received.wait(10))
                proc = Path('/proc', str(child.pid))
                self.assertEqual(proc.joinpath('cmdline').read_bytes(), os.fsencode(WACLI) + b'\0')
                self.assertNotIn(body.encode(), proc.joinpath('environ').read_bytes())
            finally:
                _, data, err = finish(child)
        self.assertIsNone(data)
        self.assertNotIn(body, err)
        self.assertEqual(self.box.files_with(body), [])


class Reading(Case):
    def test_the_selected_store_is_used_instead_of_the_default_one(self):
        default, mine = self.box.store('.local/state/wacli'), self.box.store('mine')
        self.box.env['WACLI_STORE_DIR'] = str(default)
        with Owner(default) as other, Owner(mine) as owner:
            found = self.box.read(mine, 'messages', 'list', '--chat', ALICE)['messages']
            self.assertIn('first in mine', [m['Text'] for m in found])
            status, data, _ = finish(self.send(mine, 'to my store'))
            self.assertEqual((status, data['sent']), (0, True))
        self.assertEqual([r['message'] for r in owner.sends], ['to my store'])
        self.assertEqual(other.requests, [])

    def test_a_missing_store_is_reported_and_not_created(self):
        store = self.box.home / 'gone'
        self.assertIn('store_error', self.box.read(store, 'doctor'))
        status, data, _ = self.box.wacli('--read-only', '--json', '--store', store, 'chats', 'list')
        self.assertEqual((status, data), (1, None))
        self.assertFalse(store.exists())

    def test_opening_a_chat_under_a_running_sync_changes_nothing(self):
        store = self.box.store('mine')
        before = {p.name: p.read_bytes() for p in store.iterdir()}
        with Owner(store) as owner:
            chats = self.box.read(store, 'chats', 'list')
            self.assertEqual([(c['jid'], c['kind']) for c in chats], [(GROUP, 'group'), (ALICE, 'dm')])
            rows = self.box.read(store, 'messages', 'list', '--chat', ALICE)['messages']
            group = self.box.read(store, 'messages', 'list', '--chat', GROUP)['messages']
        self.assertEqual([m['MsgID'] for m in rows], [LAST, REPLY, FIRST])
        self.assertEqual([m['MsgID'] for m in group], [IN_GROUP])
        self.assertEqual((rows[0]['Text'], rows[0]['FromMe']), ('line one\nline two 👋', False))
        self.assertEqual((rows[1]['quoted_msg_id'], rows[1]['FromMe']), (FIRST, True))
        self.assertEqual(owner.requests, [])
        after = {p.name: p.read_bytes() for p in store.iterdir() if p.name != 'LOCK'}
        self.assertEqual({k: after.get(k) for k in before}, before)

    def test_older_messages_restart_after_a_new_one_arrives(self):
        store = self.box.store('mine')
        page = ('messages', 'list', '--chat', ALICE, '--limit', '2')
        first = self.box.read(store, *page)
        older = (*page, '--cursor', first['page']['next_cursor'])
        self.assertEqual([m['MsgID'] for m in self.box.read(store, *older)['messages']], [FIRST])
        add_message(store, '3A5550100001AAAAAA05', 9, 'late')
        status, _, err = self.box.wacli('--read-only', '--json', '--store', store, *older)
        self.assertEqual(status, 1)
        self.assertIn('archive changed since cursor', err)


class NewerStore(Case):
    # The upgrade is only in the WAL. The process that wrote it still runs, then it is killed.
    WRITER = ('import sqlite3, sys\n'
              'db = sqlite3.connect(sys.argv[1], isolation_level=None)\n'
              'db.execute("INSERT INTO schema_migrations VALUES(53,\'synthetic\',1)")\n'
              'print("written", flush=True)\n'
              'sys.stdin.read()\n')

    def refused(self, child):
        status, data, err = finish(child)
        self.assertEqual((status, data), (65, None), err)
        self.assertIn('newer wacli', err)

    def test_nothing_opens_it_with_or_without_a_running_sync(self):
        store = self.box.store('Olá 100%41')
        writer = self.box.popen('/usr/bin/python3', '-I', '-c', self.WRITER, store / 'wacli.db')
        self.addCleanup(writer.communicate)
        self.addCleanup(writer.kill)
        self.assertEqual(writer.stdout.readline(), b'written\n')
        self.assertGreater((store / 'wacli.db-wal').stat().st_size, 0)
        before = {p.name: p.read_bytes() for p in store.iterdir()}

        def check():
            # This one cannot reach a session, so it goes first. A failure here stops the test.
            self.refused(self.box.wacli_start('--json', '--store', store, 'store', 'stats'))
            self.assertIn('newer wacli', self.box.read(store, 'doctor')['store_error'])
            self.refused(self.box.wacli_start('--json', '--events', '--store', store, 'sync', '--follow'))

        with Owner(store) as owner:
            check()
            self.refused(self.send(store, 'SYNTHETIC-BODY'))
        self.assertEqual(owner.requests, [])
        writer.kill()
        writer.wait()
        check()
        self.assertEqual({p.name: p.read_bytes() for p in store.iterdir() if p.name != 'LOCK'}, before)


class Replying(Case):
    def test_a_reply_reaches_only_the_running_sync_once(self):
        store = self.box.store('mine')
        body = 'Olá 👋\n"quoted" \\ SYNTHETIC'
        with Owner(store) as owner:
            status, data, err = finish(self.send(store, body))
        self.assertEqual((status, data['sent'], data['to'], err), (0, True, ALICE, ''))
        self.assertTrue(data['id'].startswith('3EB0'))
        [request] = owner.requests
        self.assertEqual({k: request[k] for k in ('version', 'kind', 'to', 'message', 'reply_to', 'no_preview')},
                         {'version': 1, 'kind': 'text', 'to': ALICE, 'message': body, 'reply_to': FIRST,
                          'no_preview': True})

    def test_refused_and_lost_replies_differ_and_are_never_retried(self):
        store = self.box.store('mine')
        for mode, phrase in (('refuse', 'it was not sent'), ('unsupported', 'unsupported send kind'),
                             ('lost', 'may still have gone through'), ('hang', 'may still have gone through')):
            with self.subTest(mode), Owner(store, mode) as owner:
                status, data, err = finish(self.send(store, 'SYNTHETIC-BODY', '--timeout', '1s'))
                self.assertEqual((status, data), (1, None))
                self.assertIn(phrase, json.loads(err)['error'])
                self.assertNotIn('SYNTHETIC-BODY', err)
                self.assertEqual(len(owner.requests), 1)

    def test_a_sync_without_a_socket_gets_no_reply_and_no_direct_send(self):
        store = self.box.store('mine')
        with Owner(store, deaf=True):
            status, data, err = finish(self.send(store, 'SYNTHETIC-BODY', '--timeout', '1s'))
        self.assertEqual((status, data), (1, None))
        self.assertIn('store is locked', json.loads(err)['error'])

    def test_read_only_refuses_before_reaching_the_sync(self):
        store = self.box.store('mine')
        with Owner(store) as owner:
            status, _, err = finish(self.send(store, 'SYNTHETIC-BODY', '--read-only'))
        self.assertEqual((status, owner.requests), (1, []))
        self.assertIn('read-only mode', err)


class Connection(Case):
    def health(self, store):
        return self.box.wacli('--read-only', '--json', '--store', store, 'sync', 'health')

    def state(self, store):
        report = self.box.read(store, 'doctor')
        return report['authenticated'], report['lock_held'], report['session_revoked'], report['connection_state']

    def test_ready_then_disconnected_keeps_the_archive(self):
        store = self.box.store('mine')
        owner = Owner(store)
        self.addCleanup(owner.crash)
        status, data, _ = self.health(store)
        self.assertEqual((status, data['connection_generation'], data['scope']), (0, 7, 'transport'))
        # Doctor never calls a store connected while another process syncs it.
        self.assertEqual(self.state(store), (True, True, False, 'locked_by_other_process'))
        owner.crash()
        self.assertTrue((store / '.send.sock').is_socket())
        self.assertEqual(self.health(store)[0], 1)
        self.assertEqual(self.state(store), (True, False, False, 'disconnected'))
        self.assertEqual(len(self.box.read(store, 'messages', 'list', '--chat', ALICE)['messages']), 3)

    def test_an_offline_or_unknown_sync_is_not_ready(self):
        store = self.box.store('mine')
        for mode in ('offline', 'stranger', 'lost', 'unsupported', 'deaf'):
            with self.subTest(mode), Owner(store, health=mode, deaf=mode == 'deaf'):
                status, data, _ = self.health(store)
                self.assertEqual((status, data), (1, None))

    def test_revoked_and_never_linked_are_told_apart(self):
        store = self.box.store('mine')
        (store / 'SESSION_REVOKED').write_text('reason=synthetic\n')
        self.assertEqual(self.state(store), (False, False, True, 'logged_out'))
        self.assertEqual(self.box.read(store, 'auth', 'status'), {'authenticated': False})
        self.assertEqual(self.state(self.box.store('new', linked=False)), (False, False, False, 'disconnected'))

    def test_the_longest_socket_path_works(self):
        room = 107 - len(os.fsencode(self.box.home / 'x')) + 1 - len('/.send.sock')
        store = self.box.store('s' * room)
        with Owner(store) as owner:
            self.assertEqual(len(os.fsencode(owner.path)), 107)
            self.assertEqual(self.health(store)[0], 0)
        with self.assertRaises(OSError), socket.socket(socket.AF_UNIX) as probe:
            probe.bind(str(store) + 's/.send.sock')


class WorkerCase(Case):
    @classmethod
    def setUpClass(cls):
        if not WORKER.is_file():
            raise RuntimeError('build/wblood-connector is missing. Build connector/ first.')

    def online(self, store):
        worker = Worker(self, self.box)
        worker.ask('existing', path=str(store))
        worker.wait('online', managed=False)
        return worker

    def open(self, worker, chat=ALICE):
        worker.ask('open', chat=chat)
        return worker.wait('messages', chat=chat)['messages']

    def can_send(self, worker, chat):
        worker.ask('refresh')
        return next(c['can_send'] for c in worker.wait('chats')['chats'] if c['id'] == chat)


class Inspection(WorkerCase):
    def test_only_the_workers_own_session_is_opened(self):
        # A synthetic outsider that a search by path or HOME would pick up.
        worker = Worker(self, self.box)
        outsider = subprocess.Popen(['/usr/bin/python3', '-I', '-c', 'import sys; sys.stdin.read()', worker.app],
                                    env={'HOME': str(worker.root)}, stdin=subprocess.PIPE, start_new_session=True)
        self.addCleanup(outsider.communicate, timeout=10)
        opened, watching = [], [True]
        sys.addaudithook(lambda name, args: watching and name == 'open' and not isinstance(args[0], int)
                         and opened.append(args[0]))
        try:
            running = worker.processes()
        finally:
            watching.clear()
        self.assertEqual(set(running), {worker.child.pid})
        self.assertEqual(opened, [f'/proc/{worker.child.pid}', 'cmdline', 'environ'])


class Helper(WorkerCase):
    """The fake helper, called the way a guard calls it."""

    def start(self, worker, *args):
        child = self.box.popen(worker.app / 'wblood-wacli')
        child.stdin.write(json.dumps([str(a) for a in args]).encode())
        child.stdin.close()
        child.stdin = None
        return child

    def test_both_forms_of_the_store_flag_reach_the_same_store(self):
        store = self.box.store('mine')
        worker = Worker(self, self.box)
        for flag in (('--store', store), (f'--store={store}',)):
            with self.subTest(flag):
                # doctor goes on to the real binary. sync stays in the fake one.
                status, data, err = finish(self.start(worker, *flag, '--json', '--read-only', 'doctor'))
                self.assertEqual((status, data['store_dir'], data['authenticated']), (0, str(store), True), err)
                child = self.start(worker, *flag, '--json', '--events', 'sync', '--follow')
                try:
                    until(lambda: lock_held(store) and (store / '.send.sock').exists(), 'sync took no lock')
                finally:
                    child.terminate()
                    self.assertEqual(finish(child)[0], 0)
                self.assertFalse(lock_held(store))
        self.assertEqual(worker.log('calls.log'), ['doctor read-only', 'sync'] * 2)

    def test_a_missing_or_doubtful_store_is_refused(self):
        store = self.box.store('mine')
        worker = Worker(self, self.box)
        for flags in ((), ('--store',), ('--store=',), ('--store=mine',), ('--store', store, f'--store={store}')):
            with self.subTest(flags):
                status, data, err = finish(self.start(worker, '--read-only', 'doctor', *flags))
                self.assertEqual((status, data), (1, None))
                self.assertIn('exactly one absolute --store', err)
        self.assertEqual(worker.log('calls.log'), [])


class Pairing(WorkerCase):
    def test_a_new_phone_links_opens_a_chat_replies_and_resumes(self):
        codes = [f'SYNTHETIC-CODE-{i}-{os.urandom(4).hex()}' for i in range(2)]
        worker = Worker(self, self.box, codes=codes, linked=str(self.box.store('phone')))
        worker.ask('available')
        worker.wait('available', last=False)
        worker.ask('pair')
        worker.wait('online', managed=True)
        self.assertEqual([e['qr'] for e in worker.seen if e['event'] == 'qr'], codes)
        self.assertEqual(worker.names()[:3], ['available', 'qr', 'offline'])
        self.assertEqual([m['id'] for m in self.open(worker)], [FIRST, REPLY, LAST])
        body = 'SYNTHETIC-SECRET-' + os.urandom(4).hex()
        worker.ask('send', chat=ALICE, body=body, seq=1, reply=LAST)
        self.assertTrue(worker.wait('sent', chat=ALICE, seq=1)['id'].startswith('3EB0'))
        for text in (*codes, body):
            self.assertEqual(self.box.files_with(text), [])

        worker.close()
        [request] = json.loads((worker.app / 'requests.json').read_text())
        self.assertEqual((request['to'], request['message'], request['reply_to']), (ALICE, body, LAST))
        worker.start()
        worker.gen = 0
        worker.ask('available')
        worker.wait('available', last=True)
        worker.ask('resume')
        worker.wait('online', managed=True)
        worker.ask('disconnect')
        worker.wait('closed')
        worker.ask('available')
        worker.wait('available', last=False)
        self.assertEqual(worker.log('calls.log').count('auth'), 1)

    def test_an_unscanned_code_expires_and_leaves_no_store(self):
        worker = Worker(self, self.box, codes=['SYNTHETIC-CODE'], scanned=False)
        worker.ask('pair')
        worker.wait('error', code='expired')
        self.assertEqual(worker.names(), ['qr', 'error'])
        self.assertEqual([p.name for p in worker.root.iterdir()], ['.home'])


class ExistingStore(WorkerCase):
    def test_the_chosen_store_opens_and_replies_through_its_own_sync(self):
        default, mine = self.box.store('.wacli'), self.box.store('mine')
        body = 'Olá 👋\n"quoted" \\ SYNTHETIC'
        with Owner(default) as other, Owner(mine) as owner:
            worker = self.online(mine)
            if not any(e['event'] == 'chats' for e in worker.seen):
                worker.wait('chats')
            chats = next(e['chats'] for e in reversed(worker.seen) if e['event'] == 'chats')
            self.assertEqual([(c['id'], c['title'], c['group'], c['can_send']) for c in chats],
                             [(GROUP, 'Synthetic Group', True, True), (ALICE, 'Synthetic Alice', False, True)])
            messages = self.open(worker)
            self.assertEqual([(m['id'], m['mine'], m['kind']) for m in messages],
                             [(FIRST, False, 'text'), (REPLY, True, 'text'), (LAST, False, 'text')])
            self.assertEqual((messages[0]['body'], messages[1]['quote']), ('first in mine', 'first in mine'))
            self.assertEqual([m['id'] for m in self.open(worker, GROUP)], [IN_GROUP])
            self.open(worker)
            for _ in range(2):  # The same seq must not send twice.
                worker.ask('send', chat=ALICE, body=body, seq=1, reply=FIRST)
            worker.wait('sent', chat=ALICE, seq=1)
            worker.ask('send', chat=ALICE, body='second', seq=2)
            worker.wait('sent', chat=ALICE, seq=2)
            worker.ask('disconnect')
            worker.wait('closed')
            worker.close()
        self.assertEqual([(r['to'], r['message'], r.get('reply_to')) for r in owner.sends],
                         [(ALICE, body, FIRST), (ALICE, 'second', None)])
        self.assertEqual(other.requests, [])
        self.assertFalse({'auth', 'auth logout', 'sync'} & set(worker.log('calls.log')))
        self.assertTrue((mine / 'session.db').exists())

    def test_a_group_is_read_only_unless_it_is_known_as_joined(self):
        for name, change in (('left', 'UPDATE groups SET left_at=1767225700, updated_at=1767225700'),
                             ('unknown', 'DELETE FROM groups'), ('parent', 'UPDATE groups SET is_parent=1')):
            with self.subTest(name):
                store = self.box.store(name)
                alter(store, change)
                with Owner(store) as owner:
                    worker = self.online(store)
                    self.assertFalse(self.can_send(worker, GROUP))
                    self.assertTrue(self.can_send(worker, ALICE))
                    self.assertEqual([m['id'] for m in self.open(worker, GROUP)], [IN_GROUP])
                    worker.ask('send', chat=GROUP, body='SYNTHETIC', seq=1)
                    worker.wait('error', code='send_failed', chat=GROUP, seq=1)
                    worker.close()
                self.assertEqual(owner.sends, [])

    def test_leaving_the_last_group_stops_replies_to_it(self):
        store = self.box.store('mine')
        with Owner(store) as owner:
            worker = self.online(store)
            self.assertTrue(self.can_send(worker, GROUP))
            self.open(worker, GROUP)
            worker.ask('send', chat=GROUP, body='SYNTHETIC member', seq=1)
            worker.wait('sent', chat=GROUP, seq=1)
            alter(store, 'UPDATE groups SET left_at=1767225700, updated_at=1767225700')
            self.assertEqual(self.box.read(store, 'groups', 'list') or [], [])
            until(lambda: not self.can_send(worker, GROUP), 'the group stayed writable')
            worker.ask('send', chat=GROUP, body='SYNTHETIC left', seq=2)
            worker.wait('error', code='send_failed', chat=GROUP, seq=2)
            self.assertEqual([m['id'] for m in self.open(worker, GROUP)], [IN_GROUP])
            worker.close()
        self.assertEqual([(r['to'], r['message']) for r in owner.sends], [(GROUP, 'SYNTHETIC member')])

    def test_a_new_message_reaches_the_open_chat(self):
        store = self.box.store('mine')
        with Owner(store):
            worker = self.online(store)
            self.open(worker)
            add_message(store, '3A5550100001AAAAAA05', 9, 'late')
            self.assertEqual(worker.wait('messages', chat=ALICE)['messages'][-1]['body'], 'late')
            worker.close()

    def test_every_chat_of_a_large_account_is_listed_and_the_oldest_opens(self):
        store = self.box.store('mine')
        long = 'long name ' * 9
        with contextlib.closing(sqlite3.connect(store / 'wacli.db')) as db, db:
            db.executemany('INSERT INTO chats(jid,kind,name,last_message_ts,archived,pinned) VALUES(?,?,?,?,?,?)', [
                *((f'1555{200000 + i:07}@s.whatsapp.net', 'dm', f'Synthetic {i} {long}', START + 10 + i, 0, 0)
                  for i in range(5000)),
                ('15550199998@s.whatsapp.net', 'dm', 'Synthetic Pinned', START, 0, 1),
                ('15550199999@s.whatsapp.net', 'dm', 'Synthetic Archived', START + 9999, 1, 0)])
        with Owner(store):
            worker = Worker(self, self.box)
            worker.ask('existing', path=str(store))
            chats, more = [], True
            while more:
                part = worker.wait('chats')
                self.assertEqual(part.get('part', 0), sum(e['event'] == 'chats' for e in worker.seen) - 1)
                self.assertNotIn('truncated', part)
                chats += part['chats']
                more = part.get('more', False)
            self.assertGreater(part['part'], 0)
            self.assertEqual((len(chats), len({c['id'] for c in chats})), (5003, 5003))
            self.assertEqual([c['title'] for c in (chats[0], *chats[-2:])],
                             ['Synthetic Pinned', 'Synthetic Group', 'Synthetic Alice'])
            self.assertEqual([c['ts'] for c in chats[1:]], sorted((c['ts'] for c in chats[1:]), reverse=True))
            self.assertNotIn('Synthetic Archived', {c['title'] for c in chats})
            self.assertEqual([m['id'] for m in self.open(worker)], [FIRST, REPLY, LAST])
            worker.close()

    def test_unusable_folders_are_refused_and_left_alone(self):
        good, new = self.box.store('good'), self.box.store('new', linked=False)
        link = self.box.home / 'link'
        link.symlink_to(good)
        shared = self.box.store('shared')
        shared.chmod(0o755)
        worker = Worker(self, self.box)
        for path in ('good', str(link), str(new), str(shared), str(self.box.home / 'gone')):
            with self.subTest(path):
                worker.ask('existing', path=path)
                worker.wait('error', code='invalid')
        self.assertFalse((self.box.home / 'gone').exists())
        self.assertEqual([p.name for p in new.iterdir()], ['wacli.db'])
        self.assertEqual(shared.stat().st_mode & 0o777, 0o755)
        self.assertNotIn('sync', worker.log('calls.log'))


    def test_a_store_from_a_newer_wacli_is_invalid_and_never_synced(self):
        store = self.box.store('mine')
        worker = Worker(self, self.box)
        with Owner(store) as owner:
            worker.ask('existing', path=str(store))
            worker.wait('online', managed=False)
            upgrade(store)
            before = {p.name: p.read_bytes() for p in store.iterdir() if p.is_file() and p.name != 'LOCK'}
            worker.ask('reconnect')
            worker.wait('error', code='invalid')
        for op, fields in (('existing', {'path': str(store)}), ('resume', {})):
            calls = len(worker.log('calls.log'))
            worker.ask(op, **fields)
            worker.wait('error', code='invalid')
            self.assertEqual(worker.log('calls.log')[calls:], ['doctor read-only'])
        self.assertNotIn('sync', worker.log('calls.log'))
        self.assertEqual(owner.sends, [])
        self.assertEqual({p.name: p.read_bytes() for p in store.iterdir() if p.name != 'LOCK'}, before)


class Startup(WorkerCase):
    def test_a_started_worker_runs_and_creates_nothing_until_asked(self):
        worker = Worker(self, self.box)
        worker.ask('available')
        worker.wait('available', last=False)
        self.assertEqual(set(worker.processes()), {worker.child.pid})
        self.assertEqual(worker.log('calls.log'), [])
        self.assertFalse(worker.root.exists())

    def test_a_removed_device_ends_the_connection_and_stays_ended_after_a_restart(self):
        store = self.box.store('mine')
        with Owner(store) as owner:
            worker = self.online(store)
            before = (store / 'session.db').read_bytes()
            (store / 'SESSION_REVOKED').write_text('reason=synthetic\n')
            (store / 'SESSION_REVOKED').chmod(0o600)
            worker.wait('error', code='revoked')
            worker.ask('reconnect')
            worker.wait('error', code='revoked')
            worker.close()
            worker.start()
            for op, fields in (('resume', {}), ('existing', {'path': str(store)})):
                with self.subTest(op):
                    worker.ask(op, **fields)
                    worker.wait('error', code='revoked')
                    self.assertFalse(any(e['event'] == 'online' and e['gen'] == worker.gen for e in worker.seen))
            worker.close()
            self.assertTrue(lock_held(store))
        self.assertEqual(owner.sends, [])
        self.assertEqual((store / 'session.db').read_bytes(), before)
        self.assertTrue((store / 'SESSION_REVOKED').exists())
        self.assertFalse({'auth', 'auth logout', 'sync'} & set(worker.log('calls.log')))


class Reconnecting(WorkerCase):
    def reopened(self, worker):
        """Wait until this connection is online and shows the chat again. The two can come in either order."""
        def seen(name):
            return any(e['event'] == name and e['gen'] == worker.gen for e in worker.seen)
        for name in ('online', 'messages'):
            if not seen(name):
                worker.wait(name)

    def again(self, worker, gen, seq, body):
        """Repeat an old request as it was. The worker must ignore it."""
        worker.ask('send', chat=ALICE, body=body, seq=seq, gen=gen)

    def test_reconnect_after_offline_keeps_the_chat_and_replays_nothing(self):
        store = self.box.store('mine')
        with Owner(store, send='lost') as owner:
            worker = self.online(store)
            self.open(worker)
            first = worker.gen
            worker.ask('send', chat=ALICE, body='SYNTHETIC lost', seq=1)
            worker.wait('error', code='uncertain', seq=1)

            owner.send, owner.health = 'ok', 'offline'
            worker.ask('reconnect')
            worker.wait('offline', managed=False)
            offline = worker.gen
            worker.ask('send', chat=ALICE, body='SYNTHETIC offline', seq=2)
            worker.wait('error', code='offline', seq=2)

            owner.health = 'ok'
            worker.ask('reconnect')
            self.reopened(worker)
            self.again(worker, first, 1, 'SYNTHETIC lost')
            self.again(worker, offline, 2, 'SYNTHETIC offline')
            worker.ask('send', chat=ALICE, body='SYNTHETIC new', seq=3)
            worker.wait('sent', chat=ALICE, seq=3)
            worker.close()
        self.assertEqual([r['message'] for r in owner.sends], ['SYNTHETIC lost', 'SYNTHETIC new'])
        self.assertFalse({'auth', 'auth logout', 'sync'} & set(worker.log('calls.log')))

    def test_a_sync_started_after_a_crash_gets_no_old_reply(self):
        store = self.box.store('mine')
        with Owner(store, send='lost') as owner:
            worker = self.online(store)
            self.open(worker)
            worker.ask('send', chat=ALICE, body='SYNTHETIC lost', seq=1)
            worker.wait('error', code='uncertain', seq=1)
            owner.crash()
            worker.ask('reconnect')
            self.reopened(worker)
            self.again(worker, worker.gen - 1, 1, 'SYNTHETIC lost')
            worker.ask('send', chat=ALICE, body='SYNTHETIC new', seq=2)
            worker.wait('sent', chat=ALICE, seq=2)
            worker.close()
        self.assertEqual([r['message'] for r in owner.sends], ['SYNTHETIC lost'])
        self.assertEqual([r['message'] for r in json.loads((worker.app / 'requests.json').read_text())],
                         ['SYNTHETIC new'])
        self.assertEqual(worker.log('calls.log').count('sync'), 1)

    def test_detaching_leaves_every_sync_running_and_replays_nothing(self):
        mine, second = self.box.store('mine'), self.box.store('second')
        with Owner(mine, send='hang') as owner, Owner(second) as other:
            worker = self.online(mine)
            self.open(worker)
            worker.ask('logout')
            worker.wait('error', code='logout_failed')
            first = worker.gen
            worker.ask('send', chat=ALICE, body='SYNTHETIC started', seq=1)
            self.assertTrue(owner.received.wait(10))
            worker.ask('send', chat=ALICE, body='SYNTHETIC waiting', seq=2)
            worker.ask('disconnect')
            worker.wait('error', code='uncertain', seq=1)
            worker.wait('error', code='send_failed', seq=2)
            worker.wait('closed')
            until(lambda: not worker.helpers(), 'a helper outlived the connection')
            self.assertEqual(other.requests, [])
            for store in (mine, second):
                self.assertTrue(lock_held(store))
                self.assertTrue((store / 'session.db').exists())
                self.assertEqual(self.box.wacli('--read-only', '--json', '--store', store, 'sync', 'health')[0], 0)

            owner.send = 'ok'
            worker.ask('existing', path=str(mine))
            worker.wait('online', managed=False)
            self.open(worker)
            self.again(worker, first, 1, 'SYNTHETIC started')
            self.again(worker, first, 2, 'SYNTHETIC waiting')
            worker.ask('send', chat=ALICE, body='SYNTHETIC new', seq=3)
            worker.wait('sent', chat=ALICE, seq=3)
            worker.close()
            self.assertTrue(lock_held(mine) and lock_held(second))
        self.assertEqual([r['message'] for r in owner.sends], ['SYNTHETIC started', 'SYNTHETIC new'])
        self.assertEqual(other.sends, [])
        self.assertFalse({'auth', 'auth logout', 'sync'} & set(worker.log('calls.log')))


class Sending(WorkerCase):
    def test_a_refused_reply_can_be_retried_and_a_lost_one_is_uncertain(self):
        store = self.box.store('mine')
        with Owner(store) as owner:
            worker = self.online(store)
            self.open(worker)
            for seq, (mode, code) in enumerate((('refuse', 'send_failed'), ('unsupported', 'send_failed'),
                                                ('lost', 'uncertain')), 1):
                with self.subTest(mode):
                    owner.send = mode
                    worker.ask('send', chat=ALICE, body=f'SYNTHETIC {mode}', seq=seq, reply=FIRST)
                    worker.wait('error', code=code, chat=ALICE, seq=seq)
            worker.close()
        self.assertEqual([r['message'] for r in owner.sends],
                         ['SYNTHETIC refuse', 'SYNTHETIC unsupported', 'SYNTHETIC lost'])

    def test_a_waiting_reply_is_not_sent_to_a_group_left_meanwhile(self):
        left = 'UPDATE groups SET left_at=1767225700, updated_at=1767225700'
        joined = 'UPDATE groups SET updated_at=1767225700'
        # Without a refresh, only the archive can tell the worker in time.
        for name, change, listed, moved in (('left', left, False, False), ('left, other chat open', left, False, True),
                                            ('left, in the list too', left, True, False),
                                            ('joined', joined, False, False),
                                            ('joined, other chat open', joined, False, True)):
            with self.subTest(name):
                store, release = self.box.store(name), threading.Event()

                class Slow(Owner):
                    def reply(self, request, probe):
                        if not probe:
                            release.wait(15)
                        return super().reply(request, probe)

                with Slow(store) as owner:
                    self.addCleanup(release.set)
                    worker = self.online(store)
                    self.open(worker)
                    worker.ask('send', chat=ALICE, body='SYNTHETIC first', seq=1)
                    self.assertTrue(owner.received.wait(10))
                    self.open(worker, GROUP)
                    worker.ask('send', chat=GROUP, body='SYNTHETIC waiting', seq=2)
                    worker.ask('available')  # Its answer shows that the reply is in the queue.
                    worker.wait('available')
                    if moved:
                        self.open(worker)
                    alter(store, change)
                    if listed:
                        until(lambda: not self.can_send(worker, GROUP), 'the list did not follow')
                    release.set()
                    worker.wait('sent', chat=ALICE, seq=1)
                    if change == joined:
                        worker.wait('sent', chat=GROUP, seq=2)
                    else:
                        worker.wait('error', code='send_failed', chat=GROUP, seq=2)
                    worker.close()
                self.assertEqual([r['to'] for r in owner.sends], [ALICE, GROUP][:1 + (change == joined)])

    def test_a_waiting_reply_is_hidden_from_other_processes_and_disk(self):
        store = self.box.store('mine')
        body = 'SYNTHETIC-SECRET-' + os.urandom(4).hex()
        with Owner(store, send='hang') as owner:
            worker = self.online(store)
            self.open(worker)
            worker.ask('send', chat=ALICE, body=body, seq=1)
            self.assertTrue(owner.received.wait(10))
            running = worker.processes()
            self.assertIn(worker.child.pid, running)
            for private in (body, ALICE):
                self.assertNotIn(private.encode(), repr(running).encode())
            self.assertEqual(self.box.files_with(body), [])
            worker.close()
        self.assertEqual(len(owner.sends), 1)

    def test_an_offline_sync_gets_no_reply(self):
        store = self.box.store('mine')
        with Owner(store, health='offline') as owner:
            worker = Worker(self, self.box)
            worker.ask('existing', path=str(store))
            worker.wait('offline', managed=False)
            self.open(worker)
            worker.ask('send', chat=ALICE, body='SYNTHETIC', seq=1)
            worker.wait('error', code='offline', seq=1)
            worker.close()
        self.assertEqual(owner.sends, [])

    def test_a_removed_device_gets_no_reply(self):
        # Upstream hands a send to a running sync without looking at this marker.
        store = self.box.store('mine')
        with Owner(store) as owner:
            worker = self.online(store)
            self.open(worker)
            (store / 'SESSION_REVOKED').write_text('reason=synthetic\n')
            (store / 'SESSION_REVOKED').chmod(0o600)
            worker.ask('send', chat=ALICE, body='SYNTHETIC', seq=1)
            event = worker.wait('error')
            self.assertIn(event['code'], ('revoked', 'offline', 'send_failed'))
            worker.close()
        self.assertEqual(owner.sends, [])

    def test_a_reply_for_another_connection_is_not_sent(self):
        store = self.box.store('mine')
        with Owner(store) as owner:
            worker = self.online(store)
            self.open(worker)
            worker.ask('send', chat=ALICE, body='SYNTHETIC', seq=1, gen=worker.gen + 1)
            worker.wait('error', code='send_failed', seq=1, gen=worker.gen + 1)
            worker.ask('send', chat=GROUP, body='SYNTHETIC', seq=2)
            self.assertEqual(worker.wait('error', seq=2)['code'], 'send_failed')
            worker.close()
        self.assertEqual(owner.sends, [])


class LeftoverLog(WorkerCase):
    """SQLite can leave an empty log without an index when a reader comes just after the last user left."""

    def leave(self, store, names):
        for name in names:
            with contextlib.closing(sqlite3.connect(store / name)) as db:
                db.execute('PRAGMA journal_mode=WAL')
            (store / f'{name}-wal').touch(mode=0o600)
            self.assertFalse((store / f'{name}-shm').exists())

    def check(self, name, account):
        for names in (('wacli.db',), ('session.db',), ('wacli.db', 'session.db')):
            with self.subTest(name, names=names):
                account(Box(self), names)

    def test_an_account_linked_here_resumes_and_unlinks(self):
        def account(box, names):
            worker = Worker(self, box, codes=['SYNTHETIC-CODE'], linked=str(box.store('phone')))
            worker.ask('pair')
            worker.wait('online', managed=True)
            [store] = [p for p in worker.root.iterdir() if (p / 'wacli.db').exists()]
            for op, event in (('resume', 'online'), ('reconnect', 'online'), ('logout', 'closed')):
                worker.ask('cancel')
                worker.wait('closed')
                self.leave(store, names)
                worker.ask(op)
                worker.wait(event)
            self.assertEqual(worker.log('calls.log').count('auth logout'), 1)
            worker.close()
        self.check('linked here', account)

    def test_an_existing_account_reconnects_after_its_own_sync_stops(self):
        def account(box, names):
            store = box.store('mine')
            worker = Worker(self, box)
            with Owner(store):
                worker.ask('existing', path=str(store))
                worker.wait('online', managed=False)
            self.leave(store, names)
            worker.ask('reconnect')
            worker.wait('online', managed=False)
            worker.ask('open', chat=ALICE)
            self.assertEqual([m['id'] for m in worker.wait('messages', chat=ALICE)['messages']], [FIRST, REPLY, LAST])
            worker.close()
            self.assertEqual(worker.log('calls.log').count('sync'), 1)
        self.check('existing', account)


if __name__ == '__main__':
    unittest.main()
