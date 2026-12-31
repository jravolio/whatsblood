"""Window-free session, engine death and recovery, CLI and OS checks."""
import argparse
import json
import os
from pathlib import Path
import signal
import subprocess
import sys
import time

from harness import ART, BUILD, ROOT, isolated, stop, wait_until
from desktop import verify_png


def session(app, launcher):
    path = Path(app.env['WBLOOD_DATA_HOME']) / 'whatsblood.lock'
    if not path.exists():
        return None
    cols = path.read_text().split()
    if len(cols) < 10 or cols[0] != 'wblood1' or cols[1] != str(launcher.pid):
        return None
    supervisor, engine = int(cols[4]), int(cols[7])
    if supervisor < 2 or engine < 2:
        return None
    return supervisor,engine


def ready(app, launcher, old=None):
    if launcher.poll() is not None:
        raise AssertionError(('launcher unexpectedly stopped', launcher.stderr.read()[-500:]))
    ids = session(app, launcher)
    if not ids or ids[1] == old:
        return False
    try:
        return ids if app.req('status', agent_port=True)['ok'] else False
    except (OSError,AssertionError):
        return False


def closed(app):
    return not any(Path(app.socket + suffix).exists() for suffix in ('','.agent','.lock'))


def start(app):
    p = subprocess.Popen([ROOT/'scripts/headless'], env=app.env, stdout=subprocess.PIPE,
                         stderr=subprocess.PIPE, text=True)
    try:
        ids = wait_until(lambda: ready(app,p), timeout=12, fail='no packaged session')
    except BaseException:
        stop(p)
        raise
    return p,ids


def main(attach=True):
    linux = sys.platform == 'linux'
    if attach and linux:
        raise SystemExit('Attaching the native window needs macOS. Pass --no-window on Linux.')
    ART.mkdir(exist_ok=True)
    with isolated(launch=False) as app:
        launcher, (supervisor, engine) = start(app)
        try:
            helpers = BUILD if linux else BUILD/'WhatsBlood.app'/'Contents'/'Helpers'
            cli = helpers/'wblood'
            assert (helpers/'wblood-engine').is_file()
            def cmd(*args,body=''):
                v = subprocess.run([cli,*args],input=body,text=True,env=app.env,timeout=6,
                                   check=True,capture_output=True)
                return json.loads(v.stdout)
            status = cmd('status')
            assert status['synthetic'] and status['messages'] == 100000
            assert status == json.loads(subprocess.check_output([ROOT/'wblood','status'],env=app.env))
            assert status == app.cli('status')
            db = Path(app.env['WBLOOD_DATA_HOME']) / 'whatsblood.sqlite'
            assert db.stat().st_mode & 0o077 == 0
            assert Path(app.socket).stat().st_mode & 0o077 == 0
            assert Path(app.socket+'.agent').stat().st_mode & 0o077 == 0
            args = ['draft','--chat','1','--revision','1','--agent','Review','--key','abc']
            d = cmd(*args,body='Chego quinta!')
            assert d['ok']
            # Another launch must not replace the live archive or socket.
            again = subprocess.run([ROOT/'scripts/headless'],env=app.env,timeout=10,capture_output=True)
            assert again.returncode == 75, again.returncode
            assert app.req('drafts', chat=1)['drafts'][0]['id'] == d['id']
            # Only ever stop this test's disposable engine. Verify PID, parent, exact executable
            # and the random temporary path on its command line. On Linux, ps -p reads every process.
            command = subprocess.check_output(['/bin/ps','-ww','-q' if linux else '-p',str(engine),'-o','ppid=,command='],
                                              text=True).split(None,1)
            assert int(command[0]) == supervisor
            assert command[1].startswith(str(helpers/'wblood-engine') + ' --db ')
            assert app.home.name in command[1]
            os.kill(engine,signal.SIGKILL)
            t = time.monotonic()
            new_supervisor,new_engine = wait_until(lambda:ready(app,launcher,old=engine),
                                                  timeout=12,fail='engine did not recover')
            assert new_supervisor == supervisor and new_engine != engine
            recovery = round((time.monotonic() - t) * 1000)
            assert cmd('status')['store'] == status['store']
            assert cmd(*args,body='Chego quinta!') == d
            assert len(app.req('drafts',chat=1)['drafts']) == 1
            assert app.req('approve',id=d['id'],revision=1)['ok']
            assert cmd('messages','--chat','1','--limit','1')['messages'][-1]['body'] == 'Chego quinta!'
            # A user can join a headless session without starting a second engine.
            if attach:
                shot = app.home / 'window.png'
                subprocess.run([ROOT/'scripts/window','1'],check=True,timeout=20,
                               env=dict(app.env,WBLOOD_SNAPSHOT=str(shot),WBLOOD_SIZE='1180x760'))
                verify_png(shot,'1180x760')
            assert session(app, launcher) == (new_supervisor,new_engine)
        finally:
            stop(launcher)
        wait_until(lambda:closed(app),timeout=10,fail='sockets left on quit')
        restarted,_ = start(app)
        try:
            assert cmd('status')['store'] == status['store']
            assert cmd('status')['messages'] == 100001
            assert not app.req('approve',id=d['id'],revision=1)['ok']
        finally:
            stop(restarted)
        wait_until(lambda:closed(app),timeout=10)
        state = dict(ready=True,headless=True,crash_recovery_ms=recovery,store_survived=True,
                     approved_once=True,second_launch_refused=True,clean_shutdown=True,attach_tested=attach)
        (ART/'headless.json').write_text(json.dumps(state,indent=2)+'\n')
        print(json.dumps(state))


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-window',action='store_true',help='skip attaching the native renderer')
    main(attach=not parser.parse_args().no_window)
