"""Drive the Settings sheet against a disposable archive and reopen it in fresh processes."""
import fcntl
import json
from pathlib import Path
import stat

from desktop import bundle_executable, probe
from harness import ART, isolated, wait_until
from headless import closed


def exercise(app, run):
    root = Path(app.env['WBLOOD_DATA_HOME'])
    root.mkdir(mode=0o700, exist_ok=True)
    prefs = root / 'preferences.json'
    legacy = dict(name='Alex from disk', about='Original about', theme='light', language='pt',
                  sounds=False, spell=False, read=False, previews=False)
    prefs.write_text(json.dumps(legacy))
    prefs.chmod(0o600)
    result = []

    def launch(scene, check, suffix=''):
        before = prefs.read_bytes()
        inode = prefs.stat().st_ino
        env = dict(app.env, WBLOOD_SCENE=scene, WBLOOD_SIZE='820x520')
        for key in ('WBLOOD_LANGUAGE', 'WBLOOD_THEME', 'WBLOOD_VOICE'):
            env.pop(key, None)
        info = run(env, app.home / (scene + suffix + '.json'))
        checks = info['checks']
        assert any(c['name'] == check and c['ok'] for c in checks), scene
        result.extend(checks)
        raw = prefs.read_bytes()
        if scene != 'prefs-write':
            assert raw == before and prefs.stat().st_ino == inode, f'{scene} replaced existing settings'
        if scene == 'prefs-corrupt':
            return
        assert stat.S_IMODE(prefs.stat().st_mode) == 0o600
        doc = json.loads(raw)
        assert doc['theme'] == 'dark' and doc['language'] == 'en'
        assert doc['downloads'] and not doc['gifs']
        assert doc['tint'] == doc['wall'] == 'blue' and not doc['alerts']['group']
        assert not doc['spell'] and not doc['previews'] and not doc['read']
        assert doc['name'] == legacy['name'] and doc['about'] == legacy['about']

    launch('prefs-write', 'preferences_write')
    launch('prefs-read', 'preferences_reopen')
    with (root / 'preferences.lock').open('rb') as held:
        fcntl.flock(held, fcntl.LOCK_EX | fcntl.LOCK_NB)
        launch('prefs-busy', 'preferences_busy')
    for label, raw in [('truncated', b'{"name":"incomplete"'), ('empty', b''),
                       ('oversized', b'{}' + b' ' * 65535), ('invalid', b'{"theme":"unknown"}')]:
        prefs.write_bytes(raw)
        launch('prefs-corrupt', 'preferences_corrupt', '-' + label)
    return result


def settings():
    ART.mkdir(exist_ok=True)
    with isolated(launch=False) as app:
        def signed(env, report):
            info = probe(bundle_executable(), env, report)
            wait_until(lambda: closed(app))
            return info
        result = exercise(app, signed)
        (ART / 'preferences.json').write_text(json.dumps(result, indent=2) + '\n')


if __name__ == '__main__':
    settings()
