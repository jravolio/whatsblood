# WhatsBlood local protocol v1

The Blood engine is the sole database writer. The desktop and the CLI talk to different Unix sockets in a private directory. Neither endpoint connects to WhatsApp.

| Endpoint | Allowed operations |
|---|---|
| `$WBLOOD_SOCKET.agent` | `status`, `chats`, `messages`, `search`, `changes`, `draft`, `proposal`, `pinnedMessages`, `starredMessages`, `sharedMedia`, `voice` |
| `$WBLOOD_SOCKET` | All agent operations plus `drafts`, `approve`, `dismiss`, `send`, `read`, `incoming`, `resume`, `compose`, `remember`, `directory`, `create`, `manage`, `attach`, `stars`, `media`, `pins`, `createPoll`, `createEvent`, `previewAll`, `manageAll` |

The listener determines the client's capabilities. No flag changes the role. The CLI has no send path. A process with unrestricted access as the same local user can open the desktop socket or the database directly. This split is useful for trusted tools only. Use separate OS identities or a broker before attaching untrusted agents or using real data.

## Framing

One UTF-8 JSON object and LF in each direction per connection. The request fits in 65,536 bytes including LF. The reply limit is 4 MiB. Only the desktop's private `resume` call can grow to 24 MiB to hold all 500 editors after JSON escaping. An unknown field is ignored and a duplicate field is an error. Success includes `"ok":true`. Failure returns an object such as `{"ok":false,"error":"restricted"}`. See [wire types](../engine/wire.blood) for the full list and [dispatch](../engine/dispatch.blood) for permissions.

Identifiers are positive integers. A missing numeric field defaults to zero. A missing string is empty. The default page size is 50 and the maximum is 100 unless specified otherwise. Timestamps are epoch seconds. Use message IDs for ordering and pagination, since two timestamps can be equal.

## Read and propose

| Request | Successful reply |
|---|---|
| `status` | `synthetic`, `store`, `seq`, `messages`, `chats`. Counts include hidden rows. |
| `chats` with optional `query` and either `limit` or `all:true` | `chats` in display order, pinned conversations first. `has_more` indicates another matching title. `all:true` returns the complete visible set in one snapshot, up to 500. |
| `messages` with `chat`, optional `limit` and one of `before`, `after`, `around` | Oldest first, with `revision`, `has_more`, `has_gap`. |
| `search` with `query`, optional `chat`, `before`, `limit`, `since`, `until` | Newest matching `messages` first and `has_more`. Searches text, the supplied voice transcript, file labels and captions. For a date-only search, omit the words and provide a chat and at least one time bound. |
| `pinnedMessages`, `starredMessages`, `sharedMedia` | The agent CLI calls these for `pins`, `stars` and `media`. They follow chat visibility rules and omit private attachment keys. Use `before` and `limit` to page. |
| `voice` with either `chat` or `all:true` | How the owner writes in that chat, or across every readable one. See [Voice](#voice). |
| `changes` with optional `after`, `store`, `limit` | Ascending `events`, the next checkpoint `seq`, and `store`. Always keep the response cursor, including when a page contains no visible events. |
| `draft` with `chat`, `agent`, `revision`, `body`, optional `key` | The proposal `id`. It remains pending until human review or a newer message. |
| `proposal` with `agent`, `key` | `id`, `chat`, `agent`, `body`, original `revision`, and `state` (`pending`, `accepted`, `stale`, `dismissed`). |

Search time bounds use UTC seconds. `since` includes the instant and `until` excludes it. With both supplied, the end must be later. A date-only result includes `first` when a visible message exists. This is the oldest matching ID for the entire interval, even on later pages. A text query with time bounds omits `first`. Use `messages` with `around` to open a hit.

A chat exposes `id`, `title`, `kind`, `unread`, `restricted`, `has_gap`, `revision`, `preview`, `ts` and the number of pending proposals in `pending`. Optional flags include `pinned`, `archived`, `manual`, `favorite`, `preview_mine`, `preview_caption` and `muted_until`. Title queries ignore case and Latin accents. Names can repeat. The original restricted chat has no preview, timestamp or proposal count. Chats locked by a person are absent from the agent surface and appear as restricted in the app. A deleted chat is absent on both surfaces. Search excludes deleted and restricted messages.

Messages expose `id`, `chat`, `title`, `sender`, `body`, `kind`, `ts`, `sent_at` (ISO 8601 UTC), `mine`, and voice `duration` in seconds. With no bound, the latest messages are returned. Both `before` and `after` are exclusive and `has_more` refers to that direction. With `around`, the response includes `anchor`, the message itself, up to 5 neighbors on each side by default (up to 25 per side with `limit`), `has_older`, and `has_newer`. An invisible or wrong-chat anchor fails with `not_found`. `has_gap` describes missing history outside the local archive.

An attached file has `file` set and a filename in `body`. A new recording has a duration label there. Optional `caption` accompanies a file and `quote_caption` can accompany its quote. The app can receive the private `attachment` key. The agent can read message metadata and captions only. Only the original fixture voice message carries a supplied transcript.

An event contains `seq`, `chat`, `kind` (`draft`, `dismiss`, `message`, `read`), `target` and `revision`. It never contains a message body or editor text. Each archive gets a random 32-character ID on first open. A different `store` on a change request yields `store_changed`. The CLI uses this check when resuming `watch`. Message IDs, change cursors and revisions serve different purposes.

A query is at most 512 UTF-8 bytes. A message or proposal is at most 4,000 bytes, and an agent label is at most 128 bytes. New text must be nonblank. A draft key is 1–96 ASCII letters, digits, dots, underscores or hyphens. The engine saves the unique pair `(agent, key)` with the proposal in one transaction. Repeating the exact original payload returns the original ID, even after review. Another payload under that pair fails with `key_conflict`. Names and keys do not authenticate a caller.

## Voice

`store` is optional. When supplied, it must match the archive that takes the measurements or the request fails with `store_changed`. The app uses the ID of the open archive. For a file tied to an archive, the CLI checks the ID returned by `status` against the file, then sends that ID back with the request. The rules stay in the CLI.

`voice` describes the owner's writing from the text they sent. It takes exactly one of `chat` and `all:true`, or fails with `bad_request`. A restricted chat fails with `restricted`. A missing, deleted or locked one fails with `not_found`, except that the app is told `restricted` for a locked one. The whole reply comes from one snapshot, writes nothing, and is the same every time until the archive changes.

| Field | Meaning |
|---|---|
| `format` | 1. It changes if a field changes its meaning. |
| `scope` | `chat` or `global`. Only `chat` has `chat`, `title` and `revision`. |
| `sample` | `messages`, `chats` and `words` measured, `per_chat_limit`, `has_more` if older messages were left out, `has_gap`, `strength`, and `first_day` and `last_day` in UTC when there is a message. |
| `length` | Median and 90th percentile, in words and in characters without spaces. Absent when nothing was measured. |
| `habits` | Each is `messages` out of `of`: `short` (three words or fewer), `several_lines`, `lowercase_start`, `full_stop`, `no_end_mark`, `question`, `exclamation`, `repeated_marks`, `ellipsis`, `emoji`. `of` leaves out messages the question makes no sense for, so it can be 0. |
| `scripts` | Writing systems, by the one most letters of a message are in. |
| `openers`, `closers`, `replies`, `phrases`, `emoji` | Up to 8 each, as `text` with the `messages` and `chats` it was in. |
| `markdown` | The same findings as a file, at most a few KB. |

`strength` is `none` at 0 messages, `sparse` below 20, `fair` below 100, and `good` from there.

Profiles use visible text messages with `mine` set. They skip attachments and captions, voice messages, polls, events, unsent editors and unchanged messages sent through proposal approval. The message event at the revision immediately after an accepted proposal identifies its message. Other replies with the same words still count. Lines that start with `>` and text between matching quotation marks are taken out first. A quote may span lines. Apostrophes inside words still count as part of the word. A chat's sample is the newest 2,000 messages found in its newest 20,000. A global one takes the same number from each chat, between 10 and 200 and about 5,000 in all, from the newest 1,000 of each and 100,000 overall.

A listed text needs 3 messages in a chat, or 3 different chats in a global reply. Links, addresses and tokens containing digits or markup are left out of the measurements. The word lists also filter likely names. A global reply has no chat ID, title or archive ID. See [the voice guide](VOICE.md) for the limits of that.

## Window operations

| Request | Effect |
|---|---|
| `directory` with optional `query` or `limit` | Application chat list with private flags, at most 500 entries. |
| `create` with `store`, `body` and `action` | Create an empty local chat with that title, either `direct` or `group`. |
| `manage` with `store`, `chat`, `revision`, `action` | Change flags, membership in favorites, read state, history, lock or message star. See [the action table](../engine/README.md#managing-chats) for required fields and revision rules. |
| `attach` with `store`, `chat`, `revision`, `key`, `body` and optional `duration`, `reply_to`, `caption` | One private reference under a 32-digit lowercase hexadecimal key. The label and caption share 4,000 UTF-8 bytes. A duration of 1–900 seconds identifies a recording and precludes a caption. A retry must match chat, label, duration, reply and caption to return the original message ID. |
| `createPoll` or `createEvent` | Add a local card with an idempotency key. Choices and attendance describe the owner's response. |
| `previewAll` then `manageAll` with the same store, action and preview token | Preview and atomically apply archive, clear or delete. Locked and restricted chats stay untouched. A stale preview needs new confirmation. Clearing or deleting saved text also requires `discard_drafts`. See the [engine reference](../engine/README.md). |
| `pins` for one chat, or `stars` or `media` with optional `chat`, `before`, `limit` | Matching visible messages, newest first. Media includes files, voice notes and messages containing web links. Individual records can include `starred` and `attachment`. A recording label is separate from the sample's supplied voice transcript. |
| `drafts` with `chat` | Latest pending proposals, oldest first within the page. |
| `dismiss` with `id` | Dismiss one pending proposal. |
| `approve` with `id`, `revision` | Append the exact proposal once if both revisions still match. |
| `send` with `chat`, `revision`, `body` | Append the person's own message at that chat revision. |
| `incoming` with `chat`, `sender`, `body` | Simulate a phone arrival and increase unread count. Used by QA. |
| `read` with `chat`, `revision` | Clear local unread only if the visible revision is current. A race returns `stale`. An explicit local request without a revision marks all read. |

Each append returns the message `id` and new `revision`. In one SQLite transaction it increments the chat revision, indexes the new message, marks outstanding proposals stale and appends the event. Sending means adding a local sample row. There are no delivery receipts or external sends.

A window can include `store` and `editor_revision` in `send`. A different archive fails with `store_changed`. A matching nonempty editor is cleared in that same transaction and its new `editor_revision` is returned. A newer editor, a missing version or an omitted archive ID leaves the editor alone and returns the ordinary send response. Approving an agent proposal always leaves the editor alone.

On the application socket, a composer returned by `resume` can include `sent_revision`. It identifies the version of that editor consumed by the last send that actually cleared saved text. A second window can use this to recognize that the shared draft was sent, even if the person edited it right before sending and immediately typed something else. Neither the marker nor the private editor text appears in agent results.

Changes to chat state share the existing `read` event kind. Targets at or above 2^52 identify management changes. Clients should refresh state on these events. A cursor can advance over hidden events, including when no visible events are returned. The [engine contract](../engine/README.md#managing-chats) specifies the event values. Clearing or deleting affects the visible history only. The database and media store do not promise physical erasure.

## Window recovery

`resume` returns the archive's `store`, the last unlocked `chat` (zero if unavailable) and `composers`. Each item has `chat`, `body` and an independent editor `revision`. A missing row starts at revision zero. `remember` takes `store` and `chat`. `compose` also takes the editor `revision` and the exact `body`, up to 8,000 UTF-8 bytes. An empty body clears the editor. Its revision survives so another window cannot restore old text by accident.

A successful save returns the editor revision. Identical retries return the current revision. A different write against an old version fails with `stale`. Both writes require the exact archive ID. Restricted chats cannot be saved or restored. Editor changes leave previews, search, agents, events and chat revisions untouched.

The [fixture generator](../fixtures/seed.py) defines the seed schema. [Store.open](../engine/store.blood) creates the additional archive, idempotency, editor and window tables on a private copy. [Integration tests](../qa/test_system.py) open a live SQLite database and exercise both sockets.
