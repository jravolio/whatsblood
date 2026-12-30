"""Measure whether a packaged session or a CLI action puts WhatsBlood onscreen."""
import argparse
import concurrent.futures
import json
from pathlib import Path
import select
import subprocess
import tempfile
import time

from harness import ART, BUILD, ROOT, isolated, stop, wait_until
from headless import start, closed
from desktop import invoke, verify_png
from bench import rss_kib
from once import run as one_shot


def noconnections(ids):
    # lsof exits 1 with no output when there are no matching files.
    r = subprocess.run(['/usr/sbin/lsof','-nP','-a','-p',','.join(str(p) for p in ids),'-i'],
                       capture_output=True,timeout=10)
    if r.returncode != 1 or r.stdout or r.stderr:
        raise AssertionError(('IP socket check failed',r.returncode,len(r.stdout),len(r.stderr)))


def exercise(attach):
    result = {}
    with isolated(launch=False) as app:
        assert one_shot(app,'search','silkneedle')['messages'][0]['chat']==12
        wait_until(lambda:closed(app))
        result['cold_query_stopped']=True
        wall = time.monotonic()
        launcher,ids = start(app)
        result['session_reopen_ms'] = round((time.monotonic()-wall)*1000,1)
        pids = [launcher.pid,*ids]
        try:
            noconnections(pids)
            def command(*args,body=''):
                cli = subprocess.run([ROOT/'wblood',*args],input=body,text=True,env=app.env,
                                     timeout=7,check=True,capture_output=True)
                payload = json.loads(cli.stdout)
                assert payload['ok']
                return payload
            assert command('status')['synthetic']
            name = 'preview-1'
            checkpoint = app.home / 'changes.json'
            watch = subprocess.Popen([ROOT/'wblood','watch','--checkpoint',checkpoint,'--interval','100'],
                    env=app.env,stdout=subprocess.PIPE,stderr=subprocess.PIPE,bufsize=0)
            try:
                wait_until(checkpoint.exists)
                noconnections(pids+[watch.pid])
                with concurrent.futures.ThreadPoolExecutor(3) as pool:
                    def search(query):
                        for _ in range(12):
                            assert command('search',query,'--limit','3')['messages']
                    jobs=[pool.submit(search,q) for q in ['bottom bell','Friday lunch','silkneedle']]
                    draft = command('draft','--agent','Notes','--key',name,'--chat','12',
                                    '--revision','1',body='One question about Silkneedle.')
                    for job in jobs:
                        job.result(timeout=10)
                wait_until(lambda:json.loads(checkpoint.read_text())['seq']==1)
                assert select.select([watch.stdout], [], [], 5)[0], 'watch did not emit the event'
                item=json.loads(watch.stdout.readline())
                assert item['target']==draft['id'] and item['kind']=='draft'
                assert command('status')['messages']==100000
                result.update(cli_searches=36,observed_proposal=True)
                result['rss_kib']=dict(zip(['launcher','supervisor','engine','watch'],
                                             [rss_kib(p) for p in pids+[watch.pid]]))
                if attach:
                    image=app.home/'hidden.png'
                    invoke(ROOT/'scripts/window',dict(app.env,WBLOOD_SNAPSHOT=str(image),
                            WBLOOD_THEME='dark',WBLOOD_SIZE='1180x760'))
                    verify_png(image,'1180x760')
                result.update(attach_tested=attach)
                assert watch.poll() is None
            finally:
                stop(watch)
        finally:
            stop(launcher)
        wait_until(lambda:closed(app))
        r = subprocess.run([ROOT/'wblood','status'],env=app.env,timeout=5,capture_output=True)
        assert r.returncode==3 and json.loads(r.stderr)['error']=='engine_unavailable'
        assert closed(app)
        result.update(no_ip_sockets=True,disconnected_cli_stays_offline=True)
    return result


def main(attach=True):
    ART.mkdir(exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='wblood-visible-',dir='/tmp') as tmp:
        observer=Path(tmp)/'observer'
        subprocess.run(['/usr/bin/clang','-Wall','-Wextra','-Werror','-fobjc-arc','-O2',
                        ROOT/'qa/visibility.m','-framework','AppKit','-framework','CoreGraphics',
                        '-o',observer],check=True)
        p = subprocess.Popen([observer,str(BUILD.resolve())],stdin=subprocess.PIPE,
                             stdout=subprocess.PIPE,text=True)
        try:
            assert p.stdout.readline().strip()=='ready'
            result = exercise(attach)
            text,_ = p.communicate(input='stop\n',timeout=5)
            state=json.loads(text)
            result.update(state)
            print(json.dumps(result,indent=2))
            (ART/'visibility.json').write_text(json.dumps(result,indent=2)+'\n')
            assert p.returncode==0
        finally:
            stop(p)


if __name__=='__main__':
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--no-window',action='store_true')
    main(not parser.parse_args().no_window)
