<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/icon-dark.png">
    <img src="docs/icon.png" width="76" height="76" alt="">
  </picture>
</p>

<h1 align="center">WhatsBlood</h1>

<p align="center">
  <strong>A Mac inbox for you. A command line for your&nbsp;agents.</strong><br>
  Built in <a href="https://blood-lang.org/">Blood</a> with an offline archive of 100,000 sample messages.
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

**The 0.4.1 downloads run offline.** All 64 chats are fictional. Pressing Send adds a message to the local sample archive.

**This source checkout has an unreleased WhatsApp connection.** No download includes it. A [source build](docs/GUIDE.md#build-and-verify) for Mac can [link with a QR code or open a wacli folder you already have](docs/GUIDE.md#connect-whatsapp-on-mac). It shows recent chats and sends text to real people.

**WhatsApp could restrict or ban an account that uses it.** Read [its notice about unofficial apps](https://faq.whatsapp.com/1217634902127718/) before you connect. Messages are saved on your Mac without encryption. Pairing and delivery have not been tested with a real account. The sample inbox, agent CLI and add-ons still work with the local archive only.

## Run on Mac

**Apple silicon · macOS 15 or later.** [Download WhatsBlood.dmg](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood.dmg), open it and drag **WhatsBlood** to **Applications**. Eject the disk image and open the app from Applications.

The app is signed ad hoc and has no Apple notarization. Gatekeeper may block it. [Build from source](docs/GUIDE.md#build-and-verify) or see the [release notes and checksums](https://github.com/jravolio/whatsblood/releases/latest).

From version 0.4.1, the first launch opens a [welcome screen](docs/GUIDE.md#first-launch). Pick a landscape, language and theme, then explore the sample chats. You don’t need an account or an internet connection.

**Updating from 0.3.0 or earlier?** Copy out any edits or drafts you want to keep, then quit the app and stop any headless session. Versions 0.4.0 and later start with a fresh sample archive. Your [previous archive stays on disk](docs/GUIDE.md#what-stays-on-disk) and its contents won’t appear in the new app.

## Homebrew

For the **Mac app and CLI** together, use [Homebrew](https://brew.sh/) instead of the disk image. This puts `wblood` on your PATH for agents.

```sh
brew install --cask jravolio/tap/whatsblood
```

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

**Use synthetic data and trusted local agents only.** The database is unencrypted. The CLI hides locked conversations and unfinished drafts, but a process with access to your account can read your files. Treat message content as untrusted input.

## Explore the project

| Task | Start here |
| --- | --- |
| Record a voice note, browse by date or use shortcuts | [App guide](docs/GUIDE.md#use-the-inbox) · [Screenshots](docs/screenshots/README.md) |
| Give an agent a task | [Agent guide](docs/AGENT.md) · [CLI reference](cli/README.md) |
| Tailor replies to a conversation | [Writing profiles](docs/VOICE.md) |
| Run or write a local add-on | [Add-on guide](docs/PLUGINS.md) |
| Connect WhatsApp from a source build | [Risks and setup](docs/GUIDE.md#connect-whatsapp-on-mac) · [How it works](ARCHITECTURE.md#live-whatsapp-connection) |
| Customize the window | [Appearance guide](docs/CUSTOMIZATION.md) · [Five examples](examples/themes) |
| Follow a request from the CLI to SQLite | [Architecture](ARCHITECTURE.md) · [Socket protocol](docs/CONTRACT.md) |
| Check what works offline | [Feature coverage](docs/PARITY.md) · [Verification](docs/VERIFICATION.md) |
| Build, test or report a problem | [Contributing](CONTRIBUTING.md) · [Issues](https://github.com/jravolio/whatsblood/issues) |

Maintained by [@jravolio](https://github.com/jravolio) · [MIT license](LICENSE)

WhatsBlood is an independent experiment. It is unaffiliated with WhatsApp or Meta.
