# Verification

## Welcome tour checks

The [setup run](../desktop/PROBES.md#setup-motion) covers the landscape loop, five distinct scenes, simulated drags and archive isolation. [Page tests](../desktop/setup_tests.blood) cover saved choices, keyboard input, small windows, retry, cancellation and reopening the tour. [Landscape tests](../desktop/landscape_tests.blood) cover transitions, reversals, Reduce Motion and inactive windows. [Physics tests](../desktop/slosh_tests.blood) cover the water's movement.

On an Apple silicon Mac, run the setup captures alone with

```sh
./scripts/local binaries seed
/usr/bin/python3 -B qa/desktop.py setup
```

These checks use a hidden window, a fixed clock and synthetic profiles. They cannot show how a real drag feels, what VoiceOver says or how an existing profile behaves after an update.

Check these by hand on a Mac, starting with the [live first launch](../desktop/PROBES.md#live-first-launch):

- With a restored draft, reopen the tour. Focus **Back to chats** and hold Return until the inbox opens. The draft must stay unsent and unchanged.
- Use VoiceOver to reach every control. It must announce each landscape’s name and selection in both languages, since the circles have no visible label. iPhone and Android, and the inbox filters, must be read with their names and as on or off.
- With VoiceOver on, go through the tour and the linking page. It must announce each page once, even as focus moves. This needs no account.
- In the linked inbox, open the list options and press Tab. The first stop is Close, with the ring around the menu, then each item. Escape must close it and return the keyboard to the reply.
- Drag the window, then repeat with Reduce Motion on.

An isolated release build on an Apple M3 Pro passed an earlier version of the setup run, with all 58 captures drawn by the Metal shader. That version had no tour page and compared the loop differently. A review covered both themes and the Portuguese guide at 820 × 520. In Lagoon and Blood, left and right drags tilted the water in opposite directions and a vertical drag gave a distinct response. Ten seconds after the drag began, the image was byte-identical to rest.

A separate offscreen run with a fixed clock drove the production spring and shader through 28 samples, comparing moving water with still water. The two matched again by the end. With the app's Reduce Motion flag on, 23 Blood frames were identical. Nobody has dragged a live window by hand or changed the macOS Reduce Motion setting for these checks.

## WhatsApp connection

These checks use invented accounts and never contact WhatsApp. The first build downloads Go, the helper's source and the window's dependencies. After that they need no account or outside network.

| Command | What it exercises |
| --- | --- |
| `./scripts/local connector-check` | The helper's argument reader and version guard, plus the [worker](../connector/README.md#tests) and its process guards against a fake helper |
| `./scripts/local connector-device` | The built worker and the real helper against synthetic account folders. On Linux, [linked_device.py](../qa/linked_device.py) also runs the helper where any IP socket ends the process. |
| `./scripts/local link-window` on a Mac | The real window, hidden, in two suites. In [link_window.py](../qa/link_window.md) the test plays the worker through linking, reading, replying, leaving and quitting, and checks the saved start page in a throwaway folder. In [link_roundtrip.py](../qa/link_roundtrip.py) the window, the built worker and the real helper share a synthetic account for a reply, a new message and older pages. |
| `./scripts/local connector-bundle` on a Mac | Copies of both programs from the finished app, started offline. They must leave no files behind. |
| `./packaging/tests/run.sh` on a Mac | Which launches get a worker, what it inherits, and that closing the window stops it. It uses mock programs. |

`./scripts/local test` runs all of them on a Mac. The Linux `portable` target runs the first two. The [Verify workflow](../.github/workflows/verify.yml) runs `portable` on Linux. On macOS it runs `check`, the disk image build, `link-window`, `qa/desktop.py setup-smoke` and the packaging tests. This table says what each command exercises. It doesn't record a result.

### Source builds on December 31, 2026

| Where | Result |
| --- | --- |
| Linux x86_64 | `./scripts/local portable dist-linux` passed, including 21 helper tests and 41 with synthetic account folders. All 14 session tests passed from source and from the unpacked kit, and its checksum matched. Four speech tests that need a Mac were skipped. |
| Go race detector on Linux | All 106 worker tests passed with IP sockets blocked, including two that use the real helper. |
| macOS 27.3 on Apple silicon | The workflow's Mac commands passed, including 62 window tests with a scripted worker, five round trips with the real worker and helper, and 70 packaging tests. IP sockets were blocked in the window and round-trip tests. All 3,552 layout checks across 16 configurations also passed. Two add-on tests for file names that aren't UTF-8 were skipped because they don't apply to Macs. |

The round trips supply the chosen folder and simulate the running sync, so the folder panel remains untested.

Pairing with a phone, history from a real account, reconnecting to WhatsApp, delivery and unlinking remain unverified. The checks above cannot establish them. Neither can they show how WhatsApp treats an account that uses this client. See the [risks and limits](GUIDE.md#connect-whatsapp-on-mac). The release measurements below describe the offline sample.

## Personalization checks

The [build and test commands](../CONTRIBUTING.md#test-a-change) exercise the following paths with disposable synthetic data.

| What to check | How it is exercised |
|---|---|
| [Writing profiles](../qa/test_voice.py) | A live engine and CLI compare per-chat and global samples, refresh edited Markdown, and check that other chats' rules, locked messages and drafts stay out. |
| [Mac export](../qa/voice_desktop.py) | Native window clicks request each scope. An engine relay changes access or the archive before a reply arrives. The save-panel test substitutes the modal response and destination, then checks the actual file and cancellation paths. |
| [Add-ons](../qa/test_plugins.py) | The launcher runs examples and a newly created add-on. Tests check grants, scope, retries, proposal review and process cleanup. |
| [Custom looks](../qa/customization.py) | Offscreen native windows check the original layout, Slate, other examples, live edits, invalid files, reset and relaunch. |
| [Kit contents](../qa/test_kit_files.py) | Copies the listed files and checks that nothing else ships and that links between the guides work. |
| [Unpacked kits](../qa/kit_addons.py) | Both packers run the guide’s commands, export chat and global profiles with `voice --from`, and create and run an add-on from another folder. They check that the input file and kit stay unchanged. |

Manual checks still include confirming a save in the system panel, revealing the file in Finder and listening to the new actions with VoiceOver.

## WhatsBlood 0.3.0

Checked on December 29, 2026 with Blood 0.0.25. All chats, recordings and file offers were synthetic. No personal accounts, live microphone input or network delivery were involved.

### Search on older systems

The macOS 15 runner initially failed 87 of 95 engine tests. Linking the previous engine to SQLite 3.43.2 on Linux reproduced the same 87 failures. SQLite rejected the search triggers with `trusted_schema` disabled. [SQLite 3.44](https://www.sqlite.org/releaselog/3_44_0.html) added support for FTS5 in those triggers.

The engine now embeds SQLite 3.55.0. With 3.43.2 still on the host, all 95 engine tests, 30 engine process tests and 67 live scenarios passed. These included edits, rollback, searches by three readers and a restart. The archive format and `trusted_schema=OFF` setting are unchanged.

### Linux x86_64

The Ubuntu 24.04 build passed the portable suite with the Blood verdict cache disabled. A build with an empty home directory verified the installer, compiler and SQLite source. Two builds produced identical Linux archives. Setup also worked offline with a populated cache and refused a modified SQLite source file.

| Check | Result |
| --- | --- |
| Blood check, lint and tests | No lint findings. 95 engine, 21 CLI and 351 desktop tests passed. |
| Live engine and agent scenarios | 67 passed across five suites, including the CLI help examples against the actual sample. |
| Fixtures | 31 passed. Four Apple speech and conversion checks require macOS. |
| Engine and CLI process tests | 30 engine and 47 CLI tests passed. |
| Linux launcher | 14 tests passed from source and again from the extracted kit. |
| Native helpers | Endpoint ownership, preference file I/O and the thumbnail queue passed. |

[Three readers](../qa/archive.py) compared ten fields on every available message with SQLite over 1,022 pages. They checked **99,360 messages in 63 chats**. Of the other 640 rows, 481 were deleted and 159 were in the restricted chat. Unread counts and the change sequence stayed the same. The direct client took 1.74 seconds. Reusing a running engine through `./wblood --once` took 10.63 seconds for the same work. The sample has since been regenerated. The same check now covers 99,323 messages over 1,023 pages. The other 677 rows are 518 deleted and 159 restricted.

[Eight competing attempts](../qa/once.py) using three distinct keys created three proposals. After a forced stop, the [headless test](../qa/headless.py) recovered the same archive, applied an approval once and refused the duplicate. The [README example](../README.md#try-the-cli) also ran against the extracted package in a directory with spaces and non-ASCII characters. Three watchers used separate checkpoints and saw a new event without its draft body.

In a separate [benchmark](../qa/bench.py), each of three clients ran 128 searches against a warm engine. Across 384 samples, median latency was 1.394 ms and the 95th percentile was 3.959 ms. The highest engine resident memory sample was 18,656 KiB. The timing includes starting the compiled CLI. It excludes the window and a cold engine startup. These measurements describe this machine and the sample data.

The extracted kit passed 31 shell examples from its quick start, CLI reference and agent guide. The example watches used a two-second timeout. Three independent watch clients resumed after a restart with no duplicate events in that run. A crash between writing output and saving the checkpoint can still lead to replay.

A separate stress run mixed 12,288 reads from three clients with 256 simulated owner edits and 16 synthetic arrivals. Three retried suggestions remained pending. No outgoing message was added, no reader saw the unfinished editor text and the final edit survived a restart.

### Apple silicon

The Mac suite ran on an M3 Pro with macOS 27.3.1. The minimum build target is macOS 15. All 467 Blood tests, 179 system and process tests and 64 packaging tests passed. These totals exclude the native interaction checks below.

| Question | What the Mac tests observed |
| --- | --- |
| Can an agent work without taking focus? | The [visibility check](../qa/no_focus.py) ran 36 searches and observed a proposal. It recorded zero visible windows and zero activations. The session processes had no IP sockets in the samples. |
| What happens while the owner types? | In two [coexistence runs](../qa/coexist.py), three clients searched alongside the offscreen editor. Both runs kept the owner's text, left three proposals pending and added zero outgoing messages. |
| Does the window work at small sizes? | Four styles at 820 × 520 and 1180 × 760 points, each in light and dark, passed 222 checks per configuration, 3,552 in total. The [English gallery](screenshots/README.md) shows six scenes in both appearances. |
| Can I review files and recordings first? | The suite passed 116 attachment checks, 16 recorded-audio checks and 28 preference checks. The [AppKit harness](../qa/native_window.m) used a private pasteboard and simulated drops. |
| Can I keep an older archive? | The [upgrade test](../qa/upgrade.py) from 0.2.0 retained 100,000 messages, two saved editors and one pending proposal. SQLite reported a healthy database. |

The [startup regression test](../packaging/tests/test_packaging.py) stopped the engine between creation of its two sockets. The old supervisor left the first socket behind in all three attempts. The corrected supervisor cleaned it up, and 48 consecutive rapid restart tests passed under load.

Before the SQLite change, all six examples from the extracted Mac kit's `wblood --help` worked with an active session and again with `--once`. The gallery comes from that testing round. After adding [the new icons](../packaging/README.md#icon), the full window matrix passed again. New light and dark captures of the draft view matched the gallery byte for byte.

The [packaging tests](../packaging/tests/test_packaging.py) unpacked ten sizes and scales for each icon. Both 256-pixel images matched the README. With dark icons enabled, macOS returned the green outline and drop on charcoal for the extracted app. The AppKit test switched to the dark icon and restored the original image inside a hidden process. It exercised the macOS 15 fallback on macOS 27.3.1. A visible Dock on macOS 15 remains untested.

The signed app passed verification after extraction and relocation. The Linux and Mac seed databases matched row for row across chats, messages, drafts and events. The app uses an ad hoc signature and has no Apple notarization. macOS may warn about downloaded copies.

The Mac checks ran offscreen. A person dragging a file from Finder, pasting from the system clipboard, recording with a real microphone or listening through speakers remains untested. Only the M3 Pro ran the full native suite. The sample transcripts are supplied with the fixtures.

### Reproduce

On Linux x86_64, [install the build dependencies](GUIDE.md#work-without-a-window-on-linux), then run these commands in the source root.

```sh
BLOOD_NO_VERDICT_CACHE=1 ./scripts/local portable dist-linux
/usr/bin/python3 -B qa/bench.py --rounds 128
```

On Apple silicon, use the [Mac build and test sequence](GUIDE.md#build-and-verify). The [screenshot gallery](screenshots/README.md) uses the native renderer, a separate archive per image and no personal chats.

## Earlier Linux offscreen checks

On December 28, before the rename, an isolated Linux test setup compiled the project’s Blood scenes and drove them through the UI library’s software Vulkan renderer. The local bridge provided substitute fonts, symbols, text editing, media decoding and filesystem callbacks. The engine, CLI, SQLite writes, settings I/O and Blood interaction logic ran locally. The launcher for this test setup is outside the deliverable. It is unsuitable for normal desktop use.

- [The coexistence test](../qa/coexist.py) ran three command-line clients while the offscreen owner view handled typing, scrolling and a new arrival. The clients completed 1,104 searches at 820 × 520 in light mode and 1,741 at 1180 × 760 in dark mode. Their 95th percentiles were 6.816 ms and 6.918 ms, respectively. In each run all three retried suggestions were pending once each, there were no outgoing messages, the editor text stayed private and the visible message stayed anchored.
- [The desktop checks](../qa/desktop.py) captured 158 full-window images across the design gallery and scene set. They include separate views of the top and bottom of Settings. Brazilian Portuguese passed 222 interactions for each combination of four layouts, two themes and the two tested sizes of 820 × 520 and 1180 × 760. That made 3,552 checks in all. The standard layout in English passed 888 more across both themes and sizes. Four separate profile picture runs passed 13 checks each.
- The spoken sample used the fixture transcript, eSpeak NG and a silent OpenAL device. The waveform came from 23 seconds of PCM. Play, pause, seek and end-of-note checks exercised the Blood controls. Recorder gestures used simulated capture state.
- [Settings](../qa/preferences.py) passed 28 checks across seven launches. One launch encountered a busy lock and four read malformed, empty, oversized or invalid settings. The stored files stayed intact.
- [Storage](../qa/storage.py) passed 96 checks across four combinations of language, size and appearance, using more than 3,000 synthetic file entries. A second chat was locked during the scan. The hidden names disappeared while aggregate bytes remained accounted for. [Attachment checks](../qa/thumbnails.py) passed 116 interactions covering review, captions, retries, missing files and the result of a paste or drop. AppKit pasteboard events require a Mac.
- [Bulk actions](../qa/all_chats.py) passed 128 checks, including a dropped reply and an excluded locked chat. The date probe passed in São Paulo, New York, Lord Howe, Casablanca, Kathmandu and Apia. It also covered an empty day, a late answer and locked chat behavior.
- [Recovery](../qa/resume.py) exercised five launches and a separate restore of 270 long editors with over 4 MiB of escaped JSON. [Interrupted sends](../qa/interrupted.py) covered forced exit after commit, two windows editing the same chat and immediate follow-up text. The Linux test launcher attached the offscreen view to the real headless service. The signed Mac launcher was outside this test.

## Earlier Mac 0.2.0 kit

Everything below records the previous Mac build. Its timings and signatures apply only to that build.

The offline Mac app and the agent CLI shared a synthetic archive while the editor stayed active. The tests used temporary databases and sockets. The real WhatsApp app was a visual reference only. That build had no WhatsApp sign-in or network transport.

### What the agents could read

Three concurrent clients used the signed package through one-shot commands. [The archive check](../qa/archive.py) requested all 1,022 pages and compared ten fields per message to an independent read-only SQLite cursor. All 99,360 visible messages in 63 conversations matched in 8.19 seconds. The remaining 640 rows were 481 deleted messages and 159 other messages in the locked conversation. Read counts, previews, drafts and the event sequence stayed unchanged. The longest conversation had 22,494 readable messages.

The [integration suite](../qa/test_system.py) also reads the long group in both directions. [Search tests](../qa/test_agent_flows.py) compare 33 queries to an independent set of expected results. One conversation deliberately has a history gap. The fixture marks one chat as permanently restricted. Its metadata is visible and its history returns `restricted`. A chat locked by the person using WhatsBlood disappears from agent queries. Message search covers the transcript supplied with the sample audio.

### Independent agent trial

In a separate trial on an earlier build, three Opus 5.6 agents worked through the CLI against a shared, windowless session. In the second trial each ran 40 synchronized searches plus its own lookups. Their search batches overlapped for 881 ms. Four incoming messages were simulated during the exercise.

| Assignment | What the agent established |
|---|---|
| Airport | Chose the correct Marina Costa among two matches by reading the voice transcript and nearby messages. The directions called for a taxi and two rings on the bottom bell. |
| Lunch | Found Tomás's table for eight in Alfama and that Søren would bring the speaker. |
| Jacket | Found Łukasz's old recommendation, Silkneedle, around message 39819. |

Each proposed a reply, repeated the same keyed request and checked the result. Three distinct pending proposals remained in chats 1, 2 and 12. There were no outgoing messages or read acknowledgments. The automated test reproduces the tasks with three local clients. The load test below uses processes to make timings repeatable.

### Mac layout and recovery

The reference was the Brazilian Portuguese edition of WhatsApp for Mac. The 320-point list ends in the floating profile control labeled **You** in English. Its sections open above it. The selected chat remains visible behind the menu. The list uses 69-point rows and 48-point portraits. The context menu is 225 points wide, and the settings sheet is 480 × 640 points when space permits. The portraits and wallpaper are original.

- The [117 desktop checks](../desktop/PROBES.md) cover entry, undo, multilingual paste, voice playback, history anchors, search, agent proposals, dropped replies and recovery. They open navigation and the row menus, change chat settings, act on the right chat after a reorder, distinguish favorite contacts from starred messages, and restore search and scroll when backing out of Settings. The [management suite](../qa/test_management.py) checks persistent state and agent visibility against live local SQLite databases.
- The [Mac window harness](../qa/native_window.m) hosts the production AppKit bridge in a window that stays offscreen. Fifteen layout checks cover the title bar and editor in both appearances. A local Shift-Return inserted a line break and Return triggered one send. Selection, emoji insertion, forwarding and local preferences also passed.
- The signed app played a 23-second sample at zero volume. [Thirteen additional checks](../qa/recorded.py) used a generated two-second AAC recording, then removed that file. These covered sending locally without replacing a draft, seeking, waveform generation and switching tracks. A missing recording showed an error and never played the sample. The [file and recorder harness](../qa/clips.m) uses temporary files, simulated panels and a simulated microphone. Its malformed-PDF case causes a diagnostic from Core Graphics.
- [Five signed launches](../qa/resume.py) restored two replies, including blank lines, an emoji and trailing spaces, and preserved the last primary chat across a secondary window. A proposal stayed separate. Both replies were sent locally and a sentence started during the send survived the next launch. A separate test restored 270 long drafts whose combined reply exceeded 4 MiB. A further stress run restored all 499 writable editors with 8,000 UTF-8 bytes each.
- The [interruption test](../qa/interrupted.py) ended a disposable window after the database committed a send, before its acknowledgment arrived. One message remained and the sent draft stayed cleared. Two signed windows rejected a conflicting save. In a separate race a clean window followed the new sentence immediately typed in the sending window, even after an edit just before Return.
- The [upgrade check](../qa/upgrade.py) opened an isolated 0.1.0 sample archive with 0.2.0. All 100,000 rows, two editors, the selected chat, a pending proposal and the archive identity were preserved. SQLite's integrity check passed.
- [Background checks](../qa/no_focus.py) covered a cold query, session reuse, three clients, a proposal, a watcher and a hidden desktop. Two checks of the session processes found no IP sockets. [Supervisor tests](../qa/headless.py) restarted the disposable engine and verified that an approval could not be repeated.

### Test coverage

The clean build passed 208 Blood tests with cached verdicts disabled (61 engine, 17 CLI and 130 desktop), all three lint runs, 138 Python tests across six suites and 59 packaging tests. One more packaging test skipped because the earlier running copy owned the default socket directory. The default archive location was tested in a temporary home using a private socket. Launcher failure tests use stand-ins. The end-to-end runs used the real binaries.

The standalone renderer and the signed app each passed 117 interaction checks. The Portuguese interface also passed those checks in all 16 combinations of four styles, light and dark appearances, and two window sizes (820 × 520 and 1180 × 760), totaling 1,872 checks. The signed app rendered 15 full-window states in each appearance at 1512 × 948 points. Offscreen images omit the macOS window frame and traffic lights. Each screenshot used a separate temporary archive.

### Results on December 28, 2026

Three CLI workers completed 804 packaged searches (268, 268, 268 per worker). Of these, 801 began while the desktop checks were running. The direct binary completed 1,480 searches, including 1,477 during those checks. Each query requested up to 25 messages.

| Operation | Samples | Median | 95th percentile | Slowest |
|---|---:|---:|---:|---:|
| Packaged one-shot search | 804 | 22.86 ms | 26.59 ms | 37.43 ms |
| Direct CLI search | 1,480 | 5.26 ms | 9.37 ms | 107.83 ms |
| Typing a character | 60 | 3.16 ms | 3.92 ms | 4.14 ms |
| Scrolling a frame | 120 | 6.29 ms | 8.75 ms | 10.94 ms |
| Switching back to a chat | 40 | 4.08 ms | 4.67 ms | 6.47 ms |
| Opening an uncached chat | 20 | 12.61 ms | 15.20 ms | 16.99 ms |
| UI search to results | 5 | 10.08 ms | 10.99 ms | 10.99 ms |
| Open a search result | 4 | 18.64 ms | 23.67 ms | 23.67 ms |
| Simulated arrival to frame | 12 | 13.40 ms | 150.18 ms | 150.18 ms |

Window rows use the packaged run. With fewer than 20 samples the 95th percentile equals the maximum. The active UI asks for changes every 150 ms, which explains the occasional wait for a simulated arrival. Inactive windows poll every 500 ms. The background workload did not interrupt the editor.

The sampled engine RSS peaked at 19.6 MiB. The UI reached 149.7 MiB maximum RSS and a 266.7 MiB peak memory footprint. The extra headless launcher and supervisor sampled at 7.7 and 1.2 MiB RSS, respectively. During the three-second idle sample the renderer submitted zero new frames. The UI used about 2.2 ms of CPU per second.

One separate cold `--once status` on a fresh archive took 430.3 ms. A later one-shot search with the app closed took 35.6 ms. After a forced engine exit, headless service returned in 210 ms. Across 15 samples and an activation observer there were no visible WhatsBlood windows, WhatsBlood activations or switches to WhatsBlood in the foreground. The extracted kit's light and dark inbox PNGs matched the original render byte for byte.

### Reading the numbers

Measurements are from one Apple M3 Pro with 18 GB of memory on macOS 27.3.1, with Blood 0.0.25 release builds. The [benchmark](../qa/bench.py) starts three clients before the interaction probe and keeps them searching throughout. It launches a new process per query and checks results, including common words, accents and results that must be hidden. Each worker occasionally reads a page of history. Each timed CLI call includes process launch, IPC and JSON decoding.

The packaged run uses a signed headless session and an attached offscreen desktop. The command includes the shell wrapper, launcher and session checks. The direct run uses the compiled CLI and local engine. The UI measures work through submission of the frame to Metal. It does not measure display latency. First-message timing begins after the renderer is open. The idle sample runs the desktop loop with empty polls for three seconds. The probe disables the automatic draft saver for repeatability. Recovery tests exercise it separately.

The harness samples engine RSS about every 100 ms. The UI maximum RSS and peak memory footprint come from `/usr/bin/time -l`. Those are different accounting measures for the same process. Do not add them together. The offscreen path includes rendering buffers. There is no head-to-head benchmark against WhatsApp Desktop.

### Reproducing the earlier run

Run these at the project root. They use isolated databases. No account or general pasteboard is needed.

```sh
BLOOD_NO_VERDICT_CACHE=1 ./scripts/local test
./scripts/local matrix
./scripts/local gallery scenes
./scripts/local bench
./scripts/local dist
(cd build && shasum -a 256 -c WhatsBlood-macOS-arm64.zip.sha256)
```

The optional upgrade check accepts the path to a previous `WhatsBlood.app` with the same bundle identifier as its only argument. Run `/usr/bin/python3 -B qa/upgrade.py /path/to/older/WhatsBlood.app` after building the new version. It uses disposable data and a disposable home folder. The published 0.3.0 downloads and earlier use another identifier and data folder, so the check refuses them without opening them.

The local `artifacts/` directory holds JSON reports, full-viewport PNGs and test logs. The build directory contains the app and portable kit. The kit is extracted to a new path and tested again before being placed there.

### Limits

No live WhatsApp transport, account safety, recipient delivery, microphone hardware, audible playback, speech recognition, remote file transfer, system authentication prompt or calls were tested. File dialogs were simulated. There is no physical-keyboard, foreground-window, display-latency or VoiceOver speech test. Message copying works at whole-message granularity. Editor text uses native selection. A forced quit can lose edits since the latest save, and a conflict or save failure requires attention before closing. A shell with the user's full account privileges can open the same files or app socket. Locks hide data from normal app and agent queries. The archive is unencrypted and deletion leaves local records and files behind.
