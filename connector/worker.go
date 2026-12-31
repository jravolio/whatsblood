package main

import (
	"context"
	"encoding/json"
	"io"
	"time"
)

const (
	maxWaitingRequests = 256
	maxWaitingEvents   = 64
)

// When the window is gone, the worker waits this long for helpers. Their guards finish the job.
var exitWait = 2 * time.Second

// target is what reconnect goes back to. confirmed is nil until an account was found there.
type target struct {
	op, path  string
	confirmed *profile
}

// worker answers one window. Only run touches session, target and used.
type worker struct {
	self, root string
	out        io.Writer
	ctx        context.Context
	close      context.CancelFunc
	requests   chan request
	events     chan []byte

	session *session
	target  *target
	used    map[[2]uint64]bool
}

func newWorker(self, root string, out io.Writer) *worker {
	ctx, cancel := context.WithCancel(context.Background())
	return &worker{
		self: self, root: root, out: out, ctx: ctx, close: cancel,
		requests: make(chan request, maxWaitingRequests), events: make(chan []byte, maxWaitingEvents),
		used: map[[2]uint64]bool{},
	}
}

// read passes requests on until the window closes its end, which stops everything.
func (w *worker) read(input io.Reader) {
	defer w.close()
	_ = readLines(input, maxLine, func(line []byte) {
		var r request
		if line == nil || json.Unmarshal(line, &r) != nil || r.Op == "send" && r.Seq == 0 {
			w.emit(errorEvent{Event: "error", Code: codeInvalid})
			return
		}
		select {
		case w.requests <- r:
		default:
			// Waiting here would hide the end of the input.
			w.close()
		}
	})
}

func (w *worker) run() {
	go w.write()
	for {
		select {
		case <-w.ctx.Done():
			w.stopSession(true)
			return
		case r := <-w.requests:
			w.handle(r)
		}
	}
}

func (w *worker) write() {
	for {
		select {
		case <-w.ctx.Done():
			return
		case line := <-w.events:
			if _, err := w.out.Write(line); err != nil {
				w.close()
				return
			}
		}
	}
}

func (w *worker) emit(event any) {
	line, err := encode(event)
	if failure, ok := event.(errorEvent); ok && err != nil {
		failure.Chat = ""
		line, err = encode(failure)
	}
	if err == nil {
		w.emitLine(line)
	}
}

func (w *worker) emitLine(line []byte) {
	select {
	case w.events <- line:
	case <-w.ctx.Done():
	}
}

func (w *worker) handle(r request) {
	current := w.session != nil && w.session.gen == r.Gen
	switch r.Op {
	case "available":
		w.emit(availableEvent{Event: "available", Gen: r.Gen, Last: hasMarker(w.root)})
	case "pair", "existing", "resume":
		w.stopSession(true)
		w.target = &target{op: r.Op, path: r.Path}
		w.begin(r.Gen)
	case "reconnect":
		w.stopSession(true)
		if w.target != nil && w.target.confirmed != nil {
			// Unlike after a logout that failed, the window starts over at the latest messages.
			latest := *w.target.confirmed
			latest.page = page{}
			w.target.confirmed = &latest
		}
		w.begin(r.Gen)
	case "open":
		if current {
			w.session.openChat(r.Chat)
		}
	case opOlder, opNewer, opLatest:
		if current {
			w.session.turn(r.Op, r.Chat)
		}
	case "refresh":
		if current {
			w.session.refresh()
		}
	case "send":
		if key := [2]uint64{r.Gen, r.Seq}; !w.used[key] {
			w.used[key] = true
			if current {
				w.session.queue(r)
			} else {
				w.emit(errorEvent{Event: "error", Gen: r.Gen, Code: codeSendFailed, Chat: r.Chat, Seq: r.Seq})
			}
		}
	case "cancel":
		if current || w.session == nil {
			w.stopSession(false)
			w.emit(closedEvent{Event: "closed", Gen: r.Gen})
		}
	case "disconnect":
		if current || w.session == nil {
			w.stopSession(true)
			w.forget(r.Gen)
		}
	case "logout":
		if current || w.session == nil {
			w.logout(r.Gen)
		}
	default:
		w.emit(errorEvent{Event: "error", Code: codeInvalid})
	}
}

// begin starts a session for the target.
func (w *worker) begin(gen uint64) {
	if w.target == nil {
		w.emit(errorEvent{Event: "error", Gen: gen, Code: codeInvalid})
		return
	}
	home, err := prepareRoot(w.root)
	if err != nil {
		w.emit(errorEvent{Event: "error", Gen: gen, Code: codeUnavailable})
		return
	}
	s, to := newSession(w, wacli{launcher{w.self, home}}, gen), *w.target
	w.session = s
	s.start(func() (*profile, string) {
		switch {
		case to.confirmed != nil:
			again, code := s.open(to.confirmed.store.path, to.confirmed.account, to.confirmed.store.owner)
			if again != nil {
				again.active, again.page = to.confirmed.active, to.confirmed.page
			}
			return again, code
		case to.op == "pair":
			return s.pair()
		case to.op == "resume":
			return s.resume()
		}
		return s.open(to.path, "", "")
	})
}

func (w *worker) stopSession(drain bool) {
	if w.session == nil {
		return
	}
	w.session.stop(drain)
	if confirmed := w.session.current(); confirmed != nil {
		w.target.confirmed = confirmed
	}
	w.session = nil
}

// forget leaves the store alone and only drops the way back to it.
func (w *worker) forget(gen uint64) {
	w.target = nil
	if clearMarker(w.root) != nil {
		w.emit(errorEvent{Event: "error", Gen: gen, Code: codeFailed})
		return
	}
	w.emit(closedEvent{Event: "closed", Gen: gen})
}

// logout removes the device from the account. It never touches an account linked by something else.
func (w *worker) logout(gen uint64) {
	var confirmed *profile
	if w.session != nil {
		confirmed = w.session.current()
	} else if w.target != nil {
		confirmed = w.target.confirmed
	}
	refused := errorEvent{Event: "error", Gen: gen, Code: codeLogoutFailed}
	if confirmed == nil || !confirmed.store.managed() {
		w.emit(refused)
		return
	}
	running := w.session != nil
	w.stopSession(true)
	if w.unlink(confirmed) {
		w.forget(gen)
		return
	}
	w.emit(refused)
	if running {
		w.begin(gen)
	}
}

// unlink reports whether the device is known to be gone. It starts nothing unless the folder is
// still the one this worker made, holds the same account and is not in use. A session that is
// missing or cannot be read proves nothing.
func (w *worker) unlink(p *profile) bool {
	home, err := prepareRoot(w.root)
	if err != nil {
		return false
	}
	helper := wacli{launcher{w.self, home}}
	look := func() (now status, ok bool) {
		again, err := openStore(p.store.path)
		if err != nil || again.dev != p.store.dev || again.ino != p.store.ino || !again.madeHere(w.root, p.store.owner) {
			return now, false
		}
		now, err = helper.status(w.ctx, again)
		return now, err == nil && now.StoreError == ""
	}
	now, ok := look()
	switch {
	case !ok:
		return false
	case now.Revoked:
		// WhatsApp already said so, and wacli wrote it down.
		return true
	case !now.Linked, now.Account != p.account, now.LockHeld:
		return false
	}
	if helper.logout(w.ctx, p.store) == nil {
		return true
	}
	now, ok = look()
	return ok && now.Revoked
}
