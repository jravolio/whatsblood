package main

import (
	"bytes"
	"encoding/json"
	"net"
	"os"
	"path/filepath"
	"slices"
	"syscall"
	"testing"
)

// answering holds the store like a sync. It calls look, if there is one, before it answers a health check.
func (r *rig) answering(store string, answers map[string]map[string]any, look func()) {
	r.t.Helper()
	lock := hold(store, syscall.LOCK_EX)
	if lock == nil {
		r.t.Fatal("the store is held already")
	}
	r.t.Cleanup(func() { lock.Close() })
	socket := filepath.Join(store, helperSocket)
	listener, err := net.Listen("unix", socket)
	if err != nil {
		r.t.Fatal(err)
	}
	r.t.Cleanup(func() { listener.Close() })
	// As wacli does, whatever the umask is.
	if err := os.Chmod(socket, 0o600); err != nil {
		r.t.Fatal(err)
	}
	go func() {
		for {
			conn, err := listener.Accept()
			if err != nil {
				return
			}
			var asked ownerRequest
			if json.NewDecoder(conn).Decode(&asked) == nil {
				answer := map[string]any{"ok": true, "health": map[string]any{"version": 1, "nonce": asked.HealthNonce,
					"connection_generation": 1, "scope": "transport"}}
				if asked.Kind == "text" {
					line, _ := json.Marshal(asked)
					appendLine(filepath.Join(r.dir, "sends.log"), string(line))
					answer = answers[asked.Message]
				} else if look != nil {
					look()
				}
				_ = json.NewEncoder(conn).Encode(answer)
			}
			conn.Close()
		}
	}()
}

func TestAnAcceptedMessageTheArchiveMayLack(t *testing.T) {
	const (
		warning = "SYNTHETIC-PRIVATE message update: database or disk is full"
		lid     = "990000000000001@lid"
		number  = "15550100077@s.whatsapp.net"
	)
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	cases := []struct {
		body    string
		answer  map[string]any
		unsaved bool
	}{
		{"saved", map[string]any{"to": alice}, false},
		{"without a recipient", map[string]any{}, false},
		{"not saved", map[string]any{"to": alice, "store_warning": warning}, true},
		{"other form of the contact", map[string]any{"to": lid}, true},
		{"other number of the contact", map[string]any{"to": number}, true},
		{"both", map[string]any{"to": lid, "store_warning": warning}, true},
	}
	answers := map[string]map[string]any{
		"no ID":    {"ok": true, "sent": true, "to": lid, "store_warning": warning},
		"not sent": {"ok": true, "to": alice, "id": "3EB0F", "store_warning": warning},
		"not ok":   {"ok": false, "sent": true, "to": alice, "id": "3EB0F", "store_warning": warning},
	}
	var want []string
	for _, c := range cases {
		c.answer["ok"], c.answer["sent"], c.answer["id"] = true, true, "3EB0"+c.body[:4]
		answers[c.body] = c.answer
		want = append(want, c.body)
	}
	r.answering(store, answers, nil)
	r.online(store)
	for i, c := range cases {
		r.ask(request{Op: "send", Gen: 1, Chat: alice, Body: c.body, Seq: uint64(i + 1)})
		if e := r.event("sent", 1); e.Seq != uint64(i+1) || e.Chat != alice || e.ID != c.answer["id"] {
			t.Errorf("%q gives %+v", c.body, e)
		}
	}
	for i, body := range []string{"no ID", "not sent", "not ok"} {
		r.ask(request{Op: "send", Gen: 1, Chat: alice, Body: body, Seq: uint64(i + 100)})
		r.failure(codeUncertain, 1, uint64(i+100))
		want = append(want, body)
	}
	r.quiet()
	if !slices.Equal(r.sends(), want) {
		t.Errorf("WhatsApp got %q, want %q", r.sends(), want)
	}

	r.mu.Lock()
	defer r.mu.Unlock()
	for _, private := range []string{lid, number, "store_warning", "disk is full"} {
		if bytes.Contains(r.raw.Bytes(), []byte(private)) {
			t.Errorf("%q reached the window", private)
		}
	}
	told := map[uint64]bool{}
	for events := json.NewDecoder(bytes.NewReader(r.raw.Bytes())); events.More(); {
		var e struct {
			Event   string
			Seq     uint64
			Unsaved *bool
		}
		if err := events.Decode(&e); err != nil {
			t.Fatal(err)
		}
		if e.Event != "sent" {
			if e.Unsaved != nil {
				t.Errorf("%q says unsaved", e.Event)
			}
			continue
		}
		told[e.Seq] = e.Unsaved != nil && *e.Unsaved
	}
	for i, c := range cases {
		if got, ok := told[uint64(i+1)]; !ok || got != c.unsaved {
			t.Errorf("%q: unsaved is %v, want %v", c.body, got, c.unsaved)
		}
	}
}
