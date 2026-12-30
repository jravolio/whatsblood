"""Three native CLI clients submit suggestions while the owner scrolls and types."""
from concurrent.futures import ThreadPoolExecutor
import json
from pathlib import Path
import shutil
import subprocess
import threading
import time

from bench import CLOCK, SEARCHES, rss_kib, stats
from desktop import verify_png
from harness import ART, BUILD, isolated, stop

# Only the test harness watches the private synthetic database for this marker.
# The agent's search and chat results must never contain it.
MARKER = 'RascunhoZéfiro'
OWNER = MARKER + ' 🌿  '
CONTINUED = 'Volto às oito.'
TASKS = ((1, 'Airport', 'Dois toques na campainha.'),
         (2, 'Lunch', 'Reserva para oito pessoas.'),
         (12, 'Jacket', 'Fica perto da farmácia.'))


def client(app, task, start, offer, done):
    chat, name, suggestion = task
    times = []
    receipt = None
    start.wait(timeout=10)
    while not done.is_set():
        word = SEARCHES[(len(times) + chat) % len(SEARCHES)]
        before = CLOCK()
        rows = app.cli('search', word, '--limit', 25)['messages']
        times.append(CLOCK() - before)
        if word in ('quietlock', 'vanishedink'):
            assert not rows
        if word in ('café aurora', 'silkneedle'):
            assert len(rows) == (25 if word == 'café aurora' else 1)
        assert all(m['chat'] != 3 for m in rows)
        if offer.is_set() and receipt is None:
            # The caller supplies no human draft to the three clients.
            assert not app.cli('search', MARKER)['messages']
            history = app.cli('messages', '--chat', chat, '--limit', 10)
            assert MARKER not in json.dumps(history, ensure_ascii=False)
            assert MARKER not in json.dumps(app.cli('chats', '--limit', 100), ensure_ascii=False)
            meta = ['--agent', name, '--key', 'coexist-1']
            args = ['draft', '--chat', chat, '--revision', history['revision'], *meta]
            first = app.cli(*args, stdin=suggestion)
            assert first == app.cli(*args, stdin=suggestion)
            receipt = app.cli('proposal', *meta)
            assert (receipt['id'], receipt['state'], receipt['chat'], receipt['body']) == (
                first['id'], 'pending', chat, suggestion)
        done.wait(.012)
    assert receipt is not None and len(times) > 1
    return times, receipt['id']


def exercise(app, executable, output, theme, size):
    initial = app.cli('status')
    assert initial['synthetic'] and initial['messages'] == 100000
    sent = app.sql('select count(*) from messages where mine = 1')
    untouched = app.sql('select id, unread from chats where id in (12, 3) order by id')
    report = app.home / f'coexist-{theme}-{size}.json'
    env = dict(app.env, WBLOOD_PROBE=str(report), WBLOOD_SCENE='coexist',
               WBLOOD_THEME=theme, WBLOOD_SIZE=size, WBLOOD_LANGUAGE='pt' if theme == 'light' else 'en')
    env.pop('WBLOOD_VOICE', None)
    start, offer, done = threading.Barrier(4), threading.Event(), threading.Event()
    samples = []
    with ThreadPoolExecutor(3) as pool:
        workers = [pool.submit(client, app, t, start, offer, done) for t in TASKS]
        ui = None
        try:
            start.wait(timeout=10)
            deadline = time.monotonic() + 100
            # No stdio pipe can fill and stall the process while we sample it.
            with (app.home / 'coexist.log').open('wb') as log:
                ui = subprocess.Popen([executable], env=env, stdout=log, stderr=log)
                while ui.poll() is None:
                    if time.monotonic() > deadline:
                        raise TimeoutError('coexist probe timed out')
                    if not offer.is_set() and app.sql('select body from wblood_composers where chat=2') == [(OWNER,)]:
                        offer.set()
                    for worker in workers:
                        if worker.done():
                            worker.result()
                    samples.append(rss_kib(app.daemon.pid))
                    time.sleep(.05)
        finally:
            done.set()
            stop(ui)
        if not report.is_file():
            raise AssertionError((ui.returncode, (app.home / 'coexist.log').read_text(errors='replace')[-500:]))
        data = json.loads(report.read_text())
        failed = [row for row in data['checks'] if not row['ok']]
        assert ui.returncode == 0 and data['ok'] and not failed, (ui.returncode, failed)
        assert offer.is_set(), 'the owner never saved the private draft'
        groups = [worker.result(timeout=8) for worker in workers]
    assert len({r for _, r in groups}) == 3
    assert app.sql('select count(*) from messages where mine = 1') == sent
    assert app.sql('select id, unread from chats where id in (12, 3) order by id') == untouched
    assert app.sql('select chat, body from wblood_composers where body != ? order by chat', '') == [(2, OWNER + CONTINUED)]
    assert app.sql('select chat, state from drafts order by chat') == [(1, 'pending'), (2, 'pending'), (12, 'pending')]
    assert app.cli('search', MARKER)['messages'] == []
    assert app.sql('pragma quick_check') == [('ok',)]
    image = Path(f'{report}.png')
    verify_png(image, size)
    results = dict(owner_checks=len(data['checks']), searches_by_client=[len(t) for t, _ in groups],
                   search_ms=stats([v for t, _ in groups for v in t]), engine_peak_kib=max(samples),
                   proposals=3, outgoing=0, owner_text_kept=True, timings_us=data['timings_us'])
    output.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(image, output / image.name)
    shutil.copyfile(report, output / report.name)
    return results


def main(executable=BUILD / 'WhatsBloodUI', output=ART):
    results = []
    for theme, size in [('light', '820x520'), ('dark', '1180x760')]:
        with isolated() as app:
            result = exercise(app, executable, output, theme, size)
            print(theme, size, json.dumps(result), flush=True)
            results.append(result)
    (output / 'coexist.json').write_text(json.dumps(results, indent=2) + '\n')


if __name__ == '__main__':
    main()
