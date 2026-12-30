# Export how you write

`wblood voice` describes your writing from messages you sent, so an agent can draft something that sounds like you. Make one file for your habits everywhere and one for each chat where your tone differs.

## What you need

Use WhatsBlood 0.4.0 or later: the Mac app from the [disk image](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood.dmg), the full [Mac kit](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood-macOS-arm64.zip), the [Linux kit](https://github.com/jravolio/whatsblood/releases/latest/download/WhatsBlood-CLI-linux-x86_64.tar.gz) or a source build. Version 0.3.0 came out before this feature. Your copy has it if the chat menu shows **Export writing style** or `./wblood voice --help` lists `--from`.

| Copy | Export from the menus | `./wblood voice` and `--from` |
|---|---|---|
| Mac app on its own | Yes | No |
| Full Mac kit, with `wblood` beside the app | Yes | Yes |
| Linux kit | No | Yes |
| Source built on a Mac with `./scripts/local bundle` | Yes | Yes |
| Source built on Linux with `./scripts/local engine cli seed` | No | Yes |

Run the commands below from the folder that holds `wblood`. With Homebrew, run `wblood voice --help` first. If it lists `--from`, type `wblood` in place of `./wblood`. Otherwise use a kit.

## Export from the Mac app

Choose **Export writing style** in the chat menu to save `VOICE-chat-1.md` for chat 1. For a global profile, choose **Settings › Chats › Export writing style** and save `VOICE.md`. Both use the local sample and leave your draft alone. **Export chat** still saves a transcript.

[See both menus in light and dark](https://github.com/jravolio/whatsblood/tree/main/docs/screenshots#export-your-writing-style).

Save to a new name if you already have rules in a file. The Mac app creates a fresh profile. To refresh measurements while keeping your edits, use [`--from`](#keep-your-edits).

## Export from the command line

```sh
./wblood --once voice --global --markdown > VOICE.md
./wblood --once voice --chat 1 --markdown > VOICE-chat-1.md
```

Leave out `--once` when WhatsBlood is open. Leave out `--markdown` for JSON with the same findings and exact counts. `./wblood --once chats --query NAME` finds a chat's number.

Nothing is sent, saved or changed in WhatsBlood. The files are yours. WhatsBlood reads one only when you [pass it with `--from`](#keep-your-edits).

## Use the two together

Give an agent both files when it drafts for a chat that has its own. From strongest to weakest:

1. What you ask for in the moment
2. **My rules** in the chat's file
3. The measured part of the chat's file
4. **My rules** in the global file
5. The measured part of the global file

So a chat where you never use emoji stays that way even if you use them elsewhere. The global file fills in whatever the chat's file leaves out. When a chat's file says it rests on only a few messages, lean on the global one.

The numbers show habits, not quotas. An agent should not add a full stop to 40% of its sentences.

## Keep your edits

Everything is plain Markdown. Write under **My rules**: words you avoid, who gets formal grammar, how you sign off. Then pass the file back with `--from` to renew the measured part:

```sh
./wblood --once voice --chat 1 --from VOICE-chat-1.md --markdown > VOICE-chat-1.new.md
```

Only the part from `<!-- wblood:measured:start -->` to `<!-- wblood:measured:end -->` is replaced. Anything you change between those two lines is lost, so write outside them.

Always print to a new name. With `> VOICE-chat-1.md`, the shell empties your file before `wblood` can read it.

If you plan to pass the new file back to `--from`, leave room for the measurements. The 65,536-byte limit applies to the whole file you give it, including any previous measurements.

`wblood` reads only the file you name, never changes it and sends none of it to the engine. Without `--from`, it reads no file.

## Write one file yourself

You can also keep all your rules in one file, with a section for each chat that needs its own:

```md
Never say "kindly".

## Global

Sign off as J.

## Chat 1

Tease a little. No sign-off.

## Chat 2

Full sentences, formal grammar.
```

```sh
./wblood --once voice --global --from VOICE.md --markdown > VOICE-global.md
./wblood --once voice --chat 1 --from VOICE.md --markdown > VOICE-chat-1.md
```

- `--global` keeps what you wrote for everyone and leaves out every chat's section.
- `--chat 1` puts **Chat 1** under **My rules**, then what was measured there, then what you wrote for everyone under **Global**. No other chat's section is included.
- A section runs until the next `## Global` or `## Chat N`, whatever other headings it has. Text before the first one is for everyone, so a file with neither is too.
- `N` is the chat's number, never a name, since two chats can have the same one.

Use exactly `## Chat 2` for private rules about chat 2. Labels like `Chat 2:`, `**Chat 2**` and `## For chat 2` are ordinary text. If they appear before the first section, their contents go into every export.

An exported global file works here as well. Its measured part is not copied into a chat's file.

Keep your original. The printed files leave out other chats' sections, so they can't replace it.

Chat numbers mean something only in one archive. To tie a file to yours, add this line near the top, with the `store` that `./wblood --once status` prints. Any other archive is then refused with `store_changed`.

```md
<!-- wblood:store 0123456789abcdef0123456789abcdef -->
```

### When a file is refused

Nothing is printed except one line of JSON on stderr, which can give a line number but never your text.

- `wrong_chat`: the file was exported for one chat, and you asked for another or for `--global`.
- `bad_voice`: the file is missing, empty, over 65,536 bytes, not plain UTF-8 text or not a regular file. Or its scope is unclear:
  - a heading starts with the word "chat" but is not exactly `## Chat N`
  - `Global` is a heading of another level
  - a heading is in a list or quote, or its indentation makes it look like code. Put scope headings at the start of the line. To include a literal example, enclose it in a fenced code block with every fence at the start of the line
  - a pasted heading contains invisible formatting marks. Retype the heading and use ordinary LF or CRLF line breaks
  - a scope heading or code fence is inside an HTML comment or shares a line with it. Put each scope heading on a line of its own outside comments
  - a code block is not closed or its opening fence sits inside a list or quote. Put the opening and closing fences on lines of their own outside any list or quote
  - a `wblood` line was changed
  - the title of an export was changed
  - two exports are in one file

## What it measures

- Length, line breaks, small letters at the start, end punctuation, questions, exclamation marks and emoji
- Writing systems, such as Latin or Cyrillic
- Words you often open with, close with, send as a whole reply, or repeat along the way

Each list shows up to eight examples. An example needs three messages in one chat or three different chats in a global profile. The global lists favor examples you use in more chats, then in more messages. Overlapping phrases can share a single entry.

It counts and does not guess. It will not call you warm or sarcastic, and it does not name languages. Your repeated words appear in the language you wrote them in. Chinese, Japanese and Thai have no spaces between words, so length is given in characters and only a whole run between punctuation can be listed. The text around the findings is in English.

## What it leaves out

Only text messages you sent and can still see are measured. These never are:

- messages from other people, lines that start with `>` and text between matching single or double quotation marks
- files, captions, voice messages, polls and events
- deleted messages and chats, locked chats and restricted chats
- text you have not sent
- agent proposals you accepted unchanged with the approval action

Text sent from the composer counts as yours, including pasted words, a forwarded message or a suggestion you inserted or edited there. Unmatched quotation marks can also leave quoted words in the sample. Approving a suggestion directly excludes only that message. Other replies with the same words still count.

The measurements skip links, addresses and tokens containing numbers or markup. Punctuation after a number, time or date still counts, so "Home by 5?" is a question. A message that consists only of a link does not count as a short reply.

A chat's file uses only that chat, and at most its newest 2,000 messages from you. The global file sets the same limit for each chat, up to 200 messages, so a busy chat cannot decide for the rest. Each file says how many messages it used, from which days, and whether older ones or gaps were left out.

## Before you share a file

A chat's file gives the chat's number, not its name. Chat names are chosen by other people and could be mistaken for instructions, so the name is only in the JSON.

The global file has no chat numbers or names, and lists only words you used in at least three chats. Both leave out links, addresses and anything with a digit. Both also leave out words that look like names: words from chat titles, the names of people who wrote in the messages it looked at, and words you mostly capitalize in the middle of a sentence.

That last check can miss a name you always write in small letters, or only at the start of a message, if you used it often enough. It also drops some ordinary words, such as German nouns or a word from a group's title. Read a file before you give it to anyone.
