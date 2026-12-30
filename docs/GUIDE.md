# Using WhatsBlood

WhatsBlood is a local chat app and agent CLI built in Blood. One conversation list sits beside the open chat. Your profile floats at the foot of the list. An agent's proposed reply appears above your own draft and leaves the keyboard with you.

**This build is a working offline prototype.** It starts with 100,000 synthetic messages in 64 chats. You can close WhatsApp Desktop and all browser tabs, or leave them alone. WhatsBlood does not read them. It has no WhatsApp sign-in, sync, network delivery, calls or account access. Sending in WhatsBlood appends a row to the sample archive.

See the [test report](VERIFICATION.md) for platform checks and known limits. See [feature coverage](PARITY.md) for the differences from WhatsApp for Mac.

## Try it on Mac

WhatsBlood runs on Apple silicon with macOS 15 or later. Pick one installation method.

- **App only.** Open the [disk image](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood.dmg), drag WhatsBlood to Applications, eject the disk and open WhatsBlood from Applications.
- **App and agent commands.** Run `brew install --cask jravolio/tap/whatsblood`. This installs the app in Applications and puts `wblood` and `wblood-headless` on your PATH. Quit and move aside any existing copy of WhatsBlood.app first.
- **Portable kit.** Unzip the [Mac kit](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood-macOS-arm64.zip). Open WhatsBlood.app and keep `wblood` beside it.

The app is signed ad hoc for local testing and has no Apple notarization. Gatekeeper may block downloaded copies. See [Apple’s guidance](https://support.apple.com/en-us/102445) or [build locally](#build-and-verify). There is no login or service at startup.

On macOS 26 or later, open [System Settings → Appearance → Icon & widget style](https://support.apple.com/guide/mac-help/change-appearance-settings-mchlp1225/26/mac/26). Choose **Dark** and then **Auto** to follow the system appearance. On macOS 15, Finder shows the light icon and the running Dock icon follows the WhatsBlood window theme.

To run `wblood` from any directory, open a terminal in the checkout or unpacked kit and run `export PATH="$PATH:$PWD"`. The launcher finds the app relative to its own location. Moving just the launcher or symlinking it into a different directory breaks that lookup.

**Updating from 0.3.0 or earlier?** Copy out any edits or drafts you want to keep. Quit the app and stop any headless session. Version 0.4.0 starts with a fresh sample archive in a [new data folder](#what-stays-on-disk). The previous archive stays on disk. WhatsBlood won’t import its messages, drafts or pending suggestions. Use the `wblood` executable from the same kit as the app and start a new checkpoint file for `wblood watch`.

### First launch

Version 0.4.1 adds a welcome screen to the Mac app. It works offline and never asks for a phone number, a QR code or a WhatsApp account.

1. Pick a landscape with the colored circles at the bottom. From left to right they are **Lagoon** (the default), **Dunes**, **Summit**, **Orbit** and **Blood**.
2. Use the buttons at the top right to switch between English and Portuguese or between light and dark.
3. Choose **Take a tour** for three things to try, or **Explore sample chats** to go straight to the inbox. The tour ends with the same **Explore sample chats** button.

After you open the sample chats, later launches go straight to the inbox. To see the welcome screen again, choose **You › Welcome tour** or **Settings › Account › Welcome tour**. Your sample messages and drafts stay as they are. On these later visits, **Back to chats** replaces **Explore sample chats**. You can also press **Escape** on the welcome screen to return to the inbox. On the tour, **Escape** goes back to the welcome screen first.

The landscape moves slowly while the window is active. It stays still when **Reduce motion** is on in the Mac’s Accessibility settings.

Updating from 0.4.0 keeps your current archive, with its edits and drafts. The welcome screen appears until you open the sample chats once.

### Search from the command line

Try a search with the app closed. The examples use a built checkout or portable kit. With Homebrew, replace `./wblood` with `wblood` and `./scripts/headless` with `wblood-headless` from any folder.

```sh
./wblood --once status
./wblood --once chats --all
./wblood --once search 'café aurora' --limit 3
./wblood --once chats --query 'Marina Costa'
./wblood --once messages --chat 1 --around 99996 --limit 3
```

A one-shot command reuses WhatsBlood if it is open. Otherwise it starts the engine just for that command, without a window. With no existing session, simultaneous one-shot calls take turns. For sustained parallel use, leave WhatsBlood open or explicitly run `./scripts/headless` from source. Stop a headless session with Control-C. Use `./scripts/window` to attach the window to that session.

A bare `./wblood` command needs an active session. Use it for long-running work such as `./wblood watch --checkpoint "$HOME/.wblood-travel.seq" --timeout 60`. Give each agent its own checkpoint. The [agent guide](AGENT.md) shows how to select a recipient, read a conversation, propose a reply and recover after an interrupted request.

## Work without a window on Linux

Run `brew install jravolio/tap/wblood` or unpack the [portable Linux CLI](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood-CLI-linux-x86_64.tar.gz). Both require x86_64, `/usr/bin/python3` with SQLite, glibc and `/proc`. Try `wblood --once status` after Homebrew installation or `./wblood --once status` in the extracted folder.

From a source checkout on Linux x86_64, build the Blood engine, agent CLI and synthetic archive. The launcher uses the Python 3 standard library, Linux process descriptors and private Unix sockets. On Ubuntu 24.04, install the build dependencies if needed. These commands use the distribution's Clang and LLD 18.

```sh
sudo apt-get update
sudo apt-get install -y git make curl ca-certificates python3 libdigest-sha-perl \
  clang-18 lld-18 libclang-rt-18-dev unzip
export PATH="/usr/lib/llvm-18/bin:$PATH"
export BLOOD_CC=/usr/bin/clang-18
```

From the repository root, build and run the sample.

```sh
./scripts/local engine cli seed
./wblood --once status
./wblood --once search 'bottom bell' --limit 5
./scripts/headless
```

The last command stays in the foreground. When it prints `ready`, agents can run `./wblood search`, `./wblood messages` or `./wblood watch` from other terminals. Control-C ends the session. For occasional reads, use `--once` on its own. The Linux sample includes the searchable voice transcript. The Mac build also renders its speech file.

Run `./scripts/local dist-linux` to produce `build/WhatsBlood-CLI-linux-x86_64.tar.gz` and its SHA-256 file. The packer generates a new sample and tests the extracted commands in a clean environment. See the [Linux kit guide](../README-linux.md) for use without the build toolchain.

Linux keeps an independent copy under `~/.whatsblood-offline`. There is no automatic transfer between computers. The Linux launcher has no system network sandbox. Keep it on a trusted machine with synthetic data. For details, see the [CLI guide](../cli/README.md).

## Use the inbox

Choose **You** at the bottom of the list to reach the other sections. The menu closes when you choose one. **Settings** lets you edit the local profile, switch appearance, turn off previews or automatic reading, and change language. WhatsBlood starts with the Mac's appearance and language. It supports Brazilian Portuguese and English. The chat text stays in its original language.

- Use **+** above the list to find someone or create an empty sample conversation or group. Use **…** in the list header to filter. Right-click a conversation or use the arrow next to its time to manage it, open it in a separate window or export a text copy.
- **Favorites** stores favorite contacts. **Starred** opens starred messages. Right-click a message to star it, reply or copy it. Forwarded text goes into the destination draft for review.
- Pick a file with **+**, paste with ⌘V or drop a single file or picture on the composer. Review the private copy and add an optional caption before sending locally. The file limit is 256 MiB. The filename and caption together can use up to 4,000 UTF-8 bytes. Your chat draft stays separate.
- **A short microphone click starts hands-free recording. Holding and releasing after at least one second of recorded audio sends the note locally.** While holding, slide left to discard or up to keep recording hands-free. Pause to review, resume to add more, or discard with the trash button. Click a voice note to play or pause and use the waveform to seek.
- Click a profile photo to inspect it at a larger size, zoom and drag. In Settings, open **Storage and data** to review space used by chats and files, find missing copies and see which conversations use the most space. The inventory is read-only.
- Calls, updates and Meta AI explain the offline limit. Communities shows local groups. Polls and events are cards in the local conversation: vote, answer or cancel your own event from the card. WhatsBlood only knows your own votes and answers. Sharing a contact inserts its name. The ticks on outgoing bubbles are illustrative and carry no delivery status.

| Shortcut | Action |
|---|---|
| ⌘K or ⌘F | Search across conversations or only the open chat |
| ←, →, ↑ or ↓, then Return | In the calendar of a chat search, pick a day and open its first message |
| ↑ or ↓, then Return | Pick a search result and open it in context |
| ⌥⌘↓ or ⌥⌘↑ | Next or previous chat |
| ⇧⌘U | Next unread chat |
| ⇧⌘↑ or ⌘J | First unread or latest message |
| ⇧⌘P | Play or pause the voice note |
| ⌥⌘I | Next chat with an agent suggestion |
| ⇧⌘I | Insert a suggestion into your text |
| Return or ⇧Return | Send locally or insert a line break |
| ⌘, | Settings |
| ⌘/ | Show all shortcuts |

Try the group **Lisbon weekend** for long scrolling. Search **café aurora** to jump into older messages, or use the calendar at the end of a chat search to go to a day. The two Marina Costas have different IDs. Chat 1 includes a 23-second voice note with a searchable, supplied transcript. Chat 3 is locked and chat 4 has an explicit gap in its history.

The default style is Standard. To open another version, quit the existing window first.

```sh
./scripts/window 1     # Standard
./scripts/window 2     # Plain background
./scripts/window 3     # Compact
./scripts/window 4     # Larger text
WBLOOD_LANGUAGE=en WBLOOD_THEME=dark ./scripts/window
```

## Customize your workspace

These features need WhatsBlood 0.4.0 or later. The Mac app alone covers custom looks and writing style exports from its menus. Add-ons and `wblood voice` need the command line from the full [Mac kit](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood-macOS-arm64.zip), the [Linux kit](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood-CLI-linux-x86_64.tar.gz) or a [source build](#build-and-verify). For Homebrew, see [what add-ons need](PLUGINS.md#what-you-need).

Choose **Settings › Appearance › Custom look › Use Slate and show in Finder**. Edit `theme.json` in a text editor. Saving applies the new layout to open windows. A bad edit keeps the last working look until you fix it or restart. The [appearance guide](CUSTOMIZATION.md) includes five layouts and the exact settings for type, color and spacing. Per-chat bubble and wallpaper choices still apply.

For help drafting replies, [export a writing profile](VOICE.md) or [build a local add-on](PLUGINS.md). Add-ons run under your account. Review the code first.

## What stays on disk

The Mac launcher copies the sample archive once to `~/Library/Application Support/WhatsBlood Offline/whatsblood.sqlite`. It keeps sent sample messages, proposals, read state, chat flags, stars, the last open conversation and unfinished replies there. Profile preferences and private file copies live beside the database. Closing the last normal window stops the engine. A separately started headless session has its own lifetime.

The archive holds up to 500 chats. Archiving only moves a chat out of the main list. Locking hides it from the agent CLI and requires the Mac owner's authentication to unlock in the interface. SQLite is unencrypted. Clearing a chat or deleting a message removes it from the interface and agent queries. **This is a soft delete.** Database rows, indexes and copied files can remain on disk. A chat-level clear or deletion can remove a saved draft with your confirmation. Never put sensitive data into this prototype.

The editor saves after a short pause, on chat switches and on a clean quit. A crash can lose the last few seconds of typing. Unsaved text above 8,000 UTF-8 bytes, a conflict with another window, or a store error needs attention before quitting. Messages and proposals have a 4,000-byte limit.

Agent queries cannot mark chats read, select a conversation, read unfinished human text or send replies through the CLI. This is an interface for trusted local agents. An unrestricted process under your macOS login can access your files and the private application socket. No real chat data belongs in this prototype.

## Build and verify

On an Apple silicon Mac with Xcode Command Line Tools and Python 3, build and open a local copy with these commands.

```sh
git clone https://github.com/jravolio/whatsblood.git
cd whatsblood
./scripts/local bundle
open build/WhatsBlood.app
```

Run `BLOOD_NO_VERDICT_CACHE=1 ./scripts/local portable` on either platform. On Linux this exercises both the compiled client and the source launcher. The full test, UI, signing and distribution targets require Apple silicon and macOS.

The Mac build uses the macOS command-line developer tools and Python 3. On both platforms, setup verifies Blood 0.0.25 and the [SQLite 3.55.0 source](https://www.sqlite.org/releaselog/3_55_0.html). It keeps the compiler in `.tools/` and SQLite in `engine/.deps/`. The first app build or test run also fetches the ten dependencies in [the desktop lockfile](../desktop/package.lock) and verifies them with Blood in frozen mode. This step needs internet access on a fresh machine. The packaged app needs no downloads.

To run the Mac checks and produce both the disk image and portable kit, quit the app first.

```sh
BLOOD_NO_VERDICT_CACHE=1 ./scripts/local test
./scripts/local bench
./scripts/local matrix
./scripts/local gallery scenes
./scripts/local dmg dist
```

`scripts/local` uses the Mac's local workload scheduler when installed and falls back to Make. The tests use isolated copies of the archive under a temporary directory. They never use your saved WhatsBlood archive. The app and the verified kit are in `build/`. Screens, probe reports and measurements are in `artifacts/`.

- [Measurements and limitations](VERIFICATION.md)
- [Window design and behavior](DESKTOP.md) and [interaction probes](../desktop/PROBES.md)
- [CLI reference](../cli/README.md) and [socket protocol](CONTRACT.md)
- [Engine](../engine/README.md), [fixtures](../fixtures/README.md) and [app packaging](../packaging/README.md)

A future live WhatsApp client would be a separate decision. A replacement client cannot guarantee that a personal account will avoid restrictions. See [WhatsApp's linked-device guidance](https://faq.whatsapp.com/1217634902127718/). This build has no connectivity to test that risk.
