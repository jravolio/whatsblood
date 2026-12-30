# How the window and CLI share an inbox

WhatsBlood uses one local SQLite archive. The Mac app and the command line each talk to the same engine over a different Unix socket. Neither reads another application's windows, files or notifications.

| Component | Role | Start reading |
| --- | --- | --- |
| Native Mac app | Renders the inbox, edits replies and reviews proposals | [Desktop guide](docs/DESKTOP.md) · [Main loop](desktop/stage.blood) |
| `wblood` | Reads the agent interface and prints JSON | [Commands](cli/args.blood) · [Watch checkpoints](cli/watch.blood) |
| `wblood-engine` | Checks the listener role and serializes writes to the archive | [Listeners](engine/server.blood) · [Dispatch](engine/dispatch.blood) · [Store](engine/store.blood) |
| Sample data | Creates the same 100,000 messages from synthetic conversations | [Generator](fixtures/README.md) |

## A reply from search to review

1. The agent runs `wblood search "bottom bell"`. The [launcher](wblood) connects to the agent socket. The [search code](engine/search.blood) filters the full-text results by conversation access and deletion state.
2. The agent reads the messages around a hit. A chat ID disambiguates people with the same name. A message ID identifies the exact hit. The returned revision describes the conversation the agent read.
3. The agent submits a draft with that revision, its own name and a retry key. A stale revision means the agent must read the chat again. The same key and request can recover a proposal after a lost response.
4. The desktop picks up the change and displays the proposal separately from the owner's editor. Inserting text, accepting the proposal or dismissing it is a desktop action. A local send writes to the sample archive.

The [protocol](docs/CONTRACT.md) documents the permitted operations and error responses. The [live coexistence test](qa/coexist.py) checks that three agents can work while the user writes and scrolls.

## Process lifetime

A plain command needs a running engine. A one-shot command reuses a compatible session or starts one without a window and closes it when done. Concurrent cold starts serialize. For several agents or a long-running watch, use the Mac app or one explicit `scripts/headless` session.

The [Mac launcher](packaging/README.md) and [Linux launcher](scripts/linux_session.py) keep separate archives. Nothing synchronizes between computers. Each watcher tracks its own archive identity and sequence. A crash before saving the checkpoint can replay an event, so consumers should deduplicate on both values.

## First launch

From version 0.4.1, the Mac app draws a welcome screen in Blood before the sample inbox. The [setup code](desktop/setup.blood) has no web view, account sign-in or network request. The window requests no chats until someone opens the inbox. The landscape, language and theme are window preferences, stored outside the message database. The archive and both socket interfaces are the same as in 0.4.0. The CLI and headless sessions skip this screen.

## Personalization

- [Writing profiles](docs/VOICE.md) use the engine's read-only `voice` request. It samples visible outgoing text in one snapshot, with a cap per chat. The CLI merges the selected sections of an explicit `--from` file locally. Its contents stay out of the engine and the archive.
- [Add-ons](docs/PLUGINS.md) run as local processes. The host checks a command's grants and chat selection, then calls `wblood` for each permitted operation. A proposal still waits for the owner's review. The grants apply to the API. Add-on code runs with the owner's operating system privileges.
- [Custom looks](docs/CUSTOMIZATION.md) are data. Each Mac window reads `theme.json` from the settings folder, validates both appearances, and updates the layout on save. An invalid edit leaves the current layout in place. The file stays outside the database.

## Trust boundary

The agent listener has no send, approval or editor access. These restrictions apply to that interface. The owner of the operating system account can access the other socket and the unencrypted files. Use only trusted processes and synthetic data.

See [data locations and deletion](docs/GUIDE.md#what-stays-on-disk).
