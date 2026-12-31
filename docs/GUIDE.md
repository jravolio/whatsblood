# Using WhatsBlood

WhatsBlood is a local chat app and agent CLI built in Blood. One conversation list sits beside the open chat. Your profile floats at the foot of the list. An agent's proposed reply appears above your own draft and leaves the keyboard with you.

Every download includes an offline sample archive with 100,000 synthetic messages in 64 chats. From version 0.5.0, the Mac app can also [connect to WhatsApp](#connect-whatsapp-on-mac), which could get your account banned. The command line, drafts, search and agent proposals described below all use the sample archive.

See the [test report](VERIFICATION.md) for platform checks and known limits. See [feature coverage](PARITY.md) for the differences from WhatsApp for Mac.

## Try it on Mac

WhatsBlood runs on Apple silicon with macOS 15 or later. Pick one installation method.

- **App only.** Open the [disk image](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood.dmg), drag WhatsBlood to Applications, eject the disk and open WhatsBlood from Applications.
- **App and agent commands.** Run `brew install --cask jravolio/tap/whatsblood`. This installs the app in Applications and puts `wblood` and `wblood-headless` on your PATH. Quit and move aside any existing copy of WhatsBlood.app first. The tap is updated separately, so check its version with `brew info --cask jravolio/tap/whatsblood`.
- **Portable kit.** Unzip the [Mac kit](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood-macOS-arm64.zip). Open WhatsBlood.app and keep `wblood` beside it.

**To stay offline, choose Explore sample chats on the welcome screen.** WhatsBlood contacts WhatsApp only after you choose **Connect WhatsApp** and then pick an option on the next page.

If you connected an account, [unlink it](#disconnect-unlink-or-erase) before you go back to a version older than 0.5.0. Older versions can’t unlink it, and the saved messages stay on your Mac until you erase them.

The app is signed ad hoc for local testing and has no Apple notarization. Gatekeeper may block downloaded copies. See [Apple’s guidance](https://support.apple.com/en-us/102445) or [build locally](#build-and-verify). The sample archive works without signing in.

On macOS 26 or later, open [System Settings → Appearance → Icon & widget style](https://support.apple.com/guide/mac-help/change-appearance-settings-mchlp1225/26/mac/26). Choose **Dark** and then **Auto** to follow the system appearance. On macOS 15, Finder shows the light icon and the running Dock icon follows the WhatsBlood window theme.

To run `wblood` from any directory, open a terminal in the checkout or unpacked kit and run `export PATH="$PATH:$PWD"`. The launcher finds the app relative to its own location. Moving just the launcher or symlinking it into a different directory breaks that lookup.

**Updating from 0.3.0 or earlier?** Copy out any edits or drafts you want to keep. Quit the app and stop any headless session. Versions 0.4.0 and later start with a fresh sample archive in a [new data folder](#what-stays-on-disk). The previous archive stays on disk. WhatsBlood won’t import its messages, drafts or pending suggestions. Use the `wblood` executable from the same kit as the app and start a new checkpoint file for `wblood watch`.

### First launch

From version 0.4.1, the Mac app opens on a welcome screen. The tour and the sample chats work offline and never ask for a phone number, a QR code or a WhatsApp account.

1. Pick a landscape with the colored circles at the bottom. From left to right they are **Lagoon** (the default), **Dunes**, **Summit**, **Orbit** and **Blood**.
2. Use the buttons at the top right to switch between English and Portuguese or between light and dark.
3. Choose **Take a tour** for three things to try, or **Explore sample chats** to go straight to the inbox. The tour ends with the same **Explore sample chats** button.

After you open the sample chats, later launches go straight to the inbox. To see the welcome screen again, choose **You · Sample › Set up WhatsApp** or **Settings › Account › Set up WhatsApp**. In 0.4.1 both are called **Welcome tour**. Your sample messages and drafts stay as they are. On these later visits, **Back to chats** replaces **Explore sample chats**. You can also press **Escape** on the welcome screen to return to the inbox. On the tour, **Escape** goes back to the welcome screen first.

The landscape moves slowly while the window is active. It stays still when **Reduce motion** is on in the Mac’s Accessibility settings.

Updating from 0.4.0 or later keeps your current archive, with its edits and drafts. The welcome screen appears until you open the sample chats once. If you already did that in 0.4.1, the app still opens on them.

From version 0.5.0, this screen also has **Connect WhatsApp**. Read [the risks](#connect-whatsapp-on-mac) before you choose it. After you connect an account, the app [opens on the welcome screen again](#disconnect-unlink-or-erase).

## Connect WhatsApp on Mac

This needs WhatsBlood 0.5.0 or later on an Apple silicon Mac. Version 0.4.1 and the Linux kit have only the sample chats.

**WhatsApp could restrict or ban your account.** WhatsBlood is unofficial, and connecting it violates WhatsApp’s terms. This applies to both ways to connect. Read [WhatsApp’s notice about unofficial apps](https://faq.whatsapp.com/1217634902127718/) first.

WhatsBlood connects through a pinned copy of [wacli](https://github.com/openclaw/wacli/tree/v0.31.0), an independent client that is not affiliated with WhatsApp or Meta. The checks for this feature use synthetic accounts. Nobody has paired a real phone or confirmed a delivery with it.

**Your messages and the keys to your linked device are saved on this Mac without encryption.** Disappearing messages can stay there after they are gone from your phone. See [what stays on disk](#what-stays-on-disk).

If you accept these risks, open WhatsBlood and choose **Connect WhatsApp** or press Return. If the app opens on the sample chats, choose **You · Sample › Set up WhatsApp** first. The next page, **Link this Mac**, repeats the risks. Nothing connects until you choose an option there.

### Link with a QR code

WhatsBlood keeps this account in its own private folder.

1. Pick **iPhone** or **Android** to see the matching steps, then choose **Link with a QR code**.
2. Open WhatsApp on your phone. Tap **Settings** on iPhone or the three dots on Android. Choose **Linked Devices**, then **Link a Device**.
3. Point your phone at the code in the WhatsBlood window. The code renews itself. WhatsBlood keeps it in memory and never saves it.
4. Wait on that page until your chats open. More messages can arrive after that. You can send once WhatsBlood is online.

### Choose a wacli folder

Choose **Choose a wacli folder**, pick the exact folder that holds `session.db` and `wacli.db`, then select **Open and sync**. On a Mac, wacli uses `~/.wacli` unless you gave it another folder. The panel shows hidden folders, and WhatsBlood doesn’t search for one. The folder has to meet all of these rules. If it doesn’t, WhatsBlood leaves it unchanged.

- It is already linked, and wacli 0.30.2 or later has updated its database. A folder from a wacli newer than 0.31.0 works only if that version kept the same database format.
- You own it. Other users can’t open the folder or change its databases.
- The folder itself isn’t a symlink. Its full path has at most 92 bytes and no `?`, `#` or control characters.

If `wacli sync --follow` is already running there, WhatsBlood uses it. Otherwise WhatsBlood starts a sync, which **writes new messages, contacts and groups to that folder and can upgrade its database**. It never logs that account out or deletes the folder.

If your own sync stops while WhatsBlood is using it, WhatsBlood goes offline and **doesn’t start another one**. Your saved chats stay readable. Start your sync again, or choose **Reconnect** to let WhatsBlood run one. A suspended sync still holds the folder, so resume it or quit it first.

### Read your chats

- The list holds up to 10,000 chats, pinned ones first and then the most recent, and says so when there are more. Archived chats are left out. Filter it by **All**, **Unread** or **Groups**. ⌘K or ⌘F searches the names in the list. It doesn’t search messages.
- The line under a chat’s name comes from the newest 600 messages across all your chats. A quieter chat can have no preview there. Its saved messages still open.
- A chat opens on its newest messages, at the first unread one on that page. **Show earlier messages** goes back through what is already saved on this Mac, up to 200 messages at a time and fewer when they are long. The arrows move to older or newer pages. **Latest**, ⌘J or Escape returns to the newest messages.
- WhatsBlood never asks your phone for more history. WhatsApp decides how much a linked device receives, so earlier messages may only be on your phone.
- Reading the newest messages clears a chat’s unread badge in this window only. WhatsBlood sends no read receipts, and the chat stays unread on your phone. It doesn’t save what you have read, so the badge can come back.
- When the connection drops, saved chats stay readable. If it doesn’t come back, choose **… › Reconnect** above the list.

### Send a message

**Messages from this window go to real people.** You can send text and quote a message.

- To quote, use the **Reply** arrow beside a message. You can also select a message and press Return while your reply is empty. The quoted message has to be on the page you are viewing. If it isn’t, go back to it or choose **Remove quote**. Some messages can’t be quoted, such as calls, locations and contacts.
- **Sent** means that WhatsApp accepted the message. It doesn’t mean the message was delivered or read.
- If a message was refused, your text stays and you can choose **Send again**.
- If WhatsBlood can’t tell whether a message went out, it asks you to check your phone. Then choose **It was sent** or **It wasn’t sent**. It never tries again by itself.
- Groups you have left, broadcast lists and your own number are read-only.
- You can post in a group only after a sync has confirmed that you are in it. Until then it is read-only. WhatsBlood’s own sync checks your groups each time it starts. If you run your own, start it with `--refresh-groups`. If you leave a group while connected, WhatsBlood may only notice after the next check. It also can’t tell when only admins can post, so WhatsApp can refuse a message there.

**Drafts for linked chats exist only while the app is open.** They survive a dropped connection and **Reconnect**. You lose them, and any note about an unconfirmed message, when you disconnect, unlink or quit, or when your phone or WhatsApp removes this Mac. **Disconnect…** and **Unlink this Mac…** warn you first. So does quitting or closing the window while there is a draft, or a message that is still being sent or was never confirmed. **Cancel** takes you back to your text. **All three can stop a message that is still being sent**, and any waiting behind it won’t go out. One that was never confirmed may already have gone out. Check your phone before you send any of them again. A crash or **Force Quit** gives no warning.

### What it leaves out

- Attachments appear as a type with a caption or file name. You can’t download, play or send them.
- There are no calls, notifications, reactions or edits. A call appears as a line in the chat. Deleted messages and reactions are left out.
- Disappearing message timers aren’t applied. Expired messages can stay in the saved copy, and replies you send may never disappear.
- View-once messages are left out only when wacli marks them. It doesn’t mark all of them, so their text or caption can appear.
- Linked chats work in the first window only. The agent CLI, add-ons and sample archive can’t see them.

### When something goes wrong

| WhatsBlood says | What to do |
| --- | --- |
| **That folder won’t work** | Check the [folder rules](#choose-a-wacli-folder), then **Choose another folder**. |
| **That session is in use** | Close the other program that has it open, then **Try again**. |
| **The code expired** | Open WhatsApp on your phone, then **Get a new code**. |
| **WhatsApp asked for a passkey** | WhatsBlood can’t complete that check yet, and a new code won’t change it. Leave your phone’s security settings as they are. Choose **See linking options** or keep exploring the sample chats. |
| **Linked devices are unavailable** | WhatsApp reports that they aren’t enabled on your phone. A new code won’t help until they are. Choose **See linking options** to go back. |
| **Can’t reach WhatsApp** or **Couldn’t connect** | Check your internet connection, then **Try again**. |
| **Couldn’t reopen your account** | Choose **See linking options** and link again with a QR code. |
| **This Mac was unlinked** | Your phone or WhatsApp removed this device. Choose **See linking options** to link again. |
| **Update WhatsBlood** | WhatsApp no longer accepts this version. Install the [latest release](https://github.com/jravolio/whatsblood/releases/latest), then link again. If you already have it, wait for a newer one. With a source build, update your checkout and rebuild. |
| **Linking stopped working** | Quit and reopen WhatsBlood. If your chats are still on screen, copy any drafts first. If it happens on every launch, open the app from Finder. Some [custom launches](../packaging/README.md#which-launches-can-connect) can’t connect. |
| **Settings couldn’t be saved** | Your last change on these screens, or the switch away from the sample chats, wasn’t kept. If the next launch opens on the sample chats, choose **You · Sample › Set up WhatsApp**. |
| **Linking isn’t available** | Part of the app is missing or didn’t start. Choose **Try again**. If that doesn’t help, reinstall the app or rebuild your source build. |
| **Use the main window** | Go back to the first window and link from there. |

### Disconnect, unlink or erase

**Disconnect…** and **Unlink this Mac…** are in the **…** menu above the chat list.

| Action | Linked device | Files on this Mac |
| --- | --- | --- |
| Quit | Stays linked. On the next launch, choose **Connect WhatsApp**, then **Reopen last account**. | Stay |
| **Disconnect…** | Stays linked until you remove it on your phone | Stay. WhatsBlood forgets which account to reopen. |
| **Unlink this Mac…**, only for an account linked in WhatsBlood | Removed from **Linked Devices**. You need a new code to return. | Stay, including saved messages |
| Erase, which you do yourself | Stays linked unless you unlink first | You delete them |

WhatsBlood never reconnects by itself at launch. Once an account has opened, the next launch starts on the welcome screen, even if the app used to open on the sample chats. A link that fails or that you cancel doesn’t change where the app opens. Disconnecting or quitting leaves a sync you started yourself running. If unlinking fails, try again or remove the device under **Linked Devices** on your phone.

To erase accounts linked in WhatsBlood, unlink, quit the app and delete `~/Library/Application Support/WhatsBlood Live` in Finder. This removes every account stored there. If you deleted the folder first, remove the device on your phone. For your own wacli folder, WhatsBlood can only disconnect. Use [wacli’s logout command](https://github.com/openclaw/wacli/blob/v0.31.0/docs/auth.md) or your phone to unlink it.

### Go back to the sample chats

Disconnect or quit first, then choose **Explore sample chats** on the welcome screen. It reads **Back to chats** if you have opened them before. From then on the app opens on the sample inbox, until you connect an account again. To return to setup, choose **You · Sample › Set up WhatsApp** or **Settings › Account › Set up WhatsApp**.

WhatsBlood never copies WhatsApp conversations into the sample archive. Only use fictional data there.

## Try the sample CLI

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

The last command stays in the foreground. When it prints `ready`, agents can run `./wblood search`, `./wblood messages` or `./wblood watch` from other terminals. Control-C ends the session. For occasional reads, use `--once` on its own. The Linux sample includes the searchable voice transcript but no audio. The Mac build also bundles the synthetic recording, [fixtures/voice.wav](../fixtures/voice.wav).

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

Agent queries cannot mark chats read, select a conversation, read unfinished human text or send replies through the CLI. This is an interface for trusted local agents. An unrestricted process under your macOS login can access your files and the private application socket. Keep real chat data out of the sample archive.

A [WhatsApp connection](#connect-whatsapp-on-mac) keeps its files elsewhere. An account linked in WhatsBlood goes in its own folder under `~/Library/Application Support/WhatsBlood Live/`, next to `last-account.json`, which names the account to reopen. A wacli folder you chose stays where it is. Both hold real messages and the keys to your linked device, **without encryption**. Other users can’t open them, but any program running under your login can read them and could use the account.

Changing `WBLOOD_DATA_HOME` doesn’t move linked accounts. An app started with that setting, or with a custom `HOME`, has no WhatsApp connection. The sample inbox still opens. See [which launches can connect](../packaging/README.md#which-launches-can-connect).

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

The build also downloads Go 1.27.5 and the source of wacli 0.31.0, checks both against pinned hashes and compiles the [WhatsApp helper](../packaging/README.md#whatsapp-helper). Everything stays in `.tools/connector/`. Building doesn’t contact WhatsApp. The app is signed ad hoc on your Mac.

For the helper’s licenses and source, right-click the built app, choose **Show Package Contents** and open `Contents/Resources/Notices`. `connector-NOTICES.txt` has the license of every component. `connector-source.tar.gz` has the source with rebuild instructions. Read the [redistribution review](../packaging/README.md#redistribution-review) before you give a build to anyone.

To run the Mac checks and produce both the disk image and portable kit, quit the app first.

```sh
BLOOD_NO_VERDICT_CACHE=1 ./scripts/local test
./scripts/local bench
./scripts/local matrix
./scripts/local gallery scenes
./scripts/local dmg dist
```

`scripts/local` uses the Mac's local workload scheduler when installed and falls back to Make. The tests use isolated copies of the archive under a temporary directory. They never use your saved WhatsBlood archive. The full test also links, reads and replies in the real window while it stays hidden, using the real helper and invented accounts. Once the dependencies are downloaded, it needs no account or outside network. [Run only those checks](VERIFICATION.md#whatsapp-connection) with `./scripts/local link-window`. The app and the verified kit are in `build/`. Screens, probe reports and measurements are in `artifacts/`.

- [Measurements and limitations](VERIFICATION.md)
- [Window design and behavior](DESKTOP.md) and [interaction probes](../desktop/PROBES.md)
- [CLI reference](../cli/README.md) and [socket protocol](CONTRACT.md)
- [Engine](../engine/README.md), [fixtures](../fixtures/README.md) and [app packaging](../packaging/README.md)
