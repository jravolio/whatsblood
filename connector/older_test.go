package main

import (
	"slices"
	"testing"
)

// fresh is a session that has just said "offline" after a reconnect. The window still shows the chat
// from the session before, and this one has read nothing yet.
func (w *window) fresh() *session {
	w.t.Helper()
	w.save()
	s, st := w.attached(w.store)
	if _, code := s.inspect(s.ctx, st, own); code != "" {
		w.t.Fatalf("the store gives %q", code)
	}
	s.active = alice
	return s
}

func freshWindow(t *testing.T, messages []map[string]any) (*window, *session) {
	t.Helper()
	w := &window{rig: newRig(t, plan{}), saved: sample()}
	w.saved.Messages = messages
	return w, w.fresh()
}

// turned asks for a page and reads it.
func (w *window) turned(s *session, op string) view {
	w.t.Helper()
	s.turn(op, alice)
	if err := s.readMessages(true); err != nil {
		w.t.Fatal(err)
	}
	return w.answer()
}

// joins fails if a message lies between the page and the latest one.
func (w *window) joins(s *session, page view) {
	w.t.Helper()
	all, ids, latest := w.shown(), page.ids(), w.turned(s, opLatest)
	if latest.Later || latest.ids()[len(latest.ids())-1] != all[len(all)-1] {
		w.t.Error("latest is not the latest page")
	}
	if end, start := slices.Index(all, ids[len(ids)-1]), slices.Index(all, latest.ids()[0]); start > end+1 {
		w.t.Errorf("%d messages are missing before the latest page", start-end-1)
	}
}

func TestOlderBeforeTheFirstPage(t *testing.T) {
	reactions := func(from, to int) func(i int) map[string]any {
		return func(i int) map[string]any {
			m := plain(i)
			if i >= from && i < to {
				m["ReactionToID"] = "M0"
			}
			return m
		}
	}
	for name, c := range map[string]struct {
		messages       []map[string]any
		from, to       string
		earlier, later bool
	}{
		"nothing":                 {nil, "", "", false, false},
		"a few":                   {numbered(3, plain), "M0", "M2", false, false},
		"one page exactly":        {numbered(maxMessages, plain), "M0", "M199", false, false},
		"one more":                {numbered(maxMessages+1, plain), "M0", "M0", false, true},
		"two pages":               {numbered(2*maxMessages, plain), "M0", "M199", false, true},
		"more":                    {numbered(650, plain), "M250", "M449", true, true},
		"only reactions before":   {numbered(1000, reactions(0, 800)), "M800", "M999", false, false},
		"only reactions recently": {numbered(650, reactions(400, 650)), "M250", "M399", true, true},
	} {
		t.Run(name, func(t *testing.T) {
			w, s := freshWindow(t, c.messages)
			s.turn(opOlder, alice)
			if err := s.readMessages(true); err != nil {
				t.Fatal(err)
			}
			w.silent()
			if err := s.readChats(false); err != nil {
				t.Fatal(err)
			}
			if err := s.readMessages(false); err != nil {
				t.Fatal(err)
			}
			v := w.answer()
			w.silent()
			from, to := "", ""
			if ids := v.ids(); len(ids) > 0 {
				from, to = ids[0], ids[len(ids)-1]
			}
			if v.Event != "messages" || from != c.from || to != c.to || v.Earlier != c.earlier || v.Later != c.later {
				t.Fatalf("got %s from %q to %q, earlier %v, later %v", v.Event, from, to, v.Earlier, v.Later)
			}
			if v.Later && name != "only reactions recently" {
				w.joins(s, v)
			}
		})
	}
}

func TestOtherPagesBeforeTheFirst(t *testing.T) {
	for _, op := range []string{opNewer, opLatest} {
		t.Run(op, func(t *testing.T) {
			w, s := freshWindow(t, numbered(650, plain))
			if err := s.readChats(false); err != nil {
				t.Fatal(err)
			}
			if v := w.turned(s, op); v.Later || !v.Earlier || v.Messages[199].ID != "M649" {
				t.Error("this is not the latest page")
			}
		})
	}
}

func TestOlderThatMeetsTheFirstRead(t *testing.T) {
	w, s := freshWindow(t, numbered(650, plain))
	if err := s.readChats(false); err != nil {
		t.Fatal(err)
	}
	if got := w.told(); !slices.Equal(got, []string{"chats"}) {
		t.Fatalf("the window got %q", got)
	}
	got := w.answers(s, func() {}, func() { s.turn(opOlder, alice) }, func() {})
	if !slices.Equal(got, []string{"M449"}) {
		t.Errorf("the window got pages that end with %q, want one with M449", got)
	}
}

// A sync can write while the page is on its way.
func TestNothingIsSkippedAfterOlderBeforeTheFirstPage(t *testing.T) {
	w, s := freshWindow(t, numbered(650, plain))
	if err := s.readChats(false); err != nil {
		t.Fatal(err)
	}
	release := w.flag(holdPages)
	done := make(chan error, 1)
	s.turn(opOlder, alice)
	go func() { done <- s.readMessages(true) }()
	eventually(t, "no page is loading", func() bool { return len(w.log("pages.log")) > 0 })
	w.saved.Messages = append(w.saved.Messages, numbered(260, func(i int) map[string]any { return plain(650 + i) })...)
	for i := 450; i < 460; i++ {
		w.saved.Messages[i]["Revoked"] = true
	}
	w.save()
	release()
	if err := <-done; err != nil {
		t.Fatal(err)
	}
	v := w.answer()
	if ids := v.ids(); !v.Later || !v.Earlier || ids[0] != "M250" || ids[len(ids)-1] != "M449" {
		t.Fatalf("got %d messages, later %v", len(v.Messages), v.Later)
	}
	last, all := "M449", w.shown()
	for v.Later {
		v = w.turned(s, opNewer)
		if start := slices.Index(all, v.ids()[0]); start > slices.Index(all, last)+1 {
			t.Fatalf("newer went from %s to %s", last, v.ids()[0])
		}
		last = v.ids()[len(v.ids())-1]
	}
	if last != "M909" {
		t.Errorf("newer ends with %s", last)
	}
}

func TestOlderThatFailsBeforeTheFirstPage(t *testing.T) {
	for name, wait := range map[string]bool{"again at once": false, "after the latest page": true} {
		t.Run(name, func(t *testing.T) {
			w, s := freshWindow(t, numbered(650, plain))
			if err := s.readChats(false); err != nil {
				t.Fatal(err)
			}
			repair := w.flag(failPages)
			if v := w.turned(s, opOlder); v.Event != "error" || v.Code != codeHistory || v.Chat != alice {
				t.Fatalf("got %+v", v)
			}
			if wait {
				if err := s.readMessages(false); err != nil {
					t.Fatal(err)
				}
				if v := w.answer(); v.Later || v.Messages[199].ID != "M649" {
					t.Fatal("the latest page did not follow")
				}
			}
			repair()
			if v := w.turned(s, opOlder); v.Event != "messages" || v.Messages[0].ID != "M250" || v.Messages[199].ID != "M449" {
				t.Errorf("got %s with %d messages", v.Event, len(v.Messages))
			}
		})
	}
}

// inHistory pairs an account and goes some pages back in a chat of 850 messages.
func inHistory(t *testing.T, back int) (w *window, shown view) {
	t.Helper()
	w = &window{rig: newRig(t, plan{}), saved: sample()}
	path := w.paired(plan{Logout: "fail"})
	w.saved.Messages = numbered(850, plain)
	if err := writeStore(path, own, w.saved); err != nil {
		t.Fatal(err)
	}
	w.ask(request{Op: "refresh", Gen: 1})
	w.ask(request{Op: "open", Gen: 1, Chat: alice})
	eventually(t, "the chat did not open", func() bool {
		v, ok := w.poll()
		return ok && v.Event == "messages" && len(v.Messages) == maxMessages
	})
	for range back {
		shown = w.page(opOlder)
	}
	return w, shown
}

// Nothing changes in the window when the account stays linked, so the page has to stay as well.
func TestALogoutThatFailsKeepsThePage(t *testing.T) {
	w, before := inHistory(t, 2)
	w.ask(request{Op: "logout", Gen: 1})
	if v := w.answer(); v.Code != codeLogoutFailed {
		t.Fatalf("got %+v", v)
	}
	if v := w.answer(); !slices.Equal(v.ids(), before.ids()) || !v.Later || !v.Earlier {
		t.Fatalf("the page went from %s to %s", before.ids()[0], v.ids()[0])
	}
	if v := w.page(opOlder); v.Messages[199].ID != "M249" {
		t.Errorf("older ends with %s", v.Messages[199].ID)
	}
	w.ask(request{Op: "reconnect", Gen: 2})
	if v := w.answer(); v.Later || v.Messages[199].ID != "M849" {
		t.Error("reconnect did not start at the latest messages")
	}
}

// The same page again would look like no answer, and the window would go on waiting.
func TestOlderRightAfterALogoutThatFails(t *testing.T) {
	w, before := inHistory(t, 1)
	release := w.flag(holdPages)
	w.ask(request{Op: "logout", Gen: 1})
	if v := w.answer(); v.Code != codeLogoutFailed {
		t.Fatalf("got %+v", v)
	}
	eventually(t, "the connection did not start again", func() bool {
		v, ok := w.poll()
		return ok && v.Event == "offline"
	})
	w.ask(request{Op: opOlder, Gen: 1, Chat: alice})
	w.told()
	release()
	v := w.answer()
	if v.Event != "messages" || len(v.Messages) != maxMessages {
		t.Fatalf("got %s %q with %d messages", v.Event, v.Code, len(v.Messages))
	}
	if ids := v.ids(); ids[0] != "M250" || ids[199] != "M449" || !v.Earlier || !v.Later {
		t.Errorf("older went from %s to %s", before.ids()[0], ids[0])
	}
	w.silent()
}
