"""Quit and reopen the signed app, with CLI activity in between. Uses only synthetic chat data."""
import json
from pathlib import Path
import sqlite3
import contextlib
import subprocess
import time

from desktop import bundle_executable, verify_png
from harness import ART, isolated, wait_until, stop
from headless import closed, start
from once import run as one_shot

WINE = 'Levo o vinho na sexta 🍷\n\nte ligo às 19h  '
EVENING = 'Ainda não sei, te digo à noite'
NEXT = 'E o queijo?'


def screen(app, scene, tag, theme='light', expected=0, open_chat=None):
    image = ART / f'resume-{tag}.png'
    env = dict(app.env, WBLOOD_THEME=theme, WBLOOD_LANGUAGE='pt', WBLOOD_SNAPSHOT=str(image),
               WBLOOD_SCENE='resume-'+scene, WBLOOD_SIZE='1180x760')
    env.pop('WBLOOD_VOICE')
    if open_chat is not None:
        env['WBLOOD_OPEN_CHAT'] = str(open_chat)
    before = time.time_ns()
    run = subprocess.run([bundle_executable()], env=env, capture_output=True, timeout=30, text=True)
    elapsed = (time.time_ns()-before)/1e6
    assert run.returncode == expected, (scene,run.returncode,run.stderr[-200:])
    assert image.stat().st_mtime_ns >= before
    verify_png(image,'1180x760')
    wait_until(lambda:closed(app), fail='the engine kept running after quit')
    data = json.loads(run.stdout)
    assert data['saved']==(expected==0), scene
    return (data['open'], {r['chat']: r['body'] for r in data['composers'] if r['body']},
            data['saves'], round(elapsed,1))


def main():
    ART.mkdir(exist_ok=True)
    with isolated(launch=False) as app:
        state, drafts, saves, cold = screen(app,'write','write')
        assert state == 5 and drafts == {1:WINE,5:EVENING}
        assert saves==2, ('coalescing failed',saves)
        status=one_shot(app,'status')
        assert status['messages']==100000 and status['synthetic']
        assert one_shot(app,'search','Levo o vinho na sexta')['messages']==[]
        assert one_shot(app,'search','Ainda não sei, te digo à noite')['messages']==[]
        assert not any('Levo o vinho' in c['preview'] or 'Ainda não sei' in c['preview']
                       for c in one_shot(app,'chats','--limit','100')['chats'])
        pair=['--agent','Opus','--key','side-by-side']
        idea='Posso confirmar o horário amanhã de manhã.'
        prop=one_shot(app,'draft','--chat','5','--revision','1',*pair,body=idea)
        # A detached window sees the same saved replies without taking over primary resume.
        secondary, shared, writes, _ = screen(app,'read','secondary','dark',open_chat=6)
        assert (secondary,shared,writes)==(6,drafts,0)
        state, restored, saves, warm = screen(app,'read','restored','dark')
        assert (state,restored,saves)==(5,drafts,0)
        assert one_shot(app,'proposal',*pair)['state']=='pending'
        assert one_shot(app,'status')['messages']==100000
        # The person sends both of their own drafts, typing the next sentence mid-send.
        state, changed, saves, _ = screen(app,'send','sent')
        assert (state,changed)==(1,{5:NEXT})
        # send clears its editor inside the engine. Only the next sentence needs a compose.
        assert saves == 1, ('unexpected extra editor writes after send',saves)
        state, restored, saves, _ = screen(app,'read','again','dark')
        assert (state,restored,saves)==(1,{5:NEXT},0)
        assert one_shot(app,'status')['messages']==100002
        for chat,text in [(1,WINE.strip()),(5,EVENING)]:
            final = one_shot(app,'messages','--chat',str(chat),'--limit','1')['messages'][0]
            assert final['mine'] and final['body']==text,chat
        assert one_shot(app,'proposal',*pair)['state']=='stale'
        assert one_shot(app,'search',idea)['messages']==[]
        assert one_shot(app,'search',NEXT)['messages']==[]
        wait_until(lambda:closed(app))
        db=Path(app.env['WBLOOD_DATA_HOME'])/'whatsblood.sqlite'
        with contextlib.closing(sqlite3.connect(db.as_uri()+'?mode=ro',uri=True)) as conn:
            assert conn.execute('PRAGMA quick_check').fetchall()==[('ok',)]
            assert conn.execute("SELECT id FROM drafts").fetchall()==[(prop['id'],)]
            assert conn.execute("SELECT count(*) FROM events WHERE kind='message'").fetchone()==(2,)
            assert conn.execute("SELECT chat,body,revision FROM wblood_composers ORDER BY chat").fetchall()==[
                (1, '', 2), (5, NEXT, 3)]
        result=dict(launches=5,own_drafts_restored=2,agent_draft_kept_separate=True,
                    secondary_window_preserved_primary=True,
                    outgoing_local_rows=2,continued_typing_restored=True,
                    write_scene_ms=cold,restore_scene_ms=warm)
        (ART/'resume.json').write_text(json.dumps(result,indent=2)+'\n')
        print(json.dumps(result))


def many_editors():
    """Escaped JSON for valid saved text can exceed a normal page's 4 MiB."""
    with isolated(launch=False) as app:
        launcher, _ = start(app)
        try:
            store = app.req('status')['store']
            ids = [row['id'] for row in app.req('directory')['chats'] if not row['restricted']]
            while len(ids) < 270:
                ids.append(app.req('create', store=store, action='direct', body=f'Local {len(ids)}')['chat'])
            drafts = {n: (f'{n} "recovery" ' + ('"\\' * 3980)) for n in ids}
            for chat, text in drafts.items():
                assert app.req('compose', chat=chat, body=text, store=store)['revision'] == 1
            assert app.req('remember', chat=1, store=store)['ok']
            assert len(json.dumps(drafts)) > 4 * 1024 * 1024
        finally:
            stop(launcher)
        wait_until(lambda: closed(app))
        opened, restored, saves, _ = screen(app,'read','many-editors')
        assert opened == 1 and restored == drafts and saves == 0, (opened, len(restored), saves)
        print(f'Restored all {len(restored)} long editors without re-saving any.')


if __name__=='__main__':
    main()
    many_editors()
