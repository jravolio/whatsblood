"""Reproduce the exact time between a durable send and its acknowledgment to the desktop."""
import json
import signal
import socket
import subprocess
import time

from desktop import bundle_executable, verify_png
from harness import ART, exchange, isolated, stop, wait_until
from headless import closed, start
from resume import screen, WINE, EVENING, NEXT


def launch(app, scene, ipc):
    dest = app.home / (scene+'.png')
    env = dict(app.env, WBLOOD_SOCKET=str(ipc), WBLOOD_LANGUAGE='pt', WBLOOD_SIZE='1180x760',
               WBLOOD_SNAPSHOT=str(dest), WBLOOD_SCENE='resume-'+scene)
    return subprocess.Popen([bundle_executable(), '--attach'], env=env, text=True,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE)


def run_window(app, scene, hook):
    # A private relay lets the test decide precisely when a reply reaches this window.
    # Every request and database write still goes through the real signed engine.
    with socket.socket(socket.AF_UNIX) as proxy:
        path = str(app.home / 'window.sock')
        proxy.bind(path)
        proxy.listen(8)
        proxy.settimeout(.05)
        proc = launch(app, scene, path)
        try:
            end = time.monotonic() + 15
            while proc.poll() is None:
                assert time.monotonic() < end, 'window did not finish'
                try:
                    conn, _ = proxy.accept()
                except socket.timeout:
                    continue
                with conn:
                    conn.settimeout(4)
                    with conn.makefile('rb') as stream:
                        line = stream.readline(65537)
                    assert line.endswith(b'\n')
                    msg = json.loads(line)
                    answer = hook(msg, lambda: exchange(app.socket, line[:-1]))
                    if answer is None:
                        proc.kill()  # Only this test's still-blocked window.
                        break
                    conn.sendall(json.dumps(answer,ensure_ascii=False).encode()+b'\n')
            out, err = proc.communicate(timeout=5)
            assert not err, err[-200:]
            return proc.returncode, json.loads(out) if out else None
        finally:
            stop(proc)


def check_crash():
    with isolated(launch=False) as app:
        screen(app,'write','before-crash')
        launcher, _ = start(app)
        try:
            def after_commit(request, forward):
                reply = forward()
                if request['op'] == 'send':
                    assert request['chat'] == 5 and request['body'] == EVENING
                    assert reply['ok'] and reply['revision'] == 2
                    return None
                return reply
            code, _ = run_window(app,'send',after_commit)
            assert code == -signal.SIGKILL
            assert app.req('status')['messages'] == 100001
            assert app.req('messages',chat=5,limit=1)['messages'][0]['body'] == EVENING
        finally:
            stop(launcher)
        wait_until(lambda: closed(app))
        opened, drafts, _, _ = screen(app,'read','after-crash','dark')
        assert opened == 5 and drafts == {1:WINE}, 'the sent message reappeared in the editor'


def check_two_windows():
    with isolated(launch=False) as app:
        launcher, _ = start(app)
        try:
            raced = False
            followup = '  E a sobremesa?'
            def other_editor(request, forward):
                nonlocal raced
                if request['op'] == 'compose' and request['chat'] == 1 and not raced:
                    raced = True
                    # The first window has already composed its reply against version zero.
                    # Finish a send and another edit in the second window before that save.
                    second = launch(app,'overlap',app.socket)
                    try:
                        out, err = second.communicate(timeout=6)
                        assert second.returncode == 0, (second.returncode, err[-200:])
                        report = json.loads(out)
                        assert report['saved'] and report['saves'] == 2, report['saves']
                        verify_png(app.home/'overlap.png','1180x760')
                    finally:
                        stop(second)
                    refusal = forward()
                    assert refusal['error'] == 'stale'
                    return refusal
                return forward()
            code, result = run_window(app,'write',other_editor)
            assert raced and code == 1 and not result['saved']
            assert {x['chat']:x['body'] for x in result['composers']} == {1:WINE,5:EVENING}
            assert app.req('status')['messages'] == 100001
            assert app.req('messages',chat=1,limit=1)['messages'][0]['body'] == 'Reserva para as oito.'
            assert app.req('resume')['composers'] == [
                dict(chat=1, body=followup, revision=3, sent_revision=1), dict(chat=5, body=EVENING, revision=1)]
        finally:
            stop(launcher)
        wait_until(lambda: closed(app))
        _, drafts, _, _ = screen(app,'read','after-race','dark')
        assert drafts == {1:followup,5:EVENING}


def check_quick_followup(edited):
    """Two signed windows share a clean editor. The first never sees the empty save."""
    with isolated(launch=False) as app:
        screen(app,'write','before-follow')
        launcher, _ = start(app)
        try:
            loaded = sent = False
            polls = 0
            def on_poll(request, forward):
                nonlocal loaded, sent, polls
                if request['op'] == 'messages' and request['chat'] == 5:
                    loaded = True
                if loaded and not sent and request['op'] == 'changes':
                    polls += 1
                    if polls == 2:
                        second = launch(app,'edited' if edited else 'send',app.socket)
                        try:
                            out, err = second.communicate(timeout=6)
                            assert second.returncode == 0, (second.returncode, err[-200:])
                            assert json.loads(out)['saved']
                        finally:
                            stop(second)
                        assert app.req('resume')['composers'] == [
                            dict(chat=1,body='',revision=2,sent_revision=1),
                            dict(chat=5,body=NEXT,revision=3,sent_revision=1)]
                        sent = True
                return forward()
            code, result = run_window(app,'follow',on_poll)
            assert sent and code == 0 and result['saved'] and result['saves'] == 0
            drafts = {r['chat']: r['body'] for r in result['composers'] if r['body']}
            assert drafts == {5:NEXT}, 'the first window is still showing an already sent draft'
            assert app.req('status')['messages'] == 100002
            expected = EVENING + (' depois do jantar.' if edited else '')
            assert app.req('messages',chat=5,limit=1)['messages'][0]['body'] == expected
        finally:
            stop(launcher)
        wait_until(lambda: closed(app))


if __name__ == '__main__':
    check_crash()
    print('Forced exit after commit and before acknowledgment. One message, no duplicate draft.')
    check_two_windows()
    print('Two signed offscreen windows. Older save refused, new reply preserved exactly.')
    check_quick_followup(edited=False)
    check_quick_followup(edited=True)
    print('An untouched editor followed a send and immediate typing, with or without a last edit.')
    (ART/'interrupted.json').write_text(json.dumps(dict(
        duplicate_after_crash=False, windows=2, send_during_save=True, stale_edit_blocked=True,
        quick_followup_restored=True, edited_before_send=True
    ), indent=2)+'\n')
