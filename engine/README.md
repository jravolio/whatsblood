# wblood-engine

Owns one synthetic WhatsBlood archive and answers for it on two Unix sockets. [docs/CONTRACT.md](../docs/CONTRACT.md) defines the wire and the schema; this covers what the engine adds. Nothing here transmits anything: `send`, `approve` and `incoming` only write to the local archive.

## Run

From the repository root. The engine writes to the archive, so give it a private copy of the seed, never the seed itself.

```sh
dir=$(mktemp -d) && cp build/seed.sqlite "$dir/whatsblood.sqlite"
build/wblood-engine --db "$dir/whatsblood.sqlite" --socket "$dir/wblood.sock"
```

It prints `wblood-engine: ready` on stdout once both sockets accept. TERM or INT stops it: responses under way get up to a second, the sockets are removed, and the archive is left as one file (Apple's SQLite may leave a `-shm`, which means nothing alone). Exit status is 0 after a stop, 1 when it can't start or serve, 2 for bad options.

`PATH.lock` beside the archive keeps a second engine off it. Use a private directory for both socket paths. The engine checks the entry type and file identity before removing a stale socket or cleaning up on exit. It refuses regular files, links and live listeners.

Before schema changes, the engine checks the seed tables, required columns and full-text index with a zero-row query. It installs any missing WhatsBlood tables and indexes in one transaction and prepares the application queries before committing. A schema error rolls back the migration. WAL mode starts after validation. The process tests compare the database bytes before and after rejected opens.

## Build and test

Run `./scripts/setup` from the project root first. The engine embeds SQLite 3.55.0 with FTS5 enabled and loadable extensions disabled. Older system libraries can reject the search triggers when `trusted_schema` is off. [SQLite 3.44](https://www.sqlite.org/releaselog/3_44_0.html) added support for this combination. The engine keeps that protection on and uses the existing archive format.

From `engine/`, run the following commands.

```sh
../scripts/blood build engine.main -o ../build/wblood-engine
../scripts/blood test
../scripts/blood check
../scripts/blood lint
python3 tests/test_engine.py    # drives build/wblood-engine; WBLOOD_ENGINE=PATH picks another binary
```

## Files

| File | Holds |
|---|---|
| `server.blood` | the listeners, the single-threaded readiness loop, deadlines and limits |
| `dispatch.blood` | one request line to one response line, and what agents may ask |
| `store.blood` | prepared queries, archive access and transactions |
| `search.blood` | what a person typed to an FTS5 expression of literal words, and how titles compare |
| `voice.blood`, `voice_text.blood` | read-only sampling, writing habits and the [VOICE.md export](../docs/VOICE.md) |
| `wire.blood` | request and response shapes, error codes, field limits |
| `sqlite.blood` | the embedded SQLite binding |

## Behavior beyond the contract

- Errors: `bad_request`, `too_large`, `timeout`, `unknown_op`, `forbidden`, `bad_query`, `bad_body`, `bad_agent`, `bad_sender`, `bad_key`, `key_conflict`, `store_changed`, `not_found`, `restricted`, `blocked`, `draft`, `chat_limit`, `pin_limit`, `not_editable`, `edit_expired`, `reply_gone`, `wrong_kind`, `event_cancelled`, `stale`, `not_pending`, `busy`, `storage`.
- A write checks the chat first, then its fields, then the key, then the revision.
- The [voice request](../docs/CONTRACT.md#voice) reads one snapshot. It uses the message event at the next revision to identify an accepted draft. The partial index `wblood_message_revision` makes that lookup local to a chat and revision. A different message with the same text still counts.
- `send` and `incoming` bodies share the 4000-byte limit. `incoming` ignores `revision`.
- `limit` over 100 means 100. `drafts` returns the newest ones that fit, oldest first.
- Searching a restricted chat by id finds nothing; an unknown chat is `not_found`.
- `search` also takes `since`, which is included, and `until`, which is not, as UTC seconds. Either may be left out. An `until` that is not after `since` is `bad_request`. The caller turns a local day into the two, taking both midnights from its calendar, since a day is not always 86,400 seconds.
- With `since` or `until` and a `chat`, `search` needs no `query`: it lists what was said in that chat in that time, newest first. The reply then has `first`, the id of the oldest such message, on every page. To jump to a day, send only `since` and open `messages` `around` that id: a day without messages leads to the next one that has some. With no such message there is no `first`. Without a `query`, a missing `chat` or time is `bad_query`. An engine from before these fields ignores them.
- `chats` with a `query` ignores case in any script and accents on Latin letters, both ways: `tomas` and `TOMÁS` both find Tomás. Restricted chats match too, since their titles are listed anyway. A blank query, or one over 512 bytes, is `bad_query`. The reply sets `has_more` when `limit` cut it short. Use `all` or a narrower search before choosing a namesake.
- `chats` with `"all":true` lists every chat its caller may see, up to 500, in one reply. It works with `query` and on both sockets, and hides the same chats as without it. With a `limit` it is `bad_request`. `has_more` is then true only in an archive with over 500. An engine from before `all` ignores it and answers with 50.
- `around` takes 5 neighbours a side by default, and a `limit` over 25 means 25. More than one of `before`, `after` and `around` is `bad_request`.
- `proposal` checks the agent, then the key, then whether the pair exists, then the chat. Its `revision` is the one the proposal was written against.
- A request must end in a newline to run. Anything after the first newline is ignored.
- A request has 5 seconds to arrive and a response 10 to be read. Each listener holds 96 clients; when it is full, one that has made no headway for 250 ms gives way.
- `busy` means another process held the archive's write lock for 250 ms. Nothing changed, so ask again.
- The engine adds the tables `wblood_archive`, `wblood_draft_keys`, `wblood_window`, `wblood_composers`, `wblood_sent_editors`, `wblood_chats`, `wblood_stars`, `wblood_attachments`, `wblood_details`, `wblood_cards`, `wblood_sweeps`, the search table `wblood_captions` and six indexes, all prefixed `wblood_`. An archive without them gets them when it opens, and its own tables keep their shape. An archive with tables from any other engine is refused unchanged, because its locks would not carry over.
- A `send` that empties a saved draft also records which revision it emptied, in the same transaction. `resume` gives the newest one as that composer's `sent_revision`, and leaves it out until there is one. Nothing else records it: not `approve`, `clear`, `delete`, `attach`, a refused `send` or one that emptied nothing. The table holds only a chat and a revision, never words, and agents can't read it.

## Managing chats

These operations answer only on the app's socket, apart from the three lists agents may read under [Messages](#messages). The first three rows need the exact `store`.

| Request | Reply |
|---|---|
| `manage` `chat` `revision` `action`, and `id`, `body`, `until`, `choices` or `editor_revision` where the action needs it | `revision` |
| `create` `body` (the title) `action` (`direct` or `group`) | `chat` |
| `attach` `chat` `revision` `body` (a label, such as the file's name) `key` (32 lowercase hex digits) `duration`? (whole seconds, for a voice note) `caption`? (words sent with a file) `reply_to`? | `id`, `revision` |
| `createPoll` `chat` `revision` `body` (the question) `options` `multiple`? `key` `reply_to`? | `id`, `revision` |
| `createEvent` `chat` `revision` `body` (the title) `starts` `ends`? `place`? `details`? `key` `reply_to`? | `id`, `revision` |
| `stars` `chat`? `before`? `limit`? | `messages`, `has_more` |
| `media` `chat`? `before`? `limit`? (voice clips, attachments and messages with a web link) | `messages`, `has_more` |
| `pins` `chat`? `before`? `limit`? (messages whose pin has not run out) | `messages`, `has_more` |
| `directory` `query`? `limit`? (`chats`, but 500 by default and at most) | `chats`, `has_more` |

| Action | Event target | Moves the chat to a new revision |
|---|---|---|
| `pin`, `archive`, `favorite`, `unread`, `mute` (`until`), and `unpin`, `unarchive`, `unfavorite`, `read`, `unmute`; `rename` (`body`); also `create` | 4503599627370496 | no |
| `clear`, `deleteMessage` (`id`), `edit` (`id`, `body`), `cancelEvent` (`id`) | 4503599627370497 | yes |
| `react` (`id`, `body`), `pinMessage` (`id`, `until`), `unpinMessage` (`id`), `vote` (`id`, `choices`), `respond` (`id`, `body`) | 4503599627370497 | no |
| `lock`, `block`, `delete` | 4503599627370498 | yes |
| `unlock`, `unblock` | 4503599627370498 | no |
| `star`, `unstar` (`id`) | 4503599627370499 + `id` * 2, plus 1 for `star` | no |

- These events have kind `read`, the only fitting kind the schema allows. No message id reaches 2^52, so a real read is never mistaken for one.
- An action that moves the chat to a new revision also makes its pending proposals stale. An action that changes nothing answers `ok` and records no event.
- `unread` marks a chat by hand. The `read` operation leaves that mark alone. The `read` and `clear` actions take off both the mark and the count.
- `deleteMessage` lowers the count by one if the message was unread: an incoming one with fewer newer incoming ones than the count. It never touches the mark.
- A locked chat reads as `restricted` in the app and refuses every action but `unlock`. Its saved draft stays in the archive, out of `resume`, until then. A chat the archive itself restricts can't be managed at all.
- A deleted chat is `not_found` for everyone. For agents a locked one is too, and neither appears in their `chats`, `search` or `changes`. `seq` still passes the hidden events, and `status` still counts every row.
- `blocked` refuses `send`, `attach`, `createPoll`, `createEvent`, `incoming`, `approve` and proposals. Agents get `restricted` instead and never see the `blocked` flag.
- `clear` and `delete` refuse with `draft` while a saved draft has text, unless `editor_revision` is that draft's revision. Then the draft goes too, and the reply carries its next `editor_revision`.
- `clear` and `delete` blank the text of every proposal in the chat. `deleteMessage` blanks only a proposal that says exactly what the message said, and only if no visible message there still says it. A key keeps answering its proposal's id either way.
- Clearing and deleting hide messages; the rows stay in the file. A `wblood-engine` built before these operations knows nothing of locks, blocks or deleted chats, so never open the same archive with one.
- `attach` with the same `key`, `chat`, `body`, `duration`, `caption` and `reply_to` answers the first message's id again, even after newer messages. The same `key` with anything else is `key_conflict`. A `/` in the label is `bad_body`: the engine stores a label and a token, never a path or a file.
- `attach` with a `duration` of 1 to 900 makes a message of kind `voice` that long. Without one, or with 0, it makes `text`. Over 900 is `bad_request`. A voice note's body is its label, such as `🎙 0:05`, not a transcript.
- A `caption` goes with a file, not a voice note: with a `duration` it is `bad_request`. It may have line breaks, links and `/`. The label and the caption together are at most 4000 bytes, and a caption of only spaces is `bad_body`. It can't be changed after sending.
- `media` finds a link in a message by its text alone: `http://` or `https://` followed by a letter or digit, or `www.` followed by one and not part of a longer word or an e-mail address, in any case. Bare `http`, `www.` or `wblood.example` is not a link. Nothing is fetched. A row with an `attachment` is a file, one of kind `voice` is a clip, and any other is a link. A message that is more than one of these comes once.
- The index behind `media` is built the first time this engine opens an archive, and replaces the one for voice clips alone.
- `create` refuses with `chat_limit` at 500 chats, locked and archived ones included, because `directory` shows no more.
- `chats` lists pinned chats first. A chat with nothing to show comes last.
- `rename` changes the title everywhere at once, for a contact or a group. The names on messages already sent stay.
- `pinned`, `archived`, `blocked`, `locked`, `favorite`, `manual`, `preview_mine`, `muted_until`, `starred` and `attachment` are left out when false, 0 or empty. So is every field in the next section.

### Every chat at once

`previewAll` says what an action on every chat would change. `manageAll` then does it, if everything is still as the preview found it. Both answer only on the app's socket and need the exact `store`. The `action` is `archive`, `clear` or `delete`.

| Request | Reply |
|---|---|
| `previewAll` `action` | `token`, `affected_chats`, `affected_messages`, `affected_stars`, `affected_drafts` |
| `manageAll` `action` `token` `discard_drafts`? | the same four counts and `seq`, the last event recorded |

- Each chat gets what the single action gives it, with the same event and revision, in one transaction: all of them or none. There is no upper limit, so chats past the 500 in `directory` are included and counted.
- `archive` reaches every chat not archived yet, and its other three counts are 0. `clear` reaches every chat with a message, an unread mark, unsent text or a proposal's words. `delete` reaches every chat. Archived and blocked chats are included.
- A locked chat, or one the archive restricts, is never changed or counted, and no reply says that one was passed over. The app must not say how many either.
- `manageAll` is `stale` once anything changed since the preview: a message in any chat, or anything `manage`, `create`, `attach`, `createPoll` or `createEvent` did. For `clear` and `delete` a change to unsent text counts too. Reading, and what agents propose, do not count, so an agent can't keep a person from confirming. `clear` can therefore take a proposal made after the preview, and reach one chat more than it showed.
- `clear` and `delete` are refused with `draft` while a chat they reach has unsent text, unless `discard_drafts` is `true`. The token already ties that to the version the preview counted.
- A `token` is good for one action and does not run out with time. Sent again, it answers what it did the first time and does nothing more, whatever happened since. If two windows confirm the same preview, it happens once.
- With nothing to change, both answer 0 and nothing is recorded.
- After `manageAll`, read `directory` and `resume` again and follow `changes` from its `seq`.

## Messages

| Field | Meaning |
|---|---|
| `reaction` | the user's own reaction |
| `edited_at` | when the words last changed, never before the message's `ts` |
| `pinned_until` | when the pin runs out, or ran out: compare it with the clock |
| `reply_to` | the id of the message this one answers |
| `quote`, `quote_sender`, `quote_mine` | that message now, while it is still there |
| `file` | for agents only, `true` where the app gets an `attachment` token |
| `caption` | the words sent with a file, whose name is the `body` |
| `quote_caption` | the caption of the file that `quote` names, cut like `quote` |

- After an event with target 4503599627370497, read every loaded message of that chat again. Rows may be gone, and those that stay may have other words, marks or quotes: changing one message also changes the quote in each reply to it.
- `react` takes one emoji, with its skin tone, flag or joined parts, or an empty `body` to take the reaction off. Anything else is `bad_body`, keycaps such as 1️⃣ included.
- `edit` is for the user's own text: a voice note, a file or someone else's message is `not_editable`. More than 900 seconds after the message's `ts` it is `edit_expired`. Search, `media` and previews follow in the same transaction, and the old words leave a proposal the way `deleteMessage` makes them.
- `pinMessage` needs an `until` in the future. With three pins still running in the chat, a fourth message is `pin_limit`. Pinning one again changes its `until`.
- `react`, `edit`, `pinMessage`, `vote`, `respond` and `cancelEvent` are refused with `blocked` in a blocked chat. `unpinMessage` and `rename` are not.
- `send`, `attach`, `createPoll` and `createEvent` take `reply_to`, a visible message of the same chat. Any other is `reply_gone`. The reply never holds the quoted words, so searching them finds only the original. `quote` is one line of at most 200 bytes, ending on a whole character. When the original is deleted the three quote fields go and `reply_to` stays.
- `search` looks in what was said, and in the names and captions of files. The words of a query may be split between a file's name and its caption, but not a quoted phrase.
- Where a message has a `caption`, agents get it too. `chats` gives the newest message's as `preview_caption`, at most 200 characters, beside the file name in `preview`. `changes` carries neither.
- Agents may read three lists: `pinnedMessages`, `starredMessages` and `sharedMedia`. They answer what `pins`, `stars` and `media` do, less what is hidden from agents: a locked or deleted chat is `not_found` by id, and a restricted one is an empty list. No reply to an agent carries an `attachment` token.

### Polls and events

A poll or an event is a message of kind `text` whose `body` is the question or the title. Paging, replies, stars, pins, reactions and `deleteMessage` treat it like any other. Search and quotes know only the `body`.

| Field | Value |
|---|---|
| `poll` | `options` (texts), `multiple`, `choices` (the user's votes, as places in `options` from 0, in order) |
| `event` | `starts`, `ends` (0 when open), `place`, `details`, `response` (`going`, `maybe`, `declined` or empty), `cancelled` |

Every part is always present, and a message has at most one of the two fields.

- The archive has nobody else's votes or responses, so there are no counts.
- `createPoll` takes 2 to 12 different `options` of at most 400 bytes each. A wrong number of them is `bad_request`; a blank, repeated or longer one is `bad_body`. All the texts of one poll or event together are at most 4000 bytes, like one message.
- `createEvent` needs a `starts` in the future and an `ends` after it, if there is one. Otherwise it is `bad_request`.
- Asking again with the same `key` and the same contents answers the first message's id. That holds after a vote, a response, a cancellation, the event's start, or the deletion of the message or of the one it replies to. A deleted message stays deleted. Anything else under that `key` is `key_conflict`, and polls and events share their keys. If the first request was never saved, the retry is judged as new, so an event that has started by then is `bad_request`.
- `vote` replaces the user's choices; an empty `choices` withdraws them. A choice that isn't there, comes twice, or is a second one where `multiple` is false is `bad_request`. On anything but a poll it is `wrong_kind`.
- `respond` puts the response in `body`, or takes it off with an empty one. It works until the event is cancelled, then it is `event_cancelled`; the engine doesn't close an event when it ends. `cancelEvent` is for the user's own event, else `not_editable`, and can't be undone. On anything but an event both are `wrong_kind`.
- `edit` on a poll or an event is `not_editable`.
- Agents read both fields wherever they may read the message. They can't create, vote, respond or cancel.

To add another kind, give `Card` in `wire.blood` one more optional field. The table `wblood_cards` keeps a card as JSON, and `message_at` reads it only for messages that have a row in `wblood_details`, so ordinary ones cost nothing.
