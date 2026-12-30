"""Add-ons end to end: the real wblood launcher, host, CLI and engine on a temporary archive."""
import contextlib
import json
import os
from pathlib import Path
import re
import shutil
import signal
import sqlite3
import subprocess
import sys
import time
import unittest

from harness import BUILD, ROOT, isolated, wait_until

EXAMPLES = ROOT / 'examples/plugins'
ONCE_READY = sys.platform != 'darwin' or (BUILD / 'WhatsBlood.app/Contents/Helpers/wblood').exists()
EVERYTHING = ['status', 'chats', 'messages', 'search', 'pins', 'stars', 'media', 'changes', 'voice', 'propose']
# Reports how each call went, so one add-on can try many things.
TRY = '''
from wblood_plugin import CallError
import json
def attempt(run, method, **params):
    try:
        return run.call(method, **params)
    except CallError as e:
        return e.error
'''


class Case(unittest.TestCase):
    launch = True

    def setUp(self):
        context = isolated(launch=self.launch)
        self.app = context.__enter__()
        self.addCleanup(context.__exit__, None, None, None)

    def start(self, *args, **options):
        return subprocess.Popen([ROOT / 'wblood', *map(str, args)], env=options.pop('env', self.app.env),
                                cwd=options.pop('cwd', self.app.home), stdout=subprocess.PIPE,
                                stderr=subprocess.PIPE, text=True, **options)

    def wblood(self, *args, code=0, **options):
        p = self.start(*args, **options)
        out, err = p.communicate(timeout=60)
        self.assertEqual(p.returncode, code, (args, out[:400], err[:800]))
        self.assertEqual(err if code == 0 else out, '')
        text = err if code else out
        self.assertEqual(text.count('\n'), 1)
        found = json.loads(text)
        self.assertEqual(found['ok'], code == 0)
        return found

    def plugin(self, *args, **options):
        return self.wblood('plugin', *args, **options)

    def write(self, code='', name='probe', permissions=(), helper=True, **manifest):
        """A one-command add-on. `code` is the body of the command, or the whole file without helper."""
        folder = self.app.home / 'made' / name
        folder.mkdir(parents=True, exist_ok=True)
        data = dict(api=1, id=name, name='Probe', version='1', description='A test.', runtime='python3',
                    entry='main.py', commands=dict(go=dict(description='Go.', permissions=list(permissions))))
        data.update(manifest)
        (folder / 'plugin.json').write_text(json.dumps({k: v for k, v in data.items() if v is not None}))
        if helper:
            code = ('from wblood_plugin import Plugin, PluginError\n' + TRY + 'plugin = Plugin()\n'
                    "@plugin.command('go')\ndef go(run):\n"
                    + ''.join('    %s\n' % line for line in code.strip().splitlines()) + 'plugin.main()\n')
        (folder / 'main.py').write_text(code)
        return folder

    def go(self, code, permissions=(), scope=('--all-chats',), args=(), expected=0, options=(), **manifest):
        folder = self.write(code, permissions=permissions, **manifest)
        allow = ['--allow', ','.join(permissions)] if permissions else []
        return self.plugin('run', folder, 'go', *allow, *scope, *options, '--', *args, code=expected)

    def assert_gone(self, pid):
        def gone():
            try:
                os.kill(pid, 0)
            except ProcessLookupError:
                return True
        wait_until(gone, fail='a child process outlived the run')


class Discovery(Case):
    launch = False

    def test_only_run_executes_anything(self):
        marker = self.app.home / 'ran'
        folder = self.write('open(%r, "w").close()\nreturn {}' % str(marker))
        self.assertEqual(self.plugin('list')['plugins'], [])
        self.assertFalse((self.app.home / 'appdata').exists())
        checked = self.plugin('check', folder)['plugin']
        self.assertEqual(checked['commands'], {'go': dict(description='Go.', usage='', permissions=[])})
        # A folder with that name in the current directory is not enough to run it.
        self.assertEqual(self.plugin('run', 'probe', 'go', cwd=folder.parent, code=2)['error'], 'not_found')
        self.assertEqual(self.plugin('add', 'probe', cwd=folder.parent)['plugin'], checked)
        self.assertEqual(self.plugin('add', folder)['plugin'], checked)
        self.assertEqual(self.plugin('list')['plugins'], [checked])
        self.assertEqual((self.app.home / 'appdata').stat().st_mode & 0o777, 0o700)
        self.assertEqual((self.app.home / 'appdata/plugins.json').stat().st_mode & 0o777, 0o600)
        self.assertFalse(marker.exists())
        self.assertEqual(self.plugin('run', 'probe', 'go')['data'], {})
        self.assertTrue(marker.exists())
        self.assertEqual(self.plugin('remove', 'probe')['removed'], 'probe')
        self.assertEqual(self.plugin('remove', 'probe', code=2)['error'], 'not_found')
        self.assertTrue((folder / 'main.py').exists())

    def test_a_broken_or_replaced_add_on_does_not_hide_the_others(self):
        good, bad = self.write(name='good'), self.write(name='bad')
        self.plugin('add', good)
        self.plugin('add', bad)
        (bad / 'plugin.json').write_text('{')
        found = {p['id']: p for p in self.plugin('list')['plugins']}
        self.assertEqual(found['bad']['problem']['error'], 'bad_manifest')
        self.assertNotIn('problem', found['good'])
        shutil.copy(good / 'plugin.json', bad / 'plugin.json')
        self.assertEqual(self.plugin('run', 'bad', 'go', code=2)['error'], 'id_changed')
        self.assertEqual(self.plugin('add', bad, code=2)['error'], 'id_taken')
        shutil.rmtree(bad)
        self.assertEqual(self.plugin('run', 'bad', 'go', code=2)['error'], 'not_found')
        self.plugin('remove', 'bad')

    def test_concurrent_adds_and_a_foreign_registry(self):
        jobs = [self.start('plugin', 'add', self.write(name='p%d' % i)) for i in range(8)]
        for job in jobs:
            job.communicate(timeout=20)
            self.assertEqual(job.returncode, 0)
        self.assertEqual(len(self.plugin('list')['plugins']), 8)
        saved = self.app.home / 'appdata/plugins.json'
        saved.write_text('{"mine": 1}')
        for command in (['list'], ['add', self.write()], ['remove', 'p1']):
            self.assertEqual(self.plugin(*command, code=2)['error'], 'bad_registry')
        self.assertEqual(saved.read_text(), '{"mine": 1}')

    def test_bad_registry_paths_leave_other_files_alone(self):
        data = Path(self.app.env['WBLOOD_DATA_HOME'])
        other = self.app.home / 'elsewhere'
        other.mkdir(mode=0o700)
        data.symlink_to(other, target_is_directory=True)
        addon = self.write()
        self.assertEqual(self.plugin('add', addon, code=2)['error'], 'bad_data_home')
        self.assertEqual(list(other.iterdir()), [])
        data.unlink()
        data.mkdir(mode=0o700)
        saved = data / 'plugins.json'
        saved.mkdir()
        for command in (['list'], ['add', addon], ['remove', 'probe']):
            self.assertEqual(self.plugin(*command, code=2)['error'], 'bad_registry')
        self.assertTrue(saved.is_dir())

    def test_registry_cannot_grow_past_its_read_limit(self):
        data = Path(self.app.env['WBLOOD_DATA_HOME'])
        data.mkdir(mode=0o700)
        saved = data / 'plugins.json'
        # Leave 24 bytes free in the format written by the host.
        plugins = {'p%d' % i: '/' + 'x' * 990 for i in range(1041)}
        plugins['last'] = '/' + 'x' * 280
        original = json.dumps(dict(version=1, plugins=plugins), indent=2).encode()
        self.assertLess(len(original), 1 << 20)
        saved.write_bytes(original)
        self.assertEqual(self.plugin('add', self.write(), code=2)['error'], 'bad_registry')
        self.assertEqual(saved.read_bytes(), original)

    def test_manifest_rules(self):
        go = dict(description='Go.', permissions=[])
        outside = self.app.home / 'outside.py'
        outside.write_text('')
        cases = [
            ('unsupported_api', dict(api=2)), ('unsupported_api', dict(api=True)), ('unsupported_api', dict(api=None)),
            ('bad_manifest', dict(id='Probe')), ('bad_manifest', dict(id='../x')), ('bad_manifest', dict(id='a' * 41)),
            ('bad_manifest', dict(name='')), ('bad_manifest', dict(name='two\nlines')), ('bad_manifest', dict(name='\x1b[2J')),
            ('bad_manifest', dict(version=1)), ('bad_manifest', dict(extra=1)), ('bad_manifest', dict(commands={})),
            ('bad_manifest', dict(commands={'--x': go})), ('bad_manifest', dict(commands={'go': dict(go, more=1)})),
            ('bad_manifest', dict(commands={'go': dict(go, permissions=['send'])})),
            ('bad_manifest', dict(commands={'go': dict(go, permissions=['chats', 'chats'])})),
            ('bad_manifest', dict(entry='gone.py')), ('bad_manifest', dict(entry='../probe/main.py')),
            ('bad_manifest', dict(entry=str(outside))), ('bad_manifest', dict(entry='link.py')),
            ('bad_manifest', dict(entry='pipe')), ('bad_manifest', dict(entry='.')),
            ('bad_manifest', dict(runtime=None)), ('bad_manifest', dict(runtime='/bin/sh')),
            ('bad_manifest', dict(runtime='python3 -c')), ('runtime_missing', dict(runtime='no-such-runtime')),
        ]
        folder = self.write()
        (folder / 'link.py').symlink_to(outside)
        os.mkfifo(folder / 'pipe')
        for error, change in cases:
            with self.subTest(change=change):
                if 'id' in change or 'name' in change:
                    data = json.loads((self.write() / 'plugin.json').read_text())
                    (folder / 'plugin.json').write_text(json.dumps(dict(data, **change)))
                else:
                    self.write(**change)
                self.assertEqual(self.plugin('check', folder, code=2)['error'], error)
        for raw in (b'{"api":1,"api":1}', b'[]', b'[' * 60000, b'\xff', b' ' * 70000, b'{"api":NaN}', b'{"x":"\\ud800"}'):
            with self.subTest(raw=raw[:20]):
                (folder / 'plugin.json').write_bytes(raw)
                self.assertEqual(self.plugin('check', folder, code=2)['error'], 'bad_manifest')
        self.write()
        (folder / 'main.py').chmod(0o666)
        self.assertEqual(self.plugin('run', folder, 'go', code=2)['error'], 'bad_manifest')

    def test_a_path_that_cannot_be_followed_is_refused(self):
        loop = self.app.home / 'loop'
        loop.symlink_to(loop)
        self.assertEqual(self.plugin('new', loop / 'x', code=2)['error'], 'cannot_write')
        self.assertEqual(self.plugin('check', loop, code=2)['error'], 'not_found')

    @unittest.skipIf(sys.platform == 'darwin', 'Mac folder names are always UTF-8')
    def test_a_folder_path_that_is_not_utf8_is_refused(self):
        outer = self.app.home / os.fsdecode(b'caf\xe9')
        folder = outer / 'probe'
        shutil.copytree(self.write('return {}'), folder)
        for command in (['check', folder], ['add', folder], ['new', outer / 'made']):
            with self.subTest(command=command[0]):
                self.assertEqual(self.plugin(*command, code=2)['error'], 'bad_args')
        self.assertEqual(self.plugin('new', './made', cwd=outer, code=2)['error'], 'bad_args')
        self.assertEqual([p.name for p in outer.iterdir()], ['probe'])
        self.assertEqual(self.plugin('run', folder, 'go')['data'], {})
        self.assertEqual(self.plugin('list')['plugins'], [])

    @unittest.skipIf(sys.platform == 'darwin', 'Mac file names are always UTF-8')
    def test_an_entry_link_with_a_non_utf8_target_does_not_break_the_list(self):
        folder = self.write('return {}')
        self.plugin('add', folder)
        other = self.plugin('add', self.write(name='second'))['plugin']
        entry = folder / 'main.py'
        target = entry.rename(folder / os.fsdecode(b'caf\xe9.py'))
        entry.symlink_to(target.name)

        for command in ('check', 'add'):
            self.assertEqual(self.plugin(command, folder, code=2)['error'], 'bad_args')
        broken, healthy = self.plugin('list')['plugins']
        self.assertEqual((broken['id'], broken['problem']['error']), ('probe', 'bad_args'))
        self.assertEqual(healthy, other)

    def test_an_explicit_id_must_be_valid_before_creating_a_folder(self):
        destination = self.app.home / 'valid-name'
        for value in ('', 'a' * 41, 'two--parts'):
            with self.subTest(value=value):
                self.assertEqual(self.plugin('new', destination, '--id', value, code=2)['error'], 'bad_args')
                self.assertFalse(destination.exists())
        self.assertEqual(self.plugin('new', destination, '--id', 'a' * 40)['plugin']['id'], 'a' * 40)

    def test_help_arguments_and_a_missing_sdk(self):
        shown = subprocess.run([ROOT / 'wblood', 'plugin', '--help'], env=self.app.env, capture_output=True, text=True)
        self.assertEqual((shown.returncode, shown.stderr), (0, ''))
        self.assertIn('Only run starts', ' '.join(shown.stdout.split()))
        for args in ([], ['jump'], ['run', './x'], ['list', '--', 'x'], ['run', './x', 'go', '--chat', '0'],
                     ['run', './x', 'go', '--chat', '1', '--all-chats'], ['run', './x', 'go', '--timeout', '0']):
            with self.subTest(args=args):
                self.assertEqual(self.plugin(*args, code=2)['error'], 'bad_args')
        alone = self.app.home / 'kit'
        alone.mkdir()
        shutil.copy(ROOT / 'wblood', alone)
        p = subprocess.run([alone / 'wblood', '--once', 'plugin', 'list'], env=self.app.env, capture_output=True, text=True)
        self.assertEqual((p.returncode, json.loads(p.stderr)['error']), (3, 'sdk_missing'))

    def test_failures_when_no_engine_runs(self):
        folder = self.write("return run.call('status')", permissions=['status'])
        found = self.plugin('run', folder, 'go', '--allow', 'status', code=3)
        self.assertEqual(found['error'], 'engine_unavailable')


class Reading(Case):
    def test_questions_after_links_keep_their_punctuation(self):
        question = 'Can you review https://example.com/file?'
        query = 'Search https://example.com/find?q=one.'
        for body in (question, query):
            self.assertTrue(self.app.req('incoming', chat=1, sender='Rui', body=body)['ok'])
        found = self.plugin('run', EXAMPLES / 'catch-up', 'brief', '--allow', 'messages', '--chat', 1, '--', 2)
        self.assertEqual([m['body'] for m in found['data']['questions']], [question])
        self.assertIn('? Rui: ' + question, found['text'])
        self.assertEqual([m['url'] for m in found['data']['links']],
                         ['https://example.com/file', 'https://example.com/find?q=one'])

    def test_links_keep_balanced_parentheses(self):
        url = 'https://example.com/A_(name)'
        self.assertTrue(self.app.req('incoming', chat=1, sender='Rui',
                                     body='See %s. (And https://example.com/map).' % url)['ok'])
        data = self.plugin('run', EXAMPLES / 'catch-up', 'brief', '--allow', 'messages', '--chat', 1, '--', 1)['data']
        self.assertEqual([m['url'] for m in data['links']], [url, 'https://example.com/map'])

    def test_catch_up_agrees_with_the_cli_and_changes_nothing(self):
        a = self.app
        before = a.sql('SELECT id,unread FROM chats ORDER BY id')
        folder = EXAMPLES / 'catch-up'
        found = self.plugin('run', folder, 'waiting', '--allow', 'chats', '--all-chats', '--', 100)
        chats = a.cli('chats', '--all')['chats']
        expected = {c['id'] for c in chats if not c['restricted'] and not c.get('archived')
                    and (c['unread'] or not c.get('preview_mine'))}
        self.assertEqual({c['id'] for c in found['data']['chats']}, expected)
        self.assertGreater(len(expected), 5)
        self.assertNotIn(3, expected)
        unread = [bool(c['unread']) for c in found['data']['chats']]
        self.assertEqual(unread, sorted(unread, reverse=True))
        a.req('incoming', chat=1, sender='Marina Costa', body='Which door? https://example.com/map.')
        a.req('incoming', chat=1, sender='Marina Costa', body='The \x1b[31mgreen one')
        found = self.plugin('run', folder, 'brief', '--allow', 'messages', '--chat', 1)
        data = found['data']
        self.assertEqual([m['body'] for m in data['since_you_wrote']],
                         [m['body'] for m in a.cli('messages', '--chat', 1, '--limit', 2)['messages']])
        self.assertEqual([m['body'][:11] for m in data['questions']], ['Which door?'])
        self.assertIn('https://example.com/map', [link['url'] for link in data['links']])
        self.assertTrue(data['reaches_your_last_message'])
        shown = subprocess.run([ROOT / 'wblood', 'plugin', 'run', folder, 'brief', '--allow', 'messages', '--chat', '1',
                                '--text'], env=a.env, capture_output=True, text=True, timeout=30)
        self.assertEqual((shown.returncode, shown.stderr), (0, ''))
        self.assertIn('2 new since you last wrote, 1 with a question', shown.stdout)
        self.assertNotIn('\x1b', shown.stdout)
        self.assertEqual(self.plugin('run', folder, 'brief', '--allow', 'messages', '--chat', 3, code=1)['error'],
                         'restricted')
        self.assertEqual(self.plugin('run', folder, 'brief', '--allow', 'messages', '--all-chats', code=1)['error'],
                         'one_chat_needed')
        self.assertEqual([(i, n - 2 * (i == 1)) for i, n in a.sql('SELECT id,unread FROM chats ORDER BY id')], before)
        self.assertEqual(a.sql('SELECT count(*) FROM drafts'), [(0,)])

    def test_every_read_method_returns_what_the_cli_returns(self):
        calls = [('status', {}, []), ('chats', dict(query='marina', limit=2), ['--query', 'marina', '--limit', 2]),
                 ('chats', dict(all=True), ['--all']), ('chats', dict(all=False), []),
                 ('messages', dict(chat=1, around=99996, limit=3), ['--chat', 1, '--around', 99996, '--limit', 3]),
                 ('search', dict(query='bottom bell', limit=3), ['bottom bell', '--limit', 3]),
                 ('search', dict(chat=2, since=1798070400, until=1798156800),
                  ['--chat', 2, '--since', 1798070400, '--until', 1798156800]),
                 ('pins', {}, []), ('stars', dict(limit=5), ['--limit', 5]), ('media', dict(chat=2), ['--chat', 2]),
                 ('changes', dict(after=0), []), ('voice', dict(chat=1), ['--chat', 1]),
                 ('voice', {'global': True}, ['--global'])]
        found = self.go('return {"r": [run.call(m, **p) for m, p in json.loads(run.args[0])]}', EVERYTHING,
                        args=[json.dumps([c[:2] for c in calls])])['data']['r']
        for (method, _, args), result in zip(calls, found):
            with self.subTest(method=method, args=args):
                direct = self.app.cli(method, *args)
                del direct['ok']
                self.assertEqual(result, direct)

    def test_a_chosen_chat_limits_every_method(self):
        a = self.app
        a.req('incoming', chat=1, sender='Marina Costa', body='one')
        a.req('incoming', chat=2, sender='Bea', body='two')
        found = self.go('''
r = lambda *a, **k: attempt(run, *a, **k)
return dict(chats=r('chats', all=True), named=r('chats', query='marina', limit=1), changes=r('changes'), own=r('search', chat=1, query='taxi', limit=1),
    refused=[r('messages', chat=2), r('messages', chat=5), r('search', query='taxi'), r('search', chat=0, query='taxi'),
             r('pins'), r('stars'), r('media', chat=2), r('propose', chat=2, revision=1, key='k', body='x')],
    smuggled=r('search', chat=1, query='--chat=2'), limits=[r('chats', limit=0), r('chats', limit=101), r('chats', limit=1, all=True)])
''', EVERYTHING, scope=['--chat', 1])['data']
        self.assertEqual([c['id'] for c in found['chats']['chats']], [1])
        self.assertEqual(([c['id'] for c in found['named']['chats']], found['named']['has_more']), ([1], False))
        self.assertEqual([e['chat'] for e in found['changes']['events']], [1])
        self.assertEqual(found['changes']['seq'], a.req('status')['seq'])
        self.assertEqual(found['own']['messages'][0]['chat'], 1)
        self.assertEqual(found['refused'], ['out_of_scope'] * 8)
        self.assertEqual(found['smuggled']['messages'], [])
        self.assertEqual(found['limits'], ['bad_args'] * 3)
        self.assertEqual(a.sql('SELECT count(*) FROM drafts'), [(0,)])

    def test_grants_are_explicit_and_exact(self):
        folder = self.write("return {'r': [attempt(run, 'messages', chat=1), attempt(run, 'propose', chat=1, "
                            "revision=1, key='k', body='x'), attempt(run, 'proposal', key='k')]}", permissions=['chats'])
        def refused(*options):
            return self.plugin('run', folder, 'go', *options, code=2)
        found = refused('--chat', 1)
        self.assertEqual((found['error'], found['permissions']), ('permission_required', ['chats']))
        self.assertEqual(refused('--allow', 'chats')['error'], 'scope_required')
        self.assertIn('does not ask for propose', refused('--allow', 'chats,propose', '--chat', 1)['detail'])
        self.assertEqual(refused('--allow', 'send', '--chat', 1)['error'], 'bad_args')
        self.assertEqual(self.plugin('run', folder, 'stop', code=2)['error'], 'unknown_command')
        found = self.plugin('run', folder, 'go', '--allow', 'chats', '--chat', 1)
        self.assertEqual(found['data']['r'], ['not_granted'] * 3)

    def test_voice_follows_its_own_grant_and_writes_nothing(self):
        a = self.app
        calls = [{'chat': 1}, {'chat': 2}, {'chat': 5}, {'global': True}, {}, {'global': False}, {'chat': 0},
                 {'chat': -1}, {'chat': '1'}, {'chat': True}, {'global': 1}, {'chat': 1, 'global': True},
                 {'chat': 1, 'global': False}, {'chat': 1, 'from': 'VOICE.md'}, {'global': True, 'markdown': True}]
        code = ('return {"r": [attempt(run, "voice", **p) for p in json.loads(run.args[0])], '
                '"other": attempt(run, "messages", chat=1)}')
        def tried(*scope):
            found = self.go(code, ['voice'], scope=scope, args=[json.dumps(calls)])['data']
            self.assertEqual(found['other'], 'not_granted')
            self.assertEqual(found['r'][4:], ['bad_args'] * 11)
            return [r if isinstance(r, str) else (r['scope'], r.get('chat')) for r in found['r'][:4]]
        with contextlib.closing(sqlite3.connect(a.db.as_uri() + '?mode=ro', uri=True)) as db:
            # Changes whenever another connection commits, whichever table it wrote to.
            version = lambda: db.execute('PRAGMA data_version').fetchone()
            before = version()
            self.assertEqual(tried('--chat', 1), [('chat', 1), 'out_of_scope', 'out_of_scope', 'out_of_scope'])
            self.assertEqual(tried('--chat', 1, '--chat', 2), [('chat', 1), ('chat', 2), 'out_of_scope', 'out_of_scope'])
            self.assertEqual(tried('--all-chats'), [('chat', 1), ('chat', 2), ('chat', 5), ('global', None)])
            self.assertEqual(self.go('return {"r": attempt(run, "voice", chat=3)}', ['voice'])['data']['r'], 'restricted')
            self.assertEqual(self.go('return {"r": attempt(run, "voice", chat=1)}', ['messages'])['data']['r'], 'not_granted')
            self.assertEqual(self.go('return {}', ['voice'], scope=(), expected=2)['error'], 'scope_required')
            self.assertEqual(version(), before)
            a.req('incoming', chat=1, sender='Marina Costa', body='A write does show')
            self.assertNotEqual(version(), before)

    def test_unsupported_calls_and_values(self):
        calls = [('send', dict(chat=1, body='x')), ('approve', dict(id=1)), ('drafts', {}), ('watch', {}),
                 ('messages', {}), ('messages', dict(chat='1')), ('messages', dict(chat=True)),
                 ('messages', dict(chat=-1)), ('messages', dict(chat=1, json=True)), ('search', dict(query='a\0b')),
                 ('search', dict(query='x' * 5000)), ('search', dict(query='x', limit=101)),
                 ('propose', dict(chat=1, revision=1, body='no key'))]
        found = self.go('return {"r": [attempt(run, m, **p) for m, p in json.loads(run.args[0])]}', EVERYTHING,
                        args=[json.dumps(calls)])['data']['r']
        self.assertEqual(found, ['unknown_method'] * 4 + ['bad_args'] * 9)

    def test_the_call_budget_counts_refused_calls(self):
        result = self.go('''
replies = [attempt(run, 'missing') for _ in range(1001)]
return {'ordinary': replies.count('unknown_method'), 'last': replies[-1]}
''')
        self.assertEqual(result['data'], {'ordinary': 1000, 'last': 'limit_reached'})

    def test_the_add_on_is_not_told_about_the_app(self):
        env = dict(self.app.env, WBLOOD_SECRET='no', PYTHONSTARTUP='/x', API_TOKEN='no')
        folder = self.write('import os\nreturn {"env": dict(os.environ), "cwd": os.getcwd(), "args": run.args}')
        found = self.plugin('run', folder, 'go', '--', '--text', '--', 'é', env=env)['data']
        self.assertEqual(found['args'], ['--text', '--', 'é'])
        self.assertEqual(found['cwd'], str(folder.resolve()))
        self.assertFalse([k for k in found['env'] if k.startswith('WBLOOD_') and k != 'WBLOOD_PLUGIN_API'
                          or k in ('API_TOKEN', 'PYTHONSTARTUP')])
        self.assertNotIn(self.app.socket, json.dumps(found['env']))


class Proposing(Case):
    def test_exiting_with_unanswered_calls_never_reports_success(self):
        folder = self.write('''
import json, os, sys
sys.stdin.readline()
for i in range(3):
    params = dict(chat=2, revision=1, key='k%d' % i, body='For review')
    print(json.dumps(dict(type='call', id=i, method='propose', params=params)))
print(json.dumps(dict(type='result', data={})), flush=True)
os._exit(0)
''', helper=False, permissions=['propose'])
        found = self.plugin('run', folder, 'go', '--allow', 'propose', '--chat', 2, code=3)
        self.assertEqual(found['error'], 'bad_plugin_output')
        self.assertEqual([p['id'] for p in found.get('proposals', [])],
                         [i for i, in self.app.sql('SELECT id FROM drafts ORDER BY id')])

    def test_dismissed_proposal_is_not_announced_as_waiting_on_retry(self):
        args = ['run', EXAMPLES / 'away-note', 'propose', '--allow', 'messages,propose', '--chat', 2]
        first = self.plugin(*args)['data']
        self.assertTrue(self.app.req('dismiss', id=first['id'])['ok'])
        p = self.start('plugin', *args, '--text')
        text, err = p.communicate(timeout=30)
        self.assertEqual((p.returncode, err), (0, ''))
        self.assertIn('Proposal %d is dismissed.' % first['id'], text)
        self.assertNotIn('Proposed for review', text)

    def test_a_proposal_key_grants_no_access_to_another_chat(self):
        revision = self.app.cli('messages', '--chat', 2, '--limit', 1)['revision']
        saved = self.go("return run.call('propose', chat=2, revision=%d, key='same', body='For chat 2')" % revision,
                        ['propose'], scope=['--chat', 2])
        lookup = "return {'reply': attempt(run, 'proposal', key='same')}"
        refused = self.go(lookup, ['propose'], scope=['--chat', 1])
        self.assertEqual(refused['data'], {'reply': 'out_of_scope'})
        allowed = self.go(lookup, ['propose'], scope=['--chat', 2])
        self.assertEqual(allowed['data']['reply']['id'], saved['data']['id'])

    def test_away_note_can_answer_again_after_the_chat_changes(self):
        a = self.app
        args = ['run', EXAMPLES / 'away-note', 'propose', '--allow', 'messages,propose', '--chat', 2]
        first = self.plugin(*args)['data']
        store = a.req('resume')['store']
        later = a.req('incoming', store=store, chat=2, sender='Rui', body='Never mind.')
        revision = a.cli('messages', '--chat', 2, '--limit', 1)['revision']
        deleted = a.req('manage', store=store, chat=2, revision=revision, action='deleteMessage', id=later['id'])
        self.assertTrue(deleted['ok'])
        second = self.plugin(*args)['data']
        self.assertEqual(second['answers'], first['answers'])
        self.assertEqual(second['state'], 'pending')
        self.assertNotEqual(second['key'], first['key'])
        self.assertEqual(self.plugin(*args)['data'], second)

    def test_away_note_waits_for_a_person(self):
        a = self.app
        folder = EXAMPLES / 'away-note'
        read = ['--allow', 'messages', '--chat', 1]
        write = ['--allow', 'messages,propose', '--chat', 1]
        self.assertEqual(self.plugin('run', folder, 'preview', *read, code=1)['error'], 'nothing_to_answer')
        a.req('incoming', chat=1, sender='Marina {0} Costa', body='Still coming?')
        messages = a.req('status')['messages']
        preview = self.plugin('run', folder, 'preview', *read, '--', 'Later, {sender}!')
        self.assertEqual(preview['data']['body'], 'Later, Marina {0} Costa!')
        self.assertEqual(a.sql('SELECT count(*) FROM drafts'), [(0,)])
        self.assertEqual(self.plugin('run', folder, 'propose', *read, code=2)['error'], 'permission_required')
        first = self.plugin('run', folder, 'propose', *write, '--', 'Later, {sender}!')
        self.assertEqual(self.plugin('run', folder, 'propose', *write, '--', 'Later, {sender}!'), first)
        (told,) = first['proposals']
        self.assertEqual((told['state'], told['agent'], told['chat']), ('proposed', 'Away note (away-note)', 1))
        (draft,) = a.req('drafts', chat=1)['drafts']
        self.assertEqual((draft['id'], draft['agent'], draft['body']), (told['id'], told['agent'], 'Later, Marina {0} Costa!'))
        self.assertEqual(a.req('status')['messages'], messages)
        self.assertTrue(a.req('approve', id=draft['id'], revision=draft['revision'])['ok'])
        self.assertEqual(a.cli('proposal', '--agent', told['agent'], '--key', told['key'])['state'], 'accepted')
        self.assertEqual(a.req('status')['messages'], messages + 1)

    def test_stale_conflicting_and_too_many_proposals(self):
        a = self.app
        waiting, answered = a.home / 'waiting', a.home / 'answered'
        folder = self.write('''
import os, time
revision = run.call('messages', chat=1, limit=1)['revision']
open(run.args[0], 'w').close()
while not os.path.exists(run.args[1]): time.sleep(0.01)
run.call('propose', chat=1, revision=revision, key='late', body='Old news')
''', permissions=['messages', 'propose'])
        p = self.start('plugin', 'run', folder, 'go', '--allow', 'messages,propose', '--chat', 1, '--', waiting, answered)
        wait_until(waiting.exists)
        a.req('incoming', chat=1, sender='Marina Costa', body='Change of plan')
        answered.touch()
        _, err = p.communicate(timeout=20)
        found = json.loads(err)
        self.assertEqual((p.returncode, found['error']), (1, 'stale'))
        self.assertNotIn('proposals', found)
        self.assertEqual(a.sql('SELECT count(*) FROM drafts'), [(0,)])
        found = self.go('''
revision = run.call('messages', chat=2, limit=1)['revision']
say = lambda key, body: attempt(run, 'propose', chat=2, revision=revision, key=key, body=body)
return {'r': [say('a', 'One'), say('a', 'One'), say('a', 'Two'), say('b', ' '), say('-c', '--agent=x'), say('d', 'x' * 4001)],
        'many': [say('n%d' % i, 'x') for i in range(20)][-2:]}
''', ['messages', 'propose'], scope=['--chat', 2])
        r = found['data']['r']
        self.assertEqual(r[0], r[1])
        self.assertEqual((r[2], r[3], r[5]), ('key_conflict', 'bad_body', 'bad_body'))
        self.assertEqual(found['data']['many'], ['limit_reached'] * 2)
        self.assertEqual(len(found['proposals']), 20)
        self.assertEqual(sorted(p['id'] for p in found['proposals']), [i for i, in a.sql('SELECT id FROM drafts ORDER BY id')])

    def test_a_failed_run_still_reports_what_it_proposed(self):
        say = "run.call('propose', chat=2, revision=1, key='k', body='Hello')\n"
        found = self.go(say + 'print("about to fail")\nraise RuntimeError("oops")', ['propose'], expected=3)
        self.assertEqual((found['error'], found['proposals'][0]['state']), ('plugin_failed', 'proposed'))
        self.assertIn('about to fail', found['log'])
        self.assertIn('RuntimeError: oops', found['log'])

    def test_a_proposal_cut_off_midway_is_unconfirmed(self):
        folder = self.write("run.call('propose', chat=2, revision=1, key='k', body='Hello')", permissions=['propose'])
        self.app.daemon.send_signal(signal.SIGSTOP)
        try:
            found = self.plugin('run', folder, 'go', '--allow', 'propose', '--chat', 2, '--timeout', 1, code=3)
        finally:
            self.app.daemon.send_signal(signal.SIGCONT)
        self.assertEqual(found['error'], 'plugin_timeout')
        self.assertEqual([(p['key'], p['state']) for p in found['proposals']], [('k', 'unconfirmed')])


    def test_text_does_not_claim_an_uncertain_proposal(self):
        # The CLI gives up after 5 seconds, while this add-on still has time to finish.
        folder = self.write("return {}, attempt(run, 'propose', chat=2, revision=1, key='k', body='Hello')",
                            permissions=['propose'])
        self.app.daemon.send_signal(signal.SIGSTOP)
        try:
            shown = subprocess.run([ROOT / 'wblood', 'plugin', 'run', folder, 'go', '--allow', 'propose', '--chat', '2',
                                    '--text'], env=self.app.env, capture_output=True, text=True, timeout=30)
        finally:
            self.app.daemon.send_signal(signal.SIGCONT)
        self.assertEqual((shown.returncode, shown.stdout.splitlines()),
                         (0, ['timeout', 'Unconfirmed, and may be waiting for review, in chat 2, revision 1, key k.']))


class Failing(Case):
    launch = False

    def raw(self, code, expected=3, options=()):
        folder = self.write('import json, os, subprocess, sys, time\n' + code, helper=False)
        return self.plugin('run', folder, 'go', *options, code=expected)

    def test_bad_output(self):
        end = 'print(\'{"type":"result","data":{}}\', flush=True)\n'
        cases = ['print("hello", flush=True); time.sleep(9)', 'print("[]")', 'print(\'{"type":"send"}\')',
                 'print(\'{"type":"result","data":[]}\')', 'print(\'{"type":"result","data":{"x":NaN}}\')',
                 'print(\'{"type":"result","data":{"x":"\\\\ud800"}}\')', 'print(\'{"type":"result","data":{},"x":1}\')',
                 'print(\'{"type":"error","error":""}\')', 'print(\'{"type":"call","id":"1","method":"status"}\', flush=True); time.sleep(9)',
                 end + 'print("more")', 'sys.stdout.write(\'{"type":"result","data":{}}\')',
                 'sys.stdout.write("x" * 5000000); sys.stdout.flush(); time.sleep(9)']
        for code in cases:
            with self.subTest(code=code):
                started = time.monotonic()
                self.assertEqual(self.raw(code)['error'], 'bad_plugin_output')
                self.assertLess(time.monotonic() - started, 5)

    def test_bad_endings(self):
        for code, detail in [('', 'exit code 0 and no result'), ('sys.exit(4)', 'exit code 4 and no result'),
                             ('os.kill(os.getpid(), 9)', 'signal 9 and no result'),
                             ('print(\'{"type":"result","data":{}}\', flush=True); sys.exit(5)', 'exit code 5')]:
            with self.subTest(code=code):
                found = self.raw(code)
                self.assertEqual((found['error'], found['detail']), ('plugin_failed', 'it ended with ' + detail))
        folder = self.write('#!/no/such/program\n', helper=False, runtime=None)
        (folder / 'main.py').chmod(0o700)
        self.assertEqual(self.plugin('run', folder, 'go', code=3)['error'], 'plugin_failed')
        found = self.go('raise PluginError("too_early", "Come back later.")', expected=1)
        self.assertEqual((found['error'], found['detail']), ('too_early', 'Come back later.'))

    def test_a_timeout_stops_the_add_on_and_what_it_started(self):
        pids = self.app.home / 'pids'
        found = self.raw('import signal\nsignal.signal(signal.SIGTERM, signal.SIG_IGN)\n'
                         'p = subprocess.Popen(["sleep", "300"])\n'
                         'open(%r, "w").write("%%d %%d" %% (os.getpid(), p.pid))\ntime.sleep(300)' % str(pids),
                         options=['--timeout', 1])
        self.assertEqual((found['error'], found['detail']), ('plugin_timeout', 'it did not finish in 1 seconds'))
        for pid in pids.read_text().split():
            self.assert_gone(int(pid))

    def test_a_forgotten_child_does_not_hold_up_a_finished_run(self):
        started = time.monotonic()
        found = self.go('import subprocess\nreturn {"pid": subprocess.Popen(["sleep", "300"]).pid}')
        self.assertLess(time.monotonic() - started, 5)
        self.assert_gone(found['data']['pid'])

    def test_a_run_started_with_hangup_ignored_survives_it(self):
        ready = self.app.home / 'ready'
        folder = self.write('import os, time\nopen(run.args[0], "w").close()\n'
                            'while not os.path.exists(run.args[1]): time.sleep(0.01)\nreturn {}')
        done = self.app.home / 'done'
        p = subprocess.Popen(['/bin/sh', '-c', 'trap "" HUP; exec "$@"', 'sh', ROOT / 'wblood',
                              'plugin', 'run', folder, 'go', '--', ready, done],
                             env=self.app.env, stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
        try:
            wait_until(ready.exists)
            p.send_signal(signal.SIGHUP)
        finally:
            done.touch()
            out, err = p.communicate(timeout=15)
        self.assertEqual((p.returncode, err), (0, ''))
        self.assertTrue(json.loads(out)['ok'])

    def test_stopping_wblood_stops_the_add_on(self):
        for signum in (signal.SIGHUP, signal.SIGINT, signal.SIGTERM):
            with self.subTest(signum=signum):
                pids = self.app.home / ('pid%d' % signum)
                folder = self.write('import os, time\nopen(run.args[0], "w").write("%d\\n" % os.getpid())\ntime.sleep(300)')
                p = self.start('plugin', 'run', folder, 'go', '--', pids)
                wait_until(lambda: pids.exists() and pids.read_text().endswith('\n'))
                p.send_signal(signum)
                _, err = p.communicate(timeout=15)
                self.assertEqual((p.returncode, json.loads(err)['error']), (128 + signum, 'interrupted'))
                self.assert_gone(int(pids.read_text()))

    def test_logs_and_large_unread_streams(self):
        found = self.go('import sys\nsys.stderr.write("x" * 500000 + "end\\x1b[0m")\nreturn {}', options=['--log'])
        self.assertTrue(found['log'].endswith('end[0m'))
        self.assertLessEqual(len(found['log']), 8192)
        self.assertNotIn('log', self.go('print("quiet")\nreturn {}'))


class Sessions(Case):
    def test_the_voice_example_in_the_guide_runs_for_both_scopes(self):
        guide = (ROOT / 'docs/PLUGINS.md').read_text()
        example = guide.split('## The format, for any language', 1)[1].split('```python\n', 1)[1].split('```', 1)[0]
        for scope, args in [(['--chat', 2], ['--chat', 2]), (['--all-chats'], ['--global'])]:
            profile = self.go(example, ['voice'], scope=scope)['data']
            self.assertEqual(profile['markdown'], self.app.cli('voice', *args)['markdown'])

    def test_many_large_replies_without_reading_first(self):
        folder = self.write('''
import json, sys
start = sys.stdin.readline()
for i in range(40):
    print(json.dumps(dict(type='call', id=i, method='messages', params=dict(chat=2, limit=100))), flush=True)
seen = [json.loads(sys.stdin.readline()) for i in range(40)]
assert all(len(s['result']['messages']) == 100 for s in seen)
print(json.dumps(dict(type='result', data=dict(ids=[s['id'] for s in seen]))))
''', permissions=['messages'], helper=False)
        found = self.plugin('run', folder, 'go', '--allow', 'messages', '--chat', 2)
        self.assertEqual(found['data']['ids'], list(range(40)))

    def test_the_scaffold_runs_as_written(self):
        folder = self.app.home / 'My First_Add-on'
        made = self.plugin('new', folder)['plugin']
        self.assertEqual((made['id'], made['name']), ('my-first-add-on', 'My first add on'))
        self.assertEqual(self.plugin('new', folder, code=2)['error'], 'exists')
        self.assertEqual(self.plugin('new', self.app.home / '…', code=2)['error'], 'bad_args')
        found = self.plugin('run', folder, 'latest', '--allow', 'messages', '--chat', 1, '--', 2)
        self.assertEqual([m['id'] for m in found['data']['messages']], [99999, 100000])
        self.assertEqual(sorted(p.name for p in folder.iterdir()), ['main.py', 'plugin.json'])

    def test_the_shell_add_on_in_the_guide_runs(self):
        guide = (ROOT / 'docs/PLUGINS.md').read_text()
        folder = self.app.home / 'unread'
        folder.mkdir()
        for name, language in (('plugin.json', 'json'), ('main.sh', 'sh')):
            (block,) = re.findall(r'`unread/%s`:\n\n```%s\n(.*?)```' % (re.escape(name), language), guide, re.S)
            (folder / name).write_text(block)
        found = self.plugin('run', folder, 'show', '--allow', 'chats', '--all-chats')
        self.assertEqual(found['data']['reply']['result']['chats'], self.app.cli('chats', '--limit', 3)['chats'])

    @unittest.skipUnless(ONCE_READY, 'build the app first with ./scripts/local bundle')
    def test_once_needs_no_running_session(self):
        a = self.app
        a.close()
        env = dict(a.env, WBLOOD_DATA_HOME=str(a.home / 'once'), WBLOOD_SOCKET=str(a.home / 'once.ipc'))
        try:
            found = self.wblood('--once', 'plugin', 'run', EXAMPLES / 'catch-up', 'brief', '--allow', 'messages',
                                '--chat', 2, env=env)
            self.assertEqual(found['data']['chat'], 2)
            args = ['--once', 'plugin', 'run', EXAMPLES / 'away-note', 'propose', '--allow', 'messages,propose', '--chat', 2]
            first = self.wblood(*args, env=env)
            self.assertEqual((first['data']['state'], self.wblood(*args, env=env)), ('pending', first))
            # Added ids live beside the archive and leave it alone.
            self.wblood('--once', 'plugin', 'add', EXAMPLES / 'catch-up', env=env)
            found = self.wblood('--once', 'plugin', 'run', 'catch-up', 'waiting', '--allow', 'chats', '--all-chats', env=env)
            self.assertGreater(found['data']['total'], 0)
            self.assertEqual(self.wblood('--once', 'status', env=env)['seq'], 1)
        finally:
            wait_until(lambda: not list(a.home.glob('once.ipc*')), timeout=15, fail='the one-shot engine kept running')


if __name__ == '__main__':
    unittest.main()
