package main

import (
	"bytes"
	"encoding/json"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"reflect"
	"slices"
	"strconv"
	"strings"
	"testing"
	"time"
)

const (
	failPages = "pages.fail"
	holdPages = "pages.hold"
)

func init() {
	if filepath.Base(os.Args[0]) != helperName {
		return
	}
	input, err := io.ReadAll(os.Stdin)
	if err != nil {
		os.Exit(64)
	}
	fakeList(input)
	in, out, err := os.Pipe()
	if err != nil {
		os.Exit(64)
	}
	_, _ = out.Write(input)
	out.Close()
	os.Stdin = in
}

func fakeList(input []byte) {
	var args []string
	if json.Unmarshal(input, &args) != nil || !slices.Contains(args, "--read-only") || !slices.Contains(args, "messages") {
		return
	}
	value := func(name string) string {
		for _, arg := range args {
			if v, ok := strings.CutPrefix(arg, name+"="); ok {
				return v
			}
		}
		return ""
	}
	if value("--chat") == "" {
		return
	}
	self, _ := os.Executable()
	waitToList(filepath.Dir(self))
	a, err := readArchive(args[slices.Index(args, "--store")+1])
	if err != nil {
		return
	}
	beside := func(name string) string { return filepath.Join(filepath.Dir(self), name) }
	exists := func(name string) bool {
		_, err := os.Lstat(beside(name))
		return err == nil
	}
	appendLine(beside("calls.log"), "messages list")
	appendLine(beside("pids.log"), strconv.Itoa(os.Getpid()))
	before, after := value("--before"), value("--after")
	if before+after != "" {
		appendLine(beside("pages.log"), before+after)
		for end := time.Now().Add(5 * time.Second); exists(holdPages) && time.Now().Before(end); {
			time.Sleep(5 * time.Millisecond)
		}
		if exists(failPages) {
			os.Exit(fakeFailure("SYNTHETIC-PRIVATE page"))
		}
	}
	bound := func(text string, otherwise time.Time) time.Time {
		if text == "" {
			return otherwise
		}
		at, err := time.Parse(time.RFC3339, text)
		if err != nil {
			os.Exit(fakeFailure("unsupported time format"))
		}
		return at
	}
	low, high := bound(after, time.Unix(-1, 0)), bound(before, time.Unix(1<<40, 0))
	at := func(m map[string]any) time.Time {
		t, _ := time.Parse(time.RFC3339, m["Timestamp"].(string))
		return time.Unix(max(t.Unix(), 0), 0)
	}
	rows := slices.DeleteFunc(a.Messages, func(m map[string]any) bool {
		return m["ChatJID"] != value("--chat") || m["deleted_at"] != nil || !at(m).After(low) || !at(m).Before(high)
	})
	slices.SortStableFunc(rows, func(a, b map[string]any) int { return at(a).Compare(at(b)) })
	if !slices.Contains(args, "--asc") {
		slices.Reverse(rows)
	}
	limit, _ := strconv.Atoi(value("--limit"))
	more := len(rows) > limit
	os.Exit(fakeSuccess(map[string]any{"messages": rows[:min(len(rows), limit)], "page": map[string]any{"has_more": more}}))
}

type view struct {
	Event, Code, Chat string
	Gen, Seq          uint64
	Earlier, Later    bool
	Messages          []message
}

func (v view) ids() (ids []string) {
	for _, m := range v.Messages {
		ids = append(ids, m.ID)
	}
	return ids
}

type window struct {
	*rig
	store  string
	saved  archive
	offset int64
}

func newWindow(t *testing.T, messages []map[string]any) *window {
	t.Helper()
	w := &window{rig: newRig(t, plan{}), saved: sample()}
	w.saved.Messages = messages
	w.save()
	w.online(w.store)
	w.skip()
	return w
}

func (w *window) save() {
	w.t.Helper()
	w.store = w.rig.store("mine", own, w.saved)
}

func (w *window) skip() {
	w.mu.Lock()
	w.offset = int64(w.raw.Len())
	w.mu.Unlock()
}

func (w *window) poll() (v view, ok bool) {
	w.mu.Lock()
	defer w.mu.Unlock()
	d := json.NewDecoder(bytes.NewReader(w.raw.Bytes()[w.offset:]))
	if d.Decode(&v) != nil {
		return v, false
	}
	w.offset += d.InputOffset()
	return v, true
}

// How long a test waits for a page. The race detector makes a refused list cost a second or more, and one
// page can need several, so with it the wait starts over when the worker starts a helper. An idle worker
// starts none: a lost page still fails after answerWait. mostWait has to stay below rereadEvery, after
// which the worker reads again by itself.
const (
	answerWait = 8 * time.Second
	mostWait   = 30 * time.Second
)

// racing is set in a build with the race detector.
var racing bool

type patience struct {
	began, moved time.Time
	helpers      int
}

func (p *patience) over(now time.Time, helpers int, still time.Duration) bool {
	if racing && helpers != p.helpers {
		p.moved, p.helpers = now, helpers
	}
	return now.Sub(p.moved) > still || now.Sub(p.began) > mostWait
}

// arrives waits for a page or an error, and gives up when nothing has moved for this long.
func (w *window) arrives(still time.Duration) (view, bool) {
	helpers := func() int { return len(w.log("pids.log")) }
	now := time.Now()
	for p := (patience{now, now, helpers()}); ; time.Sleep(10 * time.Millisecond) {
		for {
			v, ok := w.poll()
			if !ok {
				break
			}
			if v.Event == "messages" || v.Event == "error" {
				return v, true
			}
		}
		if p.over(time.Now(), helpers(), still) {
			return view{}, false
		}
	}
}

func (w *window) answer() view {
	w.t.Helper()
	v, ok := w.arrives(answerWait)
	if !ok {
		w.t.Fatal("no page and no error")
	}
	return v
}

func (w *window) silent() {
	w.t.Helper()
	for end := time.Now().Add(250 * time.Millisecond); time.Now().Before(end); time.Sleep(5 * time.Millisecond) {
		if v, ok := w.poll(); ok && (v.Event == "messages" || v.Event == "error") {
			w.t.Fatalf("got %s %q for %q with %d messages, wanted nothing", v.Event, v.Code, v.Chat, len(v.Messages))
		}
	}
}

func (w *window) page(op string) view {
	w.t.Helper()
	w.ask(request{Op: op, Gen: 1, Chat: alice})
	v := w.answer()
	if v.Event != "messages" || v.Chat != alice || v.Gen != 1 || len(v.Messages) > maxMessages {
		w.t.Fatalf("%s gives %s %q for %q with %d messages", op, v.Event, v.Code, v.Chat, len(v.Messages))
	}
	return v
}

// again takes the page that the worker sends once more after a send. Left unread, it could pass for
// the answer to the next step.
func (w *window) again(page view) {
	w.t.Helper()
	if v := w.answer(); !reflect.DeepEqual(v, page) {
		w.t.Fatalf("a send changed the page: got %s %q with %d messages", v.Event, v.Code, len(v.Messages))
	}
}

func (w *window) flag(name string) (clear func()) {
	path := filepath.Join(w.dir, name)
	if err := os.WriteFile(path, nil, 0o600); err != nil {
		w.t.Fatal(err)
	}
	return func() { _ = os.Remove(path) }
}

func (w *window) shown() (ids []string) {
	rows := slices.Clone(w.saved.Messages)
	slices.SortStableFunc(rows, func(a, b map[string]any) int {
		return a["Timestamp"].(time.Time).Compare(b["Timestamp"].(time.Time))
	})
	for _, m := range rows {
		if m["ChatJID"] == alice && m["Revoked"] == nil && m["ReactionToID"] == nil && m["deleted_at"] == nil {
			ids = append(ids, m["MsgID"].(string))
		}
	}
	return ids
}

func (w *window) walk(whileReading func(step int)) (steps int) {
	w.t.Helper()
	want := w.shown()
	w.ask(request{Op: "refresh", Gen: 1})
	v := w.answer()
	if v.Later {
		w.t.Fatal("the walk starts in history")
	}
	read := v.ids()
	for v.Earlier {
		if steps++; steps > len(want) {
			w.t.Fatal("older never reaches the start")
		}
		v = w.page(opOlder)
		if !v.Later {
			w.t.Fatal("an older page claims to be the latest")
		}
		read = append(v.ids(), read...)
		whileReading(steps)
	}
	if !slices.Equal(read, want) {
		w.t.Fatalf("going back read %d messages of %d, or not in order", len(read), len(want))
	}
	want = w.shown()
	read = v.ids()
	for back := 0; v.Later; {
		if back++; back > len(want) {
			w.t.Fatal("newer never reaches the end")
		}
		v = w.page(opNewer)
		ids := v.ids()
		if !v.Later {
			if len(ids) == 0 || !slices.Contains(want, ids[0]) {
				w.t.Fatal("the latest page is empty or unknown")
			}
			from := slices.Index(want, ids[0])
			if from > len(read) {
				w.t.Fatalf("%d messages are missing before the latest page", from-len(read))
			}
			read = read[:from]
		} else if !v.Earlier {
			w.t.Fatal("a newer page claims to be the start")
		}
		read = append(read, ids...)
	}
	if !slices.Equal(read, want) {
		w.t.Fatalf("going forward read %d messages of %d, or not in order", len(read), len(want))
	}
	return steps
}

func numbered(count int, make func(i int) map[string]any) (rows []map[string]any) {
	for i := range count {
		rows = append(rows, make(i))
	}
	return rows
}

func plain(i int) map[string]any {
	return text(alice, fmt.Sprintf("M%d", i), i, fmt.Sprintf("text %d", i))
}

func TestHistoryReachesEveryMessageOnce(t *testing.T) {
	for name, messages := range map[string][]map[string]any{
		"one page exactly": numbered(maxMessages, plain),
		"one more":         numbered(maxMessages+1, plain),
		"two pages":        numbered(2*maxMessages, plain),
		"shared seconds": numbered(1257, func(i int) map[string]any {
			second := i / 7
			if i > 300 && i < 850 {
				second = 100
			}
			return text(alice, fmt.Sprintf("M%d", i), second, "x")
		}),
		"one second": numbered(700, func(i int) map[string]any { return text(alice, fmt.Sprintf("M%d", i), 5, "x") }),
		"no time": numbered(450, func(i int) map[string]any {
			m := plain(i)
			if i < 230 {
				m["Timestamp"] = time.Time{}
			}
			return m
		}),
		"hidden and other chats": numbered(1500, func(i int) map[string]any {
			m := plain(i)
			switch {
			case i > 200 && i < 900 || i%9 == 0:
				m["ReactionToID"], m["ReactionEmoji"] = "M1", "👍"
			case i%5 == 0:
				m["Revoked"] = true
			case i%7 == 0:
				m["ChatJID"] = team
			}
			return m
		}),
		// Every read parses all of these, so they leave out the copy that the worker ignores.
		"long texts": numbered(110, func(i int) map[string]any {
			return text(alice, fmt.Sprintf("M%d", i), i/3, strings.Repeat("\"", 500+(i*7919)%30000), "DisplayText", "")
		}),
	} {
		t.Run(name, func(t *testing.T) {
			w := newWindow(t, messages)
			w.walk(func(step int) {
				if step == 1 {
					w.saved.Messages = append(w.saved.Messages, text(alice, "NEW", 5000, "arrived meanwhile"))
					w.save()
				}
			})
		})
	}
}

// A worker with nothing to do must not pass for a busy one, or a lost page would take mostWait to fail.
func TestALostPageIsNotWaitedFor(t *testing.T) {
	w := newWindow(t, numbered(10, plain))
	w.page(opLatest)
	w.ask(request{Op: opOlder, Gen: 1, Chat: "nobody"}) // The worker drops this without a word.
	began := time.Now()
	if v, ok := w.arrives(2 * time.Second); ok {
		t.Errorf("got %s %q for %q", v.Event, v.Code, v.Chat)
	}
	if took := time.Since(began); took >= mostWait {
		t.Errorf("gave up after %s", took)
	}
}

func TestOnlyAMovingWorkerGetsMoreTime(t *testing.T) {
	for name, c := range map[string]struct {
		moves       int // The worker starts a helper in each second up to this one.
		plain, race int // The second in which the wait ends.
	}{
		"idle":       {0, 9, 9},
		"then stuck": {4, 9, 13},
		"never done": {99, 9, 31},
	} {
		want := c.plain
		if racing {
			want = c.race
		}
		var start time.Time
		p, second := patience{began: start, moved: start}, 0
		for !p.over(start.Add(time.Duration(second)*time.Second), min(second, c.moves), answerWait) {
			second++
		}
		if second != want {
			t.Errorf("%s: the wait ends in second %d, not %d", name, second, want)
		}
	}
}

func TestHistoryStaysInPlace(t *testing.T) {
	w := newWindow(t, numbered(650, plain))
	if v := w.page(opNewer); v.Later || !v.Earlier || v.Messages[199].ID != "M649" {
		t.Fatal("newer left the latest page")
	}
	w.page(opOlder)
	v := w.page(opOlder)
	if v.Messages[0].ID != "M50" || v.Messages[199].ID != "M249" {
		t.Fatalf("the page goes from %s to %s", v.Messages[0].ID, v.Messages[199].ID)
	}
	w.saved.Messages = append(w.saved.Messages, text(alice, "NEW", 700, "new"))
	w.save()
	w.silent()
	w.ask(request{Op: "refresh", Gen: 1})
	if again := w.answer(); !slices.Equal(again.Messages, v.Messages) || !again.Earlier || !again.Later {
		t.Error("refresh moved the page")
	}

	w.saved.Messages[100]["Revoked"] = true
	w.saved.Messages[101]["Text"] = "edited"
	w.save()
	if v = w.answer(); len(v.Messages) != 199 || v.Messages[50].Body != "edited" {
		t.Error("the page does not show an edit and a deletion")
	}
	at := time.Unix(1767226000, 0).UTC()
	for _, i := range []int{50, 51, 249} {
		w.saved.Messages[i]["deleted_at"] = at
	}
	w.save()
	if v = w.answer(); len(v.Messages) != 196 || v.Messages[0].ID != "M52" || v.Messages[195].ID != "M248" {
		t.Error("the page kept deleted messages at its edges")
	}
	for i := 52; i < 249; i++ {
		w.saved.Messages[i]["deleted_at"] = at
	}
	w.save()
	if v = w.answer(); len(v.Messages) != 0 || !v.Earlier || !v.Later {
		t.Errorf("a page without messages is %+v", v)
	}
	if v = w.page(opOlder); v.Earlier || len(v.Messages) != 50 || v.Messages[49].ID != "M49" {
		t.Error("older stopped at the deleted messages")
	}
	if v = w.page(opNewer); v.Messages[0].ID != "M250" {
		t.Errorf("newer went on from %s", v.Messages[0].ID)
	}
	if v = w.page(opLatest); v.Later || v.Messages[199].ID != "NEW" {
		t.Error("latest is not the latest page")
	}
	w.saved.Messages = append(w.saved.Messages, text(alice, "NEWER", 701, "newer"))
	w.save()
	if v = w.answer(); v.Later || v.Messages[199].ID != "NEWER" {
		t.Error("the latest page no longer follows the chat")
	}
}

func TestHistoryThatArrivesLate(t *testing.T) {
	messages := numbered(500, plain)
	w := newWindow(t, messages[300:])
	if v := w.page(opOlder); v.Earlier || v.Later || len(v.Messages) != 200 {
		t.Fatal("the start is not known")
	}
	w.saved.Messages = messages
	w.save()
	if v := w.answer(); !v.Earlier || v.Later || v.Messages[0].ID != "M300" {
		t.Fatal("the earlier messages were not noticed")
	}
	w.page(opOlder)
	if v := w.page(opOlder); v.Earlier || v.Messages[0].ID != "M0" {
		t.Fatal("the start was not reached")
	}
	w.saved.Messages = append(numbered(20, func(i int) map[string]any {
		return text(alice, fmt.Sprintf("E%d", i), i-50, "even earlier")
	}), messages...)
	w.save()
	if v := w.answer(); !v.Earlier || v.Messages[0].ID != "M0" {
		t.Fatal("a page at the start did not notice earlier messages")
	}
	if v := w.page(opOlder); v.Earlier || len(v.Messages) != 20 {
		t.Error("the earlier messages were not read")
	}
}

func TestOnlyReactionsBeforeTheStart(t *testing.T) {
	w := newWindow(t, numbered(1000, func(i int) map[string]any {
		m := plain(i)
		if i < 800 {
			m["ReactionToID"] = "M900"
		}
		return m
	}))
	if v := w.page(opOlder); v.Earlier || v.Later || len(v.Messages) != 200 {
		t.Errorf("got %d messages, earlier %v, later %v", len(v.Messages), v.Earlier, v.Later)
	}
}

func TestRepliesFollowThePage(t *testing.T) {
	w := newWindow(t, numbered(450, plain))
	seq, page := uint64(0), w.page(opLatest)
	reply := func(id, code string) {
		t.Helper()
		seq++
		w.ask(request{Op: "send", Gen: 1, Chat: alice, Body: "re " + id, Reply: id, Seq: seq})
		if code != "" {
			w.failure(code, 1, seq)
			return
		}
		if e := w.event("sent", 1); e.Seq != seq {
			t.Errorf("sent is %+v", e)
		}
		w.again(page)
	}
	reply("M449", "")
	reply("M100", codeSendFailed)
	w.skip()
	page = w.page(opOlder)
	reply("M100", "")
	reply("M449", codeSendFailed)
	w.skip()
	w.saved.Messages[101]["MediaType"] = "image"
	w.save()
	if v := w.answer(); v.Messages[51].ID != "M101" || v.Messages[51].Kind != "image" || !v.Messages[51].NoReply {
		t.Fatal("a photo that cannot be quoted is not marked")
	}
	reply("M101", codeSendFailed)
	w.skip()
	page = w.page(opLatest)
	reply("M449", "")
	reply("M100", codeSendFailed)
	if want := []string{"re M449", "re M100", "re M449"}; !slices.Equal(w.sends(), want) {
		t.Errorf("WhatsApp got %q", w.sends())
	}
}

func TestAPageThatFailsChangesNothing(t *testing.T) {
	w := newWindow(t, numbered(650, plain))
	page := w.page(opOlder)
	repair := w.flag(failPages)
	for range readFailures + 2 {
		w.ask(request{Op: opOlder, Gen: 1, Chat: alice})
		if v := w.answer(); v.Event != "error" || v.Code != codeHistory || v.Chat != alice || v.Gen != 1 || v.Seq != 0 {
			t.Fatalf("got %+v", v)
		}
	}
	w.mu.Lock()
	if bytes.Contains(w.raw.Bytes(), []byte(`"seq"`)) {
		t.Error("the error has a seq")
	}
	w.mu.Unlock()
	repair()
	w.ask(request{Op: "send", Gen: 1, Chat: alice, Body: "still here", Reply: "M300", Seq: 1})
	eventually(t, "the reply was not sent", func() bool {
		v, ok := w.poll()
		return ok && v.Event == "sent"
	})
	w.again(page)
	if v := w.page(opOlder); v.Messages[199].ID != "M249" {
		t.Errorf("the next page ends with %s", v.Messages[199].ID)
	}
}

// Waiting for one more line only works if a log that is not there yet has none.
func TestALogStartsWithoutLines(t *testing.T) {
	r := &rig{t: t, dir: t.TempDir()}
	for want := range 3 {
		if got := r.log("pages.log"); len(got) != want {
			t.Errorf("after %d lines the log is %q", want, got)
		}
		appendLine(filepath.Join(r.dir, "pages.log"), "a page")
	}
}

func TestOnePageAtATime(t *testing.T) {
	w := newWindow(t, append(numbered(850, plain), text(team, "T1", 1, "team")))
	loading := func(op string) (release func()) {
		t.Helper()
		started := len(w.log("pages.log"))
		release = w.flag(holdPages)
		w.ask(request{Op: op, Gen: 1, Chat: alice})
		eventually(t, "no page is loading", func() bool {
			return len(w.log("pages.log")) > started
		})
		return release
	}
	release := loading(opOlder)
	for range 3 {
		w.ask(request{Op: opOlder, Gen: 1, Chat: alice})
	}
	w.ask(request{Op: opNewer, Gen: 1, Chat: alice})
	w.ask(request{Op: "available", Gen: 7})
	w.event("available", 7)
	release()
	if v := w.answer(); v.Messages[199].ID != "M649" {
		t.Errorf("the page ends with %s", v.Messages[199].ID)
	}
	w.silent()

	release = loading(opOlder)
	w.ask(request{Op: opLatest, Gen: 1, Chat: alice})
	w.ask(request{Op: "available", Gen: 8})
	w.event("available", 8)
	release()
	if v := w.answer(); v.Later || v.Messages[199].ID != "M849" {
		t.Error("latest did not replace the page that was loading")
	}
	w.silent()

	release = loading(opOlder)
	w.ask(request{Op: "open", Gen: 1, Chat: team})
	w.ask(request{Op: "available", Gen: 9})
	w.event("available", 9)
	release()
	if v := w.answer(); v.Chat != team || v.Earlier || v.Later || len(v.Messages) != 1 {
		t.Errorf("got %d messages of %q", len(v.Messages), v.Chat)
	}
	w.silent()
	w.ask(request{Op: opOlder, Gen: 1, Chat: alice})
	if v := w.answer(); v.Code != codeHistory || v.Chat != alice {
		t.Errorf("a page of a closed chat gives %+v", v)
	}
	w.ask(request{Op: opOlder, Gen: 2, Chat: team})
	w.ask(request{Op: opOlder, Gen: 1})
	w.silent()
}

func TestOpeningStartsAtTheLatestPage(t *testing.T) {
	w := newWindow(t, append(numbered(450, plain), text(team, "T1", 1, "team")))
	latest := func(v view) {
		t.Helper()
		if v.Chat != alice || v.Later || !v.Earlier || len(v.Messages) != 200 || v.Messages[199].ID != "M449" {
			t.Errorf("got %d messages of %q, later is %v", len(v.Messages), v.Chat, v.Later)
		}
	}
	w.page(opOlder)
	w.ask(request{Op: "open", Gen: 1, Chat: alice})
	latest(w.answer())
	w.page(opOlder)
	w.ask(request{Op: "open", Gen: 1, Chat: team})
	w.answer()
	w.ask(request{Op: "open", Gen: 1, Chat: alice})
	latest(w.answer())
	w.page(opOlder)
	w.ask(request{Op: "reconnect", Gen: 2})
	v := w.answer()
	latest(v)
	if v.Gen != 2 {
		t.Errorf("gen is %d", v.Gen)
	}
	w.ask(request{Op: opOlder, Gen: 1, Chat: alice})
	w.silent()
}

func TestAPageOfNothing(t *testing.T) {
	w := newWindow(t, nil)
	for _, op := range []string{opOlder, opNewer, opLatest} {
		if v := w.page(op); v.Messages == nil || len(v.Messages) != 0 || v.Earlier || v.Later {
			t.Errorf("%s gives %+v", op, v)
		}
	}
}

func TestNewerJoinsUpWithLongTexts(t *testing.T) {
	long := func(i int) map[string]any {
		return text(alice, fmt.Sprintf("M%d", i), i, strings.Repeat("x", 25700), "DisplayText", "")
	}
	w := newWindow(t, numbered(63, long))
	before := w.page(opOlder).ids()
	for i := range 5 {
		w.saved.Messages = append(w.saved.Messages, long(63+i))
	}
	w.save()
	v := w.page(opNewer)
	all := w.shown()
	if start := slices.Index(all, v.ids()[0]); start > slices.Index(all, before[len(before)-1])+1 {
		t.Errorf("newer went from %s to %s", before[len(before)-1], v.ids()[0])
	}
	for range 3 {
		if v.Later {
			v = w.page(opNewer)
		}
	}
	if v.Later || v.Messages[len(v.Messages)-1].ID != "M67" {
		t.Error("newer did not reach the latest page")
	}
}
