"""Runs the built wblood binary against a temporary fake engine that follows docs/CONTRACT.md.

WBLOOD_BIN overrides the binary, which defaults to build/wblood in the WhatsBlood root.
"""

import json
import os
import pathlib
import shutil
import socket
import subprocess
import tempfile
import threading
import time
import unittest

ROOT = pathlib.Path(__file__).resolve().parents[2]
BIN = os.environ.get("WBLOOD_BIN", str(ROOT / "build" / "wblood"))
AGENT_OPS = {"status", "chats", "messages", "search", "changes", "draft", "proposal"}
MAX_ID = 2**63 - 1
MAX_TIME = 253402300799
STORE = "0123456789abcdef" * 2
OTHER_STORE = "f" * 32


class FakeEngine:
    """One request and one response per connection on PATH.agent; PATH itself only counts callers."""

    def __init__(self, directory):
        self.base = os.path.join(directory, "s")
        self.requests = []
        self.events = []
        self.drafts = []
        self.keys = {}
        self.store = STORE
        self.revision = 1
        self.reply = None
        self.app_connections = 0
        self.lock = threading.Lock()
        self.listeners = []
        self.listen(self.base, self.count_app)
        self.listen(self.base + ".agent", self.serve)

    def listen(self, path, handler):
        listener = socket.socket(socket.AF_UNIX, socket.SOCK_STREAM)
        listener.bind(path)
        listener.listen(16)
        self.listeners.append(listener)

        def accept():
            while True:
                try:
                    connection, _ = listener.accept()
                except OSError:
                    return
                threading.Thread(target=handler, args=(connection,), daemon=True).start()

        threading.Thread(target=accept, daemon=True).start()

    def close(self):
        for listener in self.listeners:
            try:
                listener.shutdown(socket.SHUT_RDWR)
            except OSError:
                pass
            listener.close()

    def count_app(self, connection):
        self.app_connections += 1
        connection.close()

    def serve(self, connection):
        with connection:
            data = b""
            while not data.endswith(b"\n"):
                chunk = connection.recv(65536)
                if not chunk:
                    return
                data += chunk
            request = json.loads(data)
            with self.lock:
                self.requests.append(request)
            try:
                if self.reply:
                    self.reply(request, connection)
                else:
                    connection.sendall(encode(self.answer(request)))
            except OSError:
                pass

    def answer(self, request):
        op = request["op"]
        with self.lock:
            if op == "status":
                return {
                    "ok": True,
                    "messages": 100000,
                    "chats": 64,
                    "seq": len(self.events),
                    "store": self.store,
                    "synthetic": True,
                }
            if op == "chats":
                return {"ok": True, "chats": []}
            if op == "messages":
                if request["chat"] == 3:
                    return {"ok": False, "error": "restricted"}
                page = {"ok": True, "messages": [], "revision": self.revision, "has_more": False, "has_gap": False}
                if "around" in request:
                    page.update(anchor=request["around"], has_older=False, has_newer=False)
                return page
            if op == "proposal":
                draft = self.keys.get((request["agent"], request["key"]))
                if not draft:
                    return {"ok": False, "error": "not_found"}
                saved = self.drafts[draft - 1]
                fields = {name: saved[name] for name in ("chat", "agent", "body", "revision")}
                return {"ok": True, "id": draft, **fields, "state": "pending"}
            if op in ("search", "pinnedMessages", "starredMessages", "sharedMedia"):
                return {"ok": True, "messages": [], "has_more": False}
            if op == "changes":
                if request.get("store", self.store) != self.store:
                    return {"ok": False, "error": "store_changed"}
                after = request["after"]
                events = [e for e in self.events if e["seq"] > after][: request["limit"]]
                return {"ok": True, "events": events, "seq": events[-1]["seq"] if events else after, "store": self.store}
            if op == "draft":
                key = (request["agent"], request.get("key"))
                if key in self.keys:
                    draft = self.keys[key]
                    if self.drafts[draft - 1] != request:
                        return {"ok": False, "error": "key_conflict"}
                    return {"ok": True, "id": draft}
                if request["revision"] != self.revision:
                    return {"ok": False, "error": "stale"}
                self.drafts.append(request)
                self.add_event("draft", len(self.drafts))
                if key[1]:
                    self.keys[key] = len(self.drafts)
                return {"ok": True, "id": len(self.drafts)}
        return {"ok": False, "error": "unknown_op"}

    def add_event(self, kind="message", target=1):
        self.events.append(
            {"seq": len(self.events) + 1, "chat": 1, "kind": kind, "target": target, "revision": self.revision}
        )


def encode(value):
    return json.dumps(value, ensure_ascii=False).encode() + b"\n"


class EngineCase(unittest.TestCase):
    def setUp(self):
        self.dir = tempfile.mkdtemp(prefix="wblood", dir="/tmp")
        self.addCleanup(shutil.rmtree, self.dir)
        self.engine = FakeEngine(self.dir)
        self.addCleanup(self.engine.close)
        self.env = {"WBLOOD_SOCKET": self.engine.base, "PATH": "/usr/bin:/bin"}

    def wblood(self, *args, stdin=b"", env=None):
        return subprocess.run(
            [BIN, *args], input=stdin, capture_output=True, timeout=10, cwd=self.dir, env=self.env if env is None else env
        )

    def start(self, *args):
        process = subprocess.Popen(
            [BIN, *args], stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.PIPE, cwd=self.dir, env=self.env
        )

        def stop():
            if process.poll() is None:
                process.kill()
            process.communicate()

        self.addCleanup(stop)
        return process

    def succeeds(self, *args, **kwargs):
        result = self.wblood(*args, **kwargs)
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        return [json.loads(line) for line in result.stdout.splitlines()]

    def refuses(self, code, error, *args, **kwargs):
        result = self.wblood(*args, **kwargs)
        self.assertEqual((result.returncode, result.stdout), (code, b""), (args, result.stderr))
        self.assertEqual(result.stderr.count(b"\n"), 1, result.stderr)
        line = json.loads(result.stderr)
        self.assertEqual((line["ok"], line["error"]), (False, error), line)
        return line

    def wait_for(self, condition):
        deadline = time.monotonic() + 10
        while not condition():
            self.assertLess(time.monotonic(), deadline, "timed out waiting")
            time.sleep(0.01)


class CommandTest(EngineCase):
    def test_help_works_without_an_engine(self):
        result = self.wblood("--help", env={})
        self.assertEqual((result.returncode, result.stderr), (0, b""))
        for command in ("status", "chats", "messages", "search", "pins", "stars", "media", "voice", "changes", "watch", "draft"):
            self.assertIn(command.encode(), result.stdout)
        self.assertLess(result.stdout.count(b"\n"), 70)
        self.assertLess(self.wblood("-h", env={}).stdout.count(b"\n"), 40)
        for command in ("messages", "watch", "draft", "voice"):
            help_text = self.wblood(command, "--help", env={})
            self.assertEqual(help_text.returncode, 0)
            self.assertIn(b"--", help_text.stdout)
            if command == "voice":
                for option in (b"--chat", b"--global", b"--from", b"--markdown"):
                    self.assertIn(option, help_text.stdout)

    def test_help_answers_what_the_trial_agents_asked(self):
        def words(*args):
            return " ".join(self.wblood(*args, "--help", env={}).stdout.decode().split())

        self.assertIn("Matches message text, voice transcripts, file names and captions, not the names of people", words("search"))
        self.assertIn("chats --query", words("search"))
        for word in ("--since", "--until", "UTC", "seconds", "first"):
            self.assertIn(word, words("search"))
        for field in ("id", "title", "kind", "unread", "restricted", "has_gap", "revision", "preview", "preview_caption",
                      "ts", "pending"):
            self.assertRegex(words("chats"), rf"\b{field}\b")
        for field in ("id", "chat", "title", "sender", "body", "kind", "ts", "sent_at", "mine", "duration"):
            self.assertRegex(words("messages"), rf"\b{field}\b")
        for field in ("revision", "has_more", "has_gap", "anchor", "has_older", "has_newer", "file", "starred", "reaction",
                      "edited_at", "pinned_until", "reply_to", "quote", "quote_sender", "quote_mine", "caption", "quote_caption",
                      "poll", "event"):
            self.assertRegex(words("messages"), rf"\b{field}\b")
        for state in ("pending", "accepted", "stale", "dismissed"):
            self.assertRegex(words("proposal"), rf"\b{state}\b")

    def test_reads_send_the_contract_requests(self):
        self.assertEqual(self.succeeds("status")[0]["messages"], 100000)
        self.succeeds("chats")
        self.succeeds("chats", "--limit", "100", "--json")
        self.succeeds("messages", "--chat", "2", "--before", "90", "--limit", "5")
        self.succeeds("messages", "--chat", "2", "--after", "90", "--limit", "5")
        self.succeeds("messages", "--chat", "2", "--before", "0", "--after", "90")
        self.succeeds("messages", "--chat", "2", "--before", "90", "--after", "0")
        self.succeeds("search", "café aurora")
        self.succeeds("search", "cafe", "--chat", "2", "--before", "70", "--limit", "3")
        self.succeeds("changes", "--after", "4", "--limit", "9")
        self.assertEqual(
            self.engine.requests,
            [
                {"op": "status"},
                {"op": "chats", "limit": 50},
                {"op": "chats", "limit": 100},
                {"op": "messages", "chat": 2, "before": 90, "limit": 5},
                {"op": "messages", "chat": 2, "before": 0, "after": 90, "limit": 5},
                {"op": "messages", "chat": 2, "before": 0, "after": 90, "limit": 50},
                {"op": "messages", "chat": 2, "before": 90, "limit": 50},
                {"op": "search", "query": "café aurora", "chat": 0, "before": 0, "limit": 50},
                {"op": "search", "query": "cafe", "chat": 2, "before": 70, "limit": 3},
                {"op": "changes", "after": 4, "limit": 9},
            ],
        )
        self.assertEqual(self.engine.app_connections, 0)

    def test_search_sends_the_times_it_was_given_and_no_others(self):
        self.succeeds("search", "cafe", "--since", "5")
        self.succeeds("search", "cafe", "--until", "9", "--json")
        self.succeeds("search", "--chat", "2", "--since", "5", "--until", "9")
        self.succeeds("search", "--chat", "2", "--until", str(MAX_TIME), "--before", "70", "--limit", "3")
        rest = {"before": 0, "limit": 50}
        self.assertEqual(
            self.engine.requests,
            [
                {"op": "search", "query": "cafe", "chat": 0, "since": 5, **rest},
                {"op": "search", "query": "cafe", "chat": 0, "until": 9, **rest},
                {"op": "search", "chat": 2, "since": 5, "until": 9, **rest},
                {"op": "search", "chat": 2, "until": MAX_TIME, "before": 70, "limit": 3},
            ],
        )
        self.assertEqual(self.engine.app_connections, 0)

    def test_an_engine_that_ignores_a_time_is_noticed(self):
        reply = {"ok": True, "messages": [{"id": 2, "ts": 9}, {"id": 1, "ts": 5}], "has_more": False}
        self.engine.reply = lambda request, connection: connection.sendall(encode(reply))
        for times, code in (((), 0), (("--since", "5"), 0), (("--since", "5", "--until", "10"), 0), (("--since", "6"), 3),
                            (("--until", "9"), 3), (("--since", "10", "--until", "11"), 3)):
            with self.subTest(times=times):
                if code:
                    self.assertIn("older version", self.refuses(code, "bad_response", "search", "cafe", *times)["detail"])
                else:
                    self.assertEqual(self.succeeds("search", "cafe", *times), [reply])
        self.engine.reply = lambda request, connection: connection.sendall(encode({"ok": False, "error": "bad_query"}))
        self.refuses(1, "bad_query", "search", "--chat", "2", "--since", "5")

    def test_pins_stars_and_media_send_the_contract_requests(self):
        for command, op in (("pins", "pinnedMessages"), ("stars", "starredMessages"), ("media", "sharedMedia")):
            with self.subTest(command=command):
                self.engine.requests.clear()
                self.assertEqual(self.succeeds(command), [{"ok": True, "messages": [], "has_more": False}])
                self.succeeds(command, "--chat", "2", "--before", str(MAX_ID), "--limit", "100", "--json")
                self.assertEqual(
                    self.engine.requests,
                    [
                        {"op": op, "chat": 0, "before": 0, "limit": 50},
                        {"op": op, "chat": 2, "before": MAX_ID, "limit": 100},
                    ],
                )
        self.assertEqual(self.engine.app_connections, 0)

    def test_pins_stars_and_media_keep_the_engines_errors(self):
        for error in ("unknown_op", "forbidden", "not_found", "busy"):
            self.engine.reply = lambda request, connection, error=error: connection.sendall(
                encode({"ok": False, "error": error})
            )
            for command in ("pins", "stars", "media"):
                self.refuses(1, error, command, "--chat", "2")

    def test_chats_can_be_found_by_name(self):
        self.succeeds("chats", "--query", "marina c")
        self.succeeds("chats", "--query", "50% _ $(id) É", "--limit", "3")
        self.assertEqual(
            self.engine.requests,
            [
                {"op": "chats", "limit": 50, "query": "marina c"},
                {"op": "chats", "limit": 3, "query": "50% _ $(id) É"},
            ],
        )

    def test_all_asks_for_every_chat_at_once(self):
        self.engine.reply = lambda request, connection: connection.sendall(
            encode({"ok": True, "chats": [], "has_more": False})
        )
        self.succeeds("chats", "--all")
        self.succeeds("chats", "--all", "--query", "marina", "--json")
        self.assertEqual(
            self.engine.requests, [{"op": "chats", "all": True}, {"op": "chats", "all": True, "query": "marina"}]
        )

    def test_an_engine_that_ignores_all_is_noticed(self):
        chat = {"id": 2, "title": "Lisbon weekend", "pending": 0}
        for count, more, code in ((50, True, 3), (100, True, 3), (50, None, 3), (50, False, 0), (500, False, 0), (500, True, 0)):
            reply = {"ok": True, "chats": [chat] * count}
            if more is not None:
                reply["has_more"] = more
            self.engine.reply = lambda request, connection, reply=encode(reply): connection.sendall(reply)
            for name in ((), ("--query", "lisbon")):
                with self.subTest(count=count, more=more, name=name):
                    if code:
                        self.refuses(code, "bad_response", "chats", "--all", *name)
                    else:
                        self.assertEqual(self.succeeds("chats", "--all", *name)[0], reply)

    def test_around_counts_messages_on_each_side(self):
        around = ("messages", "--chat", "2", "--around", "40")
        self.succeeds(*around)
        self.succeeds(*around, "--limit", "25")
        self.succeeds(*around, "--limit", "1", "--before", "0", "--after", "0")
        self.assertEqual(
            self.engine.requests,
            [{"op": "messages", "chat": 2, "before": 0, "around": 40, "limit": limit} for limit in (5, 25, 1)],
        )

    def test_an_engine_that_ignores_around_is_noticed(self):
        for extra in ({}, {"anchor": 41}):
            reply = encode({"ok": True, "messages": [], "revision": 1, "has_more": False, "has_gap": False, **extra})
            self.engine.reply = lambda request, connection, reply=reply: connection.sendall(reply)
            self.refuses(3, "bad_response", "messages", "--chat", "2", "--around", "40")

    def test_an_engine_that_ignores_a_name_is_noticed(self):
        chat = {"id": 2, "title": "Lisbon weekend"}
        for chats, code in (([], 0), ([{**chat, "pending": 0}], 0), ([{**chat, "pending": 0}, chat], 3)):
            reply = encode({"ok": True, "chats": chats})
            self.engine.reply = lambda request, connection, reply=reply: connection.sendall(reply)
            self.assertEqual(self.wblood("chats", "--query", "lisbon").returncode, code)
            self.assertEqual(self.wblood("chats").returncode, 0)
        self.refuses(3, "bad_response", "chats", "--query", "marina")

    def test_a_keyed_draft_can_be_read_back(self):
        self.succeeds("draft", "--chat", "1", "--revision", "1", "--agent", "José", "--key", "k1", stdin=b"hi")
        proposal = self.succeeds("proposal", "--agent", "José", "--key", "k1")
        self.assertEqual(
            proposal, [{"ok": True, "id": 1, "chat": 1, "agent": "José", "body": "hi", "revision": 1, "state": "pending"}]
        )
        self.assertEqual(self.engine.requests[-1], {"op": "proposal", "agent": "José", "key": "k1"})
        self.refuses(1, "not_found", "proposal", "--agent", "Other", "--key", "k1")

    def test_the_reply_line_is_printed_unchanged(self):
        line = '{"ok":true, "messages":[{"body":"caf\\u00e9 \\"x\\"\\n🙂"}],"extra":1}\n'.encode()
        self.engine.reply = lambda request, connection: connection.sendall(line)
        self.assertEqual(self.wblood("messages", "--chat", "1").stdout, line)

    def test_a_reply_in_many_pieces_is_joined(self):
        line = encode({"ok": True, "messages": [{"body": "é" * 2000} for _ in range(100)]})

        def reply(request, connection):
            for at in range(0, len(line), 7001):
                connection.sendall(line[at : at + 7001])

        self.engine.reply = reply
        self.assertEqual(self.wblood("messages", "--chat", "1").stdout, line)

    def test_shell_text_stays_text(self):
        hostile = "$(touch pwned) `touch pwned`; touch pwned | \"x\" 'y' \\ \n%s"
        self.succeeds("search", hostile)
        self.succeeds("draft", "--chat", "1", "--revision", "1", "--agent", "$(id)", stdin=hostile.encode())
        self.assertEqual(self.engine.requests[0]["query"], hostile)
        self.assertEqual((self.engine.drafts[0]["body"], self.engine.drafts[0]["agent"]), (hostile, "$(id)"))
        self.assertEqual(sorted(os.listdir(self.dir)), ["s", "s.agent"])

    def test_a_query_can_start_with_a_dash_after_the_separator(self):
        self.succeeds("search", "--", "--limit")
        self.assertEqual(self.engine.requests[0]["query"], "--limit")

    def test_draft_sends_stdin_without_its_final_newline(self):
        reply = self.succeeds(
            "draft", "--chat", "1", "--revision", "1", "--agent", "Research", stdin="Olá!\n\n  See you \"soon\" \n".encode()
        )
        self.assertEqual(reply, [{"ok": True, "id": 1}])
        self.assertEqual(
            self.engine.requests,
            [{"op": "draft", "chat": 1, "revision": 1, "agent": "Research", "body": "Olá!\n\n  See you \"soon\" "}],
        )

    def test_draft_body_limits(self):
        draft = ("draft", "--chat", "1", "--revision", "1", "--agent", "A")
        self.succeeds(*draft, stdin=b"x" * 4000 + b"\n")
        self.succeeds(*draft, stdin=b"\x01" * 4000)
        self.assertEqual([len(d["body"]) for d in self.engine.drafts], [4000, 4000])
        self.refuses(2, "bad_body", *draft, stdin=b"x" * 4001)
        self.refuses(2, "bad_body", *draft, stdin="é".encode() * 2001)
        self.refuses(2, "bad_body", *draft, stdin=b"x" * 5_000_000)
        self.refuses(2, "bad_body", *draft, stdin=b"")
        self.refuses(2, "bad_body", *draft, stdin=" \t\u00a0\n\n".encode())
        self.refuses(2, "bad_body", *draft, stdin=b"\xff\xfe")
        self.assertEqual(len(self.engine.requests), 2)

    def test_a_stale_draft_is_refused_by_the_engine(self):
        self.engine.revision = 2
        self.refuses(1, "stale", "draft", "--chat", "1", "--revision", "1", "--agent", "A", stdin=b"hi")
        self.assertEqual(len(self.engine.requests), 1)

    def test_a_key_makes_an_uncertain_draft_safe_to_repeat(self):
        draft = ("draft", "--chat", "1", "--revision", "1", "--agent", "A", "--key", "plan.1_a-B")
        self.engine.reply = lambda request, connection: self.engine.answer(request)
        self.refuses(3, "bad_response", *draft, stdin=b"hi")
        self.assertEqual(len(self.engine.requests), 1)
        self.assertEqual(self.engine.requests[0]["key"], "plan.1_a-B")
        self.engine.reply = None
        self.engine.revision = 2
        self.assertEqual(self.succeeds(*draft, stdin=b"hi\n"), [{"ok": True, "id": 1}])
        self.assertEqual((len(self.engine.drafts), len(self.engine.events)), (1, 1))
        self.refuses(1, "key_conflict", *draft, stdin=b"something else")

    def test_a_key_can_be_96_characters(self):
        self.succeeds("draft", "--chat", "1", "--revision", "1", "--agent", "A", "--key", "k" * 96, stdin=b"hi")
        self.assertEqual(self.engine.requests[0]["key"], "k" * 96)

    def test_bad_arguments_never_reach_the_engine(self):
        for args in (
            (),
            ("nope",),
            ("status", "extra"),
            ("status", "--limit", "1"),
            ("chats", "--limit", "0"),
            ("chats", "--limit", "101"),
            ("chats", "--limit", "-1"),
            ("chats", "--limit", "1e1"),
            ("chats", "--limit", ""),
            ("chats", "--limit"),
            ("chats", "--limit", "1", "--limit", "2"),
            ("chats", "--all", "--limit", "50"),
            ("chats", "--all", "--limit", "101"),
            ("chats", "--all", "--query", ""),
            ("chats", "--all=5"),
            ("messages",),
            ("messages", "--chat", "0"),
            ("messages", "--chat", str(MAX_ID + 1)),
            ("messages", "--chat", "99999999999999999999999"),
            ("messages", "--chat", "1", "--before", str(MAX_ID + 1)),
            ("messages", "--chat", "1", "--after", str(MAX_ID + 1)),
            ("messages", "--chat", "1", "--after", "-1"),
            ("messages", "--chat", "1", "--after", "5", "--before", "9"),
            ("messages", "--chat", "1", "--around", "0"),
            ("messages", "--chat", "1", "--around", str(MAX_ID + 1)),
            ("messages", "--chat", "1", "--around", "5", "--before", "9"),
            ("messages", "--chat", "1", "--around", "5", "--after", "2"),
            ("messages", "--chat", "1", "--around", "5", "--limit", "26"),
            ("messages", "--chat", "1", "--around", "5", "--limit", "0"),
            ("messages", "--chat", "1", "--limit", "101"),
            ("messages", "--around", "5"),
            ("chats", "--query", ""),
            ("chats", "--query", " \u00a0"),
            ("chats", "--query", "é" * 257),
            ("chats", "Marina"),
            ("proposal",),
            ("proposal", "--agent", "A"),
            ("proposal", "--key", "k"),
            ("proposal", "--agent", "A", "--key", ""),
            ("proposal", "--agent", "A", "--key", "a b"),
            ("proposal", "--agent", " ", "--key", "k"),
            ("proposal", "--agent", "x" * 129, "--key", "k"),
            ("search", "cafe", "--after", "5"),
            ("search",),
            ("search", ""),
            ("search", "  "),
            ("search", "two", "words"),
            ("search", "x" * 513),
            ("search", "é" * 257),
            ("search", "--chat", "2"),
            ("search", "--since", "5"),
            ("search", "--since", "5", "--until", "9"),
            ("search", "", "--chat", "2", "--since", "5"),
            ("search", "cafe", "--since", "5", "--until", "5"),
            ("search", "cafe", "--since", "6", "--until", "5"),
            ("search", "cafe", "--since", "5", "--since", "6"),
            *(
                ("search", "cafe", name, value)
                for name in ("--since", "--until")
                for value in ("", "0", "-1", "1.5", "1e9", " 5", "0x5", "now", "2026-12-24", "2026-12-24T00:00:00Z",
                              str(MAX_TIME + 1), "1798070400000", str(2**64 - 1), str(2**64))
            ),
            ("messages", "--chat", "2", "--since", "5"),
            ("chats", "--until", "5"),
            *(
                (command, *args)
                for command in ("pins", "stars", "media")
                for args in (
                    ("words",),
                    ("--limit", "0"),
                    ("--limit", "101"),
                    ("--chat", "-1"),
                    ("--chat", str(MAX_ID + 1)),
                    ("--before", "x"),
                    ("--after", "5"),
                    ("--around", "5"),
                )
            ),
            ("changes", "--after", "x"),
            ("watch", "--interval", "99"),
            ("watch", "--interval", "60001"),
            ("watch", "--timeout", "86401"),
            ("watch", "--checkpoint", ""),
            ("draft", "--chat", "1", "--revision", "1"),
            ("draft", "--chat", "1", "--agent", "A"),
            ("draft", "--chat", "1", "--revision", "0", "--agent", "A"),
            ("draft", "--chat", "1", "--revision", "1", "--agent", " "),
            ("draft", "--chat", "1", "--revision", "1", "--agent", "a\nb"),
            ("draft", "--chat", "1", "--revision", "1", "--agent", "x" * 129),
            ("draft", "--chat", "1", "--revision", "1", "--agent", "é" * 65),
            *(
                ("draft", "--chat", "1", "--revision", "1", "--agent", "A", "--key", key)
                for key in ("", " ", "a b", "a/b", "é", "a\n", "$(id)", "k" * 97)
            ),
        ):
            with self.subTest(args=args):
                self.refuses(2, "bad_args", *args, stdin=b"hi")
        self.assertEqual(self.engine.requests, [])

    def test_the_longest_text_the_engine_takes_is_sent(self):
        self.succeeds("search", "é" * 256)
        self.succeeds("draft", "--chat", "1", "--revision", "1", "--agent", "é" * 64, stdin="é".encode() * 2000)
        search, draft = self.engine.requests
        sizes = [len(text.encode()) for text in (search["query"], draft["agent"], draft["body"])]
        self.assertEqual(sizes, [512, 128, 4000])

    def test_errors_name_the_missing_argument(self):
        self.assertIn("--chat", self.refuses(2, "bad_args", "messages")["detail"])
        both = self.refuses(2, "bad_args", "messages", "--chat", "1", "--before", "9", "--after", "5")["detail"]
        self.assertTrue("--before" in both and "--after" in both, both)
        self.assertIn("--revision", self.refuses(2, "bad_args", "draft", "--chat", "1", "--agent", "A")["detail"])
        nothing = self.refuses(2, "bad_args", "search")["detail"]
        for word in ("QUERY", "--chat", "--since", "--until"):
            self.assertIn(word, nothing)
        self.assertIn("milliseconds", self.refuses(2, "bad_args", "search", "a", "--since", "1798070400000")["detail"])

    def test_owner_operations_do_not_exist(self):
        for op in ("send", "approve", "dismiss", "read", "incoming", "drafts", "manage", "edit", "react", "rename",
                   "pinMessage", "attach", "create", "directory", "pinnedMessages"):
            self.refuses(2, "bad_args", op)
        self.assertEqual(self.engine.requests, [])

    def test_the_largest_ids_are_sent_exactly(self):
        self.succeeds("messages", "--chat", str(MAX_ID), "--before", str(MAX_ID))
        self.succeeds("messages", "--chat", str(MAX_ID), "--after", str(MAX_ID))
        before, after = self.engine.requests
        self.assertEqual((before["chat"], before["before"], after["after"]), (MAX_ID, MAX_ID, MAX_ID))

    def test_the_socket_path_is_checked(self):
        for path in (None, "", "relative/s", "/tmp/" + "x" * 91):
            env = {} if path is None else {"WBLOOD_SOCKET": path}
            self.refuses(2, "bad_socket", "status", env=env)


class FailureTest(EngineCase):
    def test_engine_errors_exit_1(self):
        self.refuses(1, "restricted", "messages", "--chat", "3")

    def test_a_missing_or_stopped_engine_exits_3(self):
        self.refuses(3, "engine_unavailable", "status", env={"WBLOOD_SOCKET": self.dir + "/none"})
        self.engine.close()
        self.refuses(3, "engine_unavailable", "status")

    def test_malformed_replies_exit_3(self):
        for reply in (
            b"",
            b"\n",
            b"nope\n",
            b"[]\n",
            b"{}\n",
            b'{"ok":1}\n',
            b'{"ok":false}\n',
            b'{"ok":true}',
            b'{"ok":true}\n{"ok":true}\n',
            b'{"ok":true,"x":"\xff"}\n',
            b'{"ok":true,"x":"' + b"x" * (4 * 1024 * 1024) + b'"}\n',
        ):
            with self.subTest(reply=reply[:40]):
                self.engine.reply = lambda request, connection, reply=reply: connection.sendall(reply)
                self.refuses(3, "bad_response", "status")

    def test_a_silent_engine_times_out(self):
        self.engine.reply = lambda request, connection: time.sleep(8)
        started = time.monotonic()
        self.refuses(3, "timeout", "draft", "--chat", "1", "--revision", "1", "--agent", "A", stdin=b"hi")
        self.assertLess(time.monotonic() - started, 7)
        self.assertEqual(len(self.engine.requests), 1, "a draft must not be sent twice")


class WatchTest(EngineCase):
    def checkpoint(self):
        return json.loads(pathlib.Path(self.dir, "seen").read_text())

    def test_watch_pages_through_a_backlog_in_order(self):
        for _ in range(7):
            self.engine.add_event()
        events = self.succeeds("watch", "--after", "2", "--limit", "2", "--timeout", "1")
        self.assertEqual(events, self.engine.events[2:])

    def test_watch_flushes_each_event_as_it_happens(self):
        process = self.start("watch", "--interval", "100")
        for seq in (1, 2):
            self.engine.add_event()
            self.assertEqual(json.loads(process.stdout.readline())["seq"], seq)
        self.assertIsNone(process.poll())

    def test_watch_resumes_from_its_checkpoint(self):
        watch = ("watch", "--after", "0", "--checkpoint", "seen", "--timeout", "1")
        self.engine.add_event()
        self.engine.add_event()
        self.assertEqual([e["seq"] for e in self.succeeds(*watch)], [1, 2])
        self.assertEqual(self.checkpoint(), {"store": STORE, "seq": 2})
        self.assertEqual(os.stat(self.dir + "/seen").st_mode & 0o777, 0o600)
        self.engine.add_event()
        self.assertEqual([e["seq"] for e in self.succeeds(*watch)], [3])
        self.assertEqual(self.succeeds(*watch), [])

    def test_a_killed_watch_loses_nothing(self):
        process = self.start("watch", "--checkpoint", "seen", "--interval", "100")
        self.engine.add_event()
        process.stdout.readline()
        self.wait_for(lambda: self.checkpoint()["seq"] == 1)
        process.kill()
        process.wait()
        self.engine.add_event()
        events = self.succeeds("watch", "--checkpoint", "seen", "--timeout", "1")
        self.assertEqual([e["seq"] for e in events], [2])

    def test_watch_stops_when_the_engine_does(self):
        process = self.start("watch", "--checkpoint", "seen", "--interval", "100")
        self.engine.add_event()
        process.stdout.readline()
        self.engine.close()
        self.assertEqual(process.wait(timeout=10), 3)
        self.assertEqual(json.loads(process.stderr.readline())["error"], "engine_unavailable")
        self.assertEqual(self.checkpoint(), {"store": STORE, "seq": 1})

    def test_watch_never_overwrites_a_file_that_is_not_a_checkpoint(self):
        self.engine.add_event()
        good = json.dumps({"store": STORE, "seq": 1})
        for text in (
            "my notes\n",
            "",
            "1\n",
            "{}",
            json.dumps({"store": STORE}),
            json.dumps({"seq": 1}),
            json.dumps({"store": STORE.upper(), "seq": 1}),
            json.dumps({"store": STORE, "seq": -1}),
            json.dumps({"store": STORE, "seq": MAX_ID + 1}),
            json.dumps({"store": STORE, "seq": 1, "notes": "keep"}),
            good + good,
            good + " " * 500,
        ):
            path = pathlib.Path(self.dir, "notes")
            path.write_text(text)
            self.refuses(2, "bad_checkpoint", "watch", "--checkpoint", "notes", "--timeout", "1")
            self.assertEqual(path.read_text(), text)

    def test_watch_refuses_a_position_the_engine_has_not_reached(self):
        self.engine.add_event()
        self.refuses(1, "checkpoint_ahead", "watch", "--after", "2", "--timeout", "1")

    def test_a_checkpoint_from_another_store_is_refused(self):
        watch = ("watch", "--checkpoint", "seen", "--timeout", "1")
        self.engine.add_event()
        self.succeeds(*watch)
        self.engine.store = OTHER_STORE
        for _ in range(5):
            self.engine.add_event()
        self.refuses(1, "store_changed", *watch)
        self.assertEqual(self.checkpoint(), {"store": STORE, "seq": 1})

    def test_a_quiet_first_watch_still_remembers_its_store(self):
        watch = ("watch", "--after", "1", "--checkpoint", "seen", "--timeout", "1")
        self.engine.add_event()
        self.assertEqual(self.succeeds(*watch), [])
        self.assertEqual(self.checkpoint(), {"store": STORE, "seq": 1})
        self.engine.store = OTHER_STORE
        self.engine.add_event()
        self.refuses(1, "store_changed", *watch)

    def test_a_running_watch_stops_when_the_store_changes(self):
        for args in (("--checkpoint", "seen"), ()):
            with self.subTest(args=args):
                self.engine.store = STORE
                process = self.start("watch", "--interval", "100", *args)
                self.engine.add_event()
                process.stdout.readline()
                with self.engine.lock:
                    self.engine.store = OTHER_STORE
                    self.engine.add_event()
                self.assertEqual(process.wait(timeout=10), 1)
                self.assertEqual(json.loads(process.stderr.readline())["error"], "store_changed")
                self.assertEqual(process.stdout.read(), b"")
                self.engine.events.clear()
        self.assertEqual(self.checkpoint(), {"store": STORE, "seq": 1})

    def test_watch_checks_the_store_in_each_reply_itself(self):
        event = {"seq": 1, "chat": 1, "kind": "message", "target": 1, "revision": 1}
        for store, code, error in (
            (OTHER_STORE, 1, "store_changed"),
            (None, 3, "bad_response"),
            ("", 3, "bad_response"),
            (7, 3, "bad_response"),
        ):

            def reply(request, connection, store=store):
                value = {"ok": True, "seq": 1, "events": [event], "store": store}
                if request["op"] == "status":
                    value["store"] = STORE
                elif store is None:
                    del value["store"]
                connection.sendall(encode(value))

            with self.subTest(store=store):
                self.engine.reply = reply
                self.refuses(code, error, "watch", "--timeout", "1")
                self.assertEqual(self.engine.requests[-1]["store"], STORE)

    def test_two_watches_cannot_share_a_checkpoint(self):
        first = self.start("watch", "--checkpoint", "seen", "--interval", "100")
        self.engine.add_event()
        first.stdout.readline()
        self.refuses(2, "checkpoint_busy", "watch", "--checkpoint", "seen", "--timeout", "1")

    def test_watch_refuses_events_out_of_order(self):
        event = {"seq": 1, "chat": 1, "kind": "message", "target": 1, "revision": 1}

        def reply(request, connection):
            if request["op"] == "status":
                connection.sendall(encode({"ok": True, "seq": 5, "store": STORE}))
            else:
                connection.sendall(encode({"ok": True, "events": [event], "seq": 1, "store": STORE}))

        self.engine.reply = reply
        self.refuses(3, "bad_response", "watch", "--after", "1", "--timeout", "1")

    def test_three_agents_work_at_once(self):
        watchers = [self.start("watch", "--checkpoint", f"seen{n}", "--interval", "100") for n in range(3)]
        failures = []

        def agent(name):
            for n in range(20):
                result = self.wblood(
                    "draft", "--chat", "1", "--revision", "1", "--agent", name, stdin=f"{name} {n}".encode()
                )
                if result.returncode or self.wblood("messages", "--chat", "1").returncode:
                    failures.append(result.stderr)

        threads = [threading.Thread(target=agent, args=(f"agent-{n}",)) for n in range(3)]
        for thread in threads:
            thread.start()
        for thread in threads:
            thread.join()
        self.assertEqual(failures, [])
        self.assertEqual(
            sorted((d["agent"], d["body"]) for d in self.engine.drafts),
            sorted((f"agent-{a}", f"agent-{a} {n}") for a in range(3) for n in range(20)),
        )
        for watcher in watchers:
            seen = [json.loads(watcher.stdout.readline())["seq"] for _ in range(60)]
            self.assertEqual(seen, list(range(1, 61)))
        self.assertLessEqual({r["op"] for r in self.engine.requests}, AGENT_OPS)
        self.assertEqual(self.engine.app_connections, 0)


if __name__ == "__main__":
    unittest.main()
