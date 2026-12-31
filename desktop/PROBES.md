# Desktop modes and probes

This is the interface between `build/WhatsBloodUI` and the launcher, QA harness and packaging.

## Approach

- The window, layout, text, lists, hit testing, keyboard routing and accessibility tree come from Blood `pkg/ui` (Metal). There is no web view.
- All interaction state is Blood: the open chat, scroll anchors, one composer draft per chat, search, filters, agent suggestions and playback state.
- `native.m` is a narrow shim. The composer is a real `NSTextView` (dead keys, press-and-hold accents, text replacement, spelling, undo, paste). Voice playback uses `AVAudioPlayer`. It also breaks message text into lines, because the renderer ignores line height for wrapped text, and reads a few system settings.
- `paper.c` draws the chat wallpaper tile.
- One loop body, `Stage.turn`, runs the live window, the snapshots and the probe.
- Socket requests run on one worker thread, so a slow or missing engine never blocks typing or scrolling.
- In the sample inbox, unsent replies and the open chat outlive the app. `memory.blood` holds the rules and the engine stores the text (`resume`, `compose`, `remember` on the application socket only).
- Live chats come from [wblood-connector](../connector/README.md) over a private socket that `connector_io.c` reads without waiting. They never reach the engine.
- The sample inbox asks the engine for changes every 150 ms while its window is active and every 500 ms otherwise. An answer with nothing new draws no frame.
- Dependencies are Blood's own `ui` and `ui.tokens`, pinned in `package.lock`.

## Build

From `desktop/`:

```sh
../scripts/blood check
../scripts/blood lint
../scripts/blood test
../scripts/blood build desktop.main -o ../build/WhatsBloodUI
```

Two `blood test` runs cannot share a workspace at the same time: the second is refused over a lock file.

## Environment

| Variable | Values | Meaning |
|---|---|---|
| `WBLOOD_SOCKET` | absolute path | Application socket, used as given. Unset or unreachable shows the offline state and retries. |
| `WBLOOD_VOICE` | absolute path | The one voice.wav. Unset or unreadable shows voice notes as unavailable. |
| `WBLOOD_DATA_HOME` | absolute directory | Local settings, archive and private clip copies. Use a throwaway folder for QA. |
| `WBLOOD_OPEN_CHAT` | chat ID | Opens a secondary window without moving the primary window's resume position. |
| `WBLOOD_VARIANT` | `1` to `4` | One layout, four finishes: `1` wallpaper (default), `2` no wallpaper, `3` compact, `4` larger type. In `setup-*` snapshots it picks the landscape instead and also takes `5`. |
| `WBLOOD_THEME` | `light`, `dark` | Default follows the system in a normal launch and is `light` in snapshot and probe modes. |
| `WBLOOD_LANGUAGE` | `en`, `pt` | English or Brazilian Portuguese. Default follows the Mac in a normal launch and is `en` in snapshot and probe modes. |
| `WBLOOD_SNAPSHOT` | absolute `.png` path | Render one frame offscreen, write it at 2x, exit. |
| `WBLOOD_PROBE` | absolute `.json` path | Run the scripted checks offscreen, write results, exit. |
| `WBLOOD_SCENE` | see below | Which state a snapshot shows. Default `inbox`. |
| `WBLOOD_SIZE` | `WIDTHxHEIGHT` in points | Window or snapshot size, from `640x420` to `4000x3000`. Default `1180x760`. |
| `WBLOOD_SETUP_MS` | unsigned milliseconds | Clock for the landscape in `setup-*` snapshots. Default `0`. The loop lasts 24000 ms, so `0` and `24000` draw the same frame. When set, the snapshot fails if the [landscape shader](landscape_shader.blood) has no GPU pipeline. [Run the motion check](#setup-motion). |
| `WBLOOD_SETUP_DRAG` | `dx,dy,ms` | Moves the hidden window before a `setup-*` snapshot. `dx` and `dy` are points and may be negative. The move eases over 320 ms. `ms` is the time since it began, including any settling after it. |

The launcher also sets `WBLOOD_UI_LINK` to hand the connector's socket to the first window. Don't set it yourself. The launcher drops any value it is given. It starts no connector if any `WBLOOD_` variable is set other than `WBLOOD_VARIANT`, `WBLOOD_THEME`, `WBLOOD_LANGUAGE`, `WBLOOD_SIZE` or `WBLOOD_SOCKET` with its default path, or if `HOME` is not the account's own. See [which launches can connect](../packaging/README.md#which-launches-can-connect).

If both `WBLOOD_PROBE` and `WBLOOD_SNAPSHOT` are set, the probe wins.

## Offscreen modes

Snapshot and probe modes never open a window on screen, activate the app, show a Dock icon or post global input events. The scene renders through the same Metal pipeline as the live window. The composer is the same `NSTextView` class in a window that is never ordered in, drawn into the image at its laid-out position. The window frame and traffic lights are absent because there is no window. Neither mode touches the general pasteboard. Voice notes play through the real player at volume 0.

Neither mode gets a connector, reads a WhatsApp account folder or shows a real pairing code. A snapshot marks nothing as read. The probe stands in for a person, so it does.

### Snapshot scenes

| `WBLOOD_SCENE` | Shows |
|---|---|
| `setup-welcome` | Welcome in Lagoon, Dunes, Summit, Orbit or Blood (`WBLOOD_VARIANT` from 1 to 5). Lagoon without a variant, as on a fresh install |
| `setup-tour` | The tour of the sample chats, over the closer view of the chosen landscape |
| `setup-phone`, `setup-android` | The page that states the risks and offers both ways to connect, with iPhone or Android selected |
| `setup-loading`, `setup-failed` | Offline previews of progress and recovery, each with its own treatment of the chosen landscape |
| `setup-qr` | The pairing page with a placeholder where the code goes. It cannot link anything. No QA run captures it. |
| `setup-live`, `setup-offline` | Invented live chats while online, and the same chats readable with sending off |
| `inbox` | Chat 1 open at the newest message |
| `nav`, `list`, `row`, `muteMenu`, `chat`, `message` | Profile navigation, list filters, conversation actions, mute durations and message actions |
| `settings`, `moreSettings`, `settingsSearch` | Top, scrolled and filtered settings |
| `chatTheme`, `chatBubble`, `chatWall`, `chatThemeHere` | Default theme, bubble and wallpaper choices and one chat's override |
| `appearance`, `privacy`, `profile`, `notifications` | Settings detail pages |
| `customLook` | The page for the person's own `theme.json`, read from `WBLOOD_DATA_HOME`, with its name or what is wrong with it |
| `picture`, `pictureZoom`, `myPicture`, `groupPicture` | Full contact, zoomed contact, owner and group pictures |
| `storage`, `storageFiles`, `storageMissing`, `storageSearch`, `storageChats`, `storageChat` | Inventory, file list, missing files, search, chats by usage and one chat. Use [storage.py](../qa/storage.py) to prepare the files. |
| `account`, `chats`, `display`, `animations`, `language`, `helpPage` | Account, chat management, system colors, GIF previews, language and help |
| `archiveAll`, `clearAll`, `deleteAll`, `sweepAgain` | Preview the counts for a bulk change, including after an update to the archive |
| `notificationsOff` | The notifications page with group alerts off, so their sound switch is dimmed |
| `banner`, `banners` | One or three banners over chat 1 for messages that arrive in other chats. These write to the store. |
| `new`, `contact`, `communities`, `calls`, `media` | Contact chooser and info, local groups, calls explanation and media browser |
| `emoji`, `attach` | Composer menus |
| `mic`, `holdVoice`, `reviewVoice`, `noMic` | Simulated recording, held press, paused review and unavailable microphone. The snapshots require no device permission. |
| `poll`, `pollWrong`, `pollFull`, `event`, `eventDays` | Poll form filled in, with a repeated option and with twelve options, then the event form and its calendar |
| `cards`, `pollCard`, `pollLong`, `cardsLong` | A created poll and event in the chat, the poll's sheet, and both with very long texts |
| `eventCard`, `eventCancel`, `eventCancelled` | An event's sheet, the question before cancelling it, and the sheet afterwards |
| `picker`, `unread`, `groups` | Empty global search or an inbox filter, all using the single list |
| `group` | Chat 2 with authors and the unread divider |
| `history` | Chat 2 scrolled up, with the jump control |
| `search` | Results for `café aurora` with one opened |
| `days`, `daysEmpty`, `daysYear` | Chat 1's search with its calendar: the newest message's day opened, an empty day offering the next one, and the year's months |
| `draft` | Chat 1 with an agent suggestion above human text |
| `voice` | Chat 1 with a voice note playing, 8 seconds in |
| `restricted` | Chat 3, locked |
| `gap` | Chat 4 at its history boundary |
| `help` | The shortcut list |
| `offline` | No engine |
| `resume-write` | Unsent replies in chats 1 and 5. See below. |
| `resume-read` | The app as it opens after an earlier launch |
| `resume-send` | Chat 5's reply sent with more typed after it, then chat 1 |
| `resume-overlap` | On a fresh archive, Return during a pending save followed by another sentence |
| `resume-follow` | The first of two signed windows while the other sends a saved draft and immediately saves new text |
| `resume-edited` | The second window edits a restored reply immediately before sending it, then starts another |

`draft` writes a suggestion to the store when none is pending, and the scenes with a finished card save it. Use a disposable copy of the seed.

### Saved replies

Only the `resume-` scenes use the normal save and restore logic, save on closing and count as a person reading. For a round trip, run each of these three scenes as its own process against the same engine and database.

1. `resume-write` pastes a reply in chat 1 and types one key by key in chat 5. The app closes before the pause that would save the second.
2. `resume-read` changes nothing by itself.
3. `resume-send` presses Return on chat 5's reply and types more before the answer. It then goes to chat 1 and presses Return as the app closes.

[The interruption test](../qa/interrupted.py) also runs `resume-overlap` in a second window. It advances the idle timer to make a save due, presses Return before the save result can reach the composer and types a second sentence with leading spaces. The first window cannot overwrite that sentence. All packaged snapshots and probes need an isolated `WBLOOD_DATA_HOME` and `WBLOOD_SOCKET`.

Each prints one line of JSON when it closes, read back from the native composers:

```json
{"open":5,"saved":true,"saves":2,"composers":[{"chat":1,"body":"Levo o vinho na sexta 🍷\n\nte ligo às 19h  "},{"chat":5,"body":"Ainda não sei, te digo à noite"}]}
```

`saves` counts the saves sent in that run. After step 3 chat 1 is open with an empty reply, and chat 5 has `E o queijo?`. If something could not be saved, `saved` is false and the exit code is 1.

A reply is saved 0.4 seconds after the last key, at least every 3 seconds while typing goes on, on leaving its chat, and on closing. Closing waits up to 2.5 seconds for the engine. Sending clears the saved reply in the same write that stores the message, so a sent message does not come back as a draft. If a save is out when Return is pressed, the message waits for its answer. A forced quit or crash can lose what was typed since the last save. If another window saved a different reply for the same chat, neither is overwritten: this window keeps its text on screen and says it is not saved.

### Exit codes

| Code | Meaning |
|---|---|
| 0 | Snapshot written, or every probe check passed |
| 1 | At least one probe check failed, and the JSON is still written. Or a `resume-` scene could not save. |
| 2 | The renderer could not start or the output path could not be written |
| 3 | The engine did not answer and the scene needs it |

## Probe

The probe writes to the store (sends, simulated incoming messages, suggestions, read state). Run it on a fresh seed copy with its own engine. Checks can run side by side, each with its own copy and engine. Take timings from a run on its own: machine load has more than doubled them.

| Group | Establishes |
|---|---|
| typing | Accents, marked text, undo and redo, paste, long text inside the window |
| reading | First unread, marking read, loading history and arrivals without jumping, position kept per chat |
| drafts, filters | A draft per chat; All, Unread, Groups and Drafts by click and by keyboard |
| agents | A suggestion never moves the view, the focus or human text; add, undo, send as is, dismiss |
| searching | Accents, locked and deleted messages stay out, results open in place, search in this chat |
| days | The date button only in a search of one chat, a clicked day opens its first message, an empty day by keys and the next one by click, nothing after today, Escape back to the same results and reply, a late answer after switching chats, no calendar in a locked chat. `WBLOOD_SCENE=days` runs only these. |
| sending | One send per message, a quick second Return, text typed after Return, an unseen reply holds the send |
| outage | A lost answer is looked up and never resent, text is handed back, reconnecting sends nothing |
| help, voice, edges | Keyboard held by the shortcut list; play, pause, seek, resume, end; locked chat and history gap |
| notices | A banner leaves the focus, the draft and the view alone, closes, opens its chat and goes by itself. Each source has its own switches. `WBLOOD_SCENE=notices` runs only these. |
| idle | An idle window draws no frames |
| states | Contrast and layout lint on ten states, including the floating navigation, a row menu, settings and the new contact field |
| panels | Profile placement, settings search and scrolling, draft retention, menus, emoji and the calls explanation |
| management | Create a test chat, send locally, pin, mark, mute, unmute, cancel a lock, block, unblock, archive, find a link, star and jump. Clear and delete only that new test chat after confirmation. |

### Special probe runs

Use the runner for each case. The same scene name may also identify a snapshot when `WBLOOD_SNAPSHOT` is supplied.

| `WBLOOD_SCENE` | Preparation and checks |
|---|---|
| `coexist` | [coexist.py](../qa/coexist.py) runs three CLI workers during typing, scroll and a simulated arrival. It checks retries, private editor isolation, suggestions, scroll position and outgoing rows. |
| `prefs-write`, `prefs-read`, `prefs-busy`, `prefs-corrupt` | [preferences.py](../qa/preferences.py) runs seven launches over one set of files. It checks persisted choices, lock contention and four damaged inputs. |
| `look-live`, `look-create`, `look-kept`, `look-outside`, `look-refused`, `look-cards`, `look-lint` | [customization.py](../qa/customization.py) opts in to Slate and checks density, side, fonts, mistakes, unsafe files, reset and relaunch. It compares screenshots without a file and with the original example, checks the contrast of poll and event buttons with custom filter colors and lints every [theme](../examples/themes). |
| `voiceFile`, `voiceFileLate`, `voiceFileLateAll` | [voice_desktop.py](../qa/voice_desktop.py) exports a VOICE.md from each menu, Settings and its search, and compares it with the engine. A relay then locks a chat, swaps the archive or answers about the wrong scope, and nothing may be offered. It also runs the save panel code with the choice of place simulated. Add `pictures` for full windows in light and dark. |
| `storage` | [storage.sh](../qa/storage.sh) exercises the native scan under sanitizers and runs the Blood screens against a synthetic file collection. |
| `thumbnails` | [thumbnails.py](../qa/thumbnails.py) stages private files and checks preview, captions, retries, pasted selections, locking and missing copies against SQLite. [native_window.sh](../qa/native_window.sh) covers the AppKit gestures. |
| `pictures` | [pictures.py](../qa/pictures.py) checks the viewer and full-size content separately from the icon crop. |
| `recorder` | Tests presses, release, review and cancellation using simulated state. [clips.sh](../qa/clips.sh) checks native audio using synthetic input. |
| `sweep`, `sweepLost` | [all_chats.py](../qa/all_chats.py) verifies the counts, lock boundary, draft guard and lost response on bulk actions. |

The layout lint leaves out `PillPadAsymmetry`, because round icon buttons break that rule on purpose. No check compares the wording of a label, so the probe does not prove a translation.

```json
{
  "ok": true,
  "variant": 1,
  "theme": "light",
  "size": [1180, 760],
  "checks": [{"name": "each_chat_keeps_its_own_draft", "ok": true, "path": "native", "detail": ""}],
  "timings_us": {"open_chat_again": {"n": 40, "p50": 0, "p95": 0, "max": 0}},
  "not_covered": ["..."]
}
```

`path` says what a check exercised:

- `scene`: pointer, wheel or key events sent through `ui.Scene` input routing, the code a live window uses after AppKit delivers an event.
- `native`: calls on the real `NSTextView` or `AVAudioPlayer`.
- `engine`: UI controls followed by checks of the assigned chat or message in an isolated daemon.
- `state`: Blood state only.

Timings are in microseconds and end when a frame is handed to the GPU. `arrival_to_frame` includes the wait for the next poll. `idle_cpu_per_second` is processor time used per second by an idle active window at the live polling rate, without AppKit's own event handling.

`not_covered` lists what offscreen mode cannot establish: a physical keyboard, the accent popover, Shift-Return, the live window's title bar, focus and composer position, VoiceOver speech, audible sound and time to light on the display.

## Recorded notes

[recorded.py](../qa/recorded.py) creates a two-second AAC file from the spoken fixture in a temporary archive, then runs the signed application in two dedicated probe scenes. `recorded` goes from the review screen through sending, seeking, waveform calculation and playback at zero volume. `missingClip` checks the same message after the test moves its file. Neither scene opens a microphone. The file picker, system authentication and microphone permission panel require a live user action.

Every send in a probe or snapshot appends to its sample archive only. The [linked window tests](../qa/link_window.md) have their own driver and never use this probe.

## Setup motion

On Apple silicon, run `./scripts/local binaries seed` from the repository root, then `/usr/bin/python3 -B qa/desktop.py setup`. `./scripts/local test` includes it. All frames use synthetic data, and a listening socket confirms that setup never contacts the archive.

The welcome runs in both themes for all five landscapes, at 23800, 23900, 0, 100 and 6000 ms. [cells.m](../qa/cells.m) averages each window into 10-point cells, which hides the fixed grain and 8-bit rounding. The checks compare the sky and ground on both sides, away from the emblem, words and controls:

- The step from 23900 to 0 ms may not exceed the steps on either side of it by more than 25%, plus 0.15 of 255 for rounding. A term that misses a whole turn by a very small amount can still pass.
- The ground must move between 0 and 6000 ms.
- Every pair of landscapes must differ in all four regions.

With no variant set, the welcome must match Lagoon. The run also checks that the starter sample contains the chats and voice note the tour mentions.

These pages are captured in Lagoon for review by eye, without comparing them:

- `setup-phone`, `setup-android`, `setup-loading`, `setup-failed`, `setup-live` and `setup-offline` at 1180x760 in Portuguese
- the tour at 1180x760 in English
- the welcome and the tour at 820x520 in Portuguese

In Lagoon and Blood it drags the hidden window right, left and along the vertical axis. Halfway through, each drag must differ from the others and from the landscape at rest. Ten seconds after the drag to the right began, the resting frame must be back. The images go to `artifacts/setup/`. Check how a real drag feels in a live window.

CI runs `qa/desktop.py setup-smoke`, which renders Lagoon and Dunes once each. It fails if the Metal shader does not register or both show the same backdrop.

These snapshots skip preference files. Saving the first launch choice and reopening on it need a [live check](#live-first-launch).

### Live first launch

Use a throwaway `WBLOOD_DATA_HOME` and `WBLOOD_SOCKET`. Such a launch has no WhatsApp connection. Pick a landscape, language and theme, then quit before opening the inbox. The next launch must show the welcome with those choices. Open the sample chats and relaunch. The inbox must open directly.

## README captures

On Apple silicon, run `./scripts/local binaries seed` from the repository root, then `/usr/bin/python3 -B qa/desktop.py readme`. This captures the English interface in light and dark, starting with `setup-welcome`, using a separate synthetic archive for each scene. The welcome files end in `-at0ms.png` because that scene sets the shader clock. Full windows go to `artifacts/readme/`.

`./scripts/local gallery` also captures `setup-welcome`, `setup-phone` and `setup-live` in English, in both themes. They go to `artifacts/designs/`.

Run `/usr/bin/python3 -B qa/customization.py` for the [Slate comparison](../docs/screenshots/README.md#try-slate). In `artifacts/customization/`, `none-*` shows the original inbox, `example-slate-*` shows Slate and `custom-look-*` shows its settings.
