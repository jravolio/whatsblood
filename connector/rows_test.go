package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"unicode/utf8"
)

// One message as wacli 0.31.0 prints it, from a synthetic store.
const realMessage = `{"mentioned_jids": null, "ChatJID": "15550100001@s.whatsapp.net", "ChatName": "Synthetic Alice", "MsgID": "3A5550100001AAAAAA03", "SenderJID": "15550100001@s.whatsapp.net", "SenderName": "Synthetic Alice", "Timestamp": "2026-01-01T00:00:02Z", "FromMe": false, "Text": "line one\nline two 👋", "DisplayText": "line one\nline two 👋", "IsForwarded": false, "ForwardingScore": 0, "ReactionToID": "", "ReactionEmoji": "", "MediaType": "", "MediaCaption": "", "Filename": "", "MimeType": "", "DirectPath": "", "LocalPath": "", "DownloadedAt": "0001-01-01T00:00:00Z", "Starred": false, "StarredAt": "0001-01-01T00:00:00Z", "Edited": false, "Revoked": false, "DeletedForMe": false, "DeliveredTo": 0, "ReadBy": 0, "Snippet": ""}`

func decode[T any](t *testing.T, line string) (value T) {
	t.Helper()
	if err := json.Unmarshal([]byte(line), &value); err != nil {
		t.Fatal(err)
	}
	return value
}

func TestMessageRows(t *testing.T) {
	got, ok := decode[storedMessage](t, realMessage).row()
	want := message{ID: "3A5550100001AAAAAA03", Sender: "Synthetic Alice", Body: "line one\nline two 👋", TS: 1767225602, Kind: "text"}
	if !ok || got != want {
		t.Errorf("got %+v", got)
	}
	for line, want := range map[string]message{
		`{"MsgID":"1","MediaType":"image","MediaCaption":"look"}`:                            {ID: "1", Kind: "image", Body: "look", NoReply: true},
		`{"MsgID":"1","MediaType":"document","Filename":"a.pdf","FromMe":true}`:              {ID: "1", Kind: "document", Body: "a.pdf", Mine: true, NoReply: true},
		`{"MsgID":"1","MediaType":"contacts"}`:                                               {ID: "1", Kind: "contact", NoReply: true},
		`{"MsgID":"1","MediaType":"hologram"}`:                                               {ID: "1", Kind: "other", NoReply: true},
		`{"MsgID":"1","DisplayText":"WhatsApp voice call"}`:                                  {ID: "1", Kind: "call", Body: "WhatsApp voice call", NoReply: true},
		`{"MsgID":"1","quoted_text":"secret"}`:                                               {ID: "1", Kind: "unavailable", NoReply: true},
		`{"MsgID":"1","Text":"yes","quoted_text":"a\nb"}`:                                    {ID: "1", Kind: "text", Body: "yes", Quote: "a b"},
		`{"MsgID":"1","Text":"a\u0000\u001b[31mb","SenderJID":"15550100001@s.whatsapp.net"}`: {ID: "1", Kind: "text", Body: "a[31mb", Sender: "+15550100001"},
		`{"MsgID":"1","Text":"x","SenderJID":"99887766@lid"}`:                                {ID: "1", Kind: "text", Body: "x"},
	} {
		if got, ok := decode[storedMessage](t, line).row(); !ok || got != want {
			t.Errorf("%s gives %+v, %v", line, got, ok)
		}
	}
	for _, line := range []string{
		`{"Text":"no ID"}`,
		`{"MsgID":"1","Text":"x","Revoked":true}`,
		`{"MsgID":"1","Text":"x","DeletedForMe":true}`,
		`{"MsgID":"1","Text":"x","deleted_at":"2026-01-01T00:00:02Z"}`,
		`{"MsgID":"1","Text":"x","payload_purged_at":"2026-01-01T00:00:02Z"}`,
		`{"MsgID":"1","Text":"x","ReactionToID":"2","ReactionEmoji":"👍"}`,
		`{"MsgID":"1","diagnostic":{"kind":"unavailable","detail":"unavailable_type=view_once"}}`,
	} {
		if got, ok := decode[storedMessage](t, line).row(); ok {
			t.Errorf("%s is shown as %+v", line, got)
		}
	}
}

func TestChatRows(t *testing.T) {
	for line, want := range map[string]chat{
		`{"jid":"15550100001@s.whatsapp.net","name":"15550100001@s.whatsapp.net","unread":true}`: {ID: alice, Title: "+15550100001", Unread: 1},
		`{"jid":"120363000000000001@g.us","unread_count":-1}`:                                    {ID: team, Group: true},
		`{"jid":"99887766@lid"}`: {ID: "99887766@lid"},
	} {
		if got, ok := decode[storedChat](t, line).row(); !ok || got != want {
			t.Errorf("%s gives %+v, %v", line, got, ok)
		}
	}
	for _, id := range []string{"", "status@broadcast", "1@newsletter", "a b@s.whatsapp.net", "--chat@s.whatsapp.net extra"} {
		if _, ok := (storedChat{JID: id}).row(); ok {
			t.Errorf("%q is listed", id)
		}
	}
}

func TestMessagesThatCannotBeAnswered(t *testing.T) {
	media := `"DirectPath":"/v/synthetic","MimeType":"image/jpeg"`
	for line, want := range map[string]bool{
		`{"MsgID":"1","Text":"yes"}`:         true,
		`{"MsgID":"1","Text":" \n"}`:         false,
		`{"MsgID":"not an id","Text":"yes"}`: false,
		`{"MsgID":"1","Text":"Pick one","Buttons":[{"type":"reply","display_text":"Yes"}]}`: false,
		`{"MsgID":"1","MediaType":"image",` + media + `}`:                                   true,
		`{"MsgID":"1","MediaType":"Sticker",` + media + `}`:                                 true,
		`{"MsgID":"1","MediaType":"image","DirectPath":"/v/synthetic"}`:                     false,
		`{"MsgID":"1","MediaType":"audio","MimeType":"audio/ogg"}`:                          false,
		`{"MsgID":"1","MediaType":"location","Text":"Here",` + media + `}`:                  false,
		`{"MsgID":"1","MediaType":"contact","Text":"Ana",` + media + `}`:                    false,
		// wacli needs to know who wrote a message in a group.
		`{"MsgID":"1","Text":"yes","ChatJID":"120363000000000001@g.us"}`:                                          false,
		`{"MsgID":"1","Text":"yes","ChatJID":"120363000000000001@g.us","FromMe":true}`:                            true,
		`{"MsgID":"1","Text":"yes","ChatJID":"120363000000000001@g.us","SenderJID":"15550100001@s.whatsapp.net"}`: true,
	} {
		if got, ok := decode[storedMessage](t, line).row(); !ok || got.NoReply == want {
			t.Errorf("%s gives %+v, %v", line, got, ok)
		}
	}
}

func TestPreviews(t *testing.T) {
	for _, c := range []struct {
		row              message
		group            bool
		text, kind, name string
	}{
		{message{Kind: "text", Body: "a\nb", Sender: "Ana"}, false, "a b", "", "words"},
		{message{Kind: "text", Body: "a", Sender: "Ana"}, true, "Ana: a", "", "words in a group"},
		{message{Kind: "text", Body: "Photo"}, false, "Photo", "", "someone's own word"},
		{message{Kind: "image", Body: "look"}, false, "look", "", "a caption"},
		{message{Kind: "image", Sender: "Ana"}, false, "", "image", "an image"},
		{message{Kind: "image", Sender: "Ana"}, true, "Ana", "image", "an image in a group"},
		{message{Kind: "audio", Mine: true}, true, "", "audio", "my own"},
		{message{Kind: "call", Body: "WhatsApp voice call"}, false, "", "call", "a call"},
		{message{Kind: "unavailable"}, false, "", "unavailable", "unavailable"},
		{message{Kind: "text", Body: " \n", Sender: "Ana"}, true, "", "", "blank"},
	} {
		if text, kind := c.row.preview(c.group); text != c.text || kind != c.kind {
			t.Errorf("%s gives %q and %q", c.name, text, kind)
		}
	}
}

func TestADeletedMessageLeavesTheList(t *testing.T) {
	r := newRig(t, plan{})
	a := sample()
	a.Messages = append(a.Messages, text(left, "L1", 4, "secret"))
	store := r.store("mine", own, a)
	r.start()
	r.ask(request{Op: "existing", Gen: 1, Path: store})
	shown := func(want string) func(anyEvent) bool {
		return func(e anyEvent) bool {
			return e.Event == "chats" && slices.ContainsFunc(e.Chats, func(c chat) bool { return c.ID == left && c.Preview == want })
		}
	}
	r.expect("the message in the list", shown("Alice: secret"))
	a.Messages[len(a.Messages)-1]["Revoked"] = true
	r.store("mine", own, a)
	r.expect("the message to leave the list", shown(""))

	// Newer messages elsewhere push one out of what is read, so nothing could tell if it goes later.
	a.Messages[len(a.Messages)-1]["Revoked"] = false
	r.store("mine", own, a)
	r.expect("the message again", shown("Alice: secret"))
	for i := range previewMessages {
		a.Messages = append(a.Messages, text(alice, fmt.Sprintf("N%d", i), 5+i, "newer"))
	}
	r.store("mine", own, a)
	r.expect("the old message to leave the list", shown(""))
}

func TestOnlyTheEndOfTheAccountIsTold(t *testing.T) {
	r := newRig(t, plan{})
	a := sample()
	a.Chats = a.Chats[:2] // Without the account's own chat, whose ID is the number.
	store := r.store("mine", own, a)
	r.start()
	r.ask(request{Op: "existing", Gen: 1, Path: store})
	for _, state := range []string{"offline", "online"} {
		if e := r.event(state, 1); e.Account != "0000" {
			t.Errorf("%s names %q", state, e.Account)
		}
	}
	r.mu.Lock()
	defer r.mu.Unlock()
	if number, _, _ := strings.Cut(own, "@"); strings.Contains(r.raw.String(), number) {
		t.Error("the window got the whole number")
	}
	for jid, want := range map[string]string{own: "0000", "99887766@lid": "", "4321@s.whatsapp.net": "", "": ""} {
		if got := accountEnd(jid); got != want {
			t.Errorf("%q gives %q", jid, got)
		}
	}
}

func TestMessagesFitInOneLine(t *testing.T) {
	stored := make([]storedMessage, maxMessages)
	for i := range stored {
		stored[i] = storedMessage{MsgID: string(rune('a'+i%26)) + strings.Repeat("i", i), Text: strings.Repeat("\"", 20000)}
	}
	event, line, err := ascending(1, alice, stored)
	if err != nil || len(line) > maxLine+1 || len(event.Messages) == 0 {
		t.Fatalf("%d messages, %d bytes, %v", len(event.Messages), len(line), err)
	}
	if last := event.Messages[len(event.Messages)-1]; last.ID != "a" {
		t.Error("the newest message was dropped")
	}
	if event, _, _ := ascending(1, alice, nil); event.Messages == nil {
		t.Error("an empty chat gives null")
	}
}

func TestCutText(t *testing.T) {
	if got := clean("ação👋x", 5); got != "ação…" || oneLine(strings.Repeat("é ", 5000), 10) != "é é é é é…" {
		t.Errorf("got %q and %q", got, oneLine(strings.Repeat("é ", 5000), 10))
	}
	if !utf8.ValidString(oneLine(strings.Repeat("👋", 5000), 7)) {
		t.Error("a character was split")
	}
}

func TestReadLinesSkipsLongOnes(t *testing.T) {
	var got []string
	input := "one\n\n" + strings.Repeat("x", 200000) + "\n" + strings.Repeat("y", 100000) + "\nunfinished"
	err := readLines(strings.NewReader(input), 100000, func(line []byte) {
		if line == nil {
			got = append(got, "too long")
		} else {
			got = append(got, string(line[:1]))
		}
	})
	if want := []string{"o", "too long", "y"}; !slices.Equal(got, want) || !errors.Is(err, io.EOF) {
		t.Errorf("got %q, %v", got, err)
	}
}

func TestRefusedBeforeSending(t *testing.T) {
	for message, want := range map[string]bool{
		"request timed out in the send queue before dispatch; it was not sent":                               true,
		`unsupported send kind "text"`:                                                                       true,
		"server returned error 403":                                                                          true,
		"delegated text failed after dispatch and may still have gone through; check before retrying: x":     false,
		"delegated text failed after dispatch and may still have gone through: failed to get device list: x": false,
		"context deadline exceeded":                                                                          false,
		"":                                                                                                   false,
	} {
		if refusedBeforeSending(message) != want {
			t.Errorf("%q is not %v", message, want)
		}
	}
}

func TestMarkerIsPrivateAndChecked(t *testing.T) {
	root := filepath.Join(t.TempDir(), "live")
	if _, err := prepareRoot(root); err != nil {
		t.Fatal(err)
	}
	if err := writeMarker(root, store{path: "/a/b", owner: "OWNER"}, own); err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(root, markerName)
	if info, err := os.Lstat(path); err != nil || info.Mode().Perm() != 0o600 {
		t.Errorf("the marker has %v, %v", info.Mode(), err)
	}
	if m, err := readMarker(root); err != nil || m != (marker{1, "/a/b", own, "OWNER"}) {
		t.Errorf("got %+v, %v", m, err)
	}
	if err := os.Chmod(path, 0o644); err != nil {
		t.Fatal(err)
	}
	if _, err := readMarker(root); err == nil {
		t.Error("a marker that others can read was used")
	}
	if err := errors.Join(clearMarker(root), clearMarker(root)); err != nil {
		t.Error(err)
	}
	if err := os.Symlink("/etc/hostname", path); err != nil {
		t.Fatal(err)
	}
	if _, err := readMarker(root); err == nil || hasMarker(root) {
		t.Error("a link was used as marker")
	}
}

func TestPrepareRootRefusesALink(t *testing.T) {
	dir := t.TempDir()
	root := filepath.Join(dir, "live")
	if err := os.Symlink(dir, root); err != nil {
		t.Fatal(err)
	}
	if _, err := prepareRoot(root); err == nil {
		t.Error("a link was used as the private folder")
	}
}
