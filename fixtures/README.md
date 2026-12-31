# Synthetic archive

Builds `build/seed.sqlite` (exactly 100,000 invented messages in 64 chats) and copies the one spoken note, `fixtures/voice.wav`, to `build/voice.wav`. It needs only `/usr/bin/python3` and SQLite with FTS5. Nothing is played aloud, sent or downloaded.

On Linux, `./scripts/local seed` runs `/usr/bin/python3 fixtures/seed.py --output build/seed.sqlite --archive-only`. This generates the same database and searchable transcript. It copies no audio and leaves any existing `build/voice.wav` untouched. The Linux kit has no recording.

To build both files and run the tests, use these commands from the project root. They work on either platform.

    /usr/bin/python3 fixtures/seed.py --output build/seed.sqlite --voice build/voice.wav
    /usr/bin/python3 fixtures/test_seed.py

The build takes about 10 seconds. It replaces both files only once both are ready. It refuses while `seed.sqlite` has a `-wal`, `-shm` or `-journal` file beside it, or when `fixtures/voice.wav` is missing, damaged or not the pinned recording. Copy the seed before opening it for writing.

## Files

- `seed.py`: schema, generator and command.
- `chats.py`: the chats, their hand-written recent messages, the search markers and the voice transcript.
- `voice.wav`: the transcript read aloud, exactly 23 seconds of mono 16-bit audio at 44,100 Hz. `VOICE_SHA256` in `seed.py` pins it. On a Mac, `./scripts/local seed` copies it again whenever `build/voice.wav` differs, and `packaging/bundle.sh` checks the same hash before it builds the app.
- `scenes.py`: short conversations with interchangeable wording that fill the older history.
- `search_mix.json`: queries with pinned hit counts, for the engine tests and the benchmark. `exact` matches whole words, `prefix` treats the last word as a prefix, and `newest` is the first prefix hit. `chat` 0 means all. Counts leave out deleted messages and the restricted chat.
- `test_seed.py`: tests, all in temporary directories.

## The recording

`voice.wav` is synthetic speech, not a recording of a person. It was generated offline on 31 December 2026 with the [Piper](https://github.com/OHF-Voice/piper1-gpl) voice `en_US-ljspeech-high`, which was trained from scratch on the [LJ Speech](https://keithito.com/LJ-Speech-Dataset/) dataset. The [voice's author](https://brycebeattie.com/files/tts/) lists the voice as public domain, and the dataset is public domain too. The project and the Mac app contain only the finished WAV, with no speech model or generator.

## What readers must handle

- The search index holds every row, including deleted messages and the restricted chat. Readers filter them. `quietlock` has 5 raw hits and `vanishedink` 3, and neither may ever surface.
- Chat 23 ends in a deleted message, so its preview is the one before it.
- Chat 4 has no messages from 30 July to 21 October 2026.
- Consecutive messages often share a timestamp. Order by `id`.
- The voice note is the only `voice` row, because there is one recording. Its `body` is the exact transcript, so it is searchable, and its `duration` is 23, the exact length of the file.
- Accents fold (`cafe` finds `Café`), but `ł` and `ø` are separate letters to SQLite, so `lukasz` does not find `Łukasz`. Japanese text without spaces is indexed as one word.

## Changing the content

Any edit to the text changes every later message id. Update `CONTENT_DIGEST` in `test_seed.py` and the counts in `search_mix.json`, and tell whoever pins ids. The newest message is fixed at 28 December 2026, 16:20 UTC, so relative dates in the app will age.

If you change `VOICE_TRANSCRIPT`, make a new `voice.wav` and update `VOICE_SHA256` in `seed.py`, `SPOKEN_WORDS` in `test_seed.py` and [its source](#the-recording). The Mac app includes the recording, so use a voice whose license allows that. Don't use the macOS system voices.
