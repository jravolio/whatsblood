"""One-command access to the signed app, including eventual shutdown and mixed owners."""
import concurrent.futures
import json
from pathlib import Path
import subprocess
import time

from harness import ROOT, ART, isolated, stop, wait_until
from headless import start, closed, session


def run(app, *args, body='', expected=0, env=None):
    cmd = [ROOT/'wblood','--once',*args]
    p = subprocess.run(cmd,env=env or app.env,input=body,capture_output=True,text=True,timeout=45)
    assert p.returncode==expected,(args,p.returncode,p.stderr[:150])
    raw = p.stderr if expected else p.stdout
    assert raw.count('\n')==1,(args,raw[:200])
    assert not (p.stdout if expected else p.stderr)
    data = json.loads(raw)
    assert data['ok']==(expected==0)
    return data


def main():
    ART.mkdir(exist_ok=True)
    with isolated(launch=False) as app:
        wall=time.perf_counter()
        status=run(app,'status')
        cold=(time.perf_counter()-wall)*1000
        assert status['synthetic'] and status['messages']==100000
        wait_until(lambda:closed(app))
        assert run(app,'watch','--timeout','1',expected=69)['error']=='session_required'
        assert run(app,'messages','--chat','3',expected=1)['error']=='restricted'
        assert run(app,'send','--chat','1',expected=2)['error']=='bad_args'
        wait_until(lambda:closed(app))
        names=run(app,'chats','--query','marina costa','--limit','1')
        assert names['has_more']
        t=time.perf_counter()
        hit=run(app,'search','silkneedle')['messages'][0]
        later=(time.perf_counter()-t)*1000
        assert hit['id']==39592
        data=run(app,'messages','--chat','12','--around',str(hit['id']))
        assert data['anchor']==39592 and data['revision']==1

        # Test that keyed concurrent requests can arrive in any order even
        # through immediate cold launches.
        def proposal(i):
            return run(app,'draft','--chat','12','--revision','1','--agent','Travel',
                       '--key','trial'+str(i),body='Amanhã às 17h? '+str(i))
        with concurrent.futures.ThreadPoolExecutor(4) as pool:
            many=list(pool.map(proposal,[0,1,2,2,0,1,1,0]))
        assert len({d['id'] for d in many})==3
        assert many[:3]==[many[4],many[5],many[3]]
        wait_until(lambda:closed(app))
        assert run(app,'status')['seq']==3
        latest=run(app,'proposal','--agent','Travel','--key','trial1')
        assert latest['state']=='pending' and latest['body']=='Amanhã às 17h? 1'
        wait_until(lambda:closed(app))

        launcher,ids=start(app)
        try:
            assert run(app,'status')['store']==status['store']
            assert run(app,'status')['messages']==100000
            assert len(app.req('drafts',chat=12)['drafts'])==3
            # A different database cannot silently join on this socket.
            with isolated(launch=False) as other:
                result=run(app,'status',env=dict(other.env,WBLOOD_SOCKET=app.socket),expected=75)
                assert result['error']=='busy'
            assert run(app,'status')['store']==status['store']
            assert session(app,launcher)==ids
        finally:
            stop(launcher)
        wait_until(lambda:closed(app))
        assert not Path(app.socket+'.agent').exists()
    record=dict(new_archive_ms=round(cold,1),reopen_search_ms=round(later,1),
                cold_drafts=8,distinct_proposals=3,no_duplicate_events=True,
                used_existing_engine=True,stopped_when_idle=True)
    (ART/'once.json').write_text(json.dumps(record,indent=2)+'\n')
    print(json.dumps(record))


if __name__=='__main__':
    main()
