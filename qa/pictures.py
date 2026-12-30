"""Verify the edges of a photo after storage, decoding, Metal rendering and PNG output."""
import json
import struct
import subprocess

from desktop import bundle_executable, invoke, verify_png
from harness import ART, isolated, wait_until
from headless import closed


def samples(png, tool, reference, width, height):
    with png.open('rb') as f:
        f.seek(16)
        pw, ph = struct.unpack('>II', f.read(8))
    density = pw / width
    iw, ih = reference['width'], reference['height']
    scale = min(2 if reference['legacy'] else 1.65, (width - 48) / iw, (height - 144) / ih)
    coords = []
    for mark in reference['samples']:
        coords.extend((pw/2 + density*scale*(mark['x'] - iw/2),
                       ph/2 + density*scale*(mark['y'] - ih/2)))
    # Legacy data only has its circular thumbnail. Its corner must remain transparent.
    coords.extend((pw/2, ph/2, pw/2 - density*scale*iw*0.46, ph/2 - density*scale*ih*0.46, 2, ph/2))
    raw = subprocess.check_output([tool, png, *[str(round(n)) for n in coords]], text=True)
    colors = [list(map(int, row.split())) for row in raw.splitlines()]
    assert len(colors) == len(reference['samples']) + 3
    for mark, rgb in zip(reference['samples'], colors):
        assert all(abs(a-b) <= 5 for a,b in zip(mark['rgb'], rgb)), (png.name, mark, rgb)
    center, corner, outside = colors[-3:]
    assert center != outside, (png.name, 'empty frame')
    assert (corner == outside) == reference['legacy'], (png.name, corner, outside)
    return len(reference['samples'])


def verify():
    dest = ART/'pictures'
    dest.mkdir(exist_ok=True, parents=True)
    tool = dest/'pixels'
    subprocess.run(['/usr/bin/clang', '-fobjc-arc', '-Wall', '-Wextra', '-Werror',
                    '-framework', 'AppKit', 'qa/pixels.m', '-o', tool], check=True)
    results = {}
    for shape in ('portrait', 'landscape', 'legacy'):
        with isolated(launch=False) as app:
            home = app.env['WBLOOD_DATA_HOME']
            ref = json.loads(subprocess.check_output(['./qa/clips.sh', 'owner', home, shape]))
            assert ref['legacy'] == (shape == 'legacy')
            assert len(ref['samples']) == (0 if ref['legacy'] else 8)
            for theme,w,h in [('light',820,520), ('dark',1512,948)]:
                png = dest/f'{theme}-{shape}.png'
                with_path = app.home / png.name
                env = dict(app.env, WBLOOD_SNAPSHOT=str(with_path), WBLOOD_LANGUAGE='pt',
                           WBLOOD_SIZE=f'{w}x{h}', WBLOOD_THEME=theme, WBLOOD_SCENE='myPicture')
                env.pop('WBLOOD_VOICE', None)
                invoke(bundle_executable(), env)
                wait_until(lambda: closed(app))
                verify_png(with_path, f'{w}x{h}')
                results[png.name] = samples(with_path, tool, ref, w, h)
                png.write_bytes(with_path.read_bytes())
    print('Signed app, six full windows,', sum(results.values()), 'edge samples and two old thumbnails.')
    (dest/'checks.json').write_text(json.dumps(results, indent=2)+'\n')


if __name__ == '__main__':
    verify()
