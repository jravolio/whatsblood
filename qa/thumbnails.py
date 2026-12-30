"""Attachment previews and captions in the signed app, from synthetic files only.

Writes a photo, a two-page PDF and a file of another kind straight into a disposable archive's private
clip store, then runs the `thumbnails` probe in light and dark, in Portuguese and English. The probe
checks the Send button, the separate caption editor, and a historical attachment missing from disk.
"""
import json
from pathlib import Path
import struct
import zlib

from desktop import bundle_executable, probe, verify_png
from harness import ART, isolated, wait_until
from headless import closed

PHOTO, PDF, OTHER = 'ab' * 16, 'cd' * 16, 'ef' * 16


def png(w, h):
    """Red, green and blue thirds from left to right, with a soft fade to the bottom."""
    rows = bytearray()
    for y in range(h):
        rows.append(0)
        for x in range(w):
            third = 3 * x // w
            shade = 255 - 120 * y // h
            rows += bytes((shade if third == 0 else 0, shade if third == 1 else 0, shade if third == 2 else 0))

    def chunk(kind, data):
        return struct.pack('>I', len(data)) + kind + data + struct.pack('>I', zlib.crc32(kind + data) & 0xffffffff)
    return (b'\x89PNG\r\n\x1a\n' + chunk(b'IHDR', struct.pack('>IIBBBBB', w, h, 8, 2, 0, 0, 0))
            + chunk(b'IDAT', zlib.compress(bytes(rows), 9)) + chunk(b'IEND', b''))


def pdf(pages):
    """US Letter pages with a red band across the top and a line of text."""
    objects = ['<< /Type /Catalog /Pages 2 0 R >>', None, '<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica >>']
    kids = []
    for n in range(pages):
        text = f'1 0 0 rg 0 692 612 100 re f 0 0 0 rg BT /F1 28 Tf 72 600 Td (Lisboa, dia {n + 1}) Tj ET'
        objects.append(f'<< /Length {len(text)} >>\nstream\n{text}\nendstream')
        objects.append(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 612 792] /Contents {len(objects)} 0 R '
                       '/Resources << /Font << /F1 3 0 R >> >> >>')
        kids.append(f'{len(objects)} 0 R')
    objects[1] = f'<< /Type /Pages /Kids [{" ".join(kids)}] /Count {pages} >>'
    out = bytearray(b'%PDF-1.4\n')
    offsets = []
    for i, body in enumerate(objects, 1):
        offsets.append(len(out))
        out += f'{i} 0 obj\n{body}\nendobj\n'.encode()
    xref = len(out)
    out += f'xref\n0 {len(objects) + 1}\n0000000000 65535 f \n'.encode()
    for at in offsets:
        out += f'{at:010d} 00000 n \n'.encode()
    out += f'trailer\n<< /Size {len(objects) + 1} /Root 1 0 R >>\nstartxref\n{xref}\n%%EOF\n'.encode()
    return bytes(out)


CASES = (('820x520', 'light', 'pt'), ('820x520', 'dark', 'en'),
         ('1180x760', 'light', 'en'), ('1180x760', 'dark', 'pt'))


def exercise(app, run, artifacts, size, theme, language, photo):
    folder = Path(app.env['WBLOOD_DATA_HOME']) / 'clips'
    folder.mkdir(parents=True, mode=0o700)
    folder.parent.chmod(0o700)
    files = {f'{PHOTO}.png': photo, f'{PDF}.pdf': pdf(2), f'{OTHER}.key': b'PK\x03\x04 not a real deck'}
    for name, contents in files.items():
        path = folder / name
        path.write_bytes(contents)
        path.chmod(0o600)
    env = dict(app.env, WBLOOD_SCENE='thumbnails', WBLOOD_LANGUAGE=language, WBLOOD_THEME=theme, WBLOOD_SIZE=size)
    env.pop('WBLOOD_VOICE', None)
    out = app.home / f'thumbnails-{theme}-{size}.json'
    data = run(env, out)
    paths = [out]
    for shot in ('staged', 'bubbles'):
        path = Path(f'{out}.{shot}.png')
        verify_png(path, size)
        paths.append(path)
    assert {p.name for p in folder.iterdir()} == set(files)
    for name, contents in files.items():
        assert (folder / name).read_bytes() == contents, name
    assert app.sql('pragma quick_check') == [('ok',)]
    rows = app.sql("select a.token, coalesce(c.caption, '') from wblood_attachments a "
                   'left join wblood_captions c on a.message=c.rowid order by a.message')
    assert rows == [(PHOTO, 'Pôr do sol 🌅 em Cascais'), (PDF, ''), (OTHER, ''), ('01' * 16, '')], rows
    names = {c['name'] for c in data['checks']}
    for name in ('staged_photo_has_preview', 'caption_editor_is_its_own', 'file_0_sent_once_with_its_caption',
                 'file_0_bubble_shows_picture_and_caption', 'file_1_bubble_shows_first_page',
                 'missing_file_cannot_send', 'file_3_bubble_shows_name', 'paste_opens_confirmation',
                 'pasted_picture_preserves_the_reply', 'caption_alone_does_not_send'):
        assert name in names, name
    artifacts.mkdir(parents=True, exist_ok=True)
    for path in paths:
        (artifacts / path.name).write_bytes(path.read_bytes())
    return data['checks']


def thumbnails():
    results = []
    photo = png(1200, 800)
    for size, theme, language in CASES:
        with isolated(launch=False) as app:
            app.db = Path(app.env['WBLOOD_DATA_HOME']) / 'whatsblood.sqlite'

            def run(env, out):
                data = probe(bundle_executable(), env, out)
                wait_until(lambda: closed(app))
                return data

            results.extend(exercise(app, run, ART, size, theme, language, photo))
    (ART / 'thumbnails.json').write_text(json.dumps(results, indent=2) + '\n')


if __name__ == '__main__':
    thumbnails()
