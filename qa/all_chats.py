"""Archive, clear and delete every chat from the settings, by clicks, on a throwaway archive.

The archive gets a locked chat with a reply, a star and a proposal of its own. Nothing of it may change.
`sweepLost` puts a relay before the engine that swallows the first answer to `manageAll`."""
import json, socket, subprocess, sys, threading
from pathlib import Path
import harness

LOCKED, RESTRICTED = 12, 3
SHOTS = harness.ART / 'all-chats'


def prepare(app):
    store = app.req('resume')['store']
    def rev(chat): return next(c['revision'] for c in app.req('directory', limit=500)['chats'] if c['id'] == chat)
    def ok(op, **f):
        r = app.req(op, **f); assert r['ok'], (op, f, r); return r
    for chat in (LOCKED, 2):
        m = app.req('messages', chat=chat, limit=5)['messages'][-1]['id']
        ok('manage', action='star', chat=chat, id=m, revision=rev(chat), store=store)
        ok('compose', store=store, chat=chat, revision=0, body='kept words')
        assert app.req('draft', agent_port=True, chat=chat, revision=rev(chat), agent='QA', body='proposal')['ok']
    ok('manage', action='lock', chat=LOCKED, revision=rev(LOCKED), store=store)


def private(app):
    """Everything stored about the two chats nobody may touch."""
    out = {}
    for (table,) in app.sql("select name from sqlite_master where type='table' and name not like 'message_fts%' and name not like 'sqlite_%'"):
        cols = [c[1] for c in app.sql(f'pragma table_info({table})')]
        key = 'id' if table == 'chats' else 'chat' if 'chat' in cols else 'chat_id' if 'chat_id' in cols else None
        if key: out[table] = sorted(map(repr, app.sql(f'select * from {table} where {key} in (?,?)', LOCKED, RESTRICTED)))
    return out


def relay(app, seen):
    """Passes everything on, except that the first `manageAll` for `clear` is done but not answered."""
    path = app.socket + '.relay'
    server = socket.socket(socket.AF_UNIX); server.bind(path); server.listen(16)
    def one(c):
        with c, c.makefile('rb') as f:
            line = f.readline()
            if not line: return
            reply = json.dumps(harness.exchange(app.socket, line.rstrip(b'\n'))).encode() + b'\n'
            r = json.loads(line)
            if r['op'] == 'manageAll':
                seen.append((r['action'], r['token'], reply))
                if r['action'] == 'clear' and json.loads(reply)['ok'] and sum(a == 'clear' and json.loads(b)['ok'] for a, _, b in seen) == 1: return
            c.sendall(reply)
    def loop():
        while True:
            try: c, _ = server.accept()
            except OSError: return
            threading.Thread(target=one, args=(c,), daemon=True).start()
    threading.Thread(target=loop, daemon=True).start()
    return path, server


def run(spec):
    variant, theme, size, lang, scene = spec.split(',')
    with harness.isolated() as app:
        prepare(app)
        before, seen, server = private(app), [], None
        out = app.home / 'probe.json'
        env = dict(app.env, WBLOOD_PROBE=str(out), WBLOOD_VARIANT=variant, WBLOOD_THEME=theme, WBLOOD_SIZE=size, WBLOOD_LANGUAGE=lang, WBLOOD_SCENE=scene)
        if scene == 'sweepLost': env['WBLOOD_SOCKET'], server = relay(app, seen)
        p = subprocess.run([harness.BUILD / 'WhatsBloodUI'], env=env, text=True, capture_output=True, timeout=110)
        if server: server.close()
        if not out.is_file(): return False, f'{spec}: no report, exit {p.returncode} {p.stderr[-400:]}'
        checks = json.loads(out.read_text())['checks']
        def also(name, ok, detail=''): checks.append(dict(name=name, path='file', ok=ok, detail=detail))
        after = private(app)
        also('locked_chats_are_untouched', after == before and len(before) > 4, str([t for t in before if after.get(t) != before[t]]) + str(len(before)))
        dirs = app.req('directory', limit=500)['chats']
        also('only_locked_chats_are_left', sorted(c['id'] for c in dirs) == [RESTRICTED, LOCKED], str([c['id'] for c in dirs][:9]))
        if scene == 'sweepLost':
            good = [(a, t, b) for a, t, b in seen if a == 'clear' and json.loads(b)['ok']]
            also('lost_answer_is_asked_again_with_the_same_token', len(good) == 2 and good[0] == good[1], str(len(good)))
            base = 4503599627370496
            twice = app.sql('select count(*) from (select chat from events where target=? group by chat having count(*)>1)', base + 1) if 'target' in [c[1] for c in app.sql('pragma table_info(events)')] else [(0,)]
            also('no_chat_is_cleared_twice', twice == [(0,)], str(twice))
        bad = [c for c in checks if not c['ok']]
        (SHOTS / (spec.replace(',', '-') + '.json')).write_text(json.dumps(checks, ensure_ascii=False, indent=1))
        return p.returncode == 0 and not bad and bool(checks), f'{spec}: exit {p.returncode}, {len(checks)} checks, {len(bad)} failed' + ''.join(f'\n   {c["name"]} [{c["path"]}] {c["detail"][:500]}' for c in bad)


if __name__ == '__main__':
    good = True
    SHOTS.mkdir(parents=True, exist_ok=True)
    for spec in ('1,dark,820x520,pt,sweep', '1,light,1180x760,en,sweepLost'):
        ok, line = run(spec)
        good &= ok
        print(line, flush=True)
    sys.exit(not good)
