# Packaging

Builds `build/WhatsBlood.app`, an ad hoc signed app that needs nothing but macOS 15 or later on Apple silicon.

From version 0.5.0, the Mac app also contains the [WhatsApp helper](#whatsapp-helper).

## Build

From the WhatsBlood root, with `WhatsBloodUI`, `wblood-engine`, `wblood`, `wblood-connector`, `wblood-wacli`, `connector-NOTICES.txt`, `connector-source.tar.gz`, `seed.sqlite` and `voice.wav` in `build/`:

```sh
./packaging/bundle.sh
```

`./scripts/local bundle` builds those inputs first. The script stops, and leaves the previous app alone, when:

- an input is missing, is a symlink, needs a library outside macOS or needs a newer macOS than `Info.plist` says
- the seed has open journal files, fails SQLite's check, lacks exactly 100,000 messages, holds events or drafts, or was ever opened by an engine (it has tables that the fixtures do not create)
- `voice.wav` isn't the recording pinned in [seed.py](../fixtures/seed.py), so one left by an earlier build can't ship
- the WhatsBlood license or a Blood notice is missing, the helper's notices are missing or empty, its source archive is missing or damaged, or signing fails
- WhatsBlood is running from `build/WhatsBlood.app`, or something else has that name

## WhatsApp helper

`./scripts/local connector` builds two programs. `bundle` runs it for you.

- `wblood-connector` is [our worker](../connector/README.md), started by the launcher.
- `wblood-wacli` is [wacli 0.31.0](https://github.com/openclaw/wacli/tree/v0.31.0) with [three changes](connector/README.md#our-changes). It reads its arguments from stdin, so message text never shows in a process list. It refuses a database that a newer wacli has upgraded, or whose version it can't read. It can still read a database after SQLite leaves an empty `-wal` file beside it.

[connector-go](../scripts/connector-go) downloads Go 1.27.5 and checks its hash. [connector-build](../scripts/connector-build) fetches the wacli module, checks its sum and hash, and verifies its dependencies. Go, the modules and the build cache stay in `.tools/connector/`, which reached 2.5 GB on our Linux machine. Later builds reuse them. Your own Go settings are ignored.

The same build writes `connector-NOTICES.txt`, with the licenses of Go and every linked module, and `connector-source.tar.gz`, with the helper's source, its modules, our three changes, the build scripts and [rebuild instructions](connector/README.md). The bundle carries both in `Contents/Resources/Notices/`.

`dmg` and `dist` run [connector_bundle.py](../qa/connector_bundle.py) before they package the app, and the full Mac test includes it. It starts copies of both programs from the finished app with no network and an empty home, and checks that they leave no files behind. Run it alone with `./scripts/local connector-bundle`.

### Redistribution review

**The technical review of the 0.5.0 helper is complete, so it no longer holds back the app, the disk image or the Mac kit.** Publishing them is still a separate decision. The Linux CLI kit doesn't contain the helper.

The helper links `go.mau.fi/libsignal` under GPL-3.0 and [whatsmeow](https://github.com/tulir/whatsmeow) under MPL-2.0, while WhatsBlood is MIT. The compiled helper is distributed under the [GPL's terms](connector/README.md#licenses), and our own files stay MIT.

Two independent reviews found that:

- all 28 linked modules, wacli and 27 others, match their pinned versions and have their source and notices in the bundle
- the MPL files are unmodified, and none is declared incompatible with the GPL
- the license files of the packages that Go bundles match Go's own
- the full GPLv3 text, our three dated changes and the build scripts are included
- on Mac and Linux, an offline rebuild from the bundled source and the pinned Go 1.27.5 gave the same helper, byte for byte
- the helper is a separate program. `wblood-connector` runs it and they exchange JSON. It isn't linked with the app's own code.

This was a technical check, not legal advice or approval by a lawyer. It covers the 0.5.0 helper only. It says nothing about WhatsApp's terms.

Before you publish another package with the helper, check these again:

- If wacli, a module, Go or a build script changed, review the pins, source and license of every linked module. Look for changed MPL files and for licenses that don't fit the GPL.
- If Go changed, look for new notices in its source files. [materials.py](connector/materials.py) stops when one it knows is gone, but it can't find new ones.
- If our changes to wacli changed, update the list and dates in `materials.py` and the [helper's README](connector/README.md#our-changes).
- Rebuild offline from the packaged source on each platform and compare the helpers.
- Confirm that the app, disk image, kit and source archive all hold the same `connector-source.tar.gz` and `connector-NOTICES.txt`.

### Source archive

Two more files belong beside the 0.5.0 downloads:

- [WhatsBlood-0.5.0-source.tar.gz](https://github.com/jravolio/whatsblood/releases/download/v0.5.0/WhatsBlood-0.5.0-source.tar.gz) has the full project source and the exact `connector-source.tar.gz` from the Mac app, with all its modules and notices. It also has the source of Go 1.27.5, SQLite, Blood's standard library and runtime, and the locked UI dependencies. It is source code, not an installer.
- [WhatsBlood-0.5.0-NOTICES.txt](https://github.com/jravolio/whatsblood/releases/download/v0.5.0/WhatsBlood-0.5.0-NOTICES.txt) has the licenses and notices.

Publish both together with the downloads, so nobody has to ask for the source. To run a changed helper, [rebuild it](connector/README.md#rebuild) and [put it in your own copy of the app](connector/README.md#use-your-build-in-the-app).

## Disk image

<picture>
  <source media="(prefers-color-scheme: dark)" srcset="../docs/screenshots/installer-dark.png">
  <img src="../docs/screenshots/installer-light.png" width="600" alt="Drag WhatsBlood from the left to the Applications folder on the right.">
</picture>

AppKit previews with the [light icon](../docs/screenshots/installer-light.png) and [dark icon](../docs/screenshots/installer-dark.png). The Finder background is the same in both appearances.

Run `./scripts/local dmg` on Apple silicon to create `build/WhatsBlood.dmg` and `build/WhatsBlood.dmg.sha256`. The first run uses pip to install [three hash-pinned build tools](dmg/requirements.txt) under `.tools/dmg/`. They stay out of the app and disk image.

The [packager](../qa/dmg.py) uses dmgbuild to set the Finder window size and icon positions without opening Finder. The [background renderer](dmg/background.m) draws the Soft focus gradient, white cursor trail and drag instruction at 1× and 2×. Finder supplies the two interactive items and their labels. Keep the window and artwork dimensions in sync when changing the layout.

Before packaging, the renderer reopens both PNGs and checks their dimensions, the background opacity at the corner and the white cursor nearest Applications. The build mounts the image read-only and checks the background, volume icon, Finder settings, app and Applications shortcut. It copies the app to a new folder, ejects the disk, verifies the copy’s signature and checks the sample through the bundled launcher before replacing the previous download.

The [Verify workflow](../.github/workflows/verify.yml) builds and checks the disk image too. It saves the image as a download only when someone runs the workflow by hand with `upload_dmg` checked and the repository variable `WHATSBLOOD_UPLOAD_DMG` is `true`, because anyone can download a public repository's artifacts. Pull requests and pushes never save it. Neither setting changes the build or the checks. The [completed review](#redistribution-review) doesn't turn uploads on. Leave the variable unset unless you have decided to publish that build.

The disk image installs the app by drag and drop. To install the app and command-line tools together, use the [Homebrew tap](https://github.com/jravolio/homebrew-tap). The tap uses the portable Mac and Linux kits below, checks their SHA-256 digests and tests the installed commands outside the checkout.

## Portable kit

Run `./scripts/local dist` to build `build/WhatsBlood-macOS-arm64.zip` and its SHA-256 file. The kit contains a signed app, the `wblood` command, a short agent guide and the add-on SDK with its examples. Keep them together after extraction. The packer unzips to a different directory, checks the signature and contents, runs the CLI and add-ons, captures both appearances and checks that the fresh archive did not change.

## Linux CLI kit

On Linux x86_64, `./scripts/local dist-linux` builds the release command. [The packer](linux.sh) creates a fresh archive in its own staging directory so the package cannot pick up an existing user database. It includes only the commands, launchers, notices, reference material, synthetic database and checksums. It exercises the launcher tests in an extracted copy, then verifies file hashes again before placing the kit under `build/`.

```sh
(cd build && sha256sum -c WhatsBlood-CLI-linux-x86_64.tar.gz.sha256)
```

Both kits copy the SDK, examples and guides named in [kit-files.txt](kit-files.txt) and nothing else from those folders. Add a line there to ship another file. `qa/test_kit_files.py` fails if a tracked SDK or example file is missing from the list, or a guide links to a file the kits lack.

Use [the Linux instructions](../README-linux.md) with the extracted kit. Its archive, runtime and tests are independent of the Mac app.

## Run

`Contents/MacOS/WhatsBlood` is the entry point. Do not start `WhatsBloodUI` directly: that skips the offline sandbox and gives the window no WhatsApp connection.

| Command | Effect |
|---|---|
| `open build/WhatsBlood.app`, or `Contents/MacOS/WhatsBlood` | Starts the engine and opens the window. The engine stops when the last window closes. |
| `Contents/MacOS/WhatsBlood --headless` | Starts the engine with no window or dialogs. Prints `ready <socket>`. TERM, INT or HUP ends it, and it exits only after the engine has stopped. |
| `Contents/MacOS/WhatsBlood --attach` | Opens the window on an engine that is already running. Closing the window leaves the engine alone. |
| `Contents/MacOS/WhatsBlood --once COMMAND ...` | Runs one CLI command, whether or not WhatsBlood is open. Never opens a window. See below. |
| `Contents/Helpers/wblood` | The CLI. Set `WBLOOD_SOCKET` to the base socket path. |

`WBLOOD_SNAPSHOT`, `WBLOOD_PROBE`, `WBLOOD_VARIANT`, `WBLOOD_THEME` and any other variables reach the UI unchanged. `WBLOOD_VOICE` is always set to the bundled file. The bundle requires a separate `WBLOOD_DATA_HOME` and `WBLOOD_SOCKET` for screenshots and probes. Some scenes write sample messages, editor text or proposals. Use disposable folders as in [the harness](../qa/harness.py).

| Variable | Default |
|---|---|
| `WBLOOD_DATA_HOME` | `~/Library/Application Support/WhatsBlood Offline`. This is the data folder itself, not its parent. |
| `WBLOOD_SOCKET` | `/tmp/wblood-demo-<uid>/ipc`. Absolute, under 96 bytes. Its folder must be private to you. |

### One command

```sh
build/WhatsBlood.app/Contents/MacOS/WhatsBlood --once search 'café aurora' --limit 5
echo 'Friday works.' | build/WhatsBlood.app/Contents/MacOS/WhatsBlood --once draft --chat 1 --revision 7 --agent Research --key dinner-1
```

- If WhatsBlood is open or running headless on this archive and socket, the command uses that session and leaves it running.
- Otherwise it starts the engine for this command only. The engine stops just after the command ends, even if the command is killed.
- The process becomes the CLI, so stdin, stdout, stderr, signals and exit codes are the CLI's own. No command is ever run twice.
- Simultaneous commands with no session take turns, waiting up to 30 seconds. Opening the app during one waits up to 12 seconds for it to finish. Pipe finished text to `draft`: the archive stays in use while it waits for input.
- `watch` needs a running session and is refused without one.
- If WhatsBlood itself refuses, it writes one CLI-style JSON line to stderr: `busy` (75), `session_required` (69) or `launch_failed` (70). In all three cases the command did not run.

### Isolated runs

This opens no window:

```sh
t=$(mktemp -d /tmp/wblood-qa.XXXXXX)
export WBLOOD_DATA_HOME=$t/data WBLOOD_SOCKET=$t/ipc
build/WhatsBlood.app/Contents/MacOS/WhatsBlood --headless &
build/WhatsBlood.app/Contents/Helpers/wblood status    # after "ready" appears
kill %1; wait
```

In a windowed, snapshot, probe or `--once` run, the caller gets the program's own exit code as soon as it exits. The engine closes just after, unless another window opened from that one is still open. Wait for `<socket>.lock` to disappear before deleting the data folder. A new launch waits by itself.

| Exit code | Meaning |
|---|---|
| 0 to 3 | From the UI (`desktop/PROBES.md`), or from the CLI with `--once` (`cli/README.md`) |
| 64 | Wrong arguments |
| 69 | `--attach` found no lasting engine, or `--once watch` found no session |
| 70 | Could not start, or a headless engine failed. The reason is on stderr. |
| 75 | This archive or socket is already in use |

A launch from Finder shows the same reason in an alert. Alerts are off with `--headless`, `--once`, `WBLOOD_SNAPSHOT`, `WBLOOD_PROBE` or `WBLOOD_DATA_HOME`, and when a shell starts the app.

## How it works

1. On an ordinary launch, `WhatsBlood` (`src/launcher.c`) starts `wblood-connector` ([connector.c](src/connector.c)) with one end of a private socket pair. It does this first, because the next step would cut the worker off.
2. It blocks direct IP networking for itself and everything it starts from here on, checks the folders, takes two locks and copies the seed if there is no archive yet.
3. It starts `wblood-supervisor` (`src/supervisor.c`), which starts `wblood-engine` and waits until both sockets answer from that exact process.
4. `WhatsBlood` replaces itself with `WhatsBloodUI`, or with the CLI for `--once`. The pid and app identity stay the same, so macOS sees one app.
5. When that pid and every window opened from it have exited, for any reason, the supervisor stops `wblood-engine` (TERM, then KILL after 5 seconds) and removes the sockets.

The first `WhatsBloodUI` gets one end of a pipe as its stdin, and the supervisor holds the other end. `NSTask` passes stdin on, so each window opened from another one holds the pipe too. The kernel closes it when a window quits, crashes or is force quit. `wblood-engine` and the CLI never get it. In `desktop/`:

- Do not set `standardInput` on the task that opens a window. The engine could stop while that window is in use.
- Do set it to `NSFileHandle.fileHandleWithNullDevice` on any other task. Otherwise the engine runs until that task ends.

A window opened with `--attach`, and any window opened from it, is not counted.

If `wblood-engine` crashes, it is restarted up to three times a minute. After that the window stays open in its offline state, and a headless session exits with 70.

`wblood-engine` holds the same locks as the supervisor. If the supervisor is killed, the archive stays locked until `wblood-engine` is gone, so two engines never share it. The next launch stops such a leftover engine.

### Which launches can connect

`WhatsBlood` starts `wblood-connector` only when all of these are true:

- It was started without arguments.
- The only `WBLOOD_` variables are `WBLOOD_VARIANT`, `WBLOOD_THEME`, `WBLOOD_LANGUAGE` and `WBLOOD_SIZE`, or `WBLOOD_SOCKET` when it is empty or has its default path.
- `HOME` is unset or exactly the home folder macOS has for your account. An empty, custom or symlinked `HOME` doesn't count. The sample inbox still follows it.

Every other launch, and every extra window, gets no worker. If the worker can't start, the sample inbox still opens. The worker gets no settings from the launch except the home folder and `TMPDIR`.

The worker stops when the first window closes, even if other windows stay open. It gives a send in progress up to three seconds. The window is gone by then, so nobody sees the result. A `wacli sync` that you started yourself keeps running.

## Data

The data folder holds `whatsblood.sqlite`, `whatsblood.lock` and `whatsblood-engine.log`. Preferences, the profile picture and the private `clips/` directory appear there as needed. An existing `whatsblood.sqlite` is never replaced, even when it is damaged or the app is rebuilt with a new seed. To start over, quit WhatsBlood and move the folder away.

A WhatsApp connection keeps its accounts in `~/Library/Application Support/WhatsBlood Live`, or in the wacli folder the person picked. `WBLOOD_DATA_HOME` doesn't move either. Both are unencrypted. See [what each folder holds](../connector/README.md#stores) and [how to erase it](../docs/GUIDE.md#disconnect-unlink-or-erase). `wblood-connector` and the helpers it starts are the only parts of the app with network access.

The bundle includes a generated sheet of fictional contact portraits and a spoken voice sample. The app launcher and window have the audio input entitlement. The CLI, supervisor and engine do not. Recording requires an explicit action and macOS microphone permission.

WhatsBlood refuses symlinks, hard-linked archives and data folders other users can open or change. An initial copy uses an exclusive, randomly named temporary file. It leaves previous partial files alone. Only remove abandoned copies after checking their ownership and contents.

The launcher checks both socket names before clearing either. A live listener gets no WhatsBlood request from this check. A socket is stale only when a local connection is refused. Shutdown and restart compare the socket identities saved when the engine answered. If the engine crashed before answering, the supervisor uses the same checks as startup. Both endpoints must be absent or refuse connections. The supervisor checks the lock's identity before unlinking it. The portable [endpoint test](../qa/endpoints.c) uses actual listeners and deliberately swaps one endpoint.

## Limits

- Other programs running as you can reach the sockets and the archive. They can also read a connected WhatsApp account's messages and keys.
- WhatsBlood cannot start inside another macOS sandbox, such as one an agent tool applies, because it cannot add its own network rule there. If that sandbox allows the socket, `Contents/Helpers/wblood` still works while WhatsBlood is running.
- Ad hoc signing suits this Mac only. A downloaded copy would be blocked by Gatekeeper.
- The network rule uses `sandbox_init`, which Apple has deprecated. If a macOS release removes it, WhatsBlood refuses to start instead of running with network access.

## Tests

```sh
packaging/tests/run.sh
```

The tests build a throwaway app from the mock programs in `tests/` under `/tmp`. They open no window and do not use `build/`. One test waits out the 15 second startup limit.

## Icon

Jade has a white chat bubble with a drop cut out of it. In dark mode, a green outline surrounds a solid drop on charcoal.

| Light | Dark |
| --- | --- |
| ![White bubble on green](../docs/icon.png) | ![Green outline on charcoal](../docs/icon-dark.png) |

On macOS 26 and later, `CFBundleIconName` selects WhatsBlood from the compiled catalog in `Assets.car`. The system controls the icon style independently of the app window. On macOS 15, Finder uses `WhatsBlood.icns`. While the main window runs, the Dock switches to `WhatsBloodDark.icns` for the dark theme and restores the bundle icon for the light theme. Agent commands never set the Dock icon.

The repository includes the rendered files so a normal build needs only the Command Line Tools. To change the artwork, edit [the Core Graphics drawing](icon/draw_icon.c) or the [Icon Composer settings](icon/WhatsBlood.icon/icon.json). With full Xcode 26 or later selected, run `./packaging/icon/build.sh` from the repository root and rebuild the app. The script regenerates the catalog, both icon sets and the README images. It also updates the two transparent layers in `WhatsBlood.icon` for preview in Icon Composer.
