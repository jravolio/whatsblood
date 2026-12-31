# WhatsBlood CLI on Linux x86_64

This local build runs without a screen. It has 100,000 invented messages. It has no WhatsApp account or network transport. The WhatsApp connection in version 0.5.0 is only in the Mac app. No personal data belongs here.

Use a trusted Linux account. The launchers need /usr/bin/python3 with SQLite, Linux process descriptors, /proc and glibc. The engine includes its own SQLite with full-text search. This copy was tested on Ubuntu 24.04 x86_64. There is no installation step or service at login.

**Updating from 0.3.0 or earlier?** Save any edits you need and stop the previous headless session. Version 0.4.0 starts with a fresh sample in `~/.whatsblood-offline` and leaves the previous archive untouched. Use the new `wblood` and `scripts/headless` together. Update scripts that set the data folder or socket to use `WBLOOD_DATA_HOME` and `WBLOOD_SOCKET`.

## One request

Run inside this folder.

```sh
sha256sum -c SHA256SUMS
./wblood --once status
./wblood --once search 'bottom bell' --limit 3
./wblood --once messages --chat 1 --around 99996 --limit 3
```

The launcher creates a private, persistent sample under ~/.whatsblood-offline on the first request. It reuses a running session or closes its temporary engine after the command completes. The sample is independent of every Mac archive.

## Concurrent agents

Run ./scripts/headless in one terminal and leave it open. After it reports ready, use ./wblood without --once in other terminals under the same login. Each client can search the archive and save suggestions. Only the owner interface can approve a proposal. No window or computer control is involved. A watch needs a running session. Control-C ends that session.

For an isolated test choose a fresh private folder and export both WBLOOD_DATA_HOME and WBLOOD_SOCKET to every participant. Keep the socket path under 96 bytes. The archive is unencrypted. There is no Linux network sandbox. Messages, drafts and watch checkpoints on disk can be read by processes with access to this login.

## Writing profiles

`./wblood --once voice --global --markdown` prints writing patterns across the sample. Use `--chat 1` in place of `--global` for one conversation. To include your own rules, add `--from VOICE.md`. Redirect to a new file to keep the original safe. See the [writing profile guide](docs/VOICE.md).

## Add-ons

Small local programs can read chats and suggest replies through `wblood`. Two examples and a template are included.

```sh
./wblood --once plugin run examples/plugins/catch-up waiting --allow chats --all-chats --text
./wblood plugin new ~/my-add-on
```

An add-on runs with the full access of your account, so read its code first. Keep your own add-ons outside this folder. See the [add-on guide](docs/PLUGINS.md).

## More

See [instructions for agents](docs/AGENT.md) and the [CLI reference](cli/README.md). Build instructions in the reference apply to a source checkout. The two executables here were compiled in release mode with Blood 0.0.25. Notices are in the Notices folder.
