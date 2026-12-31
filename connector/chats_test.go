package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"slices"
	"strings"
	"testing"
	"time"
)

// longList has count chats, newest first, and the last one is Alice. Their names start with this.
func longList(count int, name string) archive {
	a := sample()
	a.Chats = nil
	for i := range count - 1 {
		a.Chats = append(a.Chats, map[string]any{"jid": fmt.Sprintf("1555%07d@s.whatsapp.net", 200000+i), "kind": "dm",
			"name": fmt.Sprintf("%s%d", name, i), "last_message_ts": time.Unix(1767225600-int64(i), 0).UTC()})
	}
	a.Chats = append(a.Chats, map[string]any{"jid": alice, "kind": "dm", "name": name + "Alice"})
	return a
}

// whole returns the next complete list, and how many lines it took.
func (r *rig) whole(gen uint64) (chats []chat, truncated bool, parts int) {
	r.t.Helper()
	for {
		e := r.event("chats", gen)
		if e.Part != uint64(parts) {
			r.t.Fatalf("part %d came after %d parts", e.Part, parts)
		}
		parts++
		chats = append(chats, e.Chats...)
		if !e.More {
			return chats, e.Truncated, parts
		}
		if e.Truncated {
			r.t.Error("a part before the last says that chats are missing")
		}
	}
}

// Two lines for twoLines chats. The archive tests in qa/ use the real wacli and thousands more.
const twoLines = 2000

var wideName = strings.Repeat("👋", maxTitle-5)

func parts(t *testing.T, lines []byte) (events []chatsEvent) {
	t.Helper()
	for line := range bytes.Lines(lines) {
		if len(line) > maxLine+1 {
			t.Errorf("a line has %d bytes", len(line))
		}
		var e chatsEvent
		if err := json.Unmarshal(line, &e); err != nil {
			t.Fatal(err)
		}
		events = append(events, e)
	}
	return events
}

func TestAShortListStaysOnePlainEvent(t *testing.T) {
	for _, rows := range [][]chat{{}, {{ID: alice, Title: "Alice"}}} {
		plain, _ := json.Marshal(rows)
		want := fmt.Sprintf(`{"event":"chats","gen":3,"chats":%s}`+"\n", plain)
		if got, err := chatLines(3, rows, false); err != nil || string(got) != want {
			t.Errorf("got %s, %v", got, err)
		}
	}
}

func TestALongListComesInParts(t *testing.T) {
	// The longest title and preview, in characters that JSON makes longer.
	wide := make([]chat, twoLines)
	for i := range wide {
		wide[i] = chat{ID: fmt.Sprintf("%d@lid", i), Title: strings.Repeat("\u2028", maxTitle), Preview: strings.Repeat("\u2028", maxPreview)}
	}
	for _, truncated := range []bool{false, true} {
		lines, err := chatLines(3, wide, truncated)
		if err != nil {
			t.Fatal(err)
		}
		events := parts(t, lines)
		if len(events) < 2 {
			t.Fatalf("%d bytes came in %d lines", len(lines), len(events))
		}
		var got []chat
		for i, e := range events {
			last := i == len(events)-1
			if e.Event != "chats" || e.Gen != 3 || e.Part != uint64(i) || e.More == last || e.Truncated != (truncated && last) || len(e.Chats) == 0 {
				t.Errorf("part %d is %d, more %v, truncated %v, with %d chats", i, e.Part, e.More, e.Truncated, len(e.Chats))
			}
			got = append(got, e.Chats...)
		}
		if !slices.Equal(got, wide) {
			t.Error("the parts are not the list")
		}
	}
}

func TestEveryChatOfALongListCanBeOpened(t *testing.T) {
	r := newRig(t, plan{})
	a := longList(twoLines, wideName)
	store := r.store("mine", own, a)
	r.start()
	r.ask(request{Op: "existing", Gen: 1, Path: store})
	chats, truncated, parts := r.whole(1)
	if len(chats) != twoLines || truncated || parts < 2 || chats[twoLines-1].ID != alice {
		t.Fatalf("got %d chats in %d parts, truncated %v", len(chats), parts, truncated)
	}
	r.ask(request{Op: "open", Gen: 1, Chat: alice})
	if e := r.event("messages", 1); e.Chat != alice || len(e.Messages) != 2 {
		t.Errorf("got %+v", e)
	}

	// The same list is not sent again, and one change sends all of it.
	r.quiet()
	a.Chats[twoLines-1]["unread_count"] = 1
	r.store("mine", own, a)
	if chats, _, again := r.whole(1); len(chats) != twoLines || again != parts || chats[twoLines-1].Unread != 1 {
		t.Errorf("a change gives %d chats in %d parts", len(chats), again)
	}
	r.ask(request{Op: "refresh", Gen: 1})
	if chats, _, _ := r.whole(1); len(chats) != twoLines {
		t.Errorf("a refresh gives %d chats", len(chats))
	}
}

func TestAListPastTheLimitSaysSo(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, longList(maxChats, "Synthetic "))
	r.start()
	r.ask(request{Op: "existing", Gen: 1, Path: store})
	if chats, truncated, _ := r.whole(1); len(chats) != maxChats || truncated {
		t.Errorf("got %d chats, truncated %v", len(chats), truncated)
	}
	r.store("mine", own, longList(maxChats+1, "Synthetic "))
	chats, truncated, _ := r.whole(1)
	if len(chats) != maxChats || !truncated {
		t.Errorf("got %d chats, truncated %v", len(chats), truncated)
	}
	if slices.ContainsFunc(chats, func(c chat) bool { return c.ID == alice }) {
		t.Error("the oldest chat is there instead of a newer one")
	}
	// It can only be opened while it is listed.
	r.ask(request{Op: "open", Gen: 1, Chat: alice})
	r.expect("a refusal", func(e anyEvent) bool { return e.Code == codeInvalid && e.Chat == alice })
}

func TestLongListsDoNotPileUp(t *testing.T) {
	r := newRig(t, plan{})
	a := longList(twoLines, wideName)
	store := r.store("mine", own, a)
	r.start()
	r.ask(request{Op: "existing", Gen: 1, Path: store})
	r.whole(1)

	// The window stops reading while the list keeps changing.
	r.mu.Lock()
	for change := 1; change <= 6; change++ {
		seen := r.count("chats list")
		a.Chats[0]["unread_count"] = change
		r.store("mine", own, a)
		eventually(t, "the list was not read again", func() bool { return r.count("chats list") > seen })
	}
	r.mu.Unlock()
	lists := 0
	for newest := uint64(0); newest != 6; lists++ {
		chats, _, _ := r.whole(1)
		newest = chats[0].Unread
	}
	// One was on its way, one was waiting, and the last read brings the rest.
	if lists > 3 {
		t.Errorf("%d lists were waiting", lists)
	}
}
