"""Check theme.json in the real window: the original look, the examples, live edits, mistakes and reset."""
from concurrent.futures import ThreadPoolExecutor
import contextlib
import hashlib
import json
import os
from pathlib import Path
import subprocess
import threading

from desktop import probe, verify_png
from harness import ART, BUILD, ROOT, isolated, wait_until

THEMES = ROOT / 'examples/themes'
OUT = ART / 'customization'
SIZE = '1180x760'
# Each offscreen window has its own engine.
WINDOWS = 2


@contextlib.contextmanager
def own_folder(look=None):
    with isolated() as app:
        data = Path(app.env['WBLOOD_DATA_HOME'])
        data.mkdir(mode=0o700, exist_ok=True)
        if look is not None:
            (data / 'theme.json').write_bytes(look)
        yield app, data


def picture(name, theme, look=None, scene='inbox', prepare=None, size=SIZE):
    OUT.mkdir(parents=True, exist_ok=True)
    path = OUT / f'{name}-{theme}.png'
    path.unlink(missing_ok=True)
    with own_folder(look) as (app, data):
        if prepare:
            prepare(data)
        env = dict(app.env, WBLOOD_THEME=theme, WBLOOD_LANGUAGE='en', WBLOOD_SCENE=scene, WBLOOD_SIZE=size,
                   WBLOOD_SNAPSHOT=str(path))
        run = subprocess.run([BUILD / 'WhatsBloodUI'], env=env, text=True, capture_output=True, timeout=60)
        assert run.returncode == 0, (name, run.returncode, run.stderr[-300:])
    return verify_png(path, size)


def checks(name, scene, look=None, prepare=None, theme='light', size=SIZE, after=None):
    OUT.mkdir(parents=True, exist_ok=True)
    with own_folder(look) as (app, data):
        if prepare:
            prepare(data)
        env = dict(app.env, WBLOOD_SCENE=scene, WBLOOD_THEME=theme, WBLOOD_LANGUAGE='en', WBLOOD_SIZE=size)
        report = app.home / f'{name}.json'
        try:
            probe(BUILD / 'WhatsBloodUI', env, report)
        finally:
            if report.is_file():
                (OUT / report.name).write_bytes(report.read_bytes())
        if after:
            after(data)


def example(name):
    return (THEMES / f'{name}.json').read_bytes()


def starter_matches():
    """The file Settings creates, the documented example and the built-in copy are one text."""
    created = []
    checks('create', 'look-create', after=lambda data: created.append((data / 'theme.json').read_bytes()))
    assert created == [example('slate')], 'the created file differs from examples/themes/slate.json'


def original_look():
    """A missing file, the original example and a refused file all give the same inbox."""
    for theme in ('light', 'dark'):
        plain = picture('none', theme)
        assert picture('original', theme, example('original')) == plain, ('original example moved something', theme)
        assert picture('broken', theme, b'{"layout":') == plain, ('a broken file changed the window', theme)


def card_buttons():
    """Selected filters can have white text even when the owner's bubbles are pale."""
    checks('cards', 'look-cards', b'{"light":{"tint":"#1B5FA8","tint_text":"#FFFFFF"}}')


def examples_differ():
    seen = {}
    for name in sorted(p.stem for p in THEMES.glob('*.json')):
        for theme in ('light', 'dark'):
            digest = picture(f'example-{name}', theme, example(name))
            assert digest not in seen, ('two examples look the same', name, theme, seen.get(digest))
            seen[digest] = (name, theme)
    assert len(seen) == 2 * len(list(THEMES.glob('*.json'))), seen
    for theme in ('light', 'dark'):
        picture('custom-look', theme, example('slate'), scene='customLook', size='820x520')


def example_reads_well(name, theme, size):
    checks(f'lint-{name}-{theme}-{size}', 'look-lint', example(name), theme=theme, size=size)


def live_edits(size):
    """Create, edit, break and reset the file from the running window, keeping an older copy safe."""
    def before(data):
        (data / 'theme-old-1.json').write_bytes(b'an older look')

    def after(data):
        assert (data / 'theme-old-1.json').read_bytes() == b'an older look', 'reset replaced an older copy'
        assert json.loads((data / 'theme-old-2.json').read_bytes())['name'] == 'Right', 'reset lost the file'
        assert not (data / 'theme.json').exists()
    checks(f'live-{size}', 'look-live', prepare=before, after=after, size=size)


def edited_elsewhere():
    """Another program saves in two halves while the window is open."""
    look = json.dumps(dict(name='Outside', layout=dict(sidebar_width=400))).encode()
    trouble = []

    def edit(data):
        try:
            wait_until((data / 'ready').exists, timeout=20, fail='the window never opened')
            with (data / 'theme.json').open('wb') as f:
                f.write(look[:20])
                f.flush()
                threading.Event().wait(0.4)
                f.write(look[20:])
        except Exception as e:
            trouble.append(e)

    writer = []

    def prepare(data):
        writer.append(threading.Thread(target=edit, args=(data,)))
        writer[0].start()
    try:
        checks('outside', 'look-outside', prepare=prepare)
    finally:
        writer[0].join()
    assert not trouble, trouble


def kept_between_launches():
    look = json.dumps(dict(name='Compact', layout=dict(sidebar_width=280))).encode()
    checks('kept', 'look-kept', look)


def refused(kind):
    """Files that must never be followed, waited for or read whole."""
    def prepare(data):
        path = data / 'theme.json'
        if kind == 'link':
            (data / 'elsewhere.json').write_bytes(example('compact-inbox'))
            path.symlink_to(data / 'elsewhere.json')
        elif kind == 'pipe':
            os.mkfifo(path)
        elif kind == 'folder':
            path.mkdir()
        else:
            path.write_bytes(b'{}' + b' ' * 32768)
    checks(f'refused-{kind}', 'look-refused', prepare=prepare)


def main():
    text = (ROOT / 'desktop/first_look.blood').read_text()
    assert example('slate').decode() in text, 'desktop/first_look.blood and slate.json differ'
    names = sorted(p.stem for p in THEMES.glob('*.json'))
    jobs = [(starter_matches,), (original_look,), (card_buttons,), (examples_differ,), (edited_elsewhere,), (kept_between_launches,),
            (live_edits, SIZE), (live_edits, '900x620')]
    jobs += [(refused, kind) for kind in ('link', 'pipe', 'folder', 'large')]
    jobs += [(example_reads_well, name, theme, size) for name in names
             for theme in ('light', 'dark') for size in (SIZE, '820x520')]
    failures = []
    with ThreadPoolExecutor(WINDOWS) as pool:
        running = [(job, pool.submit(job[0], *job[1:])) for job in jobs]
        for job, result in running:
            label = ' '.join([job[0].__name__, *job[1:]])
            try:
                result.result()
                print('ok', label, flush=True)
            except Exception as e:
                failures.append(label)
                print('FAIL', label, str(e)[:1500], flush=True)
    digest = hashlib.sha256((BUILD / 'WhatsBloodUI').read_bytes()).hexdigest()
    OUT.mkdir(parents=True, exist_ok=True)
    (OUT / 'results.json').write_text(json.dumps(dict(sha256=digest, runs=len(jobs), failures=failures), indent=2) + '\n')
    assert not failures, failures
    print(f'{len(jobs)} customization runs passed')


if __name__ == '__main__':
    main()
