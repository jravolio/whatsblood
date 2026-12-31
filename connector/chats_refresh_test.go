package main

import (
	"errors"
	"os"
	"path/filepath"
	"slices"
	"testing"
	"time"
)

// unreadable makes every list of the store fail until it is written again. The files stay the same ones.
func unreadable(store string) error {
	return os.WriteFile(filepath.Join(store, "wacli.db"), []byte("{"), 0o600)
}

func TestTheListAnswersARefreshAfterReadsThatFailed(t *testing.T) {
	for name, c := range map[string]struct {
		failed []bool // Whether each read that fails was asked for.
		want   []string
	}{
		"a refresh":                      {[]bool{true}, []string{"chats"}},
		"a refresh and an ordinary read": {[]bool{true, false}, []string{"chats"}},
		"two refreshes":                  {[]bool{true, true}, []string{"chats"}},
		"an ordinary read":               {[]bool{false}, nil},
	} {
		t.Run(name, func(t *testing.T) {
			r := newRig(t, plan{})
			store := r.store("mine", own, sample())
			s := r.reading(store)
			if err := unreadable(store); err != nil {
				t.Fatal(err)
			}
			for _, force := range c.failed {
				if s.readChats(force) == nil {
					t.Fatal("the read counts as done")
				}
			}
			if got := r.told(); len(got) != 0 {
				t.Errorf("the window got %q from reads that failed", got)
			}
			// The same rows come back. Only the first read still owes an answer.
			if err := errors.Join(writeStore(store, own, sample()), s.readChats(false)); err != nil {
				t.Fatal(err)
			}
			if got := r.told(); !slices.Equal(got, c.want) {
				t.Errorf("the window got %q, want %q", got, c.want)
			}
			if err := s.readChats(false); err != nil {
				t.Fatal(err)
			}
			if got := r.told(); len(got) != 0 {
				t.Errorf("the window got %q again", got)
			}
		})
	}
}

func TestTheListReaderAnswersARefreshAfterAFailure(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	s := r.reading(store)
	if err := unreadable(store); err != nil {
		t.Fatal(err)
	}
	reads, results := 0, make(chan error, 8)
	s.refresh()
	s.running.Go(func() {
		s.keepReading(s.chatsWake, s.chatsNow, func(force bool) error {
			err := s.readChats(force)
			if reads++; reads == 1 {
				err = errors.Join(err, writeStore(store, own, sample()))
			}
			results <- err
			return err
		})
	})
	defer s.running.Wait()
	defer s.cancel()
	for i, fails := range []bool{true, false} {
		select {
		case err := <-results:
			if (err != nil) != fails {
				t.Fatalf("read %d gives %v", i+1, err)
			}
		case <-time.After(10 * time.Second):
			t.Fatal("the reader stopped")
		}
	}
	if got := r.told(); !slices.Equal(got, []string{"chats"}) {
		t.Errorf("the window got %q", got)
	}
}

func TestARefreshOfAListThatStaysUnreadableFails(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	s := r.reading(store)
	if err := unreadable(store); err != nil {
		t.Fatal(err)
	}
	before := r.count("chats list")
	s.refresh()
	s.running.Go(func() { s.keepReading(s.chatsWake, s.chatsNow, s.readChats) })
	if e, _ := r.next(); e.Event != "error" || e.Code != codeFailed {
		t.Errorf("got %+v", e)
	}
	s.running.Wait()
	if n := r.count("chats list") - before; n != readFailures {
		t.Errorf("the list was read %d times", n)
	}
}

// The answer comes even if the window is behind, but it does not open the way for later copies.
func TestAnOwedLongListComesOnce(t *testing.T) {
	r := newRig(t, plan{})
	a := longList(twoLines, wideName)
	store := r.store("mine", own, a)
	s, st := r.attached(store)
	if _, code := s.inspect(s.ctx, st, own); code != "" {
		t.Fatalf("the store gives %q", code)
	}
	if err := s.readChats(false); err != nil {
		t.Fatal(err)
	}
	if _, _, parts := r.whole(1); parts < 2 {
		t.Fatal("the list fits in one line")
	}
	change := func(unread int) error {
		a.Chats[0]["unread_count"] = unread
		return errors.Join(writeStore(store, own, a), s.readChats(false))
	}
	waiting := func(want int) {
		t.Helper()
		if n := len(s.w.events); n != want {
			t.Errorf("%d lists are waiting, want %d", n, want)
		}
	}
	func() {
		// The window stops reading. One list is on its way to it and one waits.
		r.mu.Lock()
		defer r.mu.Unlock()
		if err := change(1); err != nil {
			t.Fatal(err)
		}
		eventually(t, "the first list did not leave", func() bool { return len(s.w.events) == 0 })
		if err := change(2); err != nil {
			t.Fatal(err)
		}
		waiting(1)
		if err := unreadable(store); err != nil {
			t.Fatal(err)
		}
		if s.readChats(true) == nil {
			t.Error("the read counts as done")
		}
		waiting(1)
		if err := change(2); err != nil {
			t.Fatal(err)
		}
		waiting(2)
		for unread := 3; unread <= 5; unread++ {
			if err := change(unread); err != nil {
				t.Fatal(err)
			}
		}
		waiting(2)
		if len(s.chatsWake) != 1 {
			t.Error("nothing will read the newest list")
		}
	}()
	for _, want := range []uint64{1, 2, 2} {
		if chats, _, _ := r.whole(1); len(chats) != twoLines || chats[0].Unread != want {
			t.Fatalf("got %d chats, the first with %d unread, want %d", len(chats), chats[0].Unread, want)
		}
	}
	if err := s.readChats(false); err != nil {
		t.Fatal(err)
	}
	if chats, _, _ := r.whole(1); chats[0].Unread != 5 {
		t.Errorf("the newest list has %d unread", chats[0].Unread)
	}
}
