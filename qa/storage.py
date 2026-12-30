"""The storage pages against real files, on a throwaway archive kept in its own data folder.

Files of known sizes go into WBLOOD_DATA_HOME/clips, each with the message the app would have sent for it.
One message's file is missing and chat 12, which holds one, is locked. The probe drives the pages by
clicks and writes down what they count. Compare that with the folder on both sides of a lock."""
import json
import secrets
import sys
from pathlib import Path
import harness
from desktop import probe, snapshot

LOCKED, RESTRICTED, LOCKS = 12, 3, 2
SHOTS = harness.ART / 'storage'
KINDS = ('photos', 'videos', 'audio', 'documents')
# chat, label, extension, kind, bytes. A size of None leaves the file out, as if it was deleted.
FILES = [
    (1, '📷 praia.jpg', 'jpg', 'photos', 300_000),
    (1, '🎙 0:02', 'm4a', 'audio', 40_000),
    (1, '📎 relatorio-anual.pdf', 'pdf', 'documents', 1_200_000),
    (2, '🎥 festa.mov', 'mov', 'videos', 2_500_000),
    (2, '📎 relatorio-mensal.pdf', 'pdf', 'documents', 80_000),
    (2, '📷 mapa.png', 'png', 'photos', 50_000),
    (6, '📎 lista.csv', 'csv', 'documents', 4_000),
    (6, '📎 sumiu.pdf', 'pdf', 'documents', None),
    (LOCKED, '📷 segredo.jpg', 'jpg', 'photos', 700_000),
]
# Unheld files: a recording in progress, the profile photo, and enough others to make the scan take a while.
LOOSE = 3000


def prepare(app):
    data = Path(app.env['WBLOOD_DATA_HOME'])
    clips = data / 'clips'
    clips.mkdir(parents=True, mode=0o700)
    data.chmod(0o700)
    store = app.req('resume')['store']
    def rev(chat): return next(c['revision'] for c in app.req('directory', limit=500)['chats'] if c['id'] == chat)
    def ok(op, **f):
        r = app.req(op, **f); assert r['ok'], (op, f, r); return r
    for chat, label, ext, kind, size in FILES:
        key = secrets.token_hex(16)
        if size is not None:
            with open(clips / f'{key}.{ext}', 'wb') as f: f.truncate(size)
        ok('attach', chat=chat, revision=rev(chat), store=store, body=label, key=key, duration=2 if kind == 'audio' else 0)
    loose = 0
    for name, size in [(f'.{secrets.token_hex(16)}.m4a', 500), ('face.rgba', 1000), ('notes.txt', 999)] + [(f'{secrets.token_hex(16)}.bin', 10) for _ in range(LOOSE)]:
        with open(clips / name, 'wb') as f: f.truncate(size)
        loose += size if name != 'notes.txt' else 0
    for p in clips.iterdir(): p.chmod(0o600)
    ok('manage', action='lock', chat=LOCKED, revision=rev(LOCKED), store=store)
    return loose


def expected(seen, loose):
    """What the summary must say for the chats in `seen`."""
    out = {k: [0, 0] for k in KINDS}
    missing = other = 0
    for chat, _, _, kind, size in FILES:
        if size is None: missing += chat in seen; continue
        if chat in seen: out[kind][0] += 1; out[kind][1] += size
        else: other += size
    return out, missing, other + loose


def said(detail):
    """The probe's own words for what the summary counts."""
    words = dict(w.split('=', 1) for w in detail.split(' ') if '=' in w and not w.startswith('chats'))
    kinds = {k: list(map(int, words[k].split(':'))) for k in KINDS}
    return kinds, int(words['missing']), int(words['other']), int(words['archive']), int(words['total'])


def inventory(folder):
    return {p.name: (s.st_ino, s.st_size, s.st_mtime_ns, s.st_mode)
            for p in folder.iterdir() for s in [p.lstat()]}


def run(theme, size, lang):
    with harness.isolated(launch=False) as app:
        data = Path(app.env['WBLOOD_DATA_HOME'])
        data.mkdir(mode=0o700)
        app.db = data / 'whatsblood.sqlite'
        app.start()
        loose = prepare(app)
        before = inventory(data / 'clips')
        shots = []
        for scene in ('storage', 'storageFiles', 'storageMissing', 'storageSearch', 'storageChats', 'storageChat'):
            shots.append(snapshot(app, SHOTS, 1, theme, scene, size, lang))
        assert len(set(shots)) == len(shots), 'two storage pages look the same'
        env = dict(app.env, WBLOOD_THEME=theme, WBLOOD_SIZE=size, WBLOOD_LANGUAGE=lang, WBLOOD_SCENE='storage')
        out = app.home / 'probe.json'
        checks = probe(harness.BUILD / 'WhatsBloodUI', env, out)['checks']
        def also(name, ok, detail=''): checks.append(dict(name=name, path='file', ok=ok, detail=detail))
        first = next((c for c in checks if c['name'] == 'storage_summary_counts_real_files'), None)
        if first:
            kinds, missing, other, archive, total = said(first['detail'])
            want, lost, unheld = expected({1, 2, 6}, loose)
            also('storage_kinds_match_the_folder', kinds == want, f'{kinds} against {want}')
            also('storage_missing_matches_the_folder', missing == lost, f'{missing} against {lost}')
            also('storage_locked_files_only_add_to_other', other == unheld, f'{other} against {unheld}')
            sqlite = sum((data / n).stat().st_size for n in ('whatsblood.sqlite', 'whatsblood.sqlite-wal', 'whatsblood.sqlite-shm') if (data / n).exists())
            also('storage_archive_is_the_database', 0 < archive <= sqlite * 2 and total == archive + sum(v[1] for v in kinds.values()) + other, f'{archive} of {sqlite}, total {total}')
        else:
            also('storage_summary_was_checked', False)
        lock = next((c for c in checks if c['name'] == 'storage_lock_elsewhere_hides_its_files'), None)
        if lock and lock['ok']:
            kinds, missing, other, _, _ = said(lock['detail'].split(', ', 2)[-1])
            want, lost, unheld = expected({1, 6}, loose)
            also('storage_after_lock_matches_the_folder', (kinds, missing, other) == (want, lost, unheld), f'{kinds} {missing} {other} against {want} {lost} {unheld}')
        else:
            also('storage_lock_was_checked', False)
        also('storage_changes_no_file', inventory(data / 'clips') == before, str(len(before)))
        bad = [c for c in checks if not c['ok']]
        (SHOTS / f'probe-{theme}-{size}-{lang}.json').write_text(json.dumps(checks, ensure_ascii=False, indent=1))
        return not bad, f'{theme} {size} {lang}: {len(checks)} checks, {len(bad)} failed' + ''.join(f'\n   {c["name"]} [{c["path"]}] {c["detail"][:500]}' for c in bad)


if __name__ == '__main__':
    SHOTS.mkdir(parents=True, exist_ok=True)
    good = True
    for spec in (('light', '1180x760', 'pt'), ('dark', '1180x760', 'pt'),
                 ('dark', '820x520', 'en'), ('light', '820x520', 'pt')):
        ok, line = run(*spec)
        good &= ok
        print(line, flush=True)
    sys.exit(not good)
