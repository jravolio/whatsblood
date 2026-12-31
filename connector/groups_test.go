package main

import (
	"errors"
	"os"
	"path/filepath"
	"slices"
	"testing"
	"time"
)

func TestOnlyJoinedGroupsCanBeWrittenTo(t *testing.T) {
	member := map[string]any{"JID": team, "Name": "Team", "IsParent": false}
	parent := map[string]any{"JID": team, "Name": "Team", "IsParent": true}
	other := map[string]any{"JID": left, "Name": "Left", "IsParent": false}
	for name, c := range map[string]struct {
		groups []map[string]any
		want   bool
	}{
		"joined":              {[]map[string]any{other, member}, true},
		"absent":              {[]map[string]any{other}, false},
		"no group is known":   {nil, false},
		"a community parent":  {[]map[string]any{parent}, false},
		"the only one joined": {[]map[string]any{member}, true},
	} {
		t.Run(name, func(t *testing.T) {
			r := newRig(t, plan{})
			a := sample()
			a.Groups = c.groups
			s := r.reading(r.store("mine", own, a))
			if got := s.known[team].CanSend; got != c.want {
				t.Errorf("can_send is %v", got)
			}
			if !s.known[alice].CanSend {
				t.Error("a person cannot be written to")
			}
		})
	}
}

func TestLeavingTheOpenGroupStopsSends(t *testing.T) {
	for name, archived := range map[string]bool{"listed": false, "archived": true} {
		t.Run(name, func(t *testing.T) {
			r := newRig(t, plan{})
			a := sample()
			store := r.store("mine", own, a)
			r.online(store)
			r.ask(request{Op: "open", Gen: 1, Chat: team})
			r.expect("the team", func(e anyEvent) bool { return e.Event == "messages" && e.Chat == team })
			r.ask(request{Op: "send", Gen: 1, Chat: team, Body: "as a member", Seq: 1})
			r.event("sent", 1)

			if archived {
				a.Chats = a.Chats[1:]
				r.store("mine", own, a)
				r.expect("the team to leave the list", func(e anyEvent) bool { return e.Event == "chats" && e.Chats[0].ID != team })
				r.ask(request{Op: "send", Gen: 1, Chat: team, Body: "still a member", Seq: 2})
				r.event("sent", 1)
			}
			sent := r.sends()
			a.Groups = nil
			r.store("mine", own, a)
			// An archived group is not in the list, so only a requested list shows that it was read again.
			r.ask(request{Op: "refresh", Gen: 1})
			r.event("chats", 1)
			r.ask(request{Op: "send", Gen: 1, Chat: team, Body: "too late", Seq: 3})
			r.failure(codeSendFailed, 1, 3)
			if got := r.sends(); !slices.Equal(got, sent) {
				t.Errorf("WhatsApp got %q", got)
			}
			// What was saved stays readable.
			r.ask(request{Op: "open", Gen: 1, Chat: team})
			r.expect("the saved messages", func(e anyEvent) bool { return e.Event == "messages" && e.Chat == team && len(e.Messages) == 1 })
		})
	}
}

// A reply waits behind another one while its group changes. The list has not always been read again by then.
func TestAWaitingReplyGoesOnlyToAJoinedGroup(t *testing.T) {
	for name, c := range map[string]struct {
		change func(a *archive)
		moved  bool // Another chat was opened meanwhile.
		code   string
	}{
		"joined":                          {func(*archive) {}, false, ""},
		"joined, another chat open":       {func(*archive) {}, true, ""},
		"archived, another chat open":     {func(a *archive) { a.Chats = a.Chats[1:] }, true, ""},
		"left":                            {func(a *archive) { a.Groups = nil }, false, codeSendFailed},
		"left, another chat open":         {func(a *archive) { a.Groups = nil }, true, codeSendFailed},
		"left, archived, other chat open": {func(a *archive) { a.Chats, a.Groups = a.Chats[1:], nil }, true, codeSendFailed},
		"a community parent":              {func(a *archive) { a.Groups[0]["IsParent"] = true }, false, codeSendFailed},
	} {
		for when, now := range map[string]struct {
			lastLook int
			listed   bool
		}{
			"in the queue": {0, true}, "during its own check": {3, true},
			"in the queue, not listed": {0, false}, "during its own check, not listed": {3, false},
		} {
			t.Run(name+"/"+when, func(t *testing.T) {
				r := newRig(t, plan{})
				store := r.store("mine", own, sample())
				s := r.reading(store)
				change := func() {
					a := sample()
					c.change(&a)
					err := writeStore(store, own, a)
					if now.listed {
						err = errors.Join(err, s.readChats(true))
					}
					if err != nil {
						t.Error(err)
					}
				}
				looks := 0
				r.answering(store, map[string]map[string]any{
					"to Alice":    {"ok": true, "sent": true, "to": alice, "id": "3EB01"},
					"to the team": {"ok": true, "sent": true, "to": team, "id": "3EB02"},
				}, func() {
					// One look is the test's and one is for the reply to Alice.
					if looks++; looks == now.lastLook {
						change()
					}
				})
				if state, code := s.check(s.profile.store); state != ownerOnline || code != "" {
					t.Fatalf("the owner gives %d, %q", state, code)
				}
				s.setOnline(-1)
				s.queue(request{Chat: alice, Body: "to Alice", Seq: 1})
				s.openChat(team)
				s.queue(request{Chat: team, Body: "to the team", Seq: 2})
				if c.moved {
					s.openChat(alice)
				}
				if now.lastLook == 0 {
					change()
				}
				close(s.sends)
				s.keepSending()

				want := []string{"to Alice", "to the team"}
				if e := r.event("sent", 1); e.Seq != 1 {
					t.Errorf("got %+v", e)
				}
				if c.code == "" {
					if e := r.event("sent", 1); e.Seq != 2 || e.Chat != team {
						t.Errorf("got %+v", e)
					}
				} else {
					want = want[:1]
					if e := r.failure(c.code, 1, 2); e.Chat != team {
						t.Errorf("got %+v", e)
					}
				}
				r.quiet()
				if got := r.sends(); !slices.Equal(got, want) {
					t.Errorf("WhatsApp got %q, want %q", got, want)
				}
			})
		}
	}
}

// attending is a session that is online, with a sync that accepts one message to the team.
func (r *rig) attending(store string) *session {
	r.t.Helper()
	s := r.reading(store)
	r.answering(store, map[string]map[string]any{"hello": {"ok": true, "sent": true, "to": team, "id": "3EB01"}}, nil)
	if state, code := s.check(s.profile.store); state != ownerOnline || code != "" {
		r.t.Fatalf("the owner gives %d, %q", state, code)
	}
	s.setOnline(-1)
	if got := r.told(); !slices.Equal(got, []string{"offline", "online"}) {
		r.t.Fatalf("the window got %q", got)
	}
	return s
}

// Something changes while a reply to a group waits for the archive, after every other check.
func TestTheLastLookBeforeAGroupSend(t *testing.T) {
	write := func(account string, change func(a *archive)) func(*session, string) error {
		return func(_ *session, store string) error {
			time.Sleep(20 * time.Millisecond)
			a := sample()
			change(&a)
			return writeStore(store, account, a)
		}
	}
	under := func(change func(s *session)) func(*session, string) error {
		return func(s *session, _ string) error {
			s.mu.Lock()
			defer s.mu.Unlock()
			change(s)
			return nil
		}
	}
	for name, c := range map[string]struct {
		change func(s *session, store string) error
		code   string
		told   []string
	}{
		"nothing":              {under(func(*session) {}), "", nil},
		"left":                 {write(own, func(a *archive) { a.Groups = nil }), codeSendFailed, nil},
		"left in a newer list": {under(func(s *session) { s.joined = nil }), codeSendFailed, nil},
		"stopping":             {under(func(s *session) { s.closing = true }), codeSendFailed, nil},
		"offline":              {under(func(s *session) { s.setState("offline") }), codeOffline, []string{"offline"}},
		"a newer archive":      {write(own, func(a *archive) { a.Newer = true }), codeSendFailed, nil},
		"an unreadable archive": {func(_ *session, store string) error {
			return os.WriteFile(filepath.Join(store, "wacli.db"), []byte("SYNTHETIC-PRIVATE"), 0o600)
		}, codeSendFailed, nil},
		"another account": {write(intruder, func(*archive) {}), codeSendFailed, []string{codeInvalid}},
		"another archive": {func(_ *session, store string) error {
			return moveIn(store, own, sample(), "wacli.db")
		}, codeSendFailed, []string{codeInvalid}},
		"removed on the phone": {func(_ *session, store string) error {
			return os.WriteFile(filepath.Join(store, revokedName), nil, 0o600)
		}, codeSendFailed, []string{codeRevoked}},
	} {
		t.Run(name, func(t *testing.T) {
			r := newRig(t, plan{})
			store := r.store("mine", own, sample())
			s := r.attending(store)
			var code, final string
			err := r.during(func() error {
				_, code, final = s.sendOne(outgoing{chat: team, body: "hello", seq: 1, group: true})
				return nil
			}, func() error { return c.change(s, store) })
			if err != nil || code != c.code || final != "" {
				t.Errorf("got %q, %q, %v, want %q", code, final, err, c.code)
			}
			if got := r.told(); !slices.Equal(got, c.told) {
				t.Errorf("the window got %q, want %q", got, c.told)
			}
			if got := len(r.sends()); got != 0 && c.code != "" || got != 1 && c.code == "" {
				t.Errorf("WhatsApp got %d messages", got)
			}
		})
	}
}

func TestOnlyAGroupSendReadsTheArchive(t *testing.T) {
	r := newRig(t, plan{})
	s := r.attending(r.store("mine", own, sample()))
	try := func(chat, want string, reads int) {
		t.Helper()
		before := r.count("groups list")
		_, code, final := s.sendOne(outgoing{chat: chat, body: "hello", seq: 1, group: chat == team})
		if code != want || final != "" {
			t.Errorf("%s gives %q, %q", chat, code, final)
		}
		if n := r.count("groups list") - before; n != reads {
			t.Errorf("%s made %d reads, want %d", chat, n, reads)
		}
	}
	try(alice, "", 0)
	try(team, "", 1)
	// A departure that the list has shown counts, even if the archive now says otherwise.
	s.mu.Lock()
	s.joined = nil
	s.mu.Unlock()
	try(team, codeSendFailed, 0)
	if got := len(r.sends()); got != 2 {
		t.Errorf("WhatsApp got %d messages", got)
	}
}
