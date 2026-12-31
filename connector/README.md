# wblood-connector

The worker behind the Phone option. It links one WhatsApp account through `wblood-wacli`, a pinned build of [openclaw/wacli](https://github.com/openclaw/wacli) 0.31.0, and passes chats to the window over a private socket. The sample archive, the engine and the agent interface never see it.

The launcher starts it with one socket as stdin and stdout. It finds `wblood-wacli` beside its own executable and nowhere else. The only other socket it uses is the one a running wacli sync keeps in its own store. It reads no settings, writes no log and never prints to stderr.

## Protocol v1

One JSON object per line in each direction, at most 1 MiB before the newline. Unknown fields are ignored. An empty field counts as absent.

Every request has `gen`, a number the window picks for each connection. Every event repeats the `gen` it belongs to. Drop events with any other `gen`, except the outcome of a send that was still waiting under the previous one. A line that is not a valid request gets `invalid` with `gen` 0.

### Requests

| `op` | Fields | Effect |
| --- | --- | --- |
| `available` | | Answers whether an account can be resumed. Looks for the worker's own marker file and changes nothing. Any `gen` works, at any time. Send it after a `cancel`, not before: the phone can link in the last moment, and the marker is written while the `cancel` is carried out. |
| `pair` | | Creates a new private store and shows QR codes until a phone links it. |
| `existing` | `path` | Uses the wacli store in this exact folder. |
| `resume` | | Reopens the last confirmed account. |
| `open` | `chat` | Selects a chat from the last `chats` list, starts at its latest messages and streams them until another `open`. |
| `older` | `chat` | Goes to the page before the one in the last `messages`. |
| `newer` | `chat` | Goes to the page after it. The last step leads to the latest messages. |
| `latest` | `chat` | Goes back to the latest messages. |
| `send` | `chat`, `body`, `seq`, `reply`? | Sends one text to the open chat. `seq` is a nonzero number, unique within its `gen`. `reply` is the ID of a message in the last `messages` list. |
| `refresh` | | Reads the list and the open chat again, and repeats both events even if nothing changed. |
| `reconnect` | | Goes back to the last confirmed account and its open chat. If none was confirmed, repeats the last `pair`, `existing` or `resume`. |
| `disconnect` | | Stops, and forgets the account for `resume`. The device stays linked on the phone and the files stay on disk. |
| `logout` | | Removes the linked device from the account, then forgets it. Only for managed stores. Ask the user first. |
| `cancel` | | Stops the current work. `resume` still works. |

`pair`, `existing`, `resume` and `reconnect` replace whatever is running, with any `gen`. The others must use the running `gen`. With another one they are ignored, except that `send` answers `send_failed` and an idle worker answers `disconnect` and `cancel` with `closed`.

### Events

| `event` | Fields | Meaning |
| --- | --- | --- |
| `available` | `last` | True when a resume marker exists. It does not prove the account still works. |
| `qr` | `qr` | Text to draw as a QR code. Each one replaces the last. Keep it in memory only and hide it on any other event. |
| `offline` | `managed`, `account` | The account is linked and its saved chats can be read, but nothing can be sent. Also sent while history arrives after linking. |
| `online` | `managed`, `account` | WhatsApp answered a live check through this connection. Sending is possible. |
| `chats` | `chats`, `part`?, `more`?, `truncated`? | The whole list: pinned chats first, then newest. At most 10,000. A long one comes in parts. See Long lists. |
| `messages` | `chat`, `earlier`, `later`, `messages` | One page of the open chat, oldest first. At most 200 messages, and fewer when they are long. Replaces the previous list. `earlier` is true when `older` has somewhere to go. `later` is true in history and false for the latest messages. |
| `sent` | `chat`, `seq`, `id`, `unsaved` | WhatsApp accepted this message. That is not a delivery receipt. `unsaved` is true when wacli could not save its copy, or named another recipient than `chat`. See Sent but not saved. |
| `error` | `code`, `chat`?, `seq`? | See below. |
| `closed` | | Answers `disconnect`, `logout` and `cancel` once every process has stopped. |

`managed` is true for an account that `pair` linked, also after `resume` or `reconnect`. Only those can be logged out. A folder opened with `existing` never is, even one that `pair` made.

`account` is the last four digits of the linked number, so that people can tell their accounts apart. It is empty if there is no number. These events never carry the rest.

A chat is `{id, title, preview, preview_kind, ts, unread, group, can_send}`. A message is `{id, sender, body, ts, mine, kind, quote, no_reply}`. `ts` is in Unix seconds, 0 if unknown. `title` is empty for a chat without a name or number. `sender` is empty for your own messages. `quote` is the text being answered, or empty.

`kind` is `text`, `image`, `video`, `gif`, `audio`, `document`, `sticker`, `location`, `contact`, `call`, `other` or `unavailable`. `body` holds the caption or file name of an attachment and can be empty. An `unavailable` message exists but could not be read on this device. Attachments are never downloaded.

`preview` holds the words of the newest message, after the sender's name in a group. If the message has no words, or is a call, `preview_kind` is its `kind` and `preview` is only that name or empty. The window puts the kind into its own language. Previews come from the newest 600 messages of all chats and are read again each time, so the text of a deleted message does not stay behind. If those are too long to read, the worker takes fewer, and older chats have no preview. See Long messages.

`no_reply` is true for a message that wacli cannot quote: anything but text and complete attachments, a message with buttons, and one in a group without a known sender. wacli's lists do not say whether it has the keys of an attachment, so a reply to one can still fail with `send_failed`.

Deleted messages and reactions are left out. So are view-once messages that wacli marks as such, but it does not keep that mark for all of them. The text or caption of a view-once or disappearing message can therefore show up if it is in the archive.

`can_send` is false for broadcast lists, the linked account itself and every group that wacli does not list as joined: one the account has left, a community parent, or one wacli has not looked up yet. wacli looks up a group when a message arrives in it. It looks up all of them, and only then notices which were left, when a sync starts with `--refresh-groups`, as the worker's own does. A group where only admins can write is not recognised, so a send there fails.

### Errors

An error with `seq` is the outcome of that send. An error with `chat` alone is about `open`, or about a page if the code is `history`. An error with neither ends the connection, except `busy`, which keeps retrying, and `logout_failed`.

| `code` | Meaning |
| --- | --- |
| `unavailable` | The helper or the private folder cannot be used. |
| `invalid` | The folder, saved account, chat or request is not usable. Also for `resume` or `reconnect` with nothing to go back to. |
| `busy` | Another program holds this account and does not answer. Offer Reconnect. With `seq`: too many sends are waiting. |
| `expired` | Nobody scanned a code in time. |
| `revoked` | The phone or WhatsApp removed this device. Link again. |
| `outdated` | WhatsApp refused this version of the helper, while pairing or later. Only a newer WhatsBlood can connect, so ask for the update and do not offer Reconnect. |
| `passkey` | Only from `pair`. WhatsApp asked for a passkey, which the helper cannot complete. Another code ends the same way, so do not offer to try again, and do not suggest changing the phone's security. |
| `phone_unsupported` | Only from `pair`. The code was scanned, but WhatsApp reports that linked devices are not enabled on the phone. Do not offer to try again. |
| `failed` | Something else went wrong. Also when the saved account could not be read, even after several looks. It may still be linked, so offer Reconnect and not a new link. |
| `history` | `older`, `newer` or `latest` failed, or named a chat that is not open. Always has `chat` and never `seq`. The page on screen and the connection stay as they are. |
| `offline` | Not sent, because there is no live connection. Always has `seq`. |
| `send_failed` | Not sent. Trying again is safe. Also for a send with an old `gen`, to a chat that is not open, with an unknown `reply` or with blank text. |
| `uncertain` | It may have been sent. Check the phone before trying again. |
| `logout_failed` | The device may still be linked, or this account is not ours to log out. A running connection starts again and reports its own state. |

Every `seq` gets exactly one `sent` or `error`, unless the window closes the socket. A repeated `seq` in the same `gen` is ignored so that it cannot send twice, so keep counting while the `gen` stays the same. The worker never retries a send.

Just before each send it checks that the folder still holds the same account, that the device was not removed and that a sync is running. It then hands the text to that sync through wacli's own socket, unless another process has taken the store since the check. For a group it also reads the archive again right before that. The message gets `send_failed` if the archive or the last list shows that the account is no longer in the group, or if the archive cannot be read. Opening another chat does not stop a waiting message. `wacli send` is not used, because it can open a second connection to WhatsApp.

### Sent but not saved

Never offer to send a message again after `sent`, whatever `unsaved` says. It only means that the copy in the archive may be missing or in another chat. wacli's warning and the other recipient can hold a number or an ID, so they stay in the worker.

Do not tell the user right away. For a contact with a phone number, wacli can name their LID as the recipient and still file the message under the number. If the chat is open, its latest messages are read again right after `sent`. Only a message that is missing there is worth a notice.

### Long lists

A list that fits in one line is one `chats` event without `part`, `more` or `truncated`. With short names that is about 5,000 chats. A longer one comes as several `chats` events with nothing in between. `part` counts them from 0, and `more` is true for all but the last.

Collect the parts and replace the list once, after the last one. Part 0 always starts over. Drop what was collected if the next part does not follow, or if the `gen` changes.

`truncated` is true in the last part if the account has more than 10,000 chats. The others cannot be opened here. A list of several lines is not repeated while the window still has events to read, so a slow window gets the newest list and not each one in between. An answer to `refresh` always comes.

### Earlier messages

`open` and a new connection start at the latest messages, which follow the chat. `older` and `newer` read what is already in the archive, one page at a time. They never ask the phone for more. Right after `reconnect`, before its first `messages`, `older` already goes to the page before the latest one. After `logout_failed` the connection goes on from the page it had.

- A page in history stays in place while new messages arrive. It is sent again when one of its messages is edited or deleted. Sending does not leave it either, so ask for `latest` to see the new message.
- `reply` only accepts messages of the page on screen. Drop a quote that the next page does not contain.
- Each request gets one `messages` or one `history` error. While a page is loading, another `older` or `newer` is ignored and the first answer counts for both. `latest` and `open` replace it. A request whose `chat` is not a chat ID is ignored.
- Pages follow each other without a gap. Only the latest messages can repeat some of the page before them, because they always fill up a whole page.
- A page can be empty with `earlier` or `later` true, after a long run of reactions or when all its messages were deleted. Both requests go on from there.
- `earlier` can be true when only reactions or deleted messages are left. `older` then answers with the same page and `earlier` false.

The worker remembers which messages a page holds and the seconds of the first and last one, and reads with `wacli messages list --before` or `--after`. Those limits are whole seconds, so it reads the edge again and drops what it already had. `messages context` looks simpler but was not usable: it skips messages of a contact that are stored under their other ID, phone number or LID, and it fails once the message it starts from is deleted. `--cursor` stops working whenever a message arrives.

### Long messages

The worker reads at most 32 MiB from one helper command. When a list of messages is longer, it asks again for half as many, down to one. Any other failure counts at once. The chat list opens even if nothing fits, without previews.

A page gets shorter in the same way, and `older` and `newer` go on from its edge without a gap. A second is the smallest step that `--before` and `--after` can take. If the messages of one second are too long to read together, `older` or `newer` stops inside it with `history`, because going past it would hide the rest. The page stays, and `latest` still works.

### Typical order

```text
> {"op":"available","gen":0}
< {"event":"available","gen":0,"last":false}
> {"op":"pair","gen":1}
< {"event":"qr","gen":1,"qr":"..."}                     again for each new code
< {"event":"offline","gen":1,"managed":true}            the phone linked, history is arriving
< {"event":"chats","gen":1,"chats":[...]}               again when something changes
< {"event":"online","gen":1,"managed":true}
> {"op":"open","gen":1,"chat":"15550100001@s.whatsapp.net"}
< {"event":"messages","gen":1,"chat":"15550100001@s.whatsapp.net","messages":[...]}
> {"op":"send","gen":1,"chat":"15550100001@s.whatsapp.net","body":"Hi","seq":1}
< {"event":"sent","gen":1,"chat":"15550100001@s.whatsapp.net","seq":1,"id":"3EB0...","unsaved":false}
```

`online` and `offline` alternate as the network comes and goes. An `open` sent before the first `chats` waits for it.

## Stores

`~/Library/Application Support/WhatsBlood Live/` is private to the current user.

- Each `pair` makes a new folder with a short random name, because macOS limits socket paths to 103 bytes. An attempt that never links an account removes its own folder. No other store is ever deleted, including after `logout`: the saved messages stay on disk.
- `.whatsblood-owner` in each of those folders holds a random value that the resume marker repeats. Both must match, in this place, before an account counts as managed.
- `last-account.json` is the resume marker. It names the last confirmed store and account. Opening another account replaces it, and the earlier one can then only be removed on the phone.
- `.home` is an empty home folder for the helper, so it cannot read the user's wacli settings.

`existing` never searches. The path must be absolute. The folder must not be a symlink, and must be owned by this user and closed to others, with a linked account and an archive that this version can read. Everything up to that point is read-only: nothing is created, repaired or upgraded, and a store that fails gets `invalid`.

If the user's own `wacli sync --follow` is running, the worker uses it. Otherwise it starts one. That writes to the store. When a sync of the user's stops, the worker does not take its place: the window gets `offline`, and only `reconnect` starts one here. Say so before asking for a folder. An external store can only be detached.

Meanwhile the saved chats stay readable, and the worker uses that sync again if it comes back.

Every list is checked before and after it is read, online or not, and what was read is dropped unless both checks pass. The folder and `wacli.db` must be the ones that were opened, the device must not have been removed, and the account must be the same. Another account, folder or archive ends the connection with `invalid`, and a removed device with `revoked`. After `invalid`, `reconnect` accepts a replaced archive if the account is still the same. The account is only asked for again after `LOCK` or `session.db` has changed, so ordinary reads start no extra helper.

An archive that something other than wacli overwrites in place, without a new file, cannot be recognised if the session stays the same.

An archive last written by a wacli older than 0.30.2 is refused, because opening it would upgrade it. One from 0.30.2 or later can still get the two additions that 0.31.0 makes to its database.

The helper also refuses a database whose schema is newer than version 52, the last one in wacli 0.31.0, or whose version it cannot read. `existing`, `resume` and `reconnect` then answer `invalid`, and nothing is written. For a saved account, a version that cannot be read gets a few more looks first, and a newer schema gets none. This goes by the version stamped in the database, not by the version of the app: an archive from a newer wacli with the same schema opens as usual.

`logout` first checks the folder, the owner value, the account and that nothing else is using the store. If any of that fails, or the session is missing or unreadable, it does nothing and answers `logout_failed`. Only wacli's confirmation, or its record that WhatsApp removed the device, counts as logged out.

## Processes

Each helper runs under a guard, a second copy of this executable. The guard holds a pipe from the worker and stops the helper when that pipe closes, so a killed worker leaves nothing running. Arguments, including message text, go to the helper through stdin and never appear in a process list.

When stdin ends, the worker stops at once. It waits up to three seconds for a send already in progress. The guards finish stopping their helpers within five more.

## Tests

```sh
cd connector
../scripts/connector-go vet ./...
../scripts/connector-go test ./...
```

They run the worker and its guards as real processes against a fake helper. Parts of the fake are `init` functions, which Go runs in the order of the file names, so `fit_test.go` has to come before `history_test.go`. Nothing touches the network or a real account. Set `WBLOOD_TEST_WACLI` to the path of a built `wblood-wacli` to also check its real output on a synthetic store.
