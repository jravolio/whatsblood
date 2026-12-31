# WhatsBlood and WhatsApp for Mac

WhatsBlood is a local prototype with its own sample inbox. The Mac app in Brazilian Portuguese informed the interaction design. WhatsBlood uses its own Blood renderer, generated sample portraits and local SQLite data. The engine has no WhatsApp transport or account credentials.

Version 0.5.0 adds an optional [WhatsApp connection](GUIDE.md#connect-whatsapp-on-mac) to the Mac app. It is separate from the sample inbox, does much less and doesn't aim to match WhatsApp. Version 0.4.1 and the Linux kit have no connection.

**WhatsApp could restrict or ban an account that uses it.** The connection relies on an unofficial client and violates WhatsApp’s terms. Read [WhatsApp’s notice](https://faq.whatsapp.com/1217634902127718/) before connecting a personal account. Messages and device keys are saved on the Mac without encryption.

## What a WhatsApp connection can do

| Area | Behavior in 0.5.0 | Boundary |
|---|---|---|
| Accounts | Link this Mac with a QR code, use one compatible [wacli folder](GUIDE.md#choose-a-wacli-folder) you pick, or reopen the last confirmed account. | One account at a time, in the first window only. Nothing connects at launch by itself. There is no search for existing folders. |
| Reading | See your most recent chats, search them by name and browse the messages already saved on this Mac, up to 200 at a time. Saved chats stay readable offline. | WhatsApp decides how much history arrives, and the phone is never asked for more. Long messages lower the count. There is no message search. Archived chats are left out. Reading clears the badge in this window only. No read receipts are sent. |
| Sending | Send text and quoted replies to real people. | Acceptance by WhatsApp is not delivery. An uncertain send is reported and never retried. Drafts are lost on a disconnect, an unlink or a quit, each after a warning. No attachments, reactions, edits or calls. |
| Attachments and alerts | See the type, caption or file name. | No download or playback. No notifications for linked chats. |
| Disappearing and view-once messages | Read them like other messages when they are in the saved copy. | Timers aren't applied, so saved copies can stay. View-once messages are hidden only when wacli marks them, and it misses some. |
| Leaving | Disconnect any account. Unlink one that was linked in WhatsBlood. | Neither erases saved messages, which are unencrypted. [Erase them yourself](GUIDE.md#disconnect-unlink-or-erase). |
| Agents | None. | The CLI, add-ons and engine cannot see live chats. |

Nobody has tested pairing or delivery with a real account. The tables below cover the offline sample inbox.

## What the owner can do in the sample inbox

| Area | Behavior in 0.5.0 | Boundary |
|---|---|---|
| Inbox | Use one conversation list, a floating **You** menu and the open chat. Filter by unread, groups, favorites or drafts. Open another chat window. | The sample starts with 64 chats. Some histories have gaps. |
| Reading | Jump to unread messages, load older pages and follow quotes. A new arrival leaves the reading position alone when scrolled up. | Local read state never updates another app. |
| Search | Search globally or in one chat. Find accents, filename or caption matches and the supplied transcript. Pick a local calendar day to jump to its earliest message or find the next populated day. | Search covers visible archive data. File contents and new recordings have no automatic transcription or indexing. |
| Writing | Keep separate drafts, edit and reply, react, star, pin and forward text for review. A suggestion can be inserted, accepted or dismissed. | A send appends to this sample only. Bubble ticks do not establish delivery. |
| Recording | Tap to record hands-free. Hold to record and release to send locally after a second of audio. Slide left to cancel or up to lock. Pause, listen, resume, seek or discard. | Native capture needs macOS permission. The recorder accepts one second to 15 minutes. Only the fixture voice has a supplied transcript. |
| Files | Choose a file or paste or drop one item on the composer, review it, add a caption and send locally. Photos, video frames and PDF first pages can appear in review and history. | One item at a time, at most 256 MiB. Files live in a private local folder. Missing copies are marked. There is no upload or download. |
| Profile | Edit the local profile. Open contact, group or owner pictures, zoom to inspect and drag to pan. | The viewer can show only the pixels saved in the archive or supplied by the sample. An old cropped image has no recoverable outer area. |
| Settings | Search settings, change language and appearance, configure notifications and previews, and set chat colors and wallpaper. Review storage by file or chat, including missing items. | The storage inventory is read-only. The database is unencrypted. Other processes under the same unrestricted login can access it. |
| Manage chats | Archive, mute, block or lock locally. Preview bulk archive, clear or delete, then confirm against the current state. | Locked and restricted conversations stay outside bulk changes. Deletion hides records. It does not securely erase files or indexes. |
| Groups and cards | Create sample conversations, view local groups, make polls and events, vote or respond. | There is no external membership or invitation system. Votes and attendance represent the owner's actions only. |
| Connected features | Calls, updates, account features and Meta AI explain the offline boundary. | The sample has no WhatsApp history import, contact sync, presence, real delivery, calls or cloud service. |

## What an agent can do

Use [the agent guide](AGENT.md) and a separate proposal key and watch checkpoint per agent. No screen, accessibility automation or foreground window is needed. A running session supports simultaneous reads while the owner works. A closed app can service a single request through `./wblood --once`.

An agent can read visible messages and attachment descriptions, search, follow changes, inspect pins, stars and shared media, and save a proposed reply. It cannot use the agent CLI to read the owner's unfinished editor, fetch private file keys, approve a proposal, send, select a chat or mark one read. Direct filesystem access and the application socket remain outside this boundary. Use trusted local agents and synthetic data only.

## Platform boundaries

The Linux suite exercises the compiled engine and CLI. The Apple silicon suite also covers the native renderer, AppKit controls, saved preferences, image and audio handling, signing and upgrades. The [verification report](VERIFICATION.md) distinguishes offscreen checks from gestures and hardware that still need a person at a Mac.
