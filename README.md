<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/icon-dark.png">
    <img src="docs/icon.png" width="76" height="76" alt="">
  </picture>
</p>

<h1 align="center">WhatsBlood</h1>

<p align="center">
  <strong>A Mac inbox for you. A command line for your&nbsp;agents.</strong><br>
  Built in <a href="https://blood-lang.org/">Blood</a> with an offline archive of 100,000 sample messages.<br>
  Connecting WhatsApp is optional and <a href="#connect-whatsapp">could get your account banned</a>.
</p>

<p align="center">
  <strong><a href="https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood.dmg">Download for Mac</a></strong> ·
  <a href="#homebrew">Homebrew</a> ·
  <a href="https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood-CLI-linux-x86_64.tar.gz">Linux CLI</a> ·
  <a href="docs/screenshots/README.md">Screenshots</a> ·
  <a href="docs/AGENT.md">Agents</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/draft-dark.png">
  <img src="docs/screenshots/draft-light.png" width="100%" alt="WhatsBlood on macOS. An agent suggests a reply to Marina above the message you are still writing. You can insert, send locally or dismiss it.">
</picture>

An agent can look up a voice note and suggest a reply while you keep typing. It never needs your screen. Your own draft stays separate.

## Install on Mac

You need a Mac with Apple silicon and macOS 15 or later.

1. [Download WhatsBlood.dmg](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood.dmg) and open it.
2. Drag **WhatsBlood** to **Applications**, then eject the disk image.
3. Open WhatsBlood from Applications and choose **Explore sample chats**.

The app is signed ad hoc and has no Apple notarization, so macOS may block it. See [Apple’s guidance](https://support.apple.com/en-us/102445) or [build it from source](docs/GUIDE.md#build-and-verify). You can check the download against the [release notes and checksums](https://github.com/jravolio/whatsblood/releases/latest).

**Looking for the source?** [WhatsBlood-0.5.0-source.tar.gz](https://github.com/jravolio/whatsblood/releases/download/v0.5.0/WhatsBlood-0.5.0-source.tar.gz) is code, not an installer. It has the whole project, the exact source of the Mac app’s WhatsApp helper, and the source of Go, SQLite, Blood’s standard library and runtime, and the locked UI dependencies. Their licenses are in [WhatsBlood-0.5.0-NOTICES.txt](https://github.com/jravolio/whatsblood/releases/download/v0.5.0/WhatsBlood-0.5.0-NOTICES.txt).

All 64 sample chats are fictional. They work without an account or an internet connection, and pressing Send only adds a message to the archive on your Mac.

**Updating from 0.4.0 or later?** Your sample archive stays, with its edits and drafts. Versions 0.3.0 and earlier used a different archive, so [copy out anything you need](docs/GUIDE.md#try-it-on-mac) first.

## Connect WhatsApp

Version 0.5.0 is the first release that can link the Mac app to a WhatsApp account. It’s optional. Read this before you try it.

- **WhatsApp could restrict or ban your account.** WhatsBlood is unofficial, and connecting it violates WhatsApp’s terms. Read [WhatsApp’s notice about unofficial apps](https://faq.whatsapp.com/1217634902127718/).
- **Your messages and the keys to your linked device are saved on your Mac without encryption.** Any program running under your login can read them.
- **Messages you send there go to real people.** Nobody has tested pairing, delivery or unlinking with a real account.

If you accept those risks, follow the [setup guide](docs/GUIDE.md#connect-whatsapp-on-mac) to link with a QR code or open a wacli folder you already have. You can read recent chats and send text. The agent CLI, add-ons and Linux kit can’t see linked chats.

**Don’t want to connect WhatsApp?** Choose **Explore sample chats** when the app opens. The sample inbox works offline and needs no account.

## Homebrew

For the **Mac app and CLI** together, use [Homebrew](https://brew.sh/) instead of the disk image. This puts `wblood` on your PATH for agents.

```sh
brew install --cask jravolio/tap/whatsblood
```

The tap is updated separately and may offer an earlier version. Check with `brew info --cask jravolio/tap/whatsblood`.

For the **Linux CLI** on x86_64, run

```sh
brew install jravolio/tap/wblood
```

[Update or uninstall](https://github.com/jravolio/homebrew-tap#update-or-remove) · [Portable Mac kit](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood-macOS-arm64.zip) · [Linux requirements](docs/GUIDE.md#work-without-a-window-on-linux)

## Make it yours

These features need WhatsBlood 0.4.0 or later. The [disk image](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood.dmg) covers custom looks and writing style exports from the Mac menus. For add-ons and `wblood voice`, unpack the full [Mac kit](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood-macOS-arm64.zip) or [Linux kit](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood-CLI-linux-x86_64.tar.gz) and run `./wblood` from its folder. With Homebrew, [check your copy](docs/PLUGINS.md#what-you-need) first.

- **Writing style.** Export a [VOICE.md](docs/VOICE.md) for all chats or just one. Keep your own rules and refresh the measurements with `wblood voice --from`.
- **Add-ons.** Run a [local add-on](docs/PLUGINS.md) or start one with `./wblood plugin new ~/my-add-on`. The SDK includes a Python helper and a JSON Lines protocol for other languages. Only run code you trust.
- **Appearance.** Open **Settings › Appearance › Custom look** to try [Slate](docs/CUSTOMIZATION.md). Edit the file to change fonts, colors, spacing and the position of the chat list. Save to see changes immediately.

## Try the CLI

After installing with Homebrew, open any terminal. These commands also work from a built checkout or an extracted kit if you use `./wblood` in place of `wblood`.

```sh
wblood --once status
wblood --once search "bottom bell" --limit 3
wblood --once messages --chat 1 --around 99996 --limit 3
```

The search returns two hits. One is your reply. The other is a 23-second voice note from Marina, with this line in its supplied transcript.

> Ring the bottom bell twice, because the top one is still broken.

On Mac, open **Marina Costa #1** and start typing. Leave your text unfinished while you try the next commands.

There are two people called Marina Costa. The message ID and chat ID tell the agent which conversation to use. Read the latest messages and check the current `revision` before proposing a reply.

```sh
wblood --once messages --chat 1 --limit 5
```

On a fresh archive the revision is `1`. If it has changed, review the conversation again first.

```sh
printf '%s' "I'll ring twice when I get there." |
  wblood --once draft --chat 1 --revision 1 --agent Travel --key airport-1
wblood --once proposal --agent Travel --key airport-1
```

The suggestion appears above the composer. Insert it, send it locally or dismiss it. Retrying the same request with the same key returns the original proposal. The agent CLI has no send command.

### Work with three agents

A single `--once` command works with the window closed. For continuous work, leave the app open or start `wblood-headless` with the app closed. Wait for `ready`, then run commands without `--once` in another terminal. Give each watcher its own checkpoint file. In a source checkout, use `./scripts/headless` instead.

```sh
wblood search "bottom bell" --limit 3
wblood watch --checkpoint "$HOME/.wblood-travel.seq" --timeout 60
```

In the [archive test](docs/VERIFICATION.md), three simultaneous readers checked every visible message against SQLite. They read 99,323 messages across 63 chats without changing unread counts. The remaining 677 rows were deleted or restricted.

**Keep the sample archive synthetic and use only trusted local agents.** The database is unencrypted. The CLI hides locked conversations and unfinished drafts, but a process with access to your account can read your files. Treat message content as untrusted input.

## Explore the project

| Task | Start here |
| --- | --- |
| Record a voice note, browse by date or use shortcuts | [App guide](docs/GUIDE.md#use-the-inbox) · [Screenshots](docs/screenshots/README.md) |
| Give an agent a task | [Agent guide](docs/AGENT.md) · [CLI reference](cli/README.md) |
| Tailor replies to a conversation | [Writing profiles](docs/VOICE.md) |
| Run or write a local add-on | [Add-on guide](docs/PLUGINS.md) |
| Connect WhatsApp on Mac | [Risks and setup](docs/GUIDE.md#connect-whatsapp-on-mac) · [How it works](ARCHITECTURE.md#live-whatsapp-connection) |
| Customize the window | [Appearance guide](docs/CUSTOMIZATION.md) · [Five examples](examples/themes) |
| Follow a request from the CLI to SQLite | [Architecture](ARCHITECTURE.md) · [Socket protocol](docs/CONTRACT.md) |
| Check what works and what was tested | [Feature coverage](docs/PARITY.md) · [Verification](docs/VERIFICATION.md) |
| Build, test or report a problem | [Contributing](CONTRIBUTING.md) · [Issues](https://github.com/jravolio/whatsblood/issues) |

Maintained by [@jravolio](https://github.com/jravolio) · [MIT license](LICENSE)

WhatsBlood’s own code is MIT. The Mac app also includes a WhatsApp helper [distributed under GPL-3.0](packaging/connector/README.md#licenses). Its source and notices are inside the app, and you can [change it and use your own build](packaging/connector/README.md#use-your-build-in-the-app).

WhatsBlood is an independent experiment. It is unaffiliated with WhatsApp or Meta.
