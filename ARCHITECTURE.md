# How the window and CLI share an inbox

The sample inbox uses one local SQLite archive. The Mac app and the command line each talk to the same engine over a different Unix socket. Neither reads another application's windows, files or notifications. A [live WhatsApp connection](#live-whatsapp-connection) takes a separate path.

| Component | Role | Start reading |
| --- | --- | --- |
| Native Mac app | Renders the inbox, edits replies and reviews proposals | [Desktop guide](docs/DESKTOP.md) · [Main loop](desktop/stage.blood) |
| `wblood` | Reads the agent interface and prints JSON | [Commands](cli/args.blood) · [Watch checkpoints](cli/watch.blood) |
| `wblood-engine` | Checks the listener role and serializes writes to the archive | [Listeners](engine/server.blood) · [Dispatch](engine/dispatch.blood) · [Store](engine/store.blood) |
| Sample data | Creates the same 100,000 messages from synthetic conversations | [Generator](fixtures/README.md) |

## Live WhatsApp connection

Version 0.5.0 adds this path to the Mac app. The Linux kit doesn't have it. Live chats never enter the engine, the sample archive or the agent protocol.

| Component | Role | Start reading |
| --- | --- | --- |
| Launcher | Starts the worker before it blocks IP networking for itself, the window, the engine and the CLI | [connector.c](packaging/src/connector.c) |
| Window | Offers the connection choices and shows live chats, drawn in Blood like the sample inbox. It talks to the worker over a private socket pair with no path on disk. | [Setup](desktop/setup.blood) · [Linked inbox](desktop/live.blood) · [Socket](desktop/connector_io.c) |
| `wblood-connector` | Checks the chosen account folder, runs the helper and turns its output into chats, messages and send results | [Protocol and stores](connector/README.md) |
| `wblood-wacli` | Speaks to WhatsApp. It is a pinned build of wacli 0.31.0 with three changes. Arguments arrive on stdin and stay out of process lists. A database upgraded by a newer wacli, or whose version can't be read, is refused. A database can still be read after SQLite leaves an empty `-wal` file beside it. | [Changes](packaging/connector/README.md#our-changes) · [Build script](scripts/connector-build) |

Only the first window of an ordinary launch gets a worker. Extra windows, `--attach`, `--headless`, `--once`, snapshots, probes and launches with their own data folder, socket or `HOME` get none. Closing that window stops the worker and every helper it started. The [packaging guide](packaging/README.md#which-launches-can-connect) has the exact rule.

Nothing connects until the person asks. An account linked in WhatsBlood gets its own private folder. An existing wacli folder has to be picked by hand. If the person's own `wacli sync --follow` is running there, the worker uses it. If that sync stops, the worker goes offline and waits. It starts its own sync only after an explicit **Reconnect**.

Each send has one outcome. The worker never retries, and it reports `uncertain` when a message may have gone out. Pairing codes, unsent replies, unconfirmed sends and what was read here stay in the window's memory. They are gone after a disconnect, an unlink or a quit. The chats themselves are in wacli's SQLite files, unencrypted.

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

From version 0.4.1, the Mac app draws a welcome screen in Blood before the sample inbox. The [setup code](desktop/setup.blood) uses no web view. The window requests no sample chats until someone opens that inbox. The landscape, language and theme are window preferences, stored outside the message database. The archive and both sample socket interfaces are the same as in 0.4.0. The CLI and headless sessions skip this screen.

In 0.4.1 the screen has no account sign-in or network request. From version 0.5.0 it also leads to the [live connection](#live-whatsapp-connection).

## Personalization

- [Writing profiles](docs/VOICE.md) use the engine's read-only `voice` request. It samples visible outgoing text in one snapshot, with a cap per chat. The CLI merges the selected sections of an explicit `--from` file locally. Its contents stay out of the engine and the archive.
- [Add-ons](docs/PLUGINS.md) run as local processes. The host checks a command's grants and chat selection, then calls `wblood` for each permitted operation. A proposal still waits for the owner's review. The grants apply to the API. Add-on code runs with the owner's operating system privileges.
- [Custom looks](docs/CUSTOMIZATION.md) are data. Each Mac window reads `theme.json` from the settings folder, validates both appearances, and updates the layout on save. An invalid edit leaves the current layout in place. The file stays outside the database.

## Trust boundary

The agent listener has no send, approval or editor access. These restrictions apply to that interface. The owner of the operating system account can access the other socket and the unencrypted files, including the account keys and messages of a live connection. Use only trusted processes, and only synthetic data in the sample archive.

See [data locations and deletion](docs/GUIDE.md#what-stays-on-disk).
