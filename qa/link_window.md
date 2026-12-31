# Linking in the real window

`link_window.py` links, reads and replies in the real window, hidden, and plays the worker itself.

- In a temporary copy of `desktop/`, `link_window.blood` replaces `main.blood` and `link_window.m` is added to the end of `native.m`. The shipping app gets no test code.
- The driver runs one JSON command per line and nothing turns while it waits, so the test decides the order of input and worker events. `click`, `type`, `key`, `return`, `undo` and `choose` run no turn. `state` runs turns until the window is at rest.
- `click` takes the one enabled control with that accessible name, then the one whose name starts with it, then the visible words themselves. More than one match is an error.
- `key` calls the composer directly. `return` is a real AppKit event from the app's own queue, pressed, repeated or let go, so the composer can tell a held key from a new one. While the page has the keyboard it goes there instead. `returns` counts the ones the live reply got, because a repeat that does nothing looks the same as one that never arrived.
- Names given with `describe_click_label` are read from the layout, with the role `click`. The pinned `ui` package records them but never puts them in the accessibility tree.
- `settings` turns on the settings file in the window's own `WBLOOD_DATA_HOME`, which a hidden window otherwise leaves alone. `StartPage` checks that a confirmed account clears a saved `sample` start page and nothing else, and that a file it can't save stays as it was.
- `join` sets `Stage.linked`, which stays off in every hidden window. `NotJoined` checks that the link is silent without it.
- `return` is a key event out of the app's own queue. After `type` or `paste` without a `state` between them, it lands in the same turn, as fast typing does.
- `click` leaves the keyboard in the reply, as VoiceOver does. A mouse takes it to the page first.
- `press` only notes the time of a click, as the host does while it collects a poll. The window hears of the click after the keys that came in behind it, so `press`, `type`, `click` is that order.
- `tap` posts a click to the hidden window’s own queue, where a mouse click waits for the next poll, and `scroll` posts `key` empty scrolls to it. The next turn takes them through `Stage.take_input`. `scroll`, then `tap`, then `return` is a stall with a Return that the composer has before the window hears of the click.
- `mark` starts a half-typed accent, `caret` moves the caret or selects, and `command` runs an AppKit editing command by its selector. `paste` uses a private pasteboard that is released right away.
- `quit` posts to the hidden window what ⌘Q, ⌘W, the close button and **Quit** in the Dock become. The next turn takes it through `Stage.take_input`, as the live window does. `closed` says that the window closed and `Stage.finish` ran.
- `sample_yank` asks a sample chat's composer for ⌃Y and drops it. Nothing from a linked chat may come out.
- `choose` is what the folder panel does after a choice. The panel never opens.
- The options name a setup scene because it opens without the sample archive. The snapshot path in them is never written.
- `connector_io.c` wants its own pid beside the descriptor, so the window is started through `exec`, which keeps the pid.
- QR text is made up, up to 320 characters. The frame is decoded in memory and never saved, and a failure gives only the lengths of the texts.
- The controls include messages laid out just above or below the view. To click one, scroll until the page keys (`key` with `0xF72C` or `0xF72D`) move nothing.
- On the Mac the window runs without IP sockets and cannot open the folders that hold real sessions.
- To reuse it, `import link_window` and work inside `with link_window.harness():`. `Window(home, link=sock)` joins the window to a worker on the other end of `sock`, closes `sock` here once the window has it, and has no `emit` or `requests`. `Case.setUp` always plays the worker itself.
