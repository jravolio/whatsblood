"""Verify every visible row through the agent CLI in one disposable session."""
import argparse
from concurrent.futures import ThreadPoolExecutor
import contextlib
import json
from pathlib import Path
import sqlite3
import time

from harness import ART, ROOT, isolated, stop, wait_until
from headless import closed, session, start


FIELDS = ('id', 'chat', 'sender', 'body', 'kind', 'ts', 'mine', 'duration', 'title', 'sent_at')
ROWS = """
SELECT m.id, m.chat, m.sender, m.body, m.kind, m.ts, m.mine, m.duration, c.title,
       strftime('%Y-%m-%dT%H:%M:%SZ',m.ts,'unixepoch')
FROM messages m JOIN chats c ON m.chat=c.id
WHERE m.chat=? AND m.deleted=0 AND c.restricted=0 ORDER BY m.id DESC
"""


def check_chat(app, summary):
    chat, restricted, gap, revision, count = summary
    if restricted:
        failure = app.cli('messages', '--chat', chat, ok=False)
        assert not failure.stdout and json.loads(failure.stderr)['error'] == 'restricted'
        return 0, 0
    with contextlib.closing(sqlite3.connect(app.db.as_uri()+'?mode=ro', uri=True)) as db:
        oracle = db.execute(ROWS, (chat,))
        seen = pages = 0
        cursor = []
        while True:
            page = app.cli('messages', '--chat', chat, '--limit', 100, *cursor)
            assert page['revision'] == revision and page['has_gap'] == bool(gap)
            rows = page['messages']
            assert len(rows) == min(count-seen, 100), (chat, pages, len(rows), count)
            for item in reversed(rows):
                assert tuple(item[k] for k in FIELDS) == oracle.fetchone(), (chat, item['id'])
            pages += 1
            seen += len(rows)
            assert page['has_more'] == (seen < count)
            if not page['has_more']:
                break
            cursor = ['--before', rows[0]['id']]
        assert oracle.fetchone() is None
        return seen, pages


def main(direct=False):
    ART.mkdir(exist_ok=True)
    with isolated(launch=direct) as app:
        launcher = None
        try:
            if not direct:
                launcher, ids = start(app)
                app.db = Path(app.env['WBLOOD_DATA_HOME']) / 'whatsblood.sqlite'
                app.client = (ROOT / 'wblood', '--once')
            before = app.cli('status')
            inbox = app.cli('chats', '--limit', 100)
            assert before['synthetic'] and before['messages'] == 100000 and before['seq'] == 0
            meta = app.sql("""
                SELECT c.id, c.restricted, c.has_gap, c.revision, count(m.id) AS available
                FROM chats c LEFT JOIN messages m ON m.chat=c.id AND m.deleted=0
                GROUP BY c.id ORDER BY available DESC, c.id
            """)
            assert not inbox['has_more'] and len(meta) == len(inbox['chats']) == 64
            assert {x[0] for x in meta} == {x['id'] for x in inbox['chats']}
            start_time = time.monotonic()
            with ThreadPoolExecutor(3) as pool:
                reads = list(pool.map(lambda row: check_chat(app, row), meta))
            elapsed = time.monotonic() - start_time
            visible = sum(r[0] for r in reads)
            deleted = app.sql('SELECT count(*) FROM messages WHERE deleted=1')[0][0]
            restricted = sum(n for _, locked, _, _, n in meta if locked)
            assert visible + deleted + restricted == before['messages']
            assert (visible, deleted, restricted) == (99323, 518, 159)
            assert app.cli('status') == before and app.cli('chats', '--limit', 100) == inbox
            if direct:
                assert app.daemon.poll() is None
            else:
                assert session(app, launcher) == ids
            assert app.sql('PRAGMA quick_check') == [('ok',)]
            report = dict(visible=visible, deleted=deleted, restricted_undeleted=restricted,
                          readable_chats=sum(not row[1] for row in meta), workers=3,
                          pages=sum(r[1] for r in reads), fields=len(FIELDS), seconds=round(elapsed, 2),
                          unread_unchanged=True, events_added=0, client='build/wblood' if direct else './wblood --once')
        finally:
            if direct:
                app.close()
            else:
                stop(launcher)
        wait_until(lambda: closed(app), timeout=10)
    (ART/('archive-engine.json' if direct else 'archive.json')).write_text(json.dumps(report, indent=2)+'\n')
    print(json.dumps(report))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--direct', action='store_true', help='Use the compiled engine and CLI without the Mac launcher')
    main(parser.parse_args().direct)
