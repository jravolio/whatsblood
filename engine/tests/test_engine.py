"""Drives the built wblood-engine over its real sockets, on a tiny archive of its own.

    python3 engine/tests/test_engine.py            # from the repository root, after building
"""
import json
import os
import re
import shutil
import signal
import socket
import sqlite3
import stat
import subprocess
import tempfile
import threading
import time
import unicodedata
import unittest
from concurrent.futures import ThreadPoolExecutor

ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
ENGINE = os.environ.get("WBLOOD_ENGINE", os.path.join(ROOT, "build", "wblood-engine"))

SCHEMA = """
CREATE TABLE chats(id INTEGER PRIMARY KEY, title TEXT NOT NULL, kind TEXT NOT NULL, unread INTEGER NOT NULL,
    restricted INTEGER NOT NULL, has_gap INTEGER NOT NULL, revision INTEGER NOT NULL);
CREATE TABLE messages(id INTEGER PRIMARY KEY, chat INTEGER NOT NULL, sender TEXT NOT NULL, body TEXT NOT NULL,
    kind TEXT NOT NULL, ts INTEGER NOT NULL, mine INTEGER NOT NULL, duration INTEGER NOT NULL, deleted INTEGER NOT NULL);
CREATE INDEX messages_chat ON messages(chat, id);
CREATE VIRTUAL TABLE message_fts USING fts5(body, content='messages', content_rowid='id', tokenize='unicode61 remove_diacritics 2');
CREATE TRIGGER messages_ai AFTER INSERT ON messages BEGIN
    INSERT INTO message_fts(rowid, body) VALUES(new.id, new.body); END;
CREATE TRIGGER messages_ad AFTER DELETE ON messages BEGIN
    INSERT INTO message_fts(message_fts, rowid, body) VALUES('delete', old.id, old.body); END;
CREATE TRIGGER messages_au AFTER UPDATE ON messages BEGIN
    INSERT INTO message_fts(message_fts, rowid, body) VALUES('delete', old.id, old.body);
    INSERT INTO message_fts(rowid, body) VALUES(new.id, new.body); END;
CREATE TABLE drafts(id INTEGER PRIMARY KEY AUTOINCREMENT, chat INTEGER NOT NULL, agent TEXT NOT NULL,
    body TEXT NOT NULL, revision INTEGER NOT NULL, state TEXT NOT NULL);
CREATE TABLE events(seq INTEGER PRIMARY KEY AUTOINCREMENT, chat INTEGER NOT NULL, kind TEXT NOT NULL,
    target INTEGER NOT NULL, revision INTEGER NOT NULL);
"""


class Engine(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="wblood-engine")
        self.db = os.path.join(self.dir, "a.sqlite")
        self.path = os.path.join(self.dir, "wblood.sock")
        db = sqlite3.connect(self.db)
        db.executescript(SCHEMA)
        db.executemany("INSERT INTO chats VALUES(?,?,?,?,?,0,1)",
                       [(1, "Marina Costa", "direct", 0, 0), (2, "Lisbon weekend", "group", 3, 0), (3, "Private", "direct", 0, 1)])
        # Long bodies, so one page is far larger than a socket buffer.
        db.executemany("INSERT INTO messages VALUES(?,?,'Ana',?,'text',?,0,0,0)",
                       [(i, 1 + i % 3, f"message {i} " + "olá " * 700, 1000 + i) for i in range(1, 601)])
        db.commit()
        db.close()
        self.child = None
        self.start()

    def tearDown(self):
        self.reap()
        shutil.rmtree(self.dir)

    def reap(self):
        if self.child:
            self.child.kill()
            self.child.communicate()

    def spawn(self, db=None, path=None):
        return subprocess.Popen([ENGINE, "--db", db or self.db, "--socket", path or self.path],
                                stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)

    def start(self):
        self.reap()
        self.child = self.spawn()
        line = self.child.stdout.readline()
        self.assertEqual(line, "wblood-engine: ready\n", self.child.stderr.read() if not line else "")

    def stop(self, how=signal.SIGTERM):
        began = time.monotonic()
        self.child.send_signal(how)
        code = self.child.wait(5)
        return code, time.monotonic() - began

    def dial(self, agent=False, timeout=8):
        s = socket.socket(socket.AF_UNIX)
        s.settimeout(timeout)
        s.connect(self.path + (".agent" if agent else ""))
        return s

    @staticmethod
    def rest(s):
        out = b""
        while part := s.recv(65536):
            out += part
        s.close()
        return out

    def raw(self, data, agent=False):
        with self.dial(agent) as s:
            s.sendall(data)
            return self.rest(s)

    def propose(self, name, body):
        line = json.dumps({"op": "draft", "chat": 1, "revision": 1, "agent": name, "body": body})
        return json.loads(self.raw(line.encode() + b"\n", agent=True))["id"]

    def ask(self, agent=False, **request):
        """`agent` picks the listener; a request that needs the wire's own `agent` key goes through `raw`."""
        reply = self.raw(json.dumps(request).encode() + b"\n", agent)
        self.assertTrue(reply.endswith(b"\n") and reply.count(b"\n") == 1, reply[:200])
        return json.loads(reply)

    def refused(self, reply, code):
        self.assertEqual(json.loads(reply) if isinstance(reply, bytes) else reply, {"ok": False, "error": code})

    def test_listeners_are_private_and_agents_only_look_and_propose(self):
        for path in (self.path, self.path + ".agent"):
            self.assertEqual(stat.S_IMODE(os.stat(path).st_mode), 0o600)
        self.assertEqual(self.ask(agent=True, op="status"), self.ask(op="status"))
        for op in ("drafts", "dismiss", "approve", "send", "incoming", "read", "compose", "remember", "resume",
                   "manage", "create", "attach", "stars", "media", "directory", "pins",
                   "createPoll", "createEvent",
                   "previewAll", "manageAll"):
            self.refused(self.ask(agent=True, op=op, chat=1, id=1, revision=1, body="x", sender="x"), "forbidden")
        self.assertEqual(self.ask(op="status")["seq"], 0)

    def test_malformed_requests_are_answered_and_run_nothing(self):
        for line in (b"\n", b"{\n", b"null\n", b"\xff\xfe\n", b'{"op":"read","chat":2}{\n', b"[" * 60000 + b"\n"):
            self.refused(self.raw(line), "bad_request")
        # A whole request without its newline never ran.
        s = self.dial()
        s.sendall(b'{"op":"read","chat":2}')
        s.shutdown(socket.SHUT_WR)
        self.refused(self.rest(s), "bad_request")
        self.assertEqual(self.ask(op="status")["seq"], 0)
        # Only the first line counts, however it was split on the way.
        s = self.dial()
        for part in (b'{"op":', b'"status"', b'}\n{"op":"read","chat":2}\n'):
            s.sendall(part)
            time.sleep(0.02)
        self.assertTrue(json.loads(self.rest(s))["ok"])
        self.assertEqual(self.ask(op="status")["seq"], 0)

    def test_size_limit_is_exact_and_an_oversized_sender_hears_why(self):
        base = b'{"op":"status","pad":""}\n'
        exact = base.replace(b'""', b'"' + b"x" * (65536 - len(base)) + b'"')
        self.assertEqual(len(exact), 65536)
        self.assertTrue(json.loads(self.raw(exact))["ok"])
        self.refused(self.raw(exact.replace(b"x", b"xx", 1)), "too_large")
        self.refused(self.raw(b"x" * 600_000), "too_large")

    def test_stalled_and_slow_clients_delay_nobody(self):
        stalled = [self.dial(agent=True) for _ in range(96)]
        for s in stalled[::2]:
            s.sendall(b'{"op":')
        slow = self.dial()
        slow.sendall(b'{"op":"messages","chat":1,"limit":100}\n')
        began = time.monotonic()
        for _ in range(50):
            self.assertTrue(self.ask(op="messages", chat=1)["ok"])
        self.assertLess(time.monotonic() - began, 1.0)
        # The agents' listener is full of silence, and still takes in a client that asks.
        began = time.monotonic()
        self.assertTrue(self.ask(agent=True, op="status")["ok"])
        self.assertLess(time.monotonic() - began, 1.0)
        self.assertEqual(len(json.loads(self.rest(slow))["messages"]), 100)
        for s in stalled:
            s.close()

    def test_agents_that_never_read_do_not_hold_the_listener(self):
        deaf = [self.dial(agent=True) for _ in range(96)]
        for s in deaf:
            s.sendall(b'{"op":"messages","chat":1,"limit":100}\n')
        began = time.monotonic()
        self.assertTrue(self.ask(agent=True, op="status")["ok"])
        self.assertLess(time.monotonic() - began, 1.0)
        for s in deaf:
            s.close()

    def test_titles_match_without_any_latin_accent(self):
        letters = [chr(c) for block in (range(0xC0, 0x250), range(0x1E00, 0x1F00)) for c in block]
        plain = {c: unicodedata.normalize("NFD", c)[0].lower() for c in letters}
        letters = [c for c in letters if "a" <= plain[c] <= "z"]
        self.assertGreater(len(letters), 480)
        self.stop()
        db = sqlite3.connect(self.db)
        for i in range(0, len(letters), 16):
            db.execute("INSERT INTO chats VALUES(?,?,'direct',0,0,0,1)", (100 + i, "".join(letters[i:i + 16])))
        db.commit()
        db.close()
        self.start()
        for i in range(0, len(letters), 16):
            title = "".join(letters[i:i + 16])
            for query in ("".join(plain[c] for c in title), title, unicodedata.normalize("NFD", title), title.swapcase()):
                found = [c["id"] for c in self.ask(agent=True, op="chats", query=query, limit=100)["chats"]]
                self.assertIn(100 + i, found, (title, query))

    def test_a_proposal_outlives_the_engine_that_took_it(self):
        self.assertEqual(self.raw(b'{"op":"draft","chat":1,"revision":1,"agent":"A","body":"x","key":"k"}\n', True), b'{"ok":true,"id":1}\n')
        self.stop(signal.SIGKILL)
        self.start()
        reply = self.raw(b'{"op":"proposal","agent":"A","key":"k"}\n', True)
        self.assertEqual(reply, b'{"ok":true,"id":1,"chat":1,"agent":"A","body":"x","revision":1,"state":"pending"}\n')

    def test_what_the_user_decided_outlives_a_kill(self):
        store = self.ask(op="status")["store"]
        manage = lambda action, chat, revision, **more: self.ask(op="manage", store=store, action=action, chat=chat, revision=revision, **more)
        for action in ("pin", "mute"):
            self.assertEqual(manage(action, 2, 1, until=int(time.time()) + 3600), {"ok": True, "revision": 1})
        self.assertEqual(manage("star", 2, 1, id=1), {"ok": True, "revision": 1})
        self.assertEqual(self.ask(op="compose", store=store, chat=1, body="kept"), {"ok": True, "revision": 1})
        self.assertEqual(manage("lock", 1, 1), {"ok": True, "revision": 2})
        made = self.ask(op="create", store=store, body="Book club", action="group")["chat"]
        self.assertEqual(manage("clear", 2, 1), {"ok": True, "revision": 2})
        token = "0123456789abcdef" * 2
        sent = self.ask(op="attach", store=store, chat=made, revision=1, body="a.jpg", key=token)
        self.child.kill()
        self.start()
        rows = {c["id"]: c for c in self.ask(op="directory")["chats"]}
        self.assertEqual(list(rows)[0], 2)
        self.assertTrue(rows[2]["pinned"] and rows[2]["muted_until"] > time.time())
        self.assertTrue(rows[1]["locked"] and rows[1]["restricted"] and rows[1]["preview"] == "")
        self.assertEqual([c["id"] for c in self.ask(agent=True, op="chats")["chats"]], [2, made, 3])
        self.refused(self.ask(agent=True, op="messages", chat=1), "not_found")
        self.assertEqual(self.ask(agent=True, op="search", query="message"), {"ok": True, "messages": [], "has_more": False})
        self.assertEqual(self.ask(op="messages", chat=2)["messages"], [])
        self.assertEqual(self.ask(op="stars")["messages"], [])
        self.assertEqual([(m["id"], m["attachment"]) for m in self.ask(op="media")["messages"]], [(sent["id"], token)])
        self.assertEqual(self.ask(op="resume")["composers"], [])
        self.assertEqual(manage("unlock", 1, 2), {"ok": True, "revision": 2})
        self.assertEqual(self.ask(op="resume")["composers"], [{"chat": 1, "body": "kept", "revision": 1}])
        db = sqlite3.connect(self.db)
        self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
        db.close()

    def test_one_voice_note_is_kept_however_often_it_is_sent(self):
        store = self.ask(op="status")["store"]
        note = dict(op="attach", store=store, chat=2, revision=1, body="🎙 0:05", key="0123456789abcdef" * 2, duration=5)
        with ThreadPoolExecutor(12) as pool:
            replies = list(pool.map(lambda _: self.ask(**note), range(12)))
        self.assertEqual(replies, [{"ok": True, "id": 601, "revision": 2}] * 12)
        self.assertEqual(self.ask(op="incoming", chat=2, sender="Ana", body="later")["revision"], 3)
        self.child.kill()
        self.start()
        self.assertEqual(self.ask(**note), {"ok": True, "id": 601, "revision": 3})
        self.refused(self.ask(**{**note, "duration": 6}), "key_conflict")
        self.assertEqual([(m["id"], m["kind"], m["duration"]) for m in self.ask(op="media")["messages"]], [(601, "voice", 5)])
        db = sqlite3.connect(self.db)
        self.assertEqual(db.execute("SELECT kind, duration, mine, deleted FROM messages WHERE body=?", (note["body"],)).fetchall(), [("voice", 5, 1, 0)])
        self.assertEqual(db.execute("SELECT count(*) FROM messages WHERE kind='voice'").fetchone(), (1,))
        db.close()

    def test_links_are_listed_while_messages_arrive_and_after_a_kill(self):
        bodies = [f"https://wblood.example/{i}" if i % 3 else f"http {i}" for i in range(60)]
        with ThreadPoolExecutor(8) as pool:
            sent = [r["id"] for r in pool.map(lambda b: self.ask(op="incoming", chat=2, sender="Ana", body=b), bodies)]
        links = sorted((i for i, b in zip(sent, bodies) if "://" in b), reverse=True)
        seen, before = [], 0
        while True:
            page = self.ask(op="media", chat=2, before=before, limit=7)
            seen += [m["id"] for m in page["messages"]]
            if not page["has_more"]:
                break
            before = seen[-1]
            self.ask(op="incoming", chat=2, sender="Ana", body="www.wblood.example/late")
        self.assertEqual(seen, links)
        self.child.kill()
        self.start()
        everything = [m["id"] for m in self.ask(op="media", limit=100)["messages"]]
        self.assertEqual(everything[-len(links):], links)
        self.assertEqual(len(everything), len(links) + 5)

    def test_message_marks_outlive_a_kill_and_agents_never_see_a_token(self):
        store, token = self.ask(op="status")["store"], "0123456789abcdef" * 2
        manage = lambda action, revision, **more: self.ask(op="manage", store=store, action=action, chat=2, revision=revision, **more)
        first = self.ask(op="send", chat=2, revision=1, body="quicksilver")["id"]
        reply = self.ask(op="attach", store=store, chat=2, revision=2, body="a.jpg", key=token, reply_to=first)["id"]
        self.assertEqual(manage("edit", 3, id=first, body="marigold\nplan"), {"ok": True, "revision": 4})
        self.assertEqual(manage("react", 4, id=reply, body="👩🏽\u200d💻"), {"ok": True, "revision": 4})
        self.assertEqual(manage("pinMessage", 4, id=reply, until=int(time.time()) + 3600), {"ok": True, "revision": 4})
        self.assertEqual(manage("star", 4, id=reply), {"ok": True, "revision": 4})
        self.child.kill()
        self.start()
        row = self.ask(op="pins", chat=2)["messages"][0]
        self.assertEqual((row["id"], row["reaction"], row["reply_to"], row["quote"], row["quote_mine"], row["attachment"]),
                         (reply, "👩🏽\u200d💻", first, "marigold plan", True, token))
        self.assertAlmostEqual(self.ask(op="messages", chat=2, around=first)["messages"][-2]["edited_at"], time.time(), delta=30)
        self.assertEqual(self.ask(op="search", query="quicksilver")["messages"], [])
        for request in (dict(op="messages", chat=2, limit=2), dict(op="messages", chat=2, around=reply), dict(op="search", query="a.jpg"),
                        dict(op="pinnedMessages"), dict(op="starredMessages"), dict(op="sharedMedia", chat=2)):
            raw = self.raw(json.dumps(request).encode() + b"\n", agent=True)
            self.assertNotIn(token.encode(), raw)
            self.assertNotIn(b"attachment", raw)
            self.assertIs(next(m for m in json.loads(raw)["messages"] if m["id"] == reply)["file"], True)
        db = sqlite3.connect(self.db)
        self.assertEqual(db.execute("PRAGMA integrity_check").fetchone(), ("ok",))
        db.execute("INSERT INTO message_fts(message_fts) VALUES('integrity-check')")
        db.close()

    def test_a_caption_is_kept_once_and_found_after_a_kill(self):
        store, token = self.ask(op="status")["store"], "0123456789abcdef" * 2
        photo = dict(op="attach", store=store, chat=2, revision=1, body="IMG_2041.jpg", key=token, caption="Pôr do sol 🌅\nem Cascais")
        with ThreadPoolExecutor(12) as pool:
            replies = list(pool.map(lambda _: self.ask(**photo), range(12)))
        self.assertEqual(replies, [{"ok": True, "id": 601, "revision": 2}] * 12)
        self.child.kill()
        self.start()
        self.assertEqual(self.ask(**photo), replies[0])
        for query in ("cascais", "por 2041", "img_2041"):
            raw = self.raw(json.dumps(dict(op="search", query=query)).encode() + b"\n", agent=True)
            self.assertNotIn(token.encode(), raw)
            [row] = json.loads(raw)["messages"]
            self.assertEqual((row["id"], row["body"], row["caption"], row["file"]), (601, photo["body"], photo["caption"], True))
        self.assertEqual(self.ask(op="chats")["chats"][0]["preview_caption"], photo["caption"])
        self.stop()
        db = sqlite3.connect(self.db)
        for table in ("message_fts", "wblood_captions"):
            db.execute(f"INSERT INTO {table}({table}, rank) VALUES('integrity-check', 1)")
        db.close()

    def test_a_day_is_found_while_messages_arrive(self):
        # Chat 2 holds messages 1, 4, 7 and so on, each sent at 1000 plus its id.
        want = [i for i in range(598, 0, -3) if 1100 <= 1000 + i < 1400]
        stop = threading.Event()

        def write():
            while not stop.is_set():
                self.assertTrue(self.ask(op="incoming", chat=2, sender="Rui", body="olá")["ok"])

        def read(agent):
            for more in ({}, {"query": "olá"}):
                got, before = [], 0
                while True:
                    page = self.ask(agent=agent, op="search", chat=2, since=1100, until=1400, before=before, limit=40, **more)
                    self.assertEqual(page.get("first"), None if more else want[-1])
                    got += [m["id"] for m in page["messages"]]
                    if not page["has_more"]:
                        break
                    before = got[-1]
                self.assertEqual(got, want)

        with ThreadPoolExecutor(5) as pool:
            writer = pool.submit(write)
            readers = [pool.submit(read, agent) for agent in (False, True) * 2]
            try:
                for r in readers:
                    r.result(timeout=20)
            finally:
                stop.set()
            writer.result()

    def test_a_poll_is_made_once_and_its_vote_outlives_a_kill(self):
        store = self.ask(op="status")["store"]
        poll = dict(op="createPoll", store=store, chat=2, revision=1, body="Onde?", options=["Tasca", "Café 🍕"], key="0123456789abcdef" * 2)
        with ThreadPoolExecutor(12) as pool:
            replies = list(pool.map(lambda _: self.ask(**poll), range(12)))
        self.assertEqual(replies, [{"ok": True, "id": 601, "revision": 2}] * 12)
        self.assertEqual(self.ask(op="manage", store=store, action="vote", chat=2, revision=2, id=601, choices=[1]), {"ok": True, "revision": 2})
        self.child.kill()
        self.start()
        self.assertEqual(self.ask(**poll), {"ok": True, "id": 601, "revision": 2})
        for agent in (False, True):
            self.assertEqual(self.ask(agent=agent, op="messages", chat=2, limit=1)["messages"][0]["poll"],
                             {"options": poll["options"], "multiple": False, "choices": [1]})

    def test_clearing_every_chat_takes_what_was_shown_and_nothing_that_came_since(self):
        store = self.ask(op="status")["store"]
        self.assertTrue(self.ask(op="manage", store=store, action="lock", chat=1, revision=1)["ok"])
        stop = threading.Event()

        def write():
            while not stop.is_set():
                self.assertTrue(self.ask(op="incoming", chat=2, sender="Rui", body="x")["ok"])
                time.sleep(0.02)

        def clear():
            """Previews until one is still true when it is confirmed."""
            refused = 0
            while True:
                seen = self.ask(op="previewAll", store=store, action="clear")
                time.sleep(0.004)
                done = self.ask(op="manageAll", store=store, action="clear", token=seen["token"])
                if done["ok"]:
                    return seen, done, refused
                self.assertEqual(done["error"], "stale")
                refused += 1

        with ThreadPoolExecutor(5) as pool:
            writers = [pool.submit(write) for _ in range(3)]
            seen, done, _ = pool.submit(clear).result(timeout=20)
            again = list(pool.map(lambda _: self.ask(op="manageAll", store=store, action="clear", token=seen["token"]), range(2)))
            stop.set()
            for w in writers:
                w.result()
        self.assertEqual(again, [done] * 2)
        self.assertEqual({k: v for k, v in seen.items() if k != "token"}, {k: v for k, v in done.items() if k != "seq"})
        self.assertEqual(done["affected_chats"], 1)
        self.stop()
        db = sqlite3.connect(self.db)
        rows = dict(db.execute("SELECT target, seq FROM events WHERE kind='message'"))
        hidden = {row[0] for row in db.execute("SELECT id FROM messages WHERE deleted=1")}
        self.assertEqual(hidden, set(range(1, 601, 3)) | {i for i, seq in rows.items() if seq < done["seq"]})
        self.assertEqual(len(hidden), done["affected_messages"])
        [(unread, visible)] = db.execute("SELECT unread, (SELECT count(*) FROM messages WHERE chat=2 AND deleted=0) FROM chats WHERE id=2")
        self.assertEqual(unread, visible)
        db.close()

    def test_a_kill_while_every_chat_is_deleted_leaves_all_or_none(self):
        for wait in (0, 0.005, 0.02, 0.08):
            seen = self.ask(op="previewAll", store=self.ask(op="status")["store"], action="delete")
            confirm = dict(op="manageAll", store=self.ask(op="status")["store"], action="delete", token=seen["token"])
            with self.dial() as c:
                c.sendall(json.dumps(confirm).encode() + b"\n")
                time.sleep(wait)
                self.child.kill()
                self.reap()
            db = sqlite3.connect(self.db)
            [(visible, removed, events)] = db.execute("""SELECT (SELECT count(*) FROM messages WHERE chat<>3 AND deleted=0),
                (SELECT count(*) FROM wblood_chats WHERE removed), (SELECT count(*) FROM events)""")
            db.close()
            self.assertIn((visible, removed, events), [(400, 0, 0), (0, 2, 2)])
            self.start()
            done = self.ask(**confirm)
            self.assertEqual((done["affected_chats"], done["affected_messages"], done["seq"]), (2, 400, 2))
            self.assertEqual([c["id"] for c in self.ask(op="chats")["chats"]], [3])
            self.stop()
            self.tearDown()
            self.setUp()

    def test_one_of_many_managers_wins_a_revision(self):
        store = self.ask(op="status")["store"]
        requests = [dict(op="manage", store=store, action="clear", chat=2, revision=1)] * 12 + \
                   [dict(op="send", chat=2, revision=1, body="x")] * 12
        with ThreadPoolExecutor(24) as pool:
            replies = list(pool.map(lambda r: self.ask(**r), requests))
        self.assertEqual(sum(r["ok"] for r in replies), 1)
        self.assertEqual({r["error"] for r in replies if not r["ok"]}, {"stale"})
        self.assertEqual(self.ask(op="status")["seq"], 1)

    def test_a_trickling_client_runs_out_of_time(self):
        s = self.dial(agent=True)
        began = time.monotonic()
        try:
            while time.monotonic() - began < 7:
                s.sendall(b" ")
                time.sleep(0.2)
        except (BrokenPipeError, ConnectionResetError):
            pass
        self.assertLess(time.monotonic() - began, 6.5)
        self.refused(self.rest(s), "timeout")

    def test_clients_that_vanish_leave_the_engine_standing(self):
        for i in range(300):
            s = self.dial(agent=i % 2 == 0)
            if i % 3:
                s.sendall(b'{"op":"messages","chat":1,"limit":100}\n')
            if i % 3 == 2:
                s.recv(10)
            s.close()
        self.assertTrue(self.ask(op="status")["ok"])
        self.assertIsNone(self.child.poll())
        time.sleep(0.2)
        held = subprocess.run(["lsof", "-p", str(self.child.pid)], capture_output=True, text=True).stdout
        self.assertLess(len(re.findall(r"\bunix\b", held)), 6, held)

    def test_a_burst_is_served_whole(self):
        with ThreadPoolExecutor(120) as pool:
            replies = list(pool.map(lambda _: self.ask(agent=True, op="messages", chat=1, limit=20), range(600)))
        self.assertTrue(all(len(r["messages"]) == 20 for r in replies))

    def test_one_writer_wins_a_revision(self):
        drafts = [self.propose(f"a{i}", f"b{i}") for i in range(8)]
        requests = [dict(op="approve", id=d, revision=1) for d in drafts] + [dict(op="send", chat=1, revision=1, body=f"s{i}") for i in range(24)]
        gate = threading.Barrier(len(requests))

        def go(request):
            gate.wait()
            return self.ask(**request)

        with ThreadPoolExecutor(len(requests)) as pool:
            replies = list(pool.map(go, requests))
        self.assertEqual([r for r in replies if r["ok"]], [{"ok": True, "id": 601, "revision": 2}])
        self.assertEqual({r["error"] for r in replies if not r["ok"]}, {"stale"})
        self.assertEqual(self.ask(op="status")["messages"], 601)
        self.assertEqual(self.ask(op="drafts", chat=1)["drafts"], [])

    def test_one_key_makes_one_proposal(self):
        line = b'{"op":"draft","chat":1,"revision":1,"agent":"A","body":"x","key":"k-1"}\n'
        with ThreadPoolExecutor(40) as pool:
            replies = {bytes(r) for r in pool.map(lambda _: self.raw(line, True), range(80))}
        self.assertEqual(replies, {b'{"ok":true,"id":1}\n'})
        self.assertEqual(self.ask(agent=True, op="changes")["seq"], 1)

    def test_concurrent_events_are_all_kept_in_order(self):
        with ThreadPoolExecutor(40) as pool:
            replies = list(pool.map(lambda i: self.ask(op="incoming", chat=2, sender="Rui", body=f"n{i}"), range(200)))
        self.assertEqual(sorted(r["revision"] for r in replies), list(range(2, 202)))
        seen, after = [], 0
        while events := self.ask(agent=True, op="changes", after=after, limit=70)["events"]:
            seen += events
            after = events[-1]["seq"]
        self.assertEqual([e["seq"] for e in seen], list(range(1, 201)))
        self.assertEqual([e["revision"] for e in seen], list(range(2, 202)))

    def test_term_leaves_one_whole_archive_and_no_sockets(self):
        store = self.ask(op="status")["store"]
        self.assertRegex(store, r"^[0-9a-f]{32}$")
        sent = self.ask(op="send", chat=1, revision=1, body="kept ☕")
        silent = self.dial()
        code, took = self.stop()
        self.assertEqual((code, self.child.stderr.read()), (0, ""))
        self.assertLess(took, 1.5)
        self.assertEqual(silent.recv(10), b"")
        silent.close()
        # Apple's SQLite never deletes the -shm; with no -wal beside it, it means nothing.
        self.assertEqual(sorted(set(os.listdir(self.dir)) - {"a.sqlite-shm"}), ["a.sqlite", "a.sqlite.lock"])
        db = sqlite3.connect(self.db)
        self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
        self.assertEqual(db.execute("SELECT body FROM messages WHERE id=?", (sent["id"],)).fetchall(), [("kept ☕",)])
        db.close()
        self.start()
        self.assertEqual(self.ask(op="status"), {"ok": True, "messages": 601, "chats": 3, "seq": 1, "synthetic": True, "store": store})

    def test_a_kill_mid_write_loses_nothing_acknowledged(self):
        acknowledged = []

        def write():
            try:
                while True:
                    acknowledged.append(self.ask(op="incoming", chat=2, sender="Rui", body="x")["id"])
            except (OSError, AssertionError, ValueError):
                pass

        writers = [threading.Thread(target=write) for _ in range(6)]
        for w in writers:
            w.start()
        time.sleep(0.4)
        self.stop(signal.SIGKILL)
        for w in writers:
            w.join()
        self.assertGreater(len(acknowledged), 10)
        # The dead engine's sockets are still there; the next one replaces them.
        self.assertTrue(os.path.exists(self.path))
        self.start()
        self.assertTrue(self.ask(op="status")["ok"])
        self.stop()
        db = sqlite3.connect(self.db)
        self.assertEqual(db.execute("PRAGMA integrity_check").fetchall(), [("ok",)])
        db.execute("INSERT INTO message_fts(message_fts, rank) VALUES('integrity-check', 1)")
        kept = {row[0] for row in db.execute("SELECT id FROM messages WHERE id>600")}
        self.assertLessEqual(set(acknowledged), kept)
        [(revision, unread)] = db.execute("SELECT revision, unread FROM chats WHERE id=2")
        [(events,)] = db.execute("SELECT count(*) FROM events")
        self.assertEqual((revision - 1, unread - 3, events), (len(kept),) * 3)
        db.close()

    def test_a_second_engine_is_refused_and_the_first_unharmed(self):
        other = os.path.join(self.dir, "b.sqlite")
        shutil.copy(self.db, other)
        for db, path in ((self.db, os.path.join(self.dir, "other.sock")), (other, self.path)):
            child = self.spawn(db, path)
            _, err = child.communicate(timeout=5)
            self.assertEqual(child.returncode, 1)
            self.assertIn("already in use", err)
        self.assertTrue(self.ask(op="status")["ok"] and self.ask(agent=True, op="status")["ok"])

    def assert_start_refused(self, db, path):
        with self.spawn(db, path) as child:
            try:
                _, err = child.communicate(timeout=5)
            except subprocess.TimeoutExpired:
                child.kill()
                out, _ = child.communicate()
                self.fail(f"engine took an occupied path or stalled: {out!r}")
            self.assertEqual(child.returncode, 1, err)
            self.assertTrue(err.startswith("wblood-engine: "), err)

    def test_startup_leaves_non_sockets_and_links_alone_on_both_endpoints(self):
        other = os.path.join(self.dir, "other.sqlite")
        shutil.copy(self.db, other)
        stale = os.path.join(self.dir, "stale")
        with socket.socket(socket.AF_UNIX) as s:
            s.bind(stale)
        for suffix in ("", ".agent"):
            for kind in ("file", "fifo", "link", "dangling"):
                with self.subTest(endpoint=suffix, kind=kind):
                    base = os.path.join(self.dir, kind + ("-a" if suffix else "-b"))
                    target = base + suffix
                    if kind == "file":
                        with open(target, "xb") as handle:
                            handle.write(b"keep this")
                    elif kind == "fifo":
                        os.mkfifo(target, mode=0o600)
                    else:
                        os.symlink(stale if kind == "link" else stale + "-missing", target)
                    before = os.lstat(target)
                    self.assert_start_refused(other, base)
                    self.assertTrue(os.path.samestat(before, os.lstat(target)))
                    if suffix:
                        self.assertFalse(os.path.lexists(base))
                    if kind == "file":
                        with open(target, "rb") as handle:
                            self.assertEqual(handle.read(), b"keep this")
        self.assertTrue(stat.S_ISSOCK(os.lstat(stale).st_mode))

    def test_shutdown_leaves_replacements_at_both_paths_alone(self):
        os.rename(self.path, self.path + "-old")
        os.rename(self.path + ".agent", self.path + "-old.agent")
        with open(self.path, "xb") as handle:
            handle.write(b"still here")
        with socket.socket(socket.AF_UNIX) as other:
            other.bind(self.path + ".agent")
            previous = os.lstat(self.path + ".agent")
            self.assertEqual(self.stop()[0], 0)
            self.assertTrue(os.path.samestat(previous, os.lstat(self.path + ".agent")))
            with open(self.path, "rb") as handle:
                self.assertEqual(handle.read(), b"still here")

    def test_rejected_databases_are_not_migrated_or_switched_to_wal(self):
        for label, schema in (("empty", ""), ("unrelated", "CREATE TABLE notes(id INTEGER PRIMARY KEY, body TEXT)"),
                              ("incomplete", SCHEMA + "DROP TABLE drafts;"),
                              ("incompatible", SCHEMA + "CREATE TABLE wblood_chats(chat INTEGER PRIMARY KEY);")):
            path = os.path.join(self.dir, label + ".sqlite")
            with self.subTest(label=label):
                db = sqlite3.connect(path)
                db.executescript(schema)
                db.close()
                with open(path, "rb") as file:
                    before = file.read()
                self.assert_start_refused(path, self.path + "-other")
                with open(path, "rb") as file:
                    self.assertTrue(file.read() == before, "startup changed a database it rejected")
                for suffix in ("-wal", "-shm", "-journal"):
                    self.assertFalse(os.path.exists(path + suffix))

    def test_startup_refuses_what_it_cannot_own(self):
        file = os.path.join(self.dir, "file")
        with open(file, "w") as f:
            f.write("mine")
        other = os.path.join(self.dir, "b.sqlite")
        shutil.copy(self.db, other)
        for db, path in ((os.path.join(self.dir, "none.sqlite"), self.path + "2"), (file, self.path + "2"), (other, file)):
            self.assert_start_refused(db, path)
        with open(file) as f:
            self.assertEqual(f.read(), "mine")
        self.assertFalse(os.path.exists(self.path + "2") or os.path.exists(os.path.join(self.dir, "none.sqlite")))
        for args in ([], ["--db", self.db], ["--db", self.db, "--socket", "relative"], ["--db", self.db, "--socket", "/" + "x" * 95]):
            self.assertEqual(subprocess.run([ENGINE, *args], capture_output=True).returncode, 2)


if __name__ == "__main__":
    unittest.main()
