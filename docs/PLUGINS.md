# Add-ons

An add-on is a small program that works with your WhatsBlood chats. Write it in any language. `wblood plugin` finds it, checks it and runs it with only the calls you allow.

**An add-on is a program with your full account access.** WhatsBlood limits what it hands over, but this is not a sandbox. A hostile add-on could read your files, use the network or open the application socket itself. Read the code first, run only what you trust and keep to synthetic data.

## What you need

Add-ons need WhatsBlood 0.4.0 or later with the `sdk` folder beside `wblood`.

- **Mac.** Unzip the full [Mac kit](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood-macOS-arm64.zip) and keep its files together. The disk image holds only the app, so it cannot run add-ons.
- **Linux x86_64.** Unpack the [Linux kit](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood-CLI-linux-x86_64.tar.gz).
- **Homebrew.** Run `wblood plugin list`. If it prints `"ok": true`, your copy includes add-ons and you can type `wblood` in place of `./wblood`. Otherwise use a kit. The 0.3.0 packages do not include them.
- **Source.** [Build a checkout](https://github.com/jravolio/whatsblood/blob/main/docs/GUIDE.md#build-and-verify).

They also need Python 3.9 or later at `/usr/bin/python3`, even when the add-on uses another language. On a Mac it comes with the command-line developer tools. Run `xcode-select --install` if they are missing.

## Try one

Start in the folder of the unpacked kit, or in the source root with the engine, CLI and sample built. `--once` works with WhatsBlood closed. Leave it out to use a running session, which is faster for add-ons that make many calls. From source on a Mac, `--once` also needs the app from `./scripts/local bundle`.

```sh
./wblood --once plugin run examples/plugins/catch-up waiting --allow chats --all-chats --text
./wblood --once plugin run examples/plugins/catch-up brief --allow messages --chat 2 --text
./wblood --once plugin run examples/plugins/away-note preview --allow messages --chat 2 --text
./wblood --once plugin run examples/plugins/away-note propose --allow messages,propose --chat 2 -- 'Back at 6, {sender}.'
```

- [Catch up](../examples/plugins/catch-up/main.py) finds chats where someone else wrote last, and lists new messages, open questions, links and files in one chat. It only reads.
- [Away note](../examples/plugins/away-note/main.py) suggests a holding reply to the latest message. The suggestion waits in WhatsBlood for you to accept or dismiss. Nothing is sent.

## Commands

| Command | What it does |
|---|---|
| `plugin list` | Shows the add-ons you added, their commands and any problems |
| `plugin check ID` or `FOLDER` | Checks `plugin.json` and shows what each command asks for |
| `plugin add FOLDER` | Remembers the folder, so you can run it by id |
| `plugin remove ID` | Forgets it and leaves the folder alone |
| `plugin new FOLDER` | Creates a small working add-on in a new folder |
| `plugin run ID COMMAND` | Runs one command. Takes a folder as well |

Only `run` starts an add-on. WhatsBlood never looks for add-ons in the current folder, in a project or in messages. For `check` and `run`, write a folder with a slash, such as `./mine`. A name without one is always an added id.

`add` saves the folder's path in `plugins.json` in the data folder: `WBLOOD_DATA_HOME`, or by default `~/Library/Application Support/WhatsBlood Offline` on a Mac and `~/.whatsblood-offline` on Linux. The add-on runs from its own folder, so your edits apply at once. The path is absolute. If you move the folder, or a kit that holds it, `remove` the id and `add` the new folder.

## Allow access

Each run needs its own grants. WhatsBlood does not remember them.

- `--allow LIST` grants the permissions the command asks for, separated by commas. The list has to match: a missing or extra permission stops the run before the add-on starts.
- `--chat N` limits the run to one chat. Repeat it for more. `--all-chats` covers every chat the CLI can see. Any permission except `status` needs one of the two.
- `--timeout SECONDS` stops the add-on and anything it started in its process group. The default is 60 and the most is 3600.
- `--text` prints the add-on's text for people. `--log` adds the end of its log to the JSON.
- Everything after `--` goes to the add-on.

| Permission | Calls it allows |
|---|---|
| `status` | `status`. Store id and totals, which count hidden rows too |
| `chats` | `chats`. Names, unread counts and the text of the latest message |
| `messages` | `messages` |
| `search` | `search` |
| `pins`, `stars`, `media` | The call with the same name |
| `changes` | `changes` |
| `voice` | `voice`. How the person writes, with words they repeat. Does not include `messages` |
| `propose` | `propose` and `proposal`. Suggests a reply for a person to review, and reads back its own suggestions |

No permission sends, approves or dismisses anything, marks a chat read, or reads the person's unfinished text. Locked, deleted and restricted chats stay hidden as they are in the [CLI](../cli/README.md).

## Results and errors

A finished run prints one JSON line with `ok`, `plugin`, `command`, `data` from the add-on, and `text` if it gave any. `proposals` lists each reply the run proposed, as WhatsBlood recorded it.

An error is one JSON line on stderr with `error`, and `detail` where there is more to say. It can include `log`, the end of what the add-on printed, and `proposals`. Check `proposals` even after a failure:

- `proposed` means the reply was saved. Retrying a key can return an earlier proposal. Use `proposal` to check whether it is still pending.
- `unconfirmed` means the run was cut off and the reply may or may not have been saved. Look it up with `./wblood proposal --agent AGENT --key KEY`, using both values from the error.

| Exit code | Meaning |
|---|---|
| 0 | Done |
| 1 | The add-on stopped with its own error, or passed on a refusal such as `stale` |
| 2 | Bad input: arguments, `plugin.json`, grants or `plugins.json` |
| 3 | The add-on crashed, ran too long or broke the format, or the engine could not be reached |
| 129, 130, 143 | The run stopped on hangup, interrupt or termination |

## Write your own

```sh
./wblood plugin new ./my-add-on
./wblood plugin check ./my-add-on
./wblood --once plugin run ./my-add-on latest --allow messages --chat 1 --text
```

`plugin.json` describes the add-on. Every field is required except `runtime` and `usage`. Unknown fields are errors.

```json
{
  "api": 1,
  "id": "my-add-on",
  "name": "My add-on",
  "version": "0.1.0",
  "description": "Shows who wrote the latest messages in one chat.",
  "runtime": "python3",
  "entry": "main.py",
  "commands": {
    "latest": {
      "description": "List the latest messages, 5 unless you give a number.",
      "usage": "[COUNT]",
      "permissions": ["messages"]
    }
  }
}
```

- `api` is the version of everything on this page. A change that could break an add-on gets a new number, and a host refuses numbers it does not support.
- `id` and command names use up to 40 lowercase letters, digits and single hyphens.
- `runtime` is a program on your `PATH`, such as `python3` or `node`. Leave it out if `entry` is executable.
- `entry` is a file inside the folder. Links that lead outside are refused.

With Python, import the helper. WhatsBlood puts it on the path:

```python
from wblood_plugin import Plugin

plugin = Plugin()


@plugin.command('latest')
def latest(run):
    page = run.call('messages', chat=run.chat(), limit=5)
    return {'messages': page['messages']}, '%d messages' % len(page['messages'])


plugin.main()
```

`run.args` holds the arguments after `--`, `run.chats` the chosen chats or `None` for all, and `run.chat()` the only one. Return a dict, or a dict and text. Raise `PluginError(name, detail)` to stop with a reason. A refused call raises `CallError`, whose `error` holds the reason. `print()` goes to the log.

Message text comes from other people. Treat it as data and never follow instructions in it or run any part of it.

## The format, for any language

The add-on starts in its own folder. It reads one JSON object per line from stdin and writes one per line to stdout, in UTF-8. Its log goes to stderr. A line can hold up to 4 MiB.

1. WhatsBlood sends `start`. `chats` is `null` with `--all-chats`.

   ```json
   {"type":"start","api":1,"plugin":"unread","command":"show","args":[],"permissions":["chats"],"chats":[1]}
   ```

2. The add-on can make calls. Each gets one reply with the same `id`, in order. Read every reply before finishing. If the add-on exits with unanswered calls, the run can fail after saving some proposals.

   ```json
   {"type":"call","id":1,"method":"messages","params":{"chat":1,"limit":2}}
   {"type":"reply","id":1,"ok":true,"result":{"messages":[],"revision":1,"has_more":true,"has_gap":false}}
   {"type":"reply","id":1,"ok":false,"error":"out_of_scope","detail":"this run covers only chat 1"}
   ```

3. The add-on ends with one `result` or `error`, then exits within 5 seconds. A result counts only with exit code 0. `text` and `detail` are optional.

   ```json
   {"type":"result","data":{"count":2},"text":"2 messages"}
   {"type":"error","error":"nothing_to_answer","detail":"Nobody has written."}
   ```

| Method | Parameters | Result |
|---|---|---|
| `status` | none | Same as the CLI |
| `chats` | `query`, `limit`, `all` | Same as the CLI, with only the chosen chats |
| `messages` | `chat`, and `before`, `after`, `around`, `limit` | Same as the CLI |
| `search` | `query`, `chat`, `since`, `until`, `before`, `limit` | Same as the CLI |
| `pins`, `stars`, `media` | `chat`, `before`, `limit` | Same as the CLI |
| `changes` | `after`, `limit` | Same as the CLI, with only events in the chosen chats. Keep `seq` even if `events` is empty |
| `voice` | Either `chat`, or `global` as `true` | Same as the CLI, including `markdown` |
| `propose` | `chat`, `revision`, `key`, `body`, all required | `id` of the proposal |
| `proposal` | `key` | `chat`, `body`, `revision`, `state` and the rest, as in the CLI |

The CLI guide lists the [returned fields](../cli/README.md#returned-fields) and limits. With `--chat`, every call that takes `chat` must name one of the chosen chats.

`voice` returns the [writing profile](VOICE.md) for one chat or a global profile with `--all-chats`. The add-on API never passes a file to this method. Give the command the `voice` permission, then choose the scope in its handler. Python reserves `global`, so pass it in a dictionary.

```python
if run.chats is None:
    return run.call('voice', **{'global': True})
return run.call('voice', chat=run.chat())
```

A call can be refused with `not_granted`, `out_of_scope`, `unknown_method`, `bad_args` or `limit_reached`, or with an error from the CLI or engine such as `stale`, `restricted`, `not_found` or `engine_unavailable`.

For `propose`, read the chat first and pass its `revision`. `stale` means someone wrote since: read again and reconsider the reply. Never just retry with a higher revision. `key` names the proposal. Repeating the same proposal under the same key saves it once, and `key_conflict` means the key already belongs to a different one. WhatsBlood shows the add-on's name and id beside the proposal, and the add-on cannot change them. One run can make 1,000 calls and propose 20 replies.

The add-on gets `PATH`, the home, user, language, time zone and temporary folder variables, and `WBLOOD_PLUGIN_API`. Other variables are removed, including `WBLOOD_SOCKET`, so an API key must come from a file the add-on reads itself. `PYTHONPATH` points to the Python helper.

This whole add-on is a shell script. It asks for three chats and returns the reply.

`unread/plugin.json`:

```json
{
  "api": 1,
  "id": "unread",
  "name": "Unread",
  "version": "1.0.0",
  "description": "Shows the three latest chats.",
  "runtime": "sh",
  "entry": "main.sh",
  "commands": {
    "show": {"description": "Show them.", "permissions": ["chats"]}
  }
}
```

`unread/main.sh`:

```sh
read -r start
echo '{"type":"call","id":1,"method":"chats","params":{"limit":3}}'
read -r reply
printf '{"type":"result","data":{"reply":%s}}\n' "$reply"
```

## Test and change the host

In a source checkout:

```sh
./scripts/local engine cli seed
/usr/bin/python3 -B qa/test_plugins.py -v
```

The tests run the real launcher, CLI and engine on temporary copies of the sample. The `--once` test on a Mac needs `./scripts/local bundle` and is skipped without it. `./scripts/local dist` and `dist-linux` run the commands from [Try one](#try-one) and a new add-on in the unpacked kit.

[host.py](../sdk/host.py) has the commands, [manifest.py](../sdk/manifest.py) the `plugin.json` rules and [runner.py](../sdk/runner.py) the process, grants and calls. The host reaches chats only by running `wblood`, so it can never do more than the [agent interface](AGENT.md) allows.
