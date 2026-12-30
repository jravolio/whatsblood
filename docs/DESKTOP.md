# Desktop

On first launch, a [welcome screen](GUIDE.md#first-launch) fills the window. It leads to the inbox, which has two panes. By default the 320-point chat list and search are on the left. The conversation, optional agent suggestion and composer share the other pane. The profile button floats over the bottom of the list and opens navigation above it. The default uses 69-point rows, 48-point portraits, 13-point message text and an original repeating pattern. Plain, Compact and Larger Text use the same structure and actions. A [custom look](CUSTOMIZATION.md) can move the list to the right, change its width and adjust the type, colors and spacing.

The visual reference is WhatsApp for Mac in Brazilian Portuguese. WhatsBlood uses generated fictional portraits, macOS symbols and its own drawings. The ticks on outgoing bubbles are illustrative. No delivery acknowledgement, online status or remote call is available. The window uses the system appearance and language on first launch. A saved choice wins on subsequent launches. Environment overrides last for the current launch.

## Where behavior lives

| File | Responsibility |
|---|---|
| [main.blood](../desktop/main.blood) | Startup, configuration and orderly shutdown |
| [stage.blood](../desktop/stage.blood) | Blood UI scene, Metal frames, native input, background socket worker and polling |
| [setup.blood](../desktop/setup.blood), [setup_view.blood](../desktop/setup_view.blood) | Welcome and tour pages, saved start page and landscape, Reduce Motion |
| [landscape_shader.blood](../desktop/landscape_shader.blood), [scenery.blood](../desktop/scenery.blood), [slosh.blood](../desktop/slosh.blood) | Moving landscapes, their colors and still fallback, and the response to dragging the window |
| [model.blood](../desktop/model.blood) | Filters, chat state, unread boundaries, search, anchoring, sending and proposal review |
| [memory.blood](../desktop/memory.blood) | Private composer recovery, save coalescing, write conflicts and last open chat |
| [scene.blood](../desktop/scene.blood), [parts.blood](../desktop/parts.blood) | Two-pane layout, reusable controls, keyboard and accessibility elements |
| [panel.blood](../desktop/panel.blood), [menu.blood](../desktop/menu.blood), [section_icons.blood](../desktop/section_icons.blood) | Floating profile, section icons, anchored context menus, submenus and dismissal |
| [pages.blood](../desktop/pages.blood), [settings.blood](../desktop/settings.blood) | Searchable settings, profile, contact details, account limitations and confirmations |
| [commands.blood](../desktop/commands.blood), [manage.blood](../desktop/manage.blood) | Menu actions, history changes, collection pages, guarded export and visibility |
| [voice_file.blood](../desktop/voice_file.blood) | Checks the scope, archive and recent changes before offering a [writing profile](VOICE.md) in the Mac save panel |
| [transfer.blood](../desktop/transfer.blood), [clips.m](../desktop/clips.m) | Private file copies, in-app viewer, profile picture, microphone capture and playback source |
| [recording.blood](../desktop/recording.blood), [paste.blood](../desktop/paste.blood) | Gesture state, review, resuming a recording and accepting one user-initiated paste or drop |
| [thumbs.blood](../desktop/thumbs.blood), [thumb_queue.h](../desktop/thumb_queue.h) | Visible attachment requests, cache lifetime and background decoder queue |
| [storage.blood](../desktop/storage.blood), [storage.m](../desktop/storage.m) | Read-only storage views, metadata scan and joining visible messages to private files |
| [settings_io.c](../desktop/settings_io.c) | Locked preference updates, theme file creation and numbered backups |
| [custom_look.blood](../desktop/custom_look.blood), [first_look.blood](../desktop/first_look.blood) | Validates both appearances, applies the layout and provides the optional [Slate starter](../examples/themes/slate.json) |
| [cards.blood](../desktop/cards.blood) | Forms, bubbles and detail sheets for polls and events |
| [calendar.blood](../desktop/calendar.blood) | Going to a day from a search of one chat: the calendar, its keys and what each answer means |
| [look.blood](../desktop/look.blood), [labels.blood](../desktop/labels.blood) | Colors, density, localized labels, accessible names and error messages |
| [native.m](../desktop/native.m) | NSTextView, native undo and selection, AVAudioPlayer, Core Text and the system clock |
| [paper.c](../desktop/paper.c), [paper.blood](../desktop/paper.blood) | Original Core Graphics drawings rendered once as a repeating tile |
| [waveform.blood](../desktop/waveform.blood), [clips.blood](../desktop/clips.blood) | Amplitudes from the spoken PCM sample and asynchronously decoded AAC recordings |
| [wire.blood](../desktop/wire.blood) | Typed [application protocol](CONTRACT.md) client with a shared deadline for connect, write and read |

## Interaction rules

A chat has its own text view and undo history. Looking at another conversation or a search result does not move your text into that conversation. The view tracks an anchor when loading older history. Incoming messages follow the bottom only while you are there. A local read acknowledges the revision on screen when the window is active at the latest message. The CLI has no such path.

A search of one chat has a calendar button at the end of its field. The calendar takes the results' place in the same column and leaves the words, the results and the reply alone. A day runs from its first moment to the next day's on this Mac's clock, including days with 23 or 25 hours, and only days from 2009 until today can be picked. Picking one asks the engine for that chat's messages in that time and opens the first one in place. An empty day says so and offers the next day with messages, if there is one. The arrow keys move by a day or a week, Page Up and Page Down by a month, Return picks, and Escape goes back to the results. An answer counts only for the last day picked in the chat still searched. Switching chats, new words, Escape and a lock close the calendar and drop what it was waiting for. A locked chat has no calendar.

A search result highlights a matching caption or filename, even when the hit occurs beyond the first 400 bytes. The row measures the hit before fitting the surrounding words. Changing the search or the date invalidates previous requests, including pages still in flight.

Agent proposals and the person's editor are different records. Inserting a proposal can be undone. Accepting a proposal as written leaves your text alone. A later message changes the chat revision and invalidates pending proposals. If a send loses its answer, the window checks the local history before allowing a retry.

The engine stores the last open unlocked conversation and unsent text. Each editor has its own version, independent of the conversation revision. Editor changes never enter the event stream. Pressing Return captures the words and the visible chat revision immediately. If a save is pending, the message waits for the editor version. A successful send and the matching editor clear commit together. A more recent edit from another window survives. On a normal close the window gives the worker up to 2.5 seconds to finish. A warning identifies drafts that cannot safely be saved.

## Menus and local data

- The list's ellipsis reveals inbox filters. Right-click a conversation or use the chevron next to its time to act on that chat. A confirmation keeps the selected chat ID and revision even when the list moves. The engine rejects an out-of-date confirmation. User locks cover the agent interface and require LocalAuthentication in the UI for unlocking. The on-disk database is unencrypted.
- Settings opens from the profile menu or ⌘,. The 480-by-640-point sheet shortens in small windows. Its heading and search stay fixed. A save merges a single field under a file lock, publishes a new preferences file and leaves other windows' choices intact.
- A busy lock leaves the previous file intact. A corrupt, oversized or unreadable settings file keeps the last valid settings for that window. With no trustworthy copy, the app disables automatic reading and previews. It reports the problem and avoids overwriting the damaged file. An ordinary first run with no saved file uses the initial defaults.
- Back and Escape return through nested settings and restore the previous search. The chat action menu keeps the identity and position of the original conversation while a duration submenu is open.
- **Open in new window** opens the same WhatsBloodUI with the requested chat. It gets an independent reading position and keeps the original session alive. See [the supervisor](../packaging/README.md) for shutdown and explicit headless mode.
- If another window sends a saved draft and immediately starts a new one, a clean editor can follow the new text. The engine records which saved version the send consumed in the same transaction. An active edit, pending save or conflict keeps the local text intact.
- Open a contact, group or owner picture to see the full image. Click or press Space to change zoom, then drag to pan. The round icon is a separate crop. Escape returns to the previous page.
- Choose a file with **+** or explicitly paste or drop one file or picture on the visible composer. A text paste stays text, including a path typed as words. WhatsBlood uses a private pasteboard to pass the selection to the attachment flow. It checks that the chat is still open, writable and unlocked. Multiple items require separate confirmations.
- The review sheet uses a private copy of at most 256 MiB. Its caption editor leaves the chat's draft intact. A stale revision keeps the preview available. Retries preserve the token, caption and reply target. Cancelling an uncommitted item removes its copy unless a pending or lost reply makes ownership uncertain. Sent files can remain on disk after their message is removed.
- A single background decoder handles up to six outstanding requests. It can load a photo, a PDF first page or a video frame. Each requested edge is at most 480 pixels. The renderer keeps up to 16 textures and drops old requests and images on lock. Unsupported formats use a file tile. A missing private copy is marked missing and cannot be sent from review.
- **Armazenamento e dados** scans local file metadata while the page is active. Review by type, size or chat, search, refresh, or list missing copies. **Outros** includes the profile photo and bytes unassigned to visible chats. Locked chat filenames and chat rows stay hidden. The inventory has no delete command.
- **Media, links and docs** includes messages with web links. The list opens the matching message in context. WhatsBlood does not visit the address, load a thumbnail or check if the website exists.
- A microphone press can request access. A tap leaves hands-free recording active. While holding, move left by 78 points to discard or up by 54 to lock hands-free. Releasing a held press can send locally after 400 ms of holding and at least one second of captured audio. A permission prompt by itself cannot meet the audio threshold.
- Space or Escape pauses capture. A paused note can be reviewed, resumed, sent or discarded. Capture lasts up to 15 minutes and produces AAC. The player opens the copy attached to the selected message. A missing recording shows an error. Only the supplied sample has a transcript. Unsupported preview formats can be saved using **Salvar como…**.
- The new contact and group choices add local conversation titles. Communities lists groups. Status, calls and Meta AI explain the offline boundary. Text forwarding and contact names go to the composer for review.
- A poll takes two to twelve different options. An event takes a title, a future start within two years and an optional end, place and description. An unfinished form stays in memory for its chat until it is created, discarded or the window closes. It never touches the composer's draft. If the reply to **Criar** is lost, the retry uses the same token, so the card is saved once. The cards show the person's own vote or answer and nobody else's.

The native probe and snapshots are described in [PROBES.md](../desktop/PROBES.md). For fresh screenshots use `./scripts/local gallery scenes`. The QA harness creates isolated archives, including for scenes that write a proposal.
