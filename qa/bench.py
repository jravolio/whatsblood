"""Measure the actual command line, archive and optional native probe under contention."""
import argparse
import concurrent.futures
import json
import math
import os
import platform
import re
import signal
import subprocess
import threading
import time
from pathlib import Path

from desktop import bundle_executable
from harness import ART, BUILD, ROOT, isolated, stop, wait_until
from headless import closed, session, start

CLOCK = time.perf_counter_ns
SEARCHES = ['café aurora', 'silkneedle', 'the', 'a', 'cafe', 'tomorrow', 'quietlock', 'vanishedink']


def stats(samples):
    assert samples
    values = sorted(samples)
    def percentile(p):
        return round(values[math.ceil(p * len(values)) - 1] / 1e6, 3)
    return dict(n=len(samples), p50=percentile(.5), p95=percentile(.95),
                p99=percentile(.99), max=percentile(1))


def rss_kib(pid):
    # On Linux, ps -p reads every process.
    pick = '-q' if platform.system() == 'Linux' else '-p'
    return int(subprocess.check_output(['/bin/ps', '-o', 'rss=', pick, str(pid)], text=True))


def agent(app, index, ready, rounds, finish, launched):
    ready.wait(timeout=10)
    calls = []
    # Each call starts a new native CLI process, which is how an agent uses the tool.
    # Stagger the query mix, not the start. Verify results even in a benchmark run.
    while len(calls) < rounds or not finish.is_set():
        i = len(calls)
        q = SEARCHES[(i + 3 * index) % len(SEARCHES)]
        start = CLOCK()
        result = app.cli('search', q, '--limit', 25)
        end = CLOCK()
        hits = result['messages']
        if q in ('quietlock', 'vanishedink'):
            assert not hits
        if q in ('café aurora', 'silkneedle'):
            assert len(hits) == (25 if q == 'café aurora' else 1)
        assert all(m['chat'] != 3 for m in hits)
        calls.append((q, start, end, len(hits)))
        launched.set()
        if i % 8 == 3:
            assert app.cli('messages', '--chat', 2, '--limit', 12)['messages']
        time.sleep(0.012)
    return calls


def measure(app, rounds, ui, packaged_pid=None):
    status = app.cli('status')
    assert status['messages'] == 100000
    pid = packaged_pid or app.daemon.pid
    cpu = (subprocess.check_output(['sysctl', '-n', 'machdep.cpu.brand_string'], text=True).strip()
           if platform.system() == 'Darwin' else platform.machine())
    result = dict(platform=platform.platform(), cpu=cpu,
        rows=status['messages'], chats=status['chats'], seed_bytes=app.db.stat().st_size,
        engine_ready_rss_kib=rss_kib(pid), cli_workers=3,
        client='./wblood --once' if packaged_pid else 'build/wblood')
    # A quiet, warm engine sample for context. Subprocess startup is included.
    solo = []
    for q in SEARCHES * 3:
        t = CLOCK()
        app.cli('search', q, '--limit', 25)
        solo.append(CLOCK() - t)
    result['solo_search_ms'] = stats(solo)
    ready = threading.Barrier(4)
    finish = threading.Event()
    launches = [threading.Event() for i in range(3)]
    rss = []
    probe = None
    with concurrent.futures.ThreadPoolExecutor(3) as pool:
        jobs = [pool.submit(agent, app, i, ready, rounds, finish, launches[i]) for i in range(3)]
        try:
            t0 = CLOCK()
            ready.wait(timeout=10)
            assert all(e.wait(timeout=5) for e in launches)
            if ui:
                report = app.home / 'native.json'
                env = dict(app.env, WBLOOD_PROBE=str(report), WBLOOD_LANGUAGE='pt')
                t_ui = CLOCK()
                log = app.home / 'timings.log'
                with log.open('wb') as out:
                    command = [bundle_executable(), '--attach'] if packaged_pid else [BUILD/'WhatsBloodUI']
                    probe = subprocess.Popen(['/usr/bin/time', '-l', *command], env=env,
                                             stdout=subprocess.DEVNULL, stderr=out, start_new_session=True)
                    while probe.poll() is None:
                        if CLOCK() - t_ui > 120e9:
                            raise TimeoutError('UI probe timed out')
                        rss.append(rss_kib(pid))
                        time.sleep(.10)
                t_end = CLOCK()
                stderr = log.read_text(errors='replace')
                result['probe_ms'] = round((t_end-t_ui) / 1e6, 2)
                for label in ('maximum resident set size', 'peak memory footprint'):
                    match = re.search(r'(\d+)\s+' + label, stderr)
                    if match:
                        result['ui_' + label.replace(' ','_') + '_bytes'] = int(match[1])
                assert report.is_file(), (probe.returncode, stderr[-500:])
                result['ui'] = json.loads(report.read_text())
                if probe.returncode or not result['ui']['ok']:
                    (ART / 'failed-native-probe.json').write_text(report.read_text())
                    raise AssertionError(('see artifacts/failed-native-probe.json', stderr[-500:]))
            else:
                for k in range(24):
                    rss.append(rss_kib(pid))
                    if k % 4 == 0:
                        assert app.req('incoming', chat=1, sender='Rui', body='While searching')['ok']
                    time.sleep(.04)
        finally:
            finish.set()
            # /usr/bin/time is a wrapper. Stop the UI in its private process group too.
            if probe is not None and probe.poll() is None:
                try:
                    os.killpg(probe.pid, signal.SIGTERM)
                except ProcessLookupError:
                    pass
            stop(probe)
        groups = [job.result(timeout=60) for job in jobs]
        t1 = CLOCK()
    all_calls = [c for group in groups for c in group]
    result.update(engine_sampled_high_rss_kib=max(rss + [rss_kib(pid)]),
                  engine_end_rss_kib=rss_kib(pid),
                  concurrent_phase_ms=round((t1 - t0) / 1e6, 2),
                  concurrent_search_ms=stats([end - start for _, start, end, _ in all_calls]),
                  concurrent_by_query_ms={q:stats([b-a for word,a,b,_ in all_calls if word==q])
                                          for q in SEARCHES},
                  worker_counts=[len(group) for group in groups],
                  query_hit_counts={q:sum(n for word,_,_,n in all_calls if word==q) for q in SEARCHES})
    if ui:
        result['searches_during_probe'] = [sum(t_ui <= t <= t_end for _,t,_,_ in g) for g in groups]
        assert min(result['searches_during_probe']) > 0
    assert app.sql('PRAGMA quick_check') == [('ok',)]
    return result


def measure_bundle(app, rounds):
    # Keep one signed session throughout. Exercise the exact command documented for an
    # agent that cannot assume the desktop is open, including the launcher's safety checks.
    launcher, ids = start(app)
    supervisor, engine = ids
    try:
        app.db = Path(app.env['WBLOOD_DATA_HOME']) / 'whatsblood.sqlite'
        app.client = (ROOT / 'wblood', '--once')
        data = measure(app, rounds, True, engine)
        assert session(app, launcher) == ids, 'a command replaced the shared engine'
        data.update(supervisor_rss_kib=rss_kib(supervisor), headless_rss_kib=rss_kib(launcher.pid))
    finally:
        stop(launcher)
    wait_until(lambda: closed(app), timeout=10)
    return data


if __name__ == '__main__':
    args = argparse.ArgumentParser(description=__doc__)
    args.add_argument('--ui', action='store_true')
    args.add_argument('--bundle', action='store_true', help='Use the signed UI, supervisor and ./wblood --once')
    args.add_argument('--rounds', type=int, default=96)
    opts = args.parse_args()
    if not 8 <= opts.rounds <= 5000:
        args.error('--rounds must be between 8 and 5000')
    ART.mkdir(exist_ok=True)
    with isolated(launch=not opts.bundle) as instance:
        metrics = measure_bundle(instance, opts.rounds) if opts.bundle else measure(instance, opts.rounds, opts.ui)
    out = ART / ('bench-kit.json' if opts.bundle else 'bench.json' if opts.ui else 'bench-engine.json')
    out.write_text(json.dumps(metrics, ensure_ascii=False, indent=2)+'\n')
    print(json.dumps({k:v for k,v in metrics.items() if k != 'ui'}, ensure_ascii=False, indent=2))
    print(out)
