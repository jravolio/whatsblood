"""Isolated tests for the synthetic archive. Everything is built in a temporary directory."""

import array
import contextlib
import hashlib
import io
import json
import os
import re
import shutil
import sqlite3
import subprocess
import sys
import tempfile
import unittest
import wave
from collections import Counter
from unittest import mock

HERE = os.path.dirname(os.path.abspath(__file__))
sys.path.insert(0, HERE)

import chats  # noqa: E402
import seed  # noqa: E402

CONTENT_DIGEST = "c4c1339e5820179ccb32add75d5802d58fb797ec895b9288e4647c752821ab97"
LATEST = 1798474800
# The transcript that fixtures/voice.wav says out loud.
SPOKEN_WORDS = "7e7d14b0202d66a33e1fa1ed9de886b3bde743b4fe8b51ed585f94de5f9df5c7"
COLUMNS = {
    "chats": "id INTEGER, title TEXT, kind TEXT, unread INTEGER, restricted INTEGER, has_gap INTEGER, revision INTEGER",
    "messages": "id INTEGER, chat INTEGER, sender TEXT, body TEXT, kind TEXT, ts INTEGER, mine INTEGER, duration INTEGER, deleted INTEGER",
    "drafts": "id INTEGER, chat INTEGER, agent TEXT, body TEXT, revision INTEGER, state TEXT",
    "events": "seq INTEGER, chat INTEGER, kind TEXT, target INTEGER, revision INTEGER",
}


def match_expression(query, prefix):
    words = ['"%s"' % word.replace('"', '""') for word in query.split()]
    return " ".join(words) + ("*" if prefix else "")


def accessible_hits(database, query, chat=0, prefix=False):
    """Ids a client may see, newest first."""
    return [row[0] for row in database.execute(
        "SELECT m.id FROM message_fts f JOIN messages m ON m.id = f.rowid JOIN chats c ON c.id = m.chat "
        "WHERE message_fts MATCH ? AND m.deleted = 0 AND c.restricted = 0 AND (? = 0 OR m.chat = ?) ORDER BY m.id DESC",
        (match_expression(query, prefix), chat, chat))]


def raw_hits(database, query):
    return [row[0] for row in database.execute(
        "SELECT rowid FROM message_fts WHERE message_fts MATCH ? ORDER BY rowid", (match_expression(query, False),))]


def measure_mix(database, mix):
    measured = []
    for entry in mix:
        exact = accessible_hits(database, entry["query"], entry["chat"])
        prefix = accessible_hits(database, entry["query"], entry["chat"], prefix=True)
        measured.append(dict(entry, exact=len(exact), prefix=len(prefix), newest=prefix[0] if prefix else 0))
    return measured


def read(path):
    with open(path, "rb") as source:
        return source.read()


def recording(seconds=23, channels=1, rate=44100):
    """A silent WAV file."""
    target = io.BytesIO()
    with wave.open(target, "wb") as audio:
        audio.setparams((channels, 2, rate, 0, "NONE", ""))
        audio.writeframes(bytes(seconds * rate * channels * 2))
    return target.getvalue()


def setUpModule():
    """Runs the documented command once, from an unrelated directory, for every test that reads the seed."""
    scratch = tempfile.TemporaryDirectory(prefix="wblood-fixtures-")
    unittest.addModuleCleanup(scratch.cleanup)
    SeedFiles.scratch = scratch
    SeedFiles.path = os.path.join(scratch.name, "out", "seed.sqlite")
    SeedFiles.voice = os.path.join(scratch.name, "out", "voice.wav")
    result = subprocess.run(
        ["/usr/bin/python3", os.path.join(HERE, "seed.py"), "--output", SeedFiles.path, "--voice", SeedFiles.voice],
        cwd=scratch.name, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    if result.returncode:
        raise AssertionError(result.stderr)


class SeedFiles(unittest.TestCase):
    def setUp(self):
        self.db = sqlite3.connect("file:%s?mode=ro" % self.path, uri=True)
        self.addCleanup(self.db.close)

    def rows(self, sql, *values):
        return self.db.execute(sql, values).fetchall()

    def value(self, sql, *values):
        return self.db.execute(sql, values).fetchone()[0]


class ArchiveTest(SeedFiles):
    def test_command_leaves_only_two_closed_files(self):
        self.assertEqual(sorted(os.listdir(os.path.dirname(self.path))), ["seed.sqlite", "voice.wav"])
        self.assertEqual(self.value("PRAGMA journal_mode"), "delete")
        self.assertEqual(self.value("PRAGMA integrity_check"), "ok")

    def test_schema_matches_the_contract(self):
        for table, expected in COLUMNS.items():
            info = self.rows("PRAGMA table_info(%s)" % table)
            self.assertEqual(", ".join("%s %s" % (row[1], row[2]) for row in info), expected)
            self.assertTrue(all(row[3] for row in info), table)
        self.assertEqual([row[2] for row in self.rows("PRAGMA index_info(messages_chat_id)")], ["chat", "id"])
        fts = self.value("SELECT sql FROM sqlite_master WHERE name = 'message_fts'")
        self.assertIn("fts5(body, content='messages', content_rowid='id', tokenize='unicode61 remove_diacritics 2')", fts)
        self.assertEqual(self.value("SELECT count(*) FROM sqlite_master WHERE type = 'trigger'"), 3)
        for table in ("drafts", "events"):
            self.assertIn("AUTOINCREMENT", self.value("SELECT sql FROM sqlite_master WHERE name = ?", table))
            self.assertEqual(self.value("SELECT count(*) FROM %s" % table), 0)

    def test_counts(self):
        self.assertEqual(self.rows("SELECT count(*), min(id), max(id) FROM messages"), [(100000, 1, 100000)])
        self.assertEqual(self.value("SELECT count(*) FROM chats"), 64)
        self.assertGreaterEqual(self.value("SELECT count(*) FROM messages WHERE chat = 2"), 20000)
        self.assertEqual(self.value("SELECT count(*) FROM chats WHERE id NOT IN (SELECT chat FROM messages)"), 0)
        self.assertEqual(self.value("SELECT count(*) FROM messages WHERE chat NOT IN (SELECT id FROM chats)"), 0)

    def test_content_is_reproducible(self):
        self.assertEqual(seed.content_digest(self.db), CONTENT_DIGEST)
        again = os.path.join(self.scratch.name, "again", "seed.sqlite")
        self.assertEqual(seed.write_outputs(again, None), CONTENT_DIGEST)
        self.assertEqual(os.listdir(os.path.dirname(again)), ["seed.sqlite"], "the archive alone has no recording")
        self.assertEqual(read(again), read(self.path))

    def test_order_and_ties(self):
        backwards = "SELECT count(*) FROM messages a JOIN messages b ON b.id = a.id + 1 WHERE b.ts < a.ts"
        self.assertEqual(self.value(backwards), 0)
        ties = "SELECT count(*) FROM messages a JOIN messages b ON b.id = a.id + 1 WHERE b.ts = a.ts AND a.chat %s b.chat"
        self.assertGreater(self.value(ties % "="), 1000)
        self.assertGreater(self.value(ties % "<>"), 10)
        self.assertEqual(self.value("SELECT max(ts) FROM messages"), LATEST)

    def test_named_chats(self):
        self.assertEqual(
            self.rows("SELECT id, title, kind, restricted, has_gap FROM chats WHERE id <= 5 ORDER BY id"),
            [(1, "Marina Costa", "direct", 0, 0), (2, "Lisbon weekend", "group", 0, 0), (3, "Dr. Ingrid Solberg", "direct", 1, 0),
             (4, "Yuki Tanaka", "direct", 0, 1), (5, "Marina Costa", "direct", 0, 0)])
        self.assertEqual(self.value("SELECT sum(restricted) FROM chats"), 1)
        self.assertEqual(self.value("SELECT sum(has_gap) FROM chats"), 1)
        self.assertEqual(self.rows("SELECT DISTINCT revision FROM chats"), [(1,)])

    def test_recent_chat_order(self):
        order = [row[0] for row in self.rows(
            "SELECT chat FROM messages JOIN chats c ON c.id = chat WHERE deleted = 0 AND NOT c.restricted "
            "GROUP BY chat ORDER BY max(messages.id) DESC LIMIT 12")]
        self.assertEqual(order, [1, 2, 6, 7, 8, 9, 10, 11, 12, 13, 14, 15])

    def test_history_gap_is_real(self):
        gap = self.value("SELECT max(gap) FROM (SELECT ts - lag(ts) OVER (ORDER BY id) AS gap FROM messages WHERE chat = 4)")
        self.assertGreater(gap, 80 * 86400)

    def test_senders(self):
        self.assertEqual(self.value("SELECT count(*) FROM messages WHERE (sender = 'You') <> mine"), 0)
        self.assertEqual(self.value(
            "SELECT count(*) FROM messages m JOIN chats c ON c.id = m.chat WHERE c.kind = 'direct' AND NOT mine AND sender <> title"), 0)
        self.assertEqual(self.value("SELECT count(DISTINCT sender) FROM messages WHERE chat = 2"), 8)

    def test_unread_messages_are_the_latest_incoming_ones(self):
        for chat, unread in self.rows("SELECT id, unread FROM chats"):
            recent = self.rows("SELECT mine FROM messages WHERE chat = ? AND deleted = 0 ORDER BY id DESC LIMIT ?", chat, unread)
            self.assertEqual(recent, [(0,)] * unread, chat)
        self.assertEqual(self.value("SELECT unread FROM chats WHERE id = 1"), 0)
        self.assertEqual(self.value("SELECT unread FROM chats WHERE id = 2"), 6)

    def test_deleted_messages(self):
        self.assertGreater(self.value("SELECT count(*) FROM messages WHERE deleted"), 300)
        last = self.rows("SELECT deleted, body FROM messages WHERE chat = 23 ORDER BY id DESC LIMIT 2")
        self.assertEqual(last[0][0], 1)
        self.assertEqual(last[1], (0, "Sounds like a perfect week. Drive carefully on the way back"))

    def test_language_reads_as_written_by_people(self):
        bodies = Counter()
        within_chat = Counter()
        for chat, body in self.rows("SELECT chat, body FROM messages"):
            bodies[body] += 1
            if len(body) > 24:
                within_chat[chat, body] += 1
        self.assertGreater(len(bodies), 20000)
        self.assertLessEqual(max(within_chat.values()), 20)
        unfinished = re.compile(r"[\[\]{}|]|  |[?!][.,]|\.\.|lorem|ipsum|placeholder|todo:|message \d", re.IGNORECASE)
        contact = re.compile(r"https?:|www\.|\w@\w|\d[\d ()-]{6,}\d")
        for body in bodies:
            self.assertTrue(body.strip())
            self.assertIsNone(unfinished.search(body), body)
            self.assertIsNone(contact.search(body), body)

    def test_other_scripts_are_present(self):
        everything = "".join(row[0] for row in self.rows("SELECT DISTINCT body FROM messages"))
        for sample in ("Ł", "ø", "ã", "ß", "¿", "Чудово", "ありがとう", "شكرا", "👍", "e\u0301"):
            self.assertTrue(sample in everything, sample)


class MarkerTest(SeedFiles):
    def test_cafe_aurora(self):
        for spelling in ("café aurora", "cafe aurora", "CAFÉ AURORA", "cafe\u0301 aurora"):
            self.assertEqual(len(accessible_hits(self.db, spelling)), 37, spelling)
        self.assertEqual(len(raw_hits(self.db, "cafe aurora")), 39)

    def test_rare_markers(self):
        self.assertEqual(len(accessible_hits(self.db, "silkneedle")), 1)
        self.assertEqual(len(raw_hits(self.db, "silkneedle")), 1)
        for word, count, where in (("quietlock", 5, "chat = 3"), ("vanishedink", 3, "deleted = 1 AND chat <> 3")):
            self.assertEqual(accessible_hits(self.db, word), [])
            self.assertEqual(accessible_hits(self.db, word, prefix=True), [])
            self.assertEqual(len(raw_hits(self.db, word)), count)
            self.assertEqual(self.value("SELECT count(*) FROM messages WHERE body LIKE ? AND NOT (%s)" % where, "%" + word + "%"), 0)

    def test_markers_are_not_in_recent_history(self):
        for word in ("aurora", "silkneedle", "quietlock", "vanishedink"):
            newest = self.value("SELECT max(ts) FROM messages WHERE id = ?", raw_hits(self.db, word)[-1])
            self.assertLess(newest, LATEST - 200 * 86400)

    def test_search_mix(self):
        with open(os.path.join(HERE, "search_mix.json"), encoding="utf-8") as source:
            mix = json.load(source)
        self.assertGreaterEqual(len(mix), 20)
        self.maxDiff = None
        self.assertEqual(measure_mix(self.db, mix), mix)


class VoiceTest(SeedFiles):
    def test_the_only_voice_note_is_marinas(self):
        notes = self.rows("SELECT id, chat, mine, body, duration FROM messages WHERE kind = 'voice'")
        self.assertEqual(len(notes), 1)
        note, chat, mine, body, duration = notes[0]
        self.assertEqual((chat, mine, body, duration), (1, 0, chats.VOICE_TRANSCRIPT, 23))
        self.assertIn(note, [row[0] for row in self.rows("SELECT id FROM messages WHERE chat = 1 ORDER BY id DESC LIMIT 5")])
        self.assertEqual(self.value("SELECT count(*) FROM messages WHERE kind = 'text' AND duration <> 0"), 0)

    def test_the_recording_matches_the_archive(self):
        duration = self.value("SELECT duration FROM messages WHERE kind = 'voice'")
        with wave.open(self.voice, "rb") as audio:
            self.assertEqual((audio.getnchannels(), audio.getsampwidth(), audio.getframerate()), (1, 2, 44100))
            self.assertEqual(audio.getnframes(), duration * 44100)
        self.assertEqual(read(self.voice), read(os.path.join(HERE, "voice.wav")))

    def test_the_recording_says_the_transcript(self):
        words = hashlib.sha256(chats.VOICE_TRANSCRIPT.encode("utf-8")).hexdigest()
        self.assertEqual(words, SPOKEN_WORDS, "the transcript changed, so fixtures/voice.wav needs a new recording")

    def test_the_recording_is_audible_until_its_last_two_seconds(self):
        with wave.open(self.voice, "rb") as audio:
            samples = array.array("h", audio.readframes(audio.getnframes()))
        if sys.byteorder == "big":
            samples.byteswap()
        for second in range(21):
            part = samples[second * 44100:(second + 1) * 44100]
            self.assertGreater(sum(sample * sample for sample in part) / len(part), 100 ** 2, second)


class FailureTest(unittest.TestCase):
    def setUp(self):
        self.scratch = tempfile.TemporaryDirectory(prefix="wblood-fixtures-")
        self.addCleanup(self.scratch.cleanup)
        self.output = os.path.join(self.scratch.name, "seed.sqlite")
        self.voice = os.path.join(self.scratch.name, "voice.wav")
        for path in (self.output, self.voice):
            with open(path, "w") as earlier:
                earlier.write("earlier build")

    def run_main(self):
        errors = io.StringIO()
        with contextlib.redirect_stderr(errors):
            status = seed.main(["--output", self.output, "--voice", self.voice])
        return status, errors.getvalue()

    def assert_untouched(self, *extra):
        self.assertEqual(sorted(os.listdir(self.scratch.name)), sorted(("seed.sqlite", "voice.wav") + extra))
        for path in (self.output, self.voice):
            with open(path) as earlier:
                self.assertEqual(earlier.read(), "earlier build")

    def test_archive_only_failure_skips_the_recording_and_leaves_both_outputs_alone(self):
        with mock.patch.object(seed, "copy_voice", side_effect=AssertionError("unexpected recording")), \
                mock.patch.object(seed, "build_database", side_effect=seed.SeedError("database failed")):
            with self.assertRaisesRegex(seed.SeedError, "database failed"):
                seed.write_outputs(self.output, None)
        self.assert_untouched()

    def test_recording_cannot_replace_its_archive(self):
        with self.assertRaisesRegex(seed.SeedError, "different paths"):
            seed.write_outputs(self.output, self.output)
        self.assert_untouched()

    def test_archive_failure_does_not_publish_the_recording(self):
        with mock.patch.object(seed, "build_database", side_effect=seed.SeedError("database failed")):
            status, errors = self.run_main()
        self.assertEqual(status, 1)
        self.assertIn("database failed", errors)
        self.assert_untouched()

    def test_only_the_pinned_recording_is_accepted(self):
        pinned = read(os.path.join(HERE, "voice.wav"))
        source = os.path.join(self.scratch.name + "-source", "voice.wav")
        os.mkdir(os.path.dirname(source))
        self.addCleanup(shutil.rmtree, os.path.dirname(source))
        for case, content, message in (
                ("missing", None, "is missing"),
                ("empty", b"", "is not a complete WAV file"),
                ("not audio", b"earlier build", "is not a complete WAV file"),
                ("cut in the header", pinned[:30], "is not a complete WAV file"),
                ("cut in the audio", pinned[:-44100], "is not a complete WAV file"),
                ("short", recording(22), "must be 23 s"),
                ("long", recording(24), "must be 23 s"),
                ("stereo", recording(channels=2), "must be 23 s"),
                ("another rate", recording(rate=22050), "must be 23 s"),
                ("substituted", recording(), "is not the pinned recording"),
                ("one sample changed", pinned[:-1] + bytes([pinned[-1] ^ 1]), "is not the pinned recording"),
                ("extra data", pinned + b"\0\0", "is not the pinned recording")):
            with self.subTest(case):
                if content is not None:
                    with open(source, "wb") as target:
                        target.write(content)
                with mock.patch.object(seed, "VOICE_SOURCE", source), \
                        mock.patch.object(seed, "build_database", side_effect=AssertionError("built the archive first")):
                    status, errors = self.run_main()
                self.assertEqual(status, 1)
                self.assertIn(message, errors)
                self.assertIn(source, errors)
                self.assert_untouched()

    def test_open_archive_is_not_replaced(self):
        open(self.output + "-wal", "w").close()
        status, errors = self.run_main()
        self.assertEqual(status, 1)
        self.assertIn("close whatever has the seed open", errors)
        self.assert_untouched("seed.sqlite-wal")


class MakeTest(unittest.TestCase):
    """The seed target on a throwaway project whose seed.py only records that it ran."""

    def setUp(self):
        scratch = tempfile.TemporaryDirectory(prefix="wblood-fixtures-")
        self.addCleanup(scratch.cleanup)
        self.root = scratch.name
        shutil.copy(os.path.join(HERE, os.pardir, "Makefile"), self.root)
        self.write("scripts/setup", "#!/bin/sh\n")
        os.chmod(os.path.join(self.root, "scripts/setup"), 0o755)
        self.write("fixtures/seed.py", "import shutil, sys\nopen('ran', 'a').write('x')\n"
                   "if '--voice' in sys.argv: shutil.copyfile('fixtures/voice.wav', sys.argv[sys.argv.index('--voice') + 1])\n")
        for name in ("fixtures/chats.py", "fixtures/scenes.py", "build/seed.sqlite"):
            self.write(name, "earlier")
        self.write("fixtures/voice.wav", "pinned")
        self.write("build/voice.wav", "stale!")
        # The earlier recording has the size of the pinned one and is newer than everything else.
        for name, moment in (("fixtures/voice.wav", 1), ("build/seed.sqlite", 4000000000), ("build/voice.wav", 4000000000)):
            os.utime(os.path.join(self.root, name), (moment, moment))

    def write(self, name, text):
        path = os.path.join(self.root, name)
        os.makedirs(os.path.dirname(path), exist_ok=True)
        with open(path, "w") as target:
            target.write(text)

    def seed(self, voice):
        """Returns how often seed.py has run so far and the recording that is staged now."""
        env = {name: value for name, value in os.environ.items() if name not in ("MAKEFLAGS", "MFLAGS", "MAKELEVEL")}
        result = subprocess.run(["make", "seed", "VOICE=" + voice], cwd=self.root, env=env,
                                stdout=subprocess.PIPE, stderr=subprocess.STDOUT, universal_newlines=True)
        self.assertEqual(result.returncode, 0, result.stdout)
        ran = os.path.join(self.root, "ran")
        return len(read(ran)) if os.path.exists(ran) else 0, read(os.path.join(self.root, "build/voice.wav"))

    def test_an_earlier_recording_is_replaced_once(self):
        self.assertEqual(self.seed("--voice build/voice.wav"), (1, b"pinned"))
        self.assertEqual(self.seed("--voice build/voice.wav"), (1, b"pinned"))

    def test_archive_only_ignores_the_recording(self):
        self.assertEqual(self.seed("--archive-only"), (0, b"stale!"))


class SearchIndexTest(unittest.TestCase):
    """Trigger behaviour on a small archive that uses the real schema."""

    def setUp(self):
        self.db = sqlite3.connect(":memory:", isolation_level=None)
        self.addCleanup(self.db.close)
        self.db.executescript(seed.SCHEMA)
        for number, body in enumerate(("Pão de queijo at noon", "See you at the pier", "Łukasz is late"), 1):
            self.add(number, body)

    def add(self, number, body):
        self.db.execute("INSERT INTO messages VALUES (?, 1, 'You', ?, 'text', 1, 1, 0, 0)", (number, body))

    def check_index(self):
        self.db.execute("INSERT INTO message_fts(message_fts, rank) VALUES ('integrity-check', 1)")

    def test_insert(self):
        self.add(4, "The pier is closed")
        self.assertEqual(raw_hits(self.db, "pier"), [2, 4])
        self.check_index()

    def test_update_moves_the_words(self):
        self.db.execute("UPDATE messages SET body = 'See you by the fountain' WHERE id = 2")
        self.assertEqual(raw_hits(self.db, "pier"), [])
        self.assertEqual(raw_hits(self.db, "fountain"), [2])
        self.check_index()

    def test_update_of_the_id_moves_the_row(self):
        self.db.execute("UPDATE messages SET id = 9 WHERE id = 2")
        self.assertEqual(raw_hits(self.db, "pier"), [9])
        self.check_index()

    def test_delete(self):
        self.db.execute("DELETE FROM messages WHERE id = 2")
        self.assertEqual(raw_hits(self.db, "pier"), [])
        self.check_index()

    def test_marking_deleted_keeps_the_row_indexed_for_the_reader_to_filter(self):
        self.db.execute("UPDATE messages SET deleted = 1 WHERE id = 2")
        self.assertEqual(raw_hits(self.db, "pier"), [2])
        self.check_index()

    def test_rollback_restores_the_index(self):
        self.db.execute("BEGIN")
        self.add(4, "Rolled back at the pier")
        self.db.execute("DELETE FROM messages WHERE id = 2")
        self.db.execute("ROLLBACK")
        self.assertEqual(raw_hits(self.db, "pier"), [2])
        self.assertEqual(raw_hits(self.db, "rolled"), [])
        self.check_index()

    def test_diacritics_fold_but_stroked_letters_do_not(self):
        self.assertEqual(raw_hits(self.db, "pao"), [1])
        self.assertEqual(raw_hits(self.db, "PÃO"), [1])
        self.assertEqual(raw_hits(self.db, "łukasz"), [3])
        self.assertEqual(raw_hits(self.db, "lukasz"), [])

    def test_operators_in_a_query_are_plain_words(self):
        for query in ('pier OR late', 'NEAR', 'body:pier', '"', "pier*"):
            raw_hits(self.db, query)
        self.assertEqual(raw_hits(self.db, "pier OR late"), [])

    def test_constraints(self):
        for sql in ("INSERT INTO messages VALUES (8, 1, 'You', NULL, 'text', 1, 1, 0, 0)",
                    "INSERT INTO messages VALUES (8, 1, 'You', 'x', 'image', 1, 1, 0, 0)",
                    "INSERT INTO events(chat, kind, target, revision) VALUES (1, 'sent', 1, 1)",
                    "INSERT INTO drafts(chat, agent, body, revision, state) VALUES (1, 'a', 'b', 1, 'done')"):
            with self.assertRaises(sqlite3.IntegrityError):
                self.db.execute(sql)


class PrivateCopyTest(SeedFiles):
    def test_a_copy_is_writable_and_the_seed_stays_as_built(self):
        copy = shutil.copy(self.path, os.path.join(self.scratch.name, "run.sqlite"))
        database = sqlite3.connect(copy, isolation_level=None)
        self.addCleanup(database.close)
        database.execute("PRAGMA journal_mode=WAL")
        needle = accessible_hits(database, "silkneedle")[0]
        database.execute("INSERT INTO messages VALUES (100001, 1, 'You', 'Is silkneedle open today?', 'text', ?, 1, 0, 0)", (LATEST + 5,))
        self.assertEqual(accessible_hits(database, "silkneedle"), [100001, needle])
        database.execute("UPDATE messages SET body = 'Is the tailor open today?' WHERE id = 100001")
        database.execute("DELETE FROM messages WHERE id = ?", (needle,))
        self.assertEqual(accessible_hits(database, "silkneedle"), [])
        database.execute("INSERT INTO message_fts(message_fts, rank) VALUES ('integrity-check', 1)")
        database.execute("INSERT INTO drafts(chat, agent, body, revision, state) VALUES (1, 'Research', 'Hi', 1, 'pending')")
        self.assertEqual(database.execute("SELECT id FROM drafts").fetchall(), [(1,)])
        self.assertEqual(seed.content_digest(self.db), CONTENT_DIGEST)


if __name__ == "__main__":
    unittest.main()
