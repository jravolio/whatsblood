"""Verify an upgrade from an earlier WhatsBlood app with a disposable copy of that app's seed."""
import argparse
import contextlib
import json
from pathlib import Path
import plistlib
import sqlite3
import subprocess

from desktop import bundle_executable, verify_png
from harness import ART, isolated, wait_until
from headless import closed
from resume import WINE, EVENING, screen


def bundle_info(app):
    return plistlib.loads((app / 'Contents/Info.plist').read_bytes())


def executable(app):
    return app / 'Contents/MacOS' / bundle_info(app)['CFBundleExecutable']


def version(app):
    return bundle_info(app)['CFBundleShortVersionString']


def check(previous):
    current = bundle_executable().parents[2]
    # An app with another identifier ignores these settings and would open the owner's own archive.
    ours, theirs = (bundle_info(app)['CFBundleIdentifier'] for app in (current, previous))
    if ours != theirs:
        raise SystemExit('%s is %s, not %s. Its archive does not carry over, so nothing was opened.' % (previous, theirs, ours))
    for package in (previous, current):
        subprocess.run(['/usr/bin/codesign', '--verify', '--strict', '--deep', package],
                       check=True, timeout=30)
    assert previous.resolve() != current.resolve()
    ART.mkdir(exist_ok=True, parents=True)
    with isolated(launch=False) as app:
        def once(package, *args, body=''):
            proc = subprocess.run([executable(package), '--once', *args], env=app.env,
                                  text=True, capture_output=True, input=body, timeout=30, check=True)
            wait_until(lambda: closed(app))
            return json.loads(proc.stdout)

        old = once(previous, 'status')
        assert old['synthetic'] and old['messages'] == 100000 and old['seq'] == 0
        image = app.home / 'before.png'
        env = dict(app.env, WBLOOD_SNAPSHOT=str(image), WBLOOD_SCENE='resume-write',
                   WBLOOD_LANGUAGE='pt', WBLOOD_SIZE='1180x760')
        run = subprocess.run([executable(previous)], env=env, text=True,
                             capture_output=True, timeout=30, check=True)
        assert json.loads(run.stdout)['saved']
        verify_png(image,'1180x760')
        wait_until(lambda: closed(app))
        pair = ['--agent','Upgrade','--key','preserve']
        draft = once(previous, 'draft', '--chat', '5', '--revision', '1', *pair,
                     body='Que tal amanhã?')
        before = once(previous, 'status')
        after = once(current, 'status')
        assert before == after and old['store'] == after['store']
        assert len(once(current, 'chats', '--all')['chats']) == 64
        proposal = once(current, 'proposal', *pair)
        assert proposal['id'] == draft['id'] and proposal['state'] == 'pending'
        opened, replies, writes, _ = screen(app, 'read', 'upgraded', 'dark')
        assert (opened, replies, writes) == (5, {1:WINE, 5:EVENING}, 0)
        assert once(current, 'search', 'Ainda não sei, te digo à noite')['messages'] == []
        db = Path(app.env['WBLOOD_DATA_HOME'])/'whatsblood.sqlite'
        with contextlib.closing(sqlite3.connect(db.as_uri()+'?mode=ro', uri=True)) as conn:
            assert conn.execute('PRAGMA integrity_check').fetchall() == [('ok',)]
            assert conn.execute('SELECT COUNT(*) FROM messages').fetchone() == (100000,)
        result = dict(previous=version(previous), current=version(current), saved_editors=len(replies),
                      proposals=1, same_archive=True, messages=100000, integrity='ok')
        (ART/'upgrade.json').write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps(result))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('previous', type=Path, help='path to the earlier WhatsBlood.app')
    check(parser.parse_args().previous.resolve())
