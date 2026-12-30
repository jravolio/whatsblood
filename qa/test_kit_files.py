"""The shared kit list: complete, limited to what it names, and with links that work after unpacking."""
from pathlib import Path
import re
import subprocess
import sys
import tempfile
import unittest

from harness import ROOT

sys.path.insert(0, str(ROOT / 'packaging'))
from kit_files import copy, listed  # noqa: E402


def files(folder):
    return sorted(str(p.relative_to(folder)) for p in folder.rglob('*') if not p.is_dir())


def sources(root):
    folders = ('sdk', 'examples')
    if (root / '.git').exists():
        try:
            p = subprocess.run(['git', 'ls-files', '-z', '--', *folders], cwd=root, capture_output=True, text=True)
        except FileNotFoundError:
            pass
        else:
            if p.returncode == 0 and p.stdout:
                return sorted(p.stdout.split('\0')[:-1])
    # A source archive or a copied checkout may have no Git index at all.
    return sorted(str(p.relative_to(root)) for folder in folders for p in (root / folder).rglob('*')
                  if p.is_file() and p.suffix in ('.py', '.json'))


class KitFiles(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory(prefix='kit files é ')
        self.addCleanup(tmp.cleanup)
        self.root, self.out = Path(tmp.name, 'source'), Path(tmp.name, 'kit')
        self.root.mkdir()
        for name in [*listed(), 'packaging/kit-files.txt']:
            self.write(name, (ROOT / name).read_bytes())

    def write(self, name, data=b'private'):
        path = self.root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def test_stray_files_stay_out(self):
        for name in ('sdk/__pycache__/host.cpython-39.pyc', 'sdk/.DS_Store', 'sdk/local.py', 'plugins.json',
                     'examples/plugins/mine/plugin.json', 'examples/plugins/catch-up/.env', 'docs/notes.md',
                     'examples/plugins/catch-up/__pycache__/main.pyc', 'build/seed.sqlite'):
            self.write(name)
        copy(self.out, self.root)
        self.assertEqual(files(self.out), sorted(listed()))
        for name in listed():
            self.assertEqual((self.out / name).read_bytes(), (ROOT / name).read_bytes())
            self.assertEqual((self.out / name).stat().st_mode & 0o022, 0)

    def test_links_missing_files_and_bad_lists_stop_the_build(self):
        path = self.root / 'sdk/host.py'
        path.unlink()
        with self.assertRaisesRegex(SystemExit, 'sdk/host.py'):
            copy(self.out / 'missing', self.root)
        path.symlink_to(self.write('elsewhere.py'))
        with self.assertRaisesRegex(SystemExit, 'sdk/host.py'):
            copy(self.out / 'linked', self.root)
        for text in ('', '../up\n', '/etc/hosts\n', 'sdk/\n', 'sdk/runner.py\nsdk/runner.py\n'):
            with self.subTest(text=text):
                self.write('packaging/kit-files.txt', text.encode())
                with self.assertRaises(SystemExit):
                    listed(self.root)

    def test_every_sdk_and_example_file_is_listed(self):
        expected = sorted(n for n in listed() if n.startswith(('sdk/', 'examples/')))
        self.assertEqual(sources(ROOT), expected)
        self.write('sdk/__pycache__/host.cpython-39.pyc')
        self.assertEqual(sources(self.root), expected)
        self.write('examples/plugins/extra/plugin.json')
        self.assertIn('examples/plugins/extra/plugin.json', sources(self.root))

    def test_guide_links_work_inside_a_kit(self):
        names = set(listed())
        # README-linux.md becomes README.md at the root of its kit.
        for name in [n for n in names if n.endswith('.md')] + ['README-linux.md']:
            for link in re.findall(r'\]\((?!https?:|#)([^)#]+)', (ROOT / name).read_text()):
                with self.subTest(name=name, link=link):
                    found = (ROOT / name).parent.joinpath(link).resolve().relative_to(ROOT)
                    self.assertIn(str(found), names)


if __name__ == '__main__':
    unittest.main()
