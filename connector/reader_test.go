package main

import (
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"syscall"
	"testing"
	"time"
)

const intruder = "15550100009@s.whatsapp.net"

// foreign is an archive nobody chose. The rig fails a test when its words reach the window.
func foreign() archive {
	a := sample()
	a.Chats[1]["name"] = "SYNTHETIC-PRIVATE Bob"
	a.Messages = append(a.Messages, text(alice, "B1", 9, "SYNTHETIC-PRIVATE words"))
	return a
}

// relock is another wacli that takes the store for a moment. File times can be some milliseconds coarse.
func relock(store string) error {
	time.Sleep(20 * time.Millisecond)
	lock := hold(store, syscall.LOCK_EX)
	if lock == nil {
		return errors.New("the store is held already")
	}
	return lock.Close()
}

// moveIn puts files from another store in the place of this one's.
func moveIn(store, account string, a archive, names ...string) error {
	other := store + "-other"
	err := writeStore(other, account, a)
	for _, name := range names {
		err = errors.Join(err, os.Rename(filepath.Join(other, name), filepath.Join(store, name)))
	}
	return err
}

// reading is an attached session that has shown its list and one chat. Nothing checks its health.
func (r *rig) reading(store string) *session {
	r.t.Helper()
	s, st := r.attached(store)
	if _, code := s.inspect(s.ctx, st, own); code != "" {
		r.t.Fatalf("the store gives %q", code)
	}
	if err := s.readChats(false); err != nil {
		r.t.Fatal(err)
	}
	s.openChat(alice)
	if err := s.readMessages(false); err != nil {
		r.t.Fatal(err)
	}
	if got := r.told(); !slices.Equal(got, []string{"chats", "messages"}) {
		r.t.Fatalf("the window got %q", got)
	}
	return s
}

// told returns what the window got since the last time, as event names and error codes.
func (r *rig) told() (names []string) {
	r.t.Helper()
	r.ask(request{Op: "available", Gen: 99})
	for {
		e, open := r.next()
		switch {
		case !open:
			r.t.Fatal("the worker stopped")
		case e.Event == "available":
			return names
		case e.Event == "error":
			names = append(names, e.Code)
		default:
			names = append(names, e.Event)
		}
	}
}

// during runs change while a list is waiting to open the archive.
func (r *rig) during(read func() error, change func() error) error {
	r.t.Helper()
	hold := filepath.Join(r.dir, holdLists)
	if err := os.WriteFile(hold, nil, 0o600); err != nil {
		r.t.Fatal(err)
	}
	done := make(chan error, 1)
	go func() { done <- read() }()
	eventually(r.t, "no list started", func() bool {
		_, err := os.Lstat(filepath.Join(r.dir, "held.log"))
		return err == nil
	})
	if err := errors.Join(change(), os.Remove(hold)); err != nil {
		r.t.Fatal(err)
	}
	return <-done
}

func TestAReadShowsNothingFromAnotherStore(t *testing.T) {
	for name, c := range map[string]struct {
		change func(store string) error
		code   string // Empty if a later look has to decide.
	}{
		"another account linked here": {func(store string) error {
			return errors.Join(relock(store), writeStore(store, intruder, foreign()))
		}, codeInvalid},
		"another account's files": {func(store string) error {
			return moveIn(store, intruder, foreign(), "session.db", "wacli.db")
		}, codeInvalid},
		"another account copied over the files": {func(store string) error {
			time.Sleep(20 * time.Millisecond)
			return writeStore(store, intruder, foreign())
		}, codeInvalid},
		"another archive": {func(store string) error { return moveIn(store, own, foreign(), "wacli.db") }, codeInvalid},
		"another folder": {func(store string) error {
			return errors.Join(os.Rename(store, store+"-aside"), writeStore(store, own, foreign()))
		}, codeInvalid},
		"removed on the phone": {func(store string) error {
			return errors.Join(writeStore(store, own, foreign()), os.WriteFile(filepath.Join(store, revokedName), nil, 0o600))
		}, codeRevoked},
		"unlinked": {func(store string) error {
			return errors.Join(relock(store), writeStore(store, "", foreign()))
		}, ""},
	} {
		for _, what := range []string{"chats", "messages"} {
			for _, when := range []string{"before", "during"} {
				t.Run(name+"/"+what+"/"+when, func(t *testing.T) {
					r := newRig(t, plan{})
					store := r.store("mine", own, sample())
					s := r.reading(store)
					read := func() error { return s.readChats(true) }
					if what == "messages" {
						read = func() error { return s.readMessages(true) }
					}
					var err error
					if when == "before" {
						if err := c.change(store); err != nil {
							t.Fatal(err)
						}
						err = read()
					} else {
						err = r.during(read, func() error { return c.change(store) })
					}
					var want []string
					if c.code != "" {
						want = []string{c.code}
					} else if err == nil {
						t.Error("the read counts as done")
					}
					if got := r.told(); !slices.Equal(got, want) {
						t.Errorf("the window got %q, want %q", got, want)
					}
					if ended := s.ctx.Err() != nil; ended != (c.code != "") {
						t.Errorf("the connection ended: %v", ended)
					}
				})
			}
		}
	}
}

// The same account can come back under another holder, or from a copy of its session.
func TestAReadGoesOnWithTheSameAccount(t *testing.T) {
	for name, change := range map[string]func(store string) error{
		"another holder":  relock,
		"another session": func(store string) error { return moveIn(store, own, sample(), "session.db") },
	} {
		t.Run(name, func(t *testing.T) {
			r := newRig(t, plan{})
			store := r.store("mine", own, sample())
			s := r.reading(store)
			looks := r.count("doctor")
			if err := r.during(func() error { return s.readMessages(true) }, func() error { return change(store) }); err != nil {
				t.Error(err)
			}
			if got := r.told(); !slices.Equal(got, []string{"messages"}) {
				t.Errorf("the window got %q", got)
			}
			if n := r.count("doctor") - looks; n != 1 {
				t.Errorf("the store was inspected %d times", n)
			}
		})
	}
}

// answers runs the reader of the open chat. meet runs after a signal has woken it and before it looks at
// what was asked, and left once that read is over. It returns the last message of each page the window got.
func (r *rig) answers(s *session, ask, meet, left func()) (pages []string) {
	r.t.Helper()
	woken, over, again := false, make(chan struct{}), make(chan struct{}, 1)
	ask()
	s.running.Go(func() {
		s.keepReading(s.rowsWake, s.rowsNow, func(force bool) error {
			if woken {
				err := s.readMessages(force)
				if !force {
					wake(again)
				}
				return err
			}
			woken = true
			meet()
			err := s.readMessages(force)
			left()
			close(over)
			return err
		})
	})
	defer s.running.Wait()
	defer s.cancel()
	// An ordinary read comes after every read that was asked for, and shows nothing without a change.
	<-over
	wake(s.rowsWake)
	select {
	case <-again:
	case <-time.After(10 * time.Second):
		r.t.Fatal("the reader stopped")
	}
	r.ask(request{Op: "available", Gen: 99})
	for e, open := r.next(); open && e.Event != "available"; e, open = r.next() {
		if e.Event != "messages" || len(e.Messages) == 0 {
			r.t.Fatalf("got %+v", e)
		}
		pages = append(pages, e.Messages[len(e.Messages)-1].ID)
	}
	return pages
}

func TestARequestThatMeetsAReadIsAnsweredOnce(t *testing.T) {
	older := func(s *session) { s.turn(opOlder, alice) }
	latest := func(s *session) { s.turn(opLatest, alice) }
	other := func(s *session) { s.openChat(team) }
	ordinary := func(s *session) { wake(s.rowsWake) }
	for name, c := range map[string]struct {
		ask, meet func(s *session)
		want      string
	}{
		"latest after older":             {older, latest, "M449"},
		"another chat after older":       {older, other, "T1"},
		"the same chat after another":    {other, func(s *session) { s.openChat(alice) }, "M449"},
		"older in an ordinary read":      {ordinary, older, "M249"},
		"latest in an ordinary read":     {ordinary, latest, "M449"},
		"another chat in ordinary reads": {ordinary, other, "T1"},
		"refresh in an ordinary read":    {ordinary, (*session).refresh, "M449"},
	} {
		t.Run(name, func(t *testing.T) {
			r := newRig(t, plan{})
			a := sample()
			a.Messages = append(numbered(450, plain), text(team, "T1", 1, "team"))
			s := r.reading(r.store("mine", own, a))
			if got := r.answers(s, func() { c.ask(s) }, func() { c.meet(s) }, func() {}); !slices.Equal(got, []string{c.want}) {
				t.Errorf("the window got pages that end with %q, want one with %s", got, c.want)
			}
		})
	}
}

func TestARefreshIsAnsweredAfterAReadThatFailed(t *testing.T) {
	nothing := func(*session) {}
	for name, c := range map[string]struct{ ask, meet func(s *session) }{
		"its own read":     {(*session).refresh, nothing},
		"an ordinary read": {func(s *session) { wake(s.rowsWake) }, (*session).refresh},
	} {
		t.Run(name, func(t *testing.T) {
			r := newRig(t, plan{})
			a := sample()
			a.Messages = numbered(450, plain)
			s := r.reading(r.store("mine", own, a))
			s.turn(opOlder, alice)
			if err := s.readMessages(true); err != nil {
				t.Fatal(err)
			}
			if got := r.told(); !slices.Equal(got, []string{"messages"}) {
				t.Fatalf("the window got %q", got)
			}
			fail := filepath.Join(r.dir, failPages)
			if err := os.WriteFile(fail, nil, 0o600); err != nil {
				t.Fatal(err)
			}
			got := r.answers(s, func() { c.ask(s) }, func() { c.meet(s) }, func() { _ = os.Remove(fail) })
			if !slices.Equal(got, []string{"M249"}) {
				t.Errorf("the window got pages that end with %q, want one with M249", got)
			}
		})
	}
}

func TestOrdinaryReadsStartNoOtherHelper(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	s := r.reading(store)
	looks, a := r.count("doctor"), sample()
	for i := range 3 {
		a.Messages = append(a.Messages, text(alice, "N"+strconv.Itoa(i), 10+i, "new "+strconv.Itoa(i)))
		if err := errors.Join(writeStore(store, own, a), s.readChats(false), s.readMessages(false)); err != nil {
			t.Fatal(err)
		}
		if got := r.told(); !slices.Equal(got, []string{"chats", "messages"}) {
			t.Errorf("the window got %q", got)
		}
	}
	if n := r.count("doctor") - looks; n != 0 {
		t.Errorf("the store was inspected %d times", n)
	}
	// A running wacli writes to the log of session.db all the time, and now and then to the file itself.
	lock := hold(store, syscall.LOCK_EX)
	defer lock.Close()
	for i, name := range []string{"session.db-wal", "session.db-wal", "session.db-wal", "session.db"} {
		time.Sleep(20 * time.Millisecond)
		if err := errors.Join(os.WriteFile(filepath.Join(store, name), []byte(own), 0o600), s.readMessages(true)); err != nil {
			t.Fatal(err)
		}
		if n := r.count("doctor") - looks; n != 1+i/3 {
			t.Errorf("a held store was inspected %d times after write %d", n, i)
		}
	}
	if got := r.told(); !slices.Equal(got, []string{"messages", "messages", "messages", "messages"}) {
		t.Errorf("the window got %q", got)
	}
}

// The account was last seen while a sync ran, and nothing has looked since it stopped.
func TestAnotherAccountAfterItsHolderLeft(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	lock := hold(store, syscall.LOCK_EX)
	s := r.reading(store)
	lock.Close()
	time.Sleep(20 * time.Millisecond)
	if err := writeStore(store, intruder, foreign()); err != nil {
		t.Fatal(err)
	}
	_ = s.readMessages(true)
	if got := r.told(); !slices.Equal(got, []string{codeInvalid}) {
		t.Errorf("the window got %q", got)
	}
}

func TestSavedChatsStayReadableWithoutANetwork(t *testing.T) {
	r := newRig(t, plan{SyncError: noNetwork})
	store := r.store("mine", own, sample())
	r.start()
	r.ask(request{Op: "existing", Gen: 1, Path: store})
	r.ask(request{Op: "open", Gen: 1, Chat: alice})
	if got := len(r.event("messages", 1).Messages); got != 2 {
		t.Errorf("got %d messages", got)
	}
	a := sample()
	a.Messages = append(a.Messages, text(alice, "A3", 4, "new"))
	newest := func(body string) func(anyEvent) bool {
		return func(e anyEvent) bool {
			return e.Event == "messages" && e.Chat == alice && len(e.Messages) > 0 && e.Messages[len(e.Messages)-1].Body == body
		}
	}
	r.store("mine", own, a)
	r.expect("the new message", newest("new"))
	r.ask(request{Op: "open", Gen: 1, Chat: team})
	r.expect("the team", func(e anyEvent) bool { return e.Event == "messages" && e.Chat == team })
	r.ask(request{Op: "open", Gen: 1, Chat: alice})
	r.expect("the first chat again", newest("new"))

	// Only the user can accept another archive, by connecting again.
	a.Messages = append(a.Messages, text(alice, "A4", 5, "restored"))
	if err := moveIn(store, own, a, "wacli.db"); err != nil {
		t.Fatal(err)
	}
	r.failure(codeInvalid, 1, 0)
	r.ask(request{Op: "reconnect", Gen: 2})
	r.expect("the restored archive", newest("restored"))
}

func TestAnotherAccountUnderTheUsersSync(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	stop := r.owner(store)
	r.online(store)
	stop()
	r.store("mine", intruder, foreign())
	r.owner(store)
	r.failure(codeInvalid, 1, 0)
	r.quiet()
	r.ask(request{Op: "reconnect", Gen: 2})
	r.failure(codeInvalid, 2, 0)
	if len(r.sends()) != 0 {
		t.Errorf("WhatsApp got %q", r.sends())
	}
}

// The store changes hands after the last check and before the message is written.
func TestASendReachesOnlyTheHolderThatWasChecked(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	stop := r.owner(store)
	s, st := r.attached(store)
	checked := holderOf(st)
	if state, code := s.check(st); state != ownerOnline || code != "" {
		t.Fatalf("the owner gives %d, %q", state, code)
	}
	send := func(body, want string) {
		t.Helper()
		if _, code := s.helper.send(t.Context(), st, checked, alice, body, "", func() bool { return true }); code != want {
			t.Errorf("%q gives %q, want %q", body, code, want)
		}
	}
	send("to the checked one", "")
	stop()
	time.Sleep(20 * time.Millisecond)
	r.store("mine", intruder, sample())
	r.owner(store)
	send("to another account", codeSendFailed)
	checked = holderOf(st)
	if err := moveIn(store, own, sample(), "wacli.db"); err != nil {
		t.Fatal(err)
	}
	send("from another archive", codeSendFailed)
	if want := []string{"to the checked one"}; !slices.Equal(r.sends(), want) {
		t.Errorf("WhatsApp got %q", r.sends())
	}
}
