"""Copy the files listed in kit-files.txt into a kit that is being staged."""
import os
from pathlib import Path
import stat
import sys

ROOT = Path(__file__).resolve().parents[1]


def listed(root=ROOT):
    lines = (root / 'packaging/kit-files.txt').read_text().splitlines()
    names = [line for line in lines if line and not line.startswith('#')]
    for name in names:
        if name.startswith('/') or any(part in ('', '.', '..') for part in name.split('/')):
            raise SystemExit('kit-files.txt: %r must be a plain path to one file' % name)
    if not names or len(set(names)) != len(names):
        raise SystemExit('kit-files.txt must list each file once')
    return names


def copy(out, root=ROOT):
    # Honor a stricter caller, but never ship files that other users can change.
    os.umask(os.umask(0o022) | 0o022)
    for name in listed(root):
        source = root / name
        if not source.exists() or source.resolve() != root.resolve() / name or not stat.S_ISREG(source.stat().st_mode):
            raise SystemExit('kit-files.txt: %s must be a regular file, not a link' % name)
        target = Path(out) / name
        target.parent.mkdir(parents=True, exist_ok=True)
        with target.open('xb') as f:
            f.write(source.read_bytes())


if __name__ == '__main__':
    if len(sys.argv) != 2:
        raise SystemExit('usage: kit_files.py FOLDER')
    copy(sys.argv[1])
