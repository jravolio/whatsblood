# Synthetic archive

Builds `build/seed.sqlite` (exactly 100,000 invented messages in 64 chats) and `build/voice.wav` (one spoken note). It uses only stock macOS: `/usr/bin/python3`, SQLite with FTS5, `say` and `afconvert`. Nothing is played aloud, sent or downloaded.

On Linux, `./scripts/local seed` runs `/usr/bin/python3 fixtures/seed.py --output build/seed.sqlite --archive-only`. This generates the same database and searchable transcript. It leaves any existing speech file untouched. Four tests that exercise Apple speech synthesis and conversion need macOS.

On a Mac run these commands from the project root.

    /usr/bin/python3 fixtures/seed.py --output build/seed.sqlite --voice build/voice.wav
    /usr/bin/python3 fixtures/test_seed.py

The build takes about 10 seconds. It replaces both files only once both are ready, and refuses while `seed.sqlite` has a `-wal`, `-shm` or `-journal` file beside it. Copy the seed before opening it for writing.

## Files

- `seed.py`: schema, generator and command.
- `chats.py`: the chats, their hand-written recent messages, the search markers and the voice transcript.
- `scenes.py`: short conversations with interchangeable wording that fill the older history.
- `search_mix.json`: queries with pinned hit counts, for the engine tests and the benchmark. `exact` matches whole words, `prefix` treats the last word as a prefix, and `newest` is the first prefix hit. `chat` 0 means all. Counts leave out deleted messages and the restricted chat.
- `test_seed.py`: tests, all in temporary directories.

## What readers must handle

- The search index holds every row, including deleted messages and the restricted chat. Readers filter them. `quietlock` has 5 raw hits and `vanishedink` 3, and neither may ever surface.
- Chat 23 ends in a deleted message, so its preview is the one before it.
- Chat 4 has no messages from 30 July to 21 October 2026.
- Consecutive messages often share a timestamp. Order by `id`.
- The voice note is the only `voice` row, because there is one recording. Its `body` is the exact transcript, so it is searchable, and its `duration` is 23, the exact length of the file.
- Accents fold (`cafe` finds `Café`), but `ł` and `ø` are separate letters to SQLite, so `lukasz` does not find `Łukasz`. Japanese text without spaces is indexed as one word.

## Changing the content

Any edit to the text changes every later message id. Update `CONTENT_DIGEST` in `test_seed.py` and the counts in `search_mix.json`, and tell whoever pins ids. The newest message is fixed at 28 December 2026, 16:20 UTC, so relative dates in the app will age.
