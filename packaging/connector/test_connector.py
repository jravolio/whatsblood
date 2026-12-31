"""Check the source archive's contents, then run build/wblood-wacli offline on made-up chats in a temporary home.

Build the helper first with scripts/connector-build. `test_connector.py SourceArchive` doesn't need it.
"""

import contextlib
import fcntl
import json
import os
import re
import signal
import sqlite3
import subprocess
import sys
import tarfile
import tempfile
import time
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]
HELPER = ROOT / "build/wblood-wacli"
CHAT = "15550001111@s.whatsapp.net"
CACHE = ".tools/connector/gopath/pkg/mod/cache/download/"
LATEST = ".tools/connector/gopath/pkg/sumdb/sum.golang.org/latest"
TILES = CACHE + "sumdb/sum.golang.org/tile/8/"
RECORD, TREE, LATER_TREE = 74679815, 75379619, 75400000
# What Go reads to find RECORD in TREE.
TREE_TILES = {"0/x291/718", "0/x294/451.p/163", "1/x001/139", "1/x001/150.p/51", "2/004.p/126", "3/000.p/4"}
NEWER = "INSERT INTO schema_migrations VALUES (53, 'made up', 1)"
BODY = "Olá -- \"quoted\"\n👋 zebrafish"
# The first and last lines of each notice that materials.py copies out of Go's source files.
GO_NOTICES = {
    "src/math/acosh.go": ("Copyright (C) 1993 by Sun Microsystems, Inc.", "is preserved."),
    "src/math/cbrt.go": ("Copyright (C) 1993 by Sun Microsystems, Inc.", "is preserved."),
    "src/math/exp.go": ("Copyright (C) 2004 by Sun Microsystems, Inc.", "is preserved."),
    "src/math/atan.go": ("Cephes Math Library Release 2.8", "moshier@na-net.ornl.gov"),
    "src/crypto/internal/fips140/aes/aes_generic.go": ("rijndael-alg-fst.c", "POSSIBILITY OF SUCH DAMAGE."),
    "src/crypto/internal/fips140/edwards25519/scalar.go": ("Copyright (c) 2015-2020 The fiat-crypto Authors.",
                                                           "POSSIBILITY OF SUCH DAMAGE."),
    "src/runtime/memmove_amd64.s": ("Derived from Inferno's libkern", "THE SOFTWARE."),
}


class Connector(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="wblood-connector-")
        self.addCleanup(temp.cleanup)
        self.home = Path(temp.name)
        self.store = self.home / "Loja privada"
        self.env = {"HOME": temp.name, "PATH": "/usr/bin:/bin", "LANG": "C.UTF-8"}

    def raw(self, data, *argv, **options):
        return subprocess.run([HELPER, *argv], input=data, env=self.env, cwd=self.home, capture_output=True,
                              timeout=20, **options)

    def run_json(self, *args):
        result = self.raw(json.dumps(["--store", str(self.store), "--json", *args]).encode())
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        reply = json.loads(result.stdout)
        self.assertTrue(reply["success"])
        return reply["data"]

    def add_message(self, number):
        with sqlite3.connect(self.store / "wacli.db", timeout=5) as db:
            db.execute("INSERT OR IGNORE INTO chats (jid, kind, name, last_message_ts) VALUES (?, 'dm', 'Ana', 1)", (CHAT,))
            db.execute("INSERT INTO messages (chat_jid, chat_name, msg_id, sender_jid, ts, from_me, text)"
                       " VALUES (?, 'Ana', ?, ?, ?, 0, ?)", (CHAT, f"m{number}", CHAT, 1700000000 + number, BODY))
        db.close()

    def contents(self):
        return {path.name: (path.stat().st_mode, path.read_bytes()) for path in self.store.iterdir()}

    def assert_refused(self, reason):
        """Every command that names this store ends the same way, and the store stays as it was."""
        before = self.contents()
        for args in (["store", "stats"], ["doctor"], ["--read-only", "chats", "list"], ["--events", "store", "stats"]):
            with self.subTest(args=args):
                result = self.raw(json.dumps(["--json", *args, "--store", str(self.store)]).encode())
                self.assertEqual((result.returncode, result.stdout), (65, b""))
                reply = json.loads(result.stderr)
                message = reply["data"]["message"] if "--events" in args else reply["error"]
                self.assertRegex(message, reason)
                self.assertNotIn("Loja", message)
        report = self.run_json("--read-only", "doctor")
        self.assertRegex(report["store_error"], reason)
        self.assertNotIn("Loja", report["store_error"])
        self.assertEqual(self.contents(), before)

    def other_program(self, *statements):
        """Start a program that keeps the archive open after these statements."""
        code = ("import sqlite3, sys\ndb = sqlite3.connect(sys.argv[1], isolation_level=None)\n"
                "for statement in sys.argv[2:]: db.execute(statement).fetchall()\nprint(flush=True)\nsys.stdin.read()")
        process = subprocess.Popen([sys.executable, "-Ic", code, self.store / "wacli.db", *statements],
                                   stdin=subprocess.PIPE, stdout=subprocess.PIPE)
        self.addCleanup(process.communicate)
        self.addCleanup(process.kill)
        self.assertEqual(process.stdout.readline(), b"\n")
        return process

    def wait_command(self):
        """Start a command that runs until a message arrives, with stdin already at EOF."""
        self.run_json("chats", "list")
        process = subprocess.Popen([HELPER], stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                   env=self.env, cwd=self.home)
        self.addCleanup(process.communicate)
        self.addCleanup(process.kill)
        process.stdin.write(json.dumps(["--store", str(self.store), "--json", "messages", "wait", "--chat", CHAT]).encode())
        process.stdin.close()
        process.stdin = None
        time.sleep(1.5)
        self.assertIsNone(process.poll(), "the command stopped when stdin ended")
        return process

    def test_read_only_status_creates_nothing(self):
        self.assertEqual(self.run_json("--read-only", "auth", "status"), {"authenticated": False})
        self.assertFalse(self.store.exists())

    def test_version(self):
        self.assertEqual(self.raw(b'["--version"]').stdout, b"wacli 0.31.0\n")

    def test_chats_and_full_text_search(self):
        self.run_json("chats", "list")
        self.add_message(1)
        self.assertEqual([chat["jid"] for chat in self.run_json("--read-only", "chats", "list")], [CHAT])
        found = self.run_json("--read-only", "messages", "search", "zebrafish")
        self.assertTrue(found["fts"])
        self.assertEqual([message["Text"] for message in found["messages"]], [BODY])

    def test_a_store_from_a_newer_wacli_is_refused(self):
        self.store = self.home / "Loja é 100%41 +&="
        self.run_json("store", "stats")
        self.assertNotIn("store_error", self.run_json("--read-only", "doctor"))
        with contextlib.closing(sqlite3.connect(self.store / "wacli.db")) as db, db:
            self.assertEqual(db.execute("SELECT max(version) FROM schema_migrations").fetchone(), (52,))
            db.execute(NEWER)
        self.assert_refused("newer wacli")
        (self.store / "wacli.db-wal").touch(mode=0o600)
        self.assert_refused("newer wacli")

    def test_an_empty_log_left_behind_blocks_nothing(self):
        self.run_json("store", "stats")
        self.add_message(1)
        with contextlib.closing(sqlite3.connect(self.store / "session.db")) as db, db:
            db.execute("PRAGMA journal_mode=WAL")
            db.execute("CREATE TABLE whatsmeow_device (jid TEXT)")
            db.execute("INSERT INTO whatsmeow_device VALUES ('15550002222:1@s.whatsapp.net')")
        for names in (["session.db"], ["wacli.db"], ["session.db", "wacli.db"]):
            with self.subTest(names=names):
                # The SQLite in macOS keeps these after it has saved their data in the database.
                for path in [*self.store.glob("*-wal"), *self.store.glob("*-shm")]:
                    path.unlink()
                for name in names:
                    (self.store / f"{name}-wal").touch(mode=0o600)
                before = self.contents()
                report = self.run_json("--read-only", "doctor")
                self.assertNotIn("store_error", report)
                self.assertEqual((report["authenticated"], report["linked_jid"]), (True, "15550002222@s.whatsapp.net"))
                self.assertTrue(self.run_json("--read-only", "auth", "status")["authenticated"])
                self.assertEqual([chat["jid"] for chat in self.run_json("--read-only", "chats", "list")], [CHAT])
                self.assertEqual(self.contents(), before)
                self.assertEqual(self.run_json("store", "stats")["messages"], 1)
                # SQLite tidies up once a program opens the archive for writing.
                self.assertFalse((self.store / "wacli.db-wal").exists())

    def test_a_newer_version_that_is_only_in_the_log_is_refused(self):
        self.run_json("store", "stats")
        writer = self.other_program("PRAGMA wal_autocheckpoint=0", NEWER)
        with contextlib.closing(sqlite3.connect(f"file:{self.store}/wacli.db?immutable=1".replace(" ", "%20"), uri=True)) as db:
            self.assertEqual(db.execute("SELECT max(version) FROM schema_migrations").fetchone(), (52,))
        self.assert_refused("newer wacli")
        writer.kill()
        writer.wait()
        self.assert_refused("newer wacli")
        (self.store / "wacli.db-shm").unlink()
        self.assert_refused("cannot be read")

    def test_an_empty_log_in_use_is_not_ignored(self):
        self.run_json("store", "stats")
        args = json.dumps(["--store", str(self.store), "--json", "--read-only", "chats", "list"]).encode()
        log, index = (self.store / f"wacli.db-{suffix}" for suffix in ("wal", "shm"))
        # A program in this mode never makes an index.
        user = self.other_program("PRAGMA locking_mode=EXCLUSIVE", "DELETE FROM chats", "PRAGMA wal_checkpoint(TRUNCATE)")
        self.assertEqual((log.stat().st_size, index.exists()), (0, False))
        self.assertEqual(self.raw(args).returncode, 65)
        user.kill()
        user.wait()
        self.assertEqual(self.raw(args).returncode, 0)
        # One that is just opening the archive has SQLite's shared lock and makes the index next.
        with open(self.store / "wacli.db", "rb") as archive:
            fcntl.lockf(archive, fcntl.LOCK_SH, 510, 0x40000002)
            self.assertEqual(self.raw(args).returncode, 65)
        self.assertEqual(self.raw(args).returncode, 0)
        self.assertEqual((log.stat().st_size, index.exists()), (0, False))

    def test_a_store_that_cannot_be_checked_is_refused(self):
        self.store.mkdir()
        (self.store / "wacli.db").write_bytes(b"made up, not a database " * 100)
        self.assert_refused("cannot be read")

    def test_command_outlives_stdin_and_hides_its_arguments(self):
        process = self.wait_command()
        shown = subprocess.run(["ps", "-ww", "-o", "args=", "-p", str(process.pid)], capture_output=True, text=True, check=True)
        self.assertEqual(shown.stdout.strip(), str(HELPER))
        self.add_message(1)
        output, _ = process.communicate(timeout=10)
        self.assertEqual(process.returncode, 0)
        self.assertEqual(json.loads(output)["data"]["message"]["Text"], BODY)

    def test_sigterm_stops_a_running_command(self):
        process = self.wait_command()
        process.send_signal(signal.SIGTERM)
        process.communicate(timeout=10)
        self.assertEqual(process.returncode, 1)

    def test_upstream_exit_codes(self):
        self.run_json("chats", "list")
        args = ["--store", str(self.store), "--json", "--timeout", "300ms", "messages", "wait", "--chat", CHAT]
        self.assertEqual(self.raw(json.dumps(args).encode()).returncode, 3)
        self.assertEqual(self.raw(b'["no-such-command"]').returncode, 1)

    def test_closed_stdout_is_an_error_and_not_a_signal(self):
        read, write = os.pipe()
        os.close(read)
        try:
            result = subprocess.run([HELPER], input=b'["--version"]', stdout=write, stderr=subprocess.PIPE,
                                    env=self.env, cwd=self.home, timeout=20)
        finally:
            os.close(write)
        self.assertGreaterEqual(result.returncode, 0)

    def test_bad_input_is_refused_without_repeating_it(self):
        cases = [(b"", ()), (b"null", ()), (b'["SECRET"', ()), (b'["SECRET", null]', ()), (b'{"SECRET": 1}', ()),
                 (b'["SECRET"] SECRET', ()), (b'["SECRET\xff"]', ()), (b'["SECRET\\u0000"]', ()),
                 (b'["SECRET' + b"x" * (1 << 20) + b'"]', ()), (b'["--version"]', ("SECRET",)), (b"[]", ("--help",))]
        for data, argv in cases:
            with self.subTest(data=data[:24], argv=argv):
                result = self.raw(data, *argv)
                self.assertEqual((result.returncode, result.stdout), (64, b""))
                self.assertRegex(result.stderr, rb"\Awblood-wacli: [^\n]+\n\Z")
                self.assertNotIn(b"SECRET", result.stderr)
        self.assertEqual(list(self.home.iterdir()), [])


class SourceArchive(unittest.TestCase):
    """Run materials.py on a made-up checkout and Go cache."""

    def setUp(self):
        temp = tempfile.TemporaryDirectory(prefix="wblood-materials-")
        self.addCleanup(temp.cleanup)
        self.temp = Path(temp.name).resolve()
        self.root, self.work, self.goroot = self.temp / "root", self.temp / "work", self.temp / "go"
        source = self.work / "source/github.com/openclaw/wacli@v0.31.0"
        library = self.temp / "library"
        self.write(self.goroot, "VERSION", "go1.27.5\n")
        for name, (first, last) in GO_NOTICES.items():
            self.write(self.goroot, name, f"// Made-up method\n//\n//   {first}\n//\n//     terms in {name}\n//   {last}\n//\ncode()\n")
        for folder in (self.goroot, source, library):
            self.write(folder, "LICENSE", "made-up license")
        self.write(source, "go.sum", "example.com/Lib v1.0.0 h1:x\nexample.com/Lib v1.0.0/go.mod h1:x\n"
                                     "example.com/graph v1.0.0/go.mod h1:x\nexample.com/unread v1.0.0/go.mod h1:x\n")
        self.write(self.work, "packages.json", "\n".join(json.dumps(package) for package in (
            {"Dir": str(self.goroot), "Standard": True},
            {"Dir": str(library), "Module": {"Path": "example.com/Lib", "Version": "v1.0.0", "Dir": str(library)}},
            {"Dir": str(source), "Module": {"Path": "github.com/openclaw/wacli", "Dir": str(source)}})))
        tree = f"go.sum database tree\n{TREE}\nhash\n\n— signature\n"
        self.expected = {"LICENSE", "scripts/connector-build", "scripts/connector-go", LATEST,
                         CACHE + "sumdb/sum.golang.org/lookup/github.com/openclaw/wacli@v0.31.0",
                         CACHE + "example.com/graph/@v/v1.0.0.mod"}
        self.expected |= {f"packaging/connector/{name}" for name in (
            "README.md", "materials.py", "private_arguments.go", "private_arguments_test.go", "in_use.go",
            "in_use_test.go", "test_connector.py")}
        self.expected |= {f"{CACHE}{module}.{suffix}" for suffix in ("info", "mod", "zip", "ziphash")
                          for module in ("example.com/!lib/@v/v1.0.0", "github.com/openclaw/wacli/@v/v0.31.0")}
        self.expected |= {TILES + tile for tile in TREE_TILES}
        for name in self.expected:
            self.write(self.root, name, "made up")
        self.write(self.root, LATEST, tree)
        self.write(self.root, CACHE + "sumdb/sum.golang.org/lookup/github.com/openclaw/wacli@v0.31.0",
                   f"{RECORD}\ngithub.com/openclaw/wacli v0.31.0 h1:x\n\n{tree}")
        self.write(self.root, "README.md", "PRIVATE")  # In a checkout this is the app's own.
        self.write(self.root, "packaging/connector/README.md", "how to rebuild")
        self.outside = self.write(self.temp, "outside", "PRIVATE")

    def write(self, folder, name, text):
        path = folder / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
        return path

    def materials(self):
        script = Path(__file__).with_name("materials.py")
        source = self.work / "source/github.com/openclaw/wacli@v0.31.0"
        return subprocess.run([sys.executable, "-IB", script, self.root, self.goroot, self.work, source],
                              capture_output=True, text=True, timeout=20)

    def assert_archived(self, expected):
        result = self.materials()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        with tarfile.open(self.work / "connector-source.tar.gz") as archive:
            self.assertTrue(all(entry.isreg() for entry in archive))
            names = [name[len("connector-source/"):] for name in archive.getnames()]
            self.assertEqual(names, sorted(expected | {"README.md", "connector-NOTICES.txt"}))
            for entry in archive:
                self.assertNotIn(b"PRIVATE", archive.extractfile(entry).read(), entry.name)

    def assert_refused(self, name):
        result = self.materials()
        self.assertEqual((result.returncode, result.stdout), (1, ""))
        self.assertRegex(result.stderr, r"\Amaterials: [^\n]+\n\Z")
        self.assertIn(name, result.stderr)

    def test_unrelated_local_files_stay_out(self):
        for name in ("packaging/connector/.env.local", "packaging/connector/notes.txt", CACHE + "example.com/!lib/@v/list",
                     CACHE + "private.example/app/@v/v1.0.0.zip", CACHE + "sumdb/notes.txt", TILES + "0/x001/002",
                     TILES + "0/x294/451.p/9", CACHE + "sumdb/sum.golang.org/lookup/private.example/app@v1.0.0",
                     CACHE + "sumdb/other.example/lookup/private.example/app@v1.0.0"):
            self.write(self.root, name, "PRIVATE")
        (self.root / "packaging/connector/linked.go").symlink_to(self.outside)
        (self.root / CACHE / "sumdb/linked").symlink_to(self.outside)
        self.assert_archived(self.expected)

    def test_unpacked_archive_shows_its_directions_and_makes_the_same_archive(self):
        self.assert_archived(self.expected)
        first = (self.work / "connector-source.tar.gz").read_bytes()
        subprocess.run(["tar", "-xzf", self.work / "connector-source.tar.gz", "-C", self.temp], check=True, timeout=20)
        self.root = self.temp / "connector-source"
        self.assertEqual({path.name for path in self.root.iterdir()},
                         {".tools", "LICENSE", "README.md", "connector-NOTICES.txt", "packaging", "scripts"})
        self.assertEqual((self.root / "README.md").read_text(), "how to rebuild")
        self.assertEqual((self.root / "connector-NOTICES.txt").read_bytes(),
                         (self.work / "connector-NOTICES.txt").read_bytes())
        self.assert_archived(self.expected)
        self.assertEqual((self.work / "connector-source.tar.gz").read_bytes(), first)

    def test_notices_open_with_the_license_of_the_compiled_program(self):
        self.write(self.temp, "library/COPYING", "made-up terms of the library")
        self.assert_archived(self.expected)
        header, _, entries = (self.work / "connector-NOTICES.txt").read_text(encoding="utf-8").partition("=" * 80)
        first = " ".join(header.split("\n\n")[2].split())
        self.assertIn("wblood-wacli is distributed under the terms of the GNU General Public License, version 3.", first)
        self.assertIn("go.mau.fi/libsignal", first)
        self.assertIn("official go1.27.5 toolchain", header)
        self.assertRegex(" ".join(header.split()), "Go's license and patent grant, .* cover that code in both")
        for text in ("Go standard library and runtime go1.27.5", "example.com/Lib v1.0.0", "github.com/openclaw/wacli v0.31.0",
                     "made-up license", "made-up terms of the library"):
            self.assertIn(text, entries)

    def test_notices_inside_go_source_files_are_copied_without_the_code(self):
        self.assert_archived(self.expected)
        notices = (self.work / "connector-NOTICES.txt").read_text(encoding="utf-8")
        go_entry = notices.split("=" * 80)[2]
        for name, (first, last) in GO_NOTICES.items():
            self.assertIn(f"\n--- {name}\n\n{first}\n\n  terms in {name}\n{last}\n", go_entry)
        self.assertNotIn("Made-up method", notices)
        self.assertNotIn("code()", notices)
        for name, (first, last) in GO_NOTICES.items():
            path = self.goroot / name
            original = path.read_text(encoding="utf-8")
            for damaged in (original.replace(first, ""), original.replace(last, ""), None):
                with self.subTest(name=name, damaged=damaged):
                    path.unlink()
                    if damaged is not None:
                        path.write_text(damaged, encoding="utf-8")
                    self.assert_refused(name)
                    path.write_text(original, encoding="utf-8")

    def test_readme_names_the_pinned_versions(self):
        readme = Path(__file__).with_name("README.md").read_text(encoding="utf-8")
        build, go = ((ROOT / "scripts" / name).read_text() for name in ("connector-build", "connector-go"))
        wacli, toolchain = (re.search(r"^version=(\S+)$", script, re.M)[1] for script in (build, go))
        self.assertIn(f"{CACHE}github.com/openclaw/wacli/@v/v{wacli}.zip", readme)
        self.assertIn(re.search(r"is commit ([0-9a-f]{40})\.", build)[1], readme)
        platforms = re.findall(r"^ +platform=(\S+)$", go, re.M)
        self.assertEqual(len(platforms), 2)
        for platform in platforms:
            self.assertIn(f".tools/connector/go-{toolchain}-{platform}`", readme)

    def test_checksum_log_that_grew_since_the_lookup(self):
        self.write(self.root, LATEST, f"go.sum database tree\n{LATER_TREE}\nhash\n\n— signature\n")
        # Both trees' proofs, inside the later tree. A cached full tile stands in for a partial one.
        tiles = {"0/x291/718", "0/x294/451", "0/x294/531.p/64", "1/x001/139", "1/x001/150", "2/004.p/126",
                 "3/000.p/4"}
        for tile in tiles:
            self.write(self.root, TILES + tile, "made up")
        self.assert_archived({name for name in self.expected if not name.startswith(TILES)} | {TILES + tile for tile in tiles})

    def test_worktree_that_shares_tools(self):
        (self.root / ".tools").rename(self.temp / "shared")
        (self.root / ".tools").symlink_to(self.temp / "shared")
        self.assert_archived(self.expected)
        lib = self.temp / "shared" / (CACHE + "example.com/!lib/@v/v1.0.0.zip")[len(".tools/"):]
        lib.unlink()
        lib.symlink_to(self.outside)
        self.assert_refused("example.com/!lib/@v/v1.0.0.zip")

    def test_needed_files_must_exist(self):
        for name in ("LICENSE", "packaging/connector/README.md", "packaging/connector/private_arguments.go",
                     TILES + "0/x291/718", LATEST,
                     CACHE + "example.com/!lib/@v/v1.0.0.info"):
            with self.subTest(name=name):
                (self.root / name).rename(self.temp / "moved")
                self.assert_refused(name)
                (self.temp / "moved").rename(self.root / name)

    def test_needed_files_must_be_regular_and_inside(self):
        for name in ("packaging/connector/private_arguments.go", CACHE + "example.com/graph/@v/v1.0.0.mod", LATEST,
                     TILES + "0/x291/718", "scripts", ".tools/connector/gopath"):
            with self.subTest(name=name):
                (self.root / name).rename(self.temp / "moved")
                (self.root / name).symlink_to(self.temp / "moved")
                self.assert_refused(name)
                (self.root / name).unlink()
                (self.temp / "moved").rename(self.root / name)
        for make in (os.mkfifo, os.mkdir):
            with self.subTest(make=make.__name__):
                (self.root / "LICENSE").unlink()
                make(self.root / "LICENSE")
                self.assert_refused("LICENSE")


if __name__ == "__main__":
    unittest.main()
