#!/usr/bin/python3
"""Builds the synthetic WhatsBlood archive and its spoken voice note. See fixtures/README.md."""

import argparse
import hashlib
import os
import random
import re
import sqlite3
import subprocess
import sys
import tempfile
import wave
from collections import Counter
from datetime import datetime, timedelta, timezone

from chats import CHATS, MARKERS, VOICE_TRANSCRIPT
from scenes import CLOSERS, POOLS, SCENES

SEED = "wblood-fixtures-1"
TOTAL_MESSAGES = 100000
VOICE_NAME = "Samantha"
VOICE_SECONDS = 23
VOICE_RATE = 44100
LOCAL = timezone(timedelta(hours=1))

SCHEMA = """
CREATE TABLE chats(
  id INTEGER PRIMARY KEY NOT NULL,
  title TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('direct','group')),
  unread INTEGER NOT NULL CHECK(unread >= 0),
  restricted INTEGER NOT NULL CHECK(restricted IN (0,1)),
  has_gap INTEGER NOT NULL CHECK(has_gap IN (0,1)),
  revision INTEGER NOT NULL CHECK(revision >= 1)
);
CREATE TABLE messages(
  id INTEGER PRIMARY KEY NOT NULL,
  chat INTEGER NOT NULL,
  sender TEXT NOT NULL,
  body TEXT NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('text','voice')),
  ts INTEGER NOT NULL,
  mine INTEGER NOT NULL CHECK(mine IN (0,1)),
  duration INTEGER NOT NULL CHECK(duration >= 0),
  deleted INTEGER NOT NULL CHECK(deleted IN (0,1))
);
CREATE INDEX messages_chat_id ON messages(chat, id);
CREATE VIRTUAL TABLE message_fts USING fts5(body, content='messages', content_rowid='id', tokenize='unicode61 remove_diacritics 2');
CREATE TRIGGER messages_fts_insert AFTER INSERT ON messages BEGIN
  INSERT INTO message_fts(rowid, body) VALUES (new.id, new.body);
END;
CREATE TRIGGER messages_fts_delete AFTER DELETE ON messages BEGIN
  INSERT INTO message_fts(message_fts, rowid, body) VALUES ('delete', old.id, old.body);
END;
CREATE TRIGGER messages_fts_update AFTER UPDATE OF id, body ON messages BEGIN
  INSERT INTO message_fts(message_fts, rowid, body) VALUES ('delete', old.id, old.body);
  INSERT INTO message_fts(rowid, body) VALUES (new.id, new.body);
END;
CREATE TABLE drafts(
  id INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
  chat INTEGER NOT NULL,
  agent TEXT NOT NULL,
  body TEXT NOT NULL,
  revision INTEGER NOT NULL,
  state TEXT NOT NULL CHECK(state IN ('pending','dismissed','accepted','stale'))
);
CREATE TABLE events(
  seq INTEGER PRIMARY KEY AUTOINCREMENT NOT NULL,
  chat INTEGER NOT NULL,
  kind TEXT NOT NULL CHECK(kind IN ('draft','dismiss','message','read')),
  target INTEGER NOT NULL,
  revision INTEGER NOT NULL
);
"""

ME = "You"
OFFICE_HOURS = {"work", "service", "repair", "private", "ceramics", "vet", "bike"}
GAP_UNITS = {"m": 60, "h": 3600, "d": 86400}
CHOICE = re.compile(r"\[([^\[\]]*)\]")
SLOT = re.compile(r"\{([a-z]+)(\d?)\}")
TAIL_LINE = re.compile(r"^(?:\((?:(\d+)([mhd])|0)\) )?(?:(>|<)|([^:<]+?)(?=:| <))(:?)(.*)$")


class SeedError(Exception):
    pass


class Message:
    __slots__ = ("sender", "body", "ts", "kind", "deleted")

    def __init__(self, sender, body, ts=0, kind="text", deleted=0):
        self.sender, self.body, self.ts, self.kind, self.deleted = sender, body, ts, kind, deleted


class Scene:
    def __init__(self, block):
        header, *lines = block.strip().splitlines()
        tags, hours = header[1:].split()
        self.tags = set(tags.split(","))
        self.yearly = "yearly" in self.tags
        self.hours = tuple(int(hour) for hour in hours.split("-"))
        if self.tags & OFFICE_HOURS:
            lines = [line.replace("{day", "{weekday") for line in lines]
        self.lines = [tuple(line.split(": ", 1)) for line in lines]
        self.needs_group = any(role == "C" for role, _ in self.lines)


def parse_scenes(text=SCENES):
    return [Scene(block) for block in text.strip().split("\n\n")]


def local_time(text):
    return int(datetime.strptime(text, "%Y-%m-%d %H:%M").replace(tzinfo=LOCAL).timestamp())


def local_day(moment):
    return (moment + 3600) // 86400


def expand(template, slots, rng):
    while True:
        match = CHOICE.search(template)
        if not match:
            break
        template = template[:match.start()] + rng.choice(match.group(1).split("|")) + template[match.end():]

    def fill(match):
        name, suffix = match.groups()
        key = name + suffix
        if key not in slots:
            used = {value for other, value in slots.items() if other.rstrip("0123456789") == name}
            slots[key] = rng.choice([value for value in POOLS[name] if value not in used])
        return slots[key]

    while SLOT.search(template):
        template = SLOT.sub(fill, template, count=1)
    text = " ".join(template.split())
    text = re.sub(r" ([,.])", r"\1", text)
    text = re.sub(r"([?!])[.,]", r"\1", text)
    return re.sub(r"(^|[?!.] )([a-z])", lambda match: match.group(1) + match.group(2).upper(), text)


def lowercase_habit(sender):
    return (0.0, 0.03, 0.12, 0.3)[hashlib.sha256(sender.encode()).digest()[0] % 4]


def cast(scene, chat, rng):
    others = chat.members or [chat.title]
    people = [ME] + rng.sample(others, len(others))
    if chat.kind == "group":
        speakers = rng.sample(people, len(people))
    else:
        speakers = rng.sample(people, 2)
    roles = dict(zip("ABC", speakers))
    roles["M"] = ME
    roles["T"] = people[1]
    return roles


def least_used(template, slots, seen, rng):
    """Expands a line a few ways and keeps the wording this chat has used least."""
    options = []
    for _ in range(4):
        trial = dict(slots)
        body = expand(template, trial, rng)
        options.append((seen[body] if len(body) > 24 else 0, len(options), body, trial))
        if not options[-1][0]:
            break
    _, _, body, trial = min(options, key=lambda option: option[:2])
    slots.update(trial)
    return body


def perform(scene, chat, seen, rng):
    roles, slots, messages = cast(scene, chat, rng), {}, []
    for role, template in scene.lines:
        body = least_used(template, slots, seen, rng)
        sender = roles[role]
        if rng.random() < lowercase_habit(sender):
            body = body.lower()
        typo = misspell(body, rng) if rng.random() < 0.006 else None
        if typo:
            messages.append(Message(sender, typo[0]))
            messages.append(Message(sender, "*" + typo[1]))
        else:
            messages.append(Message(sender, body))
    if rng.random() < 0.3:
        group = next((tag for tag in CLOSERS if tag in scene.tags), "default")
        previous = messages[-1].sender
        candidates = [person for person in roles.values() if person != previous]
        messages.append(Message(rng.choice(candidates), rng.choice(CLOSERS[group])))
    return messages


def misspell(body, rng):
    words = [match for match in re.finditer(r"\b[a-z]{5,}\b", body)]
    if not words:
        return None
    word = rng.choice(words)
    text = word.group()
    at = rng.randrange(1, len(text) - 2)
    if text[at] == text[at + 1]:
        return None
    wrong = text[:at] + text[at + 1] + text[at] + text[at + 2:]
    return body[:word.start()] + wrong + body[word.end():], text


def parse_tail(text, chat):
    """Returns (gap before in seconds or None, Message) pairs from the hand-written notation."""
    parsed = []
    for line in text.strip().splitlines():
        match = TAIL_LINE.match(line)
        if not match:
            raise SeedError("unreadable line in chat %d: %s" % (chat.id, line))
        amount, unit, arrow, name, _, body = match.groups()
        gap = None
        if line.startswith("("):
            gap = int(amount) * GAP_UNITS[unit] if amount else 0
        sender = name or (ME if arrow == ">" else chat.title)
        if name and name not in chat.members:
            raise SeedError("%s is not in chat %d" % (name, chat.id))
        body, kind, deleted = body.strip(), "text", 0
        if body == "VOICE" or body == "<VOICE":
            body, kind = VOICE_TRANSCRIPT, "voice"
        elif body.startswith("DELETED ") or body.startswith("<DELETED "):
            body, deleted = body.split("DELETED ", 1)[1], 1
        parsed.append((gap, Message(sender, body, kind=kind, deleted=deleted)))
    return parsed


def typing_gap(body, rng):
    return 4 + len(body) // 6 + rng.randrange(3, 75)


def pause(rng):
    roll = rng.random()
    if roll < 0.06:
        return 0
    if roll < 0.52:
        return rng.randrange(3, 40)
    if roll < 0.9:
        return rng.randrange(40, 300)
    return rng.randrange(300, 2400)


def build_tail(chat, rng):
    parsed = parse_tail(chat.tail, chat)
    moment = local_time(chat.ends)
    for index in range(len(parsed) - 1, -1, -1):
        gap, message = parsed[index]
        message.ts = moment
        moment -= typing_gap(message.body, rng) if gap is None else gap
    return [message for _, message in parsed]


def build_markers(chat, rng):
    blocks = []
    for chat_id, date, text in MARKERS:
        if chat_id != chat.id:
            continue
        messages = []
        for gap, message in parse_tail(text, chat):
            message.ts = typing_gap(message.body, rng) if gap is None else gap
            messages.append(message)
        blocks.append((local_time(date), messages))
    return blocks


def choose_performance(chat, scenes, recent, yearly_used, day, seen, rng):
    """Prefers wording this chat has not used, so long lines rarely repeat within a conversation."""
    pool = []
    while not pool:
        tag = rng.choice(chat.tags)
        pool = [scene for scene in scenes if tag in scene.tags and scene not in recent
                and (chat.kind == "group" or not scene.needs_group)
                and not (scene.yearly and day - yearly_used.get(id(scene), -999) < 340)]
        if not pool:
            del recent[:len(recent) // 2 + 1]
    best = None
    for _ in range(10):
        scene = rng.choice(pool)
        messages = perform(scene, chat, seen, rng)
        repeats = sum(seen[message.body] for message in messages if len(message.body) > 24)
        if best is None or repeats < best[0]:
            best = (repeats, scene, messages)
        if not repeats:
            break
    return best[1], best[2]


def build_history(chat, scenes, needed, tail_start, rng):
    markers = build_markers(chat, rng)
    needed -= sum(len(messages) for _, messages in markers)
    if needed < 0:
        raise SeedError("chat %d has no room for its markers" % chat.id)
    first = local_day(local_time(chat.since + " 00:00"))
    last = local_day(tail_start) - 1
    days = list(range(first, last + 1))
    if chat.gap:
        lost_from, lost_to = (local_day(local_time(edge + " 00:00")) for edge in chat.gap)
        days = [day for day in days if not lost_from <= day <= lost_to]
    estimate = max(1, round(needed / 5.0))
    calendar = sorted(rng.choices(days, k=estimate))
    blocks, count, recent, yearly_used, seen = [], 0, [], {}, Counter()
    while count < needed:
        day = calendar[len(blocks)] if len(blocks) < len(calendar) else rng.choice(days)
        scene, messages = choose_performance(chat, scenes, recent, yearly_used, day, seen, rng)
        if "work" in scene.tags and "friend" not in scene.tags:
            weekday = datetime.fromtimestamp(day * 86400, timezone.utc).weekday()
            day -= max(0, weekday - 4)
        if scene.yearly:
            yearly_used[id(scene)] = day
        recent.append(scene)
        del recent[:-18]
        seen.update(message.body for message in messages)
        opens, closes = scene.hours
        start = day * 86400 - 3600 + rng.randrange(opens * 3600, closes * 3600)
        for message in messages:
            message.ts = pause(rng)
            message.deleted = int(rng.random() < 0.005)
        blocks.append((start, messages))
        count += len(messages)
    blocks.sort(key=lambda block: block[0])
    surplus = count - needed
    while surplus:
        dropped = min(surplus, len(blocks[0][1]))
        del blocks[0][1][:dropped]
        if not blocks[0][1]:
            del blocks[0]
        surplus -= dropped
    history, clock = [], 0
    for start, messages in sorted(blocks + markers, key=lambda block: block[0]):
        clock = max(start, clock + 90)
        for index, message in enumerate(messages):
            clock += message.ts if index else 0
            message.ts = clock
            history.append(message)
    if history and history[-1].ts >= tail_start:
        raise SeedError("history of chat %d runs into its recent messages" % chat.id)
    return history


def allocate(chats, total):
    """Splits the total by share, giving rounding leftovers to the largest remainders."""
    counts = {chat.id: chat.count for chat in chats if chat.count}
    sharing = [chat for chat in chats if not chat.count]
    room = total - sum(counts.values())
    weight = sum(chat.share for chat in sharing)
    for chat in sharing:
        counts[chat.id] = room * chat.share // weight
    leftovers = sorted(sharing, key=lambda chat: (-(room * chat.share % weight), chat.id))
    for chat in leftovers[:total - sum(counts.values())]:
        counts[chat.id] += 1
    return counts


def generate():
    """Returns (chat rows, message rows) for the whole archive, always the same ones."""
    scenes = parse_scenes()
    counts = allocate(CHATS, TOTAL_MESSAGES)
    merged = []
    for chat in CHATS:
        rng = random.Random("%s:%d" % (SEED, chat.id))
        tail = build_tail(chat, rng)
        history = build_history(chat, scenes, counts[chat.id] - len(tail), tail[0].ts, rng)
        merged.extend((message.ts, chat.id, order, message) for order, message in enumerate(history + tail))
    merged.sort(key=lambda entry: entry[:3])
    chat_rows = [(chat.id, chat.title, chat.kind, chat.unread, chat.restricted, int(bool(chat.gap)), 1) for chat in CHATS]
    message_rows = [
        (row_id, chat_id, message.sender, message.body, message.kind, ts, int(message.sender == ME),
         VOICE_SECONDS if message.kind == "voice" else 0, message.deleted)
        for row_id, (ts, chat_id, _, message) in enumerate(merged, 1)
    ]
    return chat_rows, message_rows


def content_digest(database):
    """Hashes logical content, so it does not depend on the SQLite version that wrote the file."""
    digest = hashlib.sha256()
    for table in ("chats", "messages", "drafts", "events"):
        for row in database.execute("SELECT * FROM %s ORDER BY 1" % table):
            digest.update(repr(row).encode("utf-8"))
    return digest.hexdigest()


def build_database(path):
    """Writes a closed, self-contained archive to a path that must not exist yet."""
    chat_rows, message_rows = generate()
    database = sqlite3.connect(path, isolation_level=None)
    try:
        database.executescript("PRAGMA journal_mode=DELETE; PRAGMA synchronous=OFF;" + SCHEMA)
        database.execute("BEGIN")
        database.executemany("INSERT INTO chats VALUES (?,?,?,?,?,?,?)", chat_rows)
        database.executemany("INSERT INTO messages VALUES (?,?,?,?,?,?,?,?,?)", message_rows)
        database.execute("COMMIT")
        database.execute("INSERT INTO message_fts(message_fts) VALUES ('optimize')")
        database.execute("INSERT INTO message_fts(message_fts, rank) VALUES ('integrity-check', 1)")
        database.execute("VACUUM")
        if database.execute("PRAGMA integrity_check").fetchone()[0] != "ok":
            raise SeedError("SQLite integrity check failed")
        return content_digest(database)
    finally:
        database.close()


def render_voice(path):
    """Speaks the transcript into a file and pads it with silence to exactly VOICE_SECONDS.

    say exits 0 and uses the default voice when the requested one is missing, hence the lookup.
    """
    with tempfile.TemporaryDirectory(prefix="wblood-voice-") as scratch:
        spoken, converted = os.path.join(scratch, "note.aiff"), os.path.join(scratch, "note.wav")
        installed = run_tool(["/usr/bin/say", "-v", "?"])
        if not re.search(r"^%s\b" % re.escape(VOICE_NAME), installed, re.MULTILINE):
            raise SeedError("the %s voice is not installed, add it in System Settings" % VOICE_NAME)
        run_tool(["/usr/bin/say", "-v", VOICE_NAME, "-o", spoken, "--", VOICE_TRANSCRIPT])
        run_tool(["/usr/bin/afconvert", "-f", "WAVE", "-d", "LEI16@%d" % VOICE_RATE, "-c", "1", spoken, converted])
        with wave.open(converted, "rb") as source:
            frames = source.readframes(source.getnframes())
    missing = VOICE_SECONDS * VOICE_RATE * 2 - len(frames)
    if not 0 <= missing < 2 * VOICE_RATE * 2:
        raise SeedError("the voice note runs %.1f s, expected just under %d s" % (len(frames) / 2 / VOICE_RATE, VOICE_SECONDS))
    with wave.open(path, "wb") as target:
        target.setnchannels(1)
        target.setsampwidth(2)
        target.setframerate(VOICE_RATE)
        target.writeframes(frames + bytes(missing))


def run_tool(command):
    result = subprocess.run(command, stdout=subprocess.PIPE, stderr=subprocess.PIPE, universal_newlines=True)
    if result.returncode:
        raise SeedError("%s failed: %s" % (os.path.basename(command[0]), result.stderr.strip() or result.returncode))
    return result.stdout


def write_outputs(output, voice):
    """Publish the archive and optional spoken fixture only once all requested outputs exist."""
    output = os.path.abspath(output)
    if voice is not None:
        voice = os.path.abspath(voice)
        if voice == output:
            raise SeedError("the recording and archive need different paths")
    for suffix in ("-wal", "-shm", "-journal"):
        if os.path.exists(output + suffix):
            raise SeedError("%s%s exists, close whatever has the seed open" % (output, suffix))
    os.makedirs(os.path.dirname(output), exist_ok=True)
    if voice is not None:
        os.makedirs(os.path.dirname(voice), exist_ok=True)
    with tempfile.TemporaryDirectory(prefix=".seed-", dir=os.path.dirname(output)) as staging:
        staged_voice, staged_output = os.path.join(staging, "voice.wav"), os.path.join(staging, "seed.sqlite")
        if voice is not None:
            render_voice(staged_voice)
        digest = build_database(staged_output)
        if voice is not None:
            os.replace(staged_voice, voice)
        os.replace(staged_output, output)
    return digest


def main(arguments=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--output", required=True, help="SQLite archive to write")
    speech = parser.add_mutually_exclusive_group(required=True)
    speech.add_argument("--voice", help="WAV voice note to write on macOS")
    speech.add_argument("--archive-only", action="store_true", help="Build the same database without synthesizing audio")
    options = parser.parse_args(arguments)
    try:
        digest = write_outputs(options.output, options.voice)
    except (SeedError, OSError, sqlite3.Error) as error:
        print("seed: %s" % error, file=sys.stderr)
        return 1
    print("%d messages in %d chats, content %s" % (TOTAL_MESSAGES, len(CHATS), digest))
    if options.voice is not None:
        print("%d s voice note spoken by %s" % (VOICE_SECONDS, VOICE_NAME))
    return 0


if __name__ == "__main__":
    sys.exit(main())
