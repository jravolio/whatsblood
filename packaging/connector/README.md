# Source of wblood-wacli

This is the source of `wblood-wacli`, the WhatsApp helper in WhatsBlood. It is [openclaw/wacli](https://github.com/openclaw/wacli) 0.31.0 with three changes. You can rebuild the helper from this folder.

## The source is in a hidden folder

Most of the source is in `.tools/`. Use `ls -A` in a terminal to see it, or press Command-Shift-Period in Finder.

| Path | Contents |
| --- | --- |
| `.tools/connector/gopath/pkg/mod/cache/download/` | An unmodified source ZIP of wacli and of every module linked into the helper, at the exact version used. Beside them are the checksum records that Go needs. |
| `.tools/connector/gopath/pkg/mod/cache/download/github.com/openclaw/wacli/@v/v0.31.0.zip` | wacli itself, tag v0.31.0, commit `4172f544a0fc2e9308c18b1bf44a4c82eb370be8` |
| `packaging/connector/` | Our changes, their tests and the script that writes the notices and this archive |
| `scripts/` | The build |

Go is not included. Its runtime and standard library are compiled into the helper. `scripts/connector-go` downloads the official Go 1.27.5 toolchain from go.dev, with the library's source, and checks its SHA-256. The project's source archive, beside the [WhatsBlood downloads](https://github.com/jravolio/whatsblood/releases), includes Go's source too.

## Our changes

All three were made in December 2026. The first two are in `packaging/connector/private_arguments.go` and the third is in `packaging/connector/in_use.go`.

1. The helper reads its arguments from stdin instead of the command line. For this, `scripts/connector-build` also replaces one call in wacli's `cmd/wacli/main.go`.
2. The helper refuses a store that a newer wacli has written to or whose version it cannot read.
3. The helper can still read a database with an empty `-wal` file left beside it. For this, `scripts/connector-build` also replaces one condition in wacli's `internal/sqliteutil/files.go`.

### The empty `-wal` file

SQLite deletes a database's `-wal` and `-shm` files when its last user closes it. If a read-only command opens the database at that moment, SQLite can leave an empty `-wal` behind. Unchanged, wacli then can't read that database until another program opens it for writing. Change 2 would refuse that too.

The helper reads such a database without SQLite's locks, as wacli does when neither file exists. All of these must be true:

- The `-wal` is a regular file of exactly 0 bytes.
- There is no `-shm` and no `-journal`.
- No other process holds a lock on the database.

Otherwise it reads with locks as before, or refuses. It never writes or deletes these files itself. The next command that opens the database for writing removes them.

Two cases remain:

- A read-only command that runs at the very moment another program opens or closes the database can still fail once. `doctor` can then report an unreadable session as not signed in. The next command works.
- On a Mac, SQLite uses other kinds of locks on SMB, AFP and WebDAV shares. The helper can't see those, so keep the store on a local disk.

## Rebuild

You need an Apple silicon Mac or Linux on x86_64. Mac builds are for macOS 15 or later.

- On a Mac, install Apple's Command Line Tools with `xcode-select --install`.
- On Linux, install a C compiler such as GCC, Python 3.9 or later at `/usr/bin/python3`, `curl`, `unzip` and `shasum`, which comes with Perl.

From this folder, run:

```sh
./scripts/connector-build
```

The first run downloads Go. The results are `wblood-wacli`, `connector-NOTICES.txt` and `connector-source.tar.gz` in `build/`.

The build stops if a module's ZIP was altered. To change the helper, edit our Go files, or add a step to `connector-build` after its own changes to wacli. It checks the hash of each wacli file that it changes.

### Without internet

Only the Go toolchain is missing from this archive. Install it in one of these ways, then run the same build offline:

- While you still have a connection, run `./scripts/connector-go version`.
- Copy the whole `.tools/connector/go-1.27.5-darwin-arm64` or `.tools/connector/go-1.27.5-linux-amd64` folder from another copy of this folder where the script installed it. Include its hidden `.archive-sha256` file.

### Use your build in the app

You can replace the helper in your own copy of the Mac app. WhatsBlood doesn't check who built it. Quit WhatsBlood, then run this from the folder where you built the helper:

```sh
app="$HOME/Desktop/WhatsBlood-mine.app"
ditto /Applications/WhatsBlood.app "$app"
cp build/wblood-wacli "$app/Contents/Helpers/"
cp build/connector-NOTICES.txt build/connector-source.tar.gz "$app/Contents/Resources/Notices/"
codesign --force --sign - --options runtime --identifier local.whatsblood.offline.wacli "$app/Contents/Helpers/wblood-wacli"
codesign --force --sign - --options runtime --preserve-metadata=identifier,entitlements "$app"
codesign --verify --strict --deep "$app"
```

`--sign -` makes an ad hoc signature, the kind WhatsBlood's own downloads have. It needs no Apple account or key from us. Sign the helper first and the app last, because the app's signature covers the helper.

macOS may block your copy at first or ask for microphone access again. See [Apple's guidance](https://support.apple.com/en-us/102445). Your copy opens the same chats and WhatsApp connection as the original, so run one at a time.

## Test

```sh
./scripts/connector-build test
/usr/bin/python3 -B packaging/connector/test_connector.py
```

The second command tests the helper in `build/` with made-up chats. Neither signs in to WhatsApp.

## Licenses

The compiled `wblood-wacli` is distributed under the terms of the GNU General Public License, version 3, because it includes `go.mau.fi/libsignal`, which is under that license.

Each component keeps its own license. For example, wacli is under the MIT License, and `go.mau.fi/whatsmeow` and `go.mau.fi/util` are under the Mozilla Public License 2.0. `connector-NOTICES.txt` has the notices of every component, with the full text of the GPL under `go.mau.fi/libsignal`. The originals are in the module ZIPs.

`LICENSE` is WhatsBlood's own MIT License. It covers our files here, and the GPL terms of the compiled helper don't change it.

Go's license and patent grant come first in `connector-NOTICES.txt`. They cover Go's runtime and standard library, which are compiled into both the helper and `wblood-connector`, WhatsBlood's MIT worker. After them come the notices that Go keeps in its source files.

### Your rights

You can run, study, change and pass on the helper under the GPL. Every copy of the Mac app has this source and the notices in `Contents/Resources/Notices/`, so you don't need to ask us for them. The helper comes without a warranty, as sections 15 to 17 of the GPL explain.

If you pass on a changed helper, the GPL asks you to include its source and to say that you changed it and when. Add your changes to the list in `packaging/connector/materials.py`, which writes the notices. If you add a file, name it in `SOURCES` there too, or the archive will leave it out.
