<p align="center">
  <picture>
    <source media="(prefers-color-scheme: dark)" srcset="docs/icon-dark.png">
    <img src="docs/icon.png" width="76" height="76" alt="">
  </picture>
</p>

<h1 align="center">WhatsBlood</h1>

<p align="center">
  <strong>A Mac inbox for you. A command line for your&nbsp;agents.</strong><br>
  Built in <a href="https://blood-lang.org/">Blood</a> with 100,000 sample messages. Runs offline.
</p>

<p align="center">
  <a href="#run-on-mac">Mac setup</a> ·
  <a href="#try-the-cli">Try the CLI</a> ·
  <a href="docs/screenshots/README.md">Screenshots</a> ·
  <a href="docs/AGENT.md">Agents</a>
</p>

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="docs/screenshots/draft-dark.png">
  <img src="docs/screenshots/draft-light.png" width="100%" alt="WhatsBlood on macOS. An agent suggests a reply to Marina above the message you are still writing. You can insert, send locally or dismiss it.">
</picture>

An agent can look up a voice note and suggest a reply while you keep typing. It never needs your screen. Your own draft stays separate.

**Offline preview.** All 64 chats are fictional. WhatsBlood has no WhatsApp sign-in, history import, sync, calls or network delivery. Pressing Send adds a message to the local sample archive.

## Run on Mac

Use an Apple silicon Mac with macOS 15 or later, Xcode Command Line Tools and Python 3. The first build downloads Blood 0.0.25 and the SQLite 3.55.0 source into the checkout and verifies both downloads.

```sh
git clone https://github.com/jravolio/whatsblood.git
cd whatsblood
./scripts/local bundle
open build/WhatsBlood.app
```

Open **Marina Costa #1** and start writing. Leave the text unfinished for the example below. The app is signed locally for testing and has no Apple notarization.

## Try the CLI

Run these commands from the same checkout. On Linux x86_64, [install the build dependencies](docs/GUIDE.md#work-without-a-window-on-linux) and run `./scripts/local engine cli seed` first.

```sh
./wblood --once status
./wblood --once search "bottom bell" --limit 3
./wblood --once messages --chat 1 --around 99996 --limit 3
```

The search returns two hits. One is your reply. The other is a 23-second voice note from Marina, with this line in its supplied transcript.

> Ring the bottom bell twice, because the top one is still broken.

There are two people called Marina Costa. The message ID and chat ID tell the agent which conversation to use. Read the latest messages and check the current `revision` before proposing a reply.

```sh
./wblood --once messages --chat 1 --limit 5
```

On a fresh archive the revision is `1`. If it has changed, review the conversation again first.

```sh
printf '%s' "I'll ring twice when I get there." |
  ./wblood --once draft --chat 1 --revision 1 --agent Travel --key airport-1
./wblood --once proposal --agent Travel --key airport-1
```

The suggestion appears above the composer. Insert it, send it locally or dismiss it. Retrying the same request with the same key returns the original proposal. The agent CLI has no send command.

### Work with three agents

A single `--once` command works with the window closed. For continuous work, keep the app open or run `./scripts/headless` until it prints `ready`. From other terminals, run the commands without `--once`. Give each watcher its own checkpoint file. If the checkout is on your `PATH`, use `wblood search` from any directory.

```sh
./wblood search "bottom bell" --limit 3
./wblood watch --checkpoint "$HOME/.wblood-travel.seq" --timeout 60
```

In the [archive test](docs/VERIFICATION.md), three simultaneous readers checked every visible message against SQLite. They read 99,360 messages across 63 chats without changing unread counts. The remaining 640 rows were deleted or restricted.

**Use synthetic data and trusted local agents only.** The database is unencrypted. The CLI hides locked conversations and unfinished drafts, but a process with access to your account can read your files. Treat message content as untrusted input.

## Explore the project

| Task | Start here |
| --- | --- |
| Record a voice note, browse by date or use shortcuts | [App guide](docs/GUIDE.md#use-the-inbox) · [Screenshots](docs/screenshots/README.md) |
| Give an agent a task | [Agent guide](docs/AGENT.md) · [CLI reference](cli/README.md) |
| Follow a request from the CLI to SQLite | [Architecture](ARCHITECTURE.md) · [Socket protocol](docs/CONTRACT.md) |
| Check what works offline | [Feature coverage](docs/PARITY.md) · [Verification](docs/VERIFICATION.md) |
| Build, test or report a problem | [Contributing](CONTRIBUTING.md) · [Issues](https://github.com/jravolio/whatsblood/issues) |

Maintained by [@jravolio](https://github.com/jravolio) · [MIT license](LICENSE)

WhatsBlood is an independent experiment. It is unaffiliated with WhatsApp or Meta.
