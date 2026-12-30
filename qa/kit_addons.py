"""Use add-ons from an extracted kit, as its guide describes. Takes the kit folder."""
import contextlib
import hashlib
import json
from pathlib import Path
import re
import shlex
import sqlite3
import subprocess
import sys

from harness import ROOT, isolated, wait_until
from headless import closed

sys.path.insert(0, str(ROOT / 'packaging'))
from kit_files import listed  # noqa: E402


def contents(kit):
    """Every path with its mode, times and bytes, so a cache or a rewritten file shows up."""
    found = {}
    for path in sorted(kit.rglob('*')):
        info = path.lstat()
        data = hashlib.sha256(path.read_bytes()).hexdigest() if path.is_file() else None
        found[str(path.relative_to(kit))] = (info.st_mode, info.st_mtime_ns, data)
    return found


def drafts(archive):
    with contextlib.closing(sqlite3.connect(archive.as_uri() + '?mode=ro', uri=True, timeout=5)) as db:
        return db.execute('SELECT chat,agent,state FROM drafts').fetchall()


def verify(kit):
    kit = kit.resolve()
    client = kit / 'wblood'
    names = listed()
    for name in names:
        assert (kit / name).read_bytes() == (ROOT / name).read_bytes(), name
    for folder in ('sdk', 'examples', 'docs'):
        shipped = {str(p.relative_to(kit)) for p in (kit / folder).rglob('*') if not p.is_dir()}
        assert shipped == {n for n in names if n.startswith(folder + '/')}, (folder, shipped)
    before = contents(kit)

    with isolated(launch=False) as app:
        archive = Path(app.env['WBLOOD_DATA_HOME']) / 'whatsblood.sqlite'
        away = app.home / 'Outra pasta é'
        away.mkdir()

        def run(*args, cwd=away, code=0):
            p = subprocess.run([client, *map(str, args)], env=app.env, cwd=cwd, text=True, capture_output=True, timeout=60)
            assert p.returncode == code, (args, p.returncode, p.stdout[:300], p.stderr[:500])
            assert not (p.stdout if code else p.stderr), (args, p.stdout[:300], p.stderr[:300])
            return p.stderr if code else p.stdout

        def ask(*args, **options):
            return json.loads(run(*args, **options))

        def plugin(*args, **options):
            return ask('--once', 'plugin', *args, **options)

        assert 'wblood [--once] plugin' in run('--help')
        assert 'Only run starts' in ' '.join(run('plugin', '--help').split())
        assert plugin('list')['plugins'] == []
        assert not archive.parent.exists(), 'listing add-ons created data'
        initial = ask('--once', 'status')
        assert initial['synthetic'] and initial['seq'] == 0

        # A caller's VOICE.md lives outside the kit and may cover more than one chat.
        source = away / 'VOICE.md'
        rules = '## Global\nGive a short answer.\n\n## Chat 1\nUse the nickname.\n\n## Chat 2\nEnd with a question.\n'
        source.write_text(rules)
        for args in (['--global'], ['--chat', 1]):
            profile = ask('--once', 'voice', *args, '--from', source.name)
            text = run('--once', 'voice', *args, '--from', source.name, '--markdown')
            assert profile['markdown'] == text and 'Give a short answer.' in text
            assert ('Use the nickname.' in text) == ('--chat' in args)
            assert 'End with a question.' not in text
            assert source.read_text() == rules
        assert ask('--once', 'status') == initial

        # The guide's own commands, from the kit folder. Only the last one proposes a reply.
        guide = (kit / 'docs/PLUGINS.md').read_text().split('## Try one', 1)[1]
        examples = [shlex.split(x) for x in re.search(r'```sh\n(.*?)```', guide, re.S).group(1).splitlines()]
        assert [(x[4], x[5]) for x in examples] == [
            ('examples/plugins/catch-up', 'waiting'), ('examples/plugins/catch-up', 'brief'),
            ('examples/plugins/away-note', 'preview'), ('examples/plugins/away-note', 'propose')], examples
        for example in examples:
            assert example[:4] == ['./wblood', '--once', 'plugin', 'run'], example
            assert drafts(archive) == [], example
            assert run(*example[1:], cwd=kit).strip()
        assert drafts(archive) == [(2, 'Away note (away-note)', 'pending')]
        after = ask('--once', 'status')
        assert (after['messages'], after['seq']) == (initial['messages'], 1), after

        # Make an add-on from the template outside the kit, then run it by folder and by id.
        made = away / 'Olá add-on'
        assert plugin('new', made)['plugin']['id'] == 'ol-add-on'
        assert plugin('check', made)['plugin']['commands'].keys() == {'latest'}
        latest = ['latest', '--allow', 'messages', '--chat', 1, '--', 2]
        direct = [m['id'] for m in ask('--once', 'messages', '--chat', 1, '--limit', 2)['messages']]
        found = plugin('run', './Olá add-on', *latest)
        assert [m['id'] for m in found['data']['messages']] == direct and len(direct) == 2
        plugin('add', made)
        assert plugin('run', 'ol-add-on', *latest) == found
        assert plugin('run', 'ol-add-on', 'latest', code=2)['error'] == 'permission_required'
        plugin('remove', 'ol-add-on')
        assert sorted(p.name for p in made.iterdir()) == ['main.py', 'plugin.json']
        assert ask('--once', 'status') == after and len(drafts(archive)) == 1
        wait_until(lambda: closed(app), timeout=15, fail='the one-shot engine kept running')

    after = contents(kit)
    changed = {name for name in before.keys() | after.keys() if before.get(name) != after.get(name)}
    assert not changed, ('using add-ons changed the kit', sorted(changed))
    print('Verified add-ons from %s: VOICE.md, 4 guide commands, a new add-on and an unchanged kit.' % kit.name)


if __name__ == '__main__':
    verify(Path(sys.argv[1]))
