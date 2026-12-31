package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"io/fs"
	"net"
	"os"
	"os/exec"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"sync"
	"syscall"
	"testing"
	"time"
)

// anyEvent holds the fields of every event.
type anyEvent struct {
	Event    string
	Gen      uint64
	Code     string
	Chat     string
	Seq      uint64
	QR       string
	ID       string
	Managed  bool
	Account  string
	Last     bool
	Chats    []chat
	Messages []message

	Part      uint64
	More      bool
	Truncated bool
}

// rig is a worker with its own folders and helper.
type rig struct {
	t        *testing.T
	dir      string // The executables and their logs.
	home     string
	root     string
	in       io.WriteCloser
	events   chan anyEvent
	finished chan struct{}
	mu       sync.Mutex
	raw      bytes.Buffer // Everything the window got.
}

func newRig(t *testing.T, p plan) *rig {
	t.Helper()
	return rigWith(t, p, "")
}

// realRig is a rig with the pinned wacli as its helper.
func realRig(t *testing.T) *rig {
	t.Helper()
	built := os.Getenv("WBLOOD_TEST_WACLI")
	if built == "" {
		t.Skip("WBLOOD_TEST_WACLI is not set")
	}
	return rigWith(t, plan{}, built)
}

// rigWith copies helper into the rig, or this test binary if helper is empty.
func rigWith(t *testing.T, p plan, helper string) *rig {
	t.Helper()
	t.Parallel()
	self, err := os.Executable()
	if err != nil {
		t.Fatal(err)
	}
	if helper == "" {
		helper = self
	}
	// t.TempDir would make socket paths too long for macOS.
	dir, err := os.MkdirTemp("/tmp", "wbc-")
	if err != nil {
		t.Fatal(err)
	}
	t.Cleanup(func() { os.RemoveAll(dir) })
	dir, _ = filepath.EvalSymlinks(dir)
	r := &rig{t: t, dir: dir, home: filepath.Join(dir, "h"), events: make(chan anyEvent, 1024), finished: make(chan struct{})}
	r.root = liveRoot(r.home)
	if err := errors.Join(os.Mkdir(r.home, 0o700), place(self, filepath.Join(dir, workerName)), place(helper, filepath.Join(dir, helperName))); err != nil {
		t.Fatal(err)
	}
	r.plan(p)
	return r
}

// start runs the worker in this process, so that the race detector and coverage see it.
func (r *rig) start() *worker {
	fromWindow, in := io.Pipe()
	fromWorker, out := io.Pipe()
	r.in = in
	w := newWorker(filepath.Join(r.dir, workerName), r.root, out)
	go w.read(fromWindow)
	go r.collect(fromWorker)
	go func() {
		w.run()
		out.Close()
		close(r.finished)
	}()
	r.t.Cleanup(func() {
		in.Close()
		select {
		case <-r.finished:
		case <-time.After(15 * time.Second):
			r.t.Error("the worker did not stop")
		}
		r.gone()
		if refused, _ := os.ReadFile(filepath.Join(r.dir, "refused.log")); len(refused) > 0 {
			r.t.Errorf("the worker ran %q without --read-only", refused)
		}
		r.mu.Lock()
		defer r.mu.Unlock()
		if bytes.Contains(r.raw.Bytes(), []byte("SYNTHETIC-PRIVATE")) {
			r.t.Error("the text of a helper's error reached the window")
		}
	})
	return w
}

func (r *rig) collect(from io.Reader) {
	_ = readLines(from, maxLine, func(line []byte) {
		r.mu.Lock()
		r.raw.Write(line)
		r.mu.Unlock()
		var event anyEvent
		if line == nil || json.Unmarshal(line, &event) != nil {
			event.Event = "not an event"
		}
		r.events <- event
	})
	close(r.events)
}

func (r *rig) plan(p plan) {
	r.t.Helper()
	data, _ := json.Marshal(p)
	if err := os.WriteFile(filepath.Join(r.dir, "plan.json"), data, 0o600); err != nil {
		r.t.Fatal(err)
	}
}

func (r *rig) store(name, account string, a archive) string {
	r.t.Helper()
	path := filepath.Join(r.dir, name)
	if err := writeStore(path, account, a); err != nil {
		r.t.Fatal(err)
	}
	return path
}

func (r *rig) ask(request request) {
	line, _ := json.Marshal(request)
	_, _ = r.in.Write(append(line, '\n'))
}

func (r *rig) next() (anyEvent, bool) {
	r.t.Helper()
	select {
	case event, open := <-r.events:
		return event, open
	case <-time.After(10 * time.Second):
		r.t.Fatal("no event in 10 seconds")
		return anyEvent{}, false
	}
}

// expect returns the next event that matches. An error event that does not match is a failure.
func (r *rig) expect(what string, match func(anyEvent) bool) anyEvent {
	r.t.Helper()
	for {
		event, open := r.next()
		if !open {
			r.t.Fatalf("the worker stopped before %s", what)
		}
		if match(event) {
			return event
		}
		if event.Event == "error" || event.Event == "not an event" {
			r.t.Fatalf("got %+v before %s", event, what)
		}
	}
}

func (r *rig) event(name string, gen uint64) anyEvent {
	r.t.Helper()
	return r.expect(name, func(e anyEvent) bool { return e.Event == name && e.Gen == gen })
}

func (r *rig) failure(code string, gen, seq uint64) anyEvent {
	r.t.Helper()
	return r.expect(fmt.Sprintf("%s for %d", code, seq), func(e anyEvent) bool {
		return e.Event == "error" && e.Code == code && e.Gen == gen && e.Seq == seq
	})
}

// quiet fails if anything but a list arrives soon.
func (r *rig) quiet() {
	r.t.Helper()
	deadline := time.After(300 * time.Millisecond)
	for {
		select {
		case event := <-r.events:
			if event.Event != "chats" && event.Event != "messages" {
				r.t.Fatalf("got %+v, wanted nothing", event)
			}
		case <-deadline:
			return
		}
	}
}

func (r *rig) log(name string) []string {
	data, _ := os.ReadFile(filepath.Join(r.dir, name))
	if len(data) == 0 {
		return nil // Split would find one empty line.
	}
	return strings.Split(strings.TrimSuffix(string(data), "\n"), "\n")
}

func (r *rig) count(command string) (n int) {
	for _, line := range r.log("calls.log") {
		if line == command {
			n++
		}
	}
	return n
}

func (r *rig) sends() (bodies []string) {
	for _, line := range r.log("sends.log") {
		var sent ownerRequest
		if json.Unmarshal([]byte(line), &sent) == nil {
			bodies = append(bodies, sent.Message)
		}
	}
	return bodies
}

func eventually(t *testing.T, what string, check func() bool) {
	t.Helper()
	for end := time.Now().Add(8 * time.Second); !check(); time.Sleep(10 * time.Millisecond) {
		if time.Now().After(end) {
			t.Fatal(what)
		}
	}
}

// gone waits until no helper of this rig is running.
func (r *rig) gone() {
	r.t.Helper()
	eventually(r.t, "a helper is still running", func() bool {
		return !slices.ContainsFunc(r.log("pids.log"), func(line string) bool {
			pid, err := strconv.Atoi(line)
			return err == nil && syscall.Kill(pid, 0) == nil
		})
	})
}

// owner runs the fake sync outside the worker, like a user's own `wacli sync --follow`.
func (r *rig) owner(store string) (stop func()) {
	r.t.Helper()
	cmd := exec.Command(filepath.Join(r.dir, helperName))
	args, _ := json.Marshal([]string{"--store", store, "sync"})
	cmd.Stdin = bytes.NewReader(args)
	if err := cmd.Start(); err != nil {
		r.t.Fatal(err)
	}
	var once sync.Once
	stop = func() {
		once.Do(func() {
			_ = cmd.Process.Signal(syscall.SIGTERM)
			_ = cmd.Wait()
		})
	}
	r.t.Cleanup(stop)
	eventually(r.t, "the other sync did not start", func() bool {
		conn, err := net.Dial("unix", filepath.Join(store, helperSocket))
		if err == nil {
			conn.Close()
		}
		return err == nil
	})
	return stop
}

// play sends the fake sync an event from WhatsApp.
func (r *rig) play(store, what string) {
	r.t.Helper()
	conn, err := net.Dial("unix", filepath.Join(store, helperSocket))
	if err != nil {
		r.t.Fatal(err)
	}
	defer conn.Close()
	_ = json.NewEncoder(conn).Encode(ownerRequest{Kind: "test", Message: what})
	_, _ = io.Copy(io.Discard, conn)
}

// online opens an existing store with gen 1 and selects a chat.
func (r *rig) online(store string) {
	r.t.Helper()
	r.start()
	r.ask(request{Op: "existing", Gen: 1, Path: store})
	r.event("online", 1)
	r.ask(request{Op: "open", Gen: 1, Chat: alice})
	r.event("messages", 1)
}

func (r *rig) folders() (names []string) {
	entries, _ := os.ReadDir(r.root)
	for _, entry := range entries {
		names = append(names, entry.Name())
	}
	return names
}

func TestPairLinksOpensSendsResumesAndLogsOut(t *testing.T) {
	r := newRig(t, plan{Codes: []string{"QR-1", "QR-2"}, Scanned: true})
	r.start()
	r.ask(request{Op: "available"})
	if r.event("available", 0).Last {
		t.Error("a first run has a last account")
	}
	if _, err := os.Lstat(filepath.Dir(r.root)); !errors.Is(err, fs.ErrNotExist) {
		t.Error("available made a folder")
	}
	r.ask(request{Op: "pair", Gen: 1})
	for _, want := range []string{"QR-1", "QR-2"} {
		if e, _ := r.next(); e.Event != "qr" || e.QR != want || e.Gen != 1 {
			t.Fatalf("got %+v, want code %s", e, want)
		}
	}
	if e, _ := r.next(); e.Event != "offline" || !e.Managed {
		t.Fatalf("got %+v after the codes, want offline", e)
	}
	if !r.event("online", 1).Managed {
		t.Error("a paired store is not managed")
	}
	r.ask(request{Op: "open", Gen: 1, Chat: alice})
	rows := r.event("messages", 1).Messages
	if len(rows) != 2 || rows[0].ID != first || rows[1].ID != "A2" {
		t.Fatalf("messages are %+v", rows)
	}
	r.ask(request{Op: "send", Gen: 1, Chat: alice, Body: "hi", Reply: first, Seq: 1})
	if e := r.event("sent", 1); e.ID != "3EB01" || e.Seq != 1 || e.Chat != alice {
		t.Errorf("sent is %+v", e)
	}

	r.ask(request{Op: "cancel", Gen: 1})
	r.event("closed", 1)
	r.gone()
	r.ask(request{Op: "resume", Gen: 2})
	r.event("online", 2)
	r.ask(request{Op: "logout", Gen: 2})
	r.event("closed", 2)
	r.ask(request{Op: "available", Gen: 2})
	if r.event("available", 2).Last {
		t.Error("the account is still offered after logout")
	}
	folders := r.folders()
	if len(folders) != 2 || !managedName.MatchString(folders[1]) {
		t.Fatalf("folders are %q", folders)
	}
	if _, err := os.Stat(filepath.Join(r.root, folders[1], "wacli.db")); err != nil {
		t.Error("logout deleted the saved chats")
	}
	if r.count("auth") != 1 || r.count("auth logout") != 1 || r.count("send text") != 0 {
		t.Errorf("commands were %q", r.log("calls.log"))
	}
	environment := strings.Join(r.log("environ.log"), "\n")
	for _, want := range []string{"HOME=" + r.root + "/.home", "WACLI_DEVICE_LABEL=WhatsBlood"} {
		if !strings.Contains(environment, want) {
			t.Errorf("the helper ran without %s", want)
		}
	}
	if strings.Contains(environment, "HOME="+os.Getenv("HOME")+"\n") {
		t.Error("the helper got the user's home folder")
	}
}

func TestPairWithoutAPhoneLeavesNothing(t *testing.T) {
	for name, c := range map[string]struct {
		plan   plan
		code   string
		cancel bool
	}{
		"expired":  {plan: plan{Codes: []string{"QR"}}, code: codeExpired},
		"no code":  {plan: plan{}, code: codeExpired},
		"canceled": {plan: plan{Codes: []string{}}, cancel: true},
		// wacli logs the refusal, and may end with it before or after that.
		"outdated in the log":   {plan: plan{Codes: []string{"QR"}, AuthLog: outdatedLog}, code: codeOutdated},
		"outdated in the error": {plan: plan{AuthError: "WhatsApp client outdated; update wacli and try again"}, code: codeOutdated},
		"outdated at login":     {plan: plan{AuthError: "WhatsApp client is outdated; update wacli and try again"}, code: codeOutdated},
		// wacli's own words for each, from internal/wa/client.go.
		"passkey request":      {plan: plan{Codes: []string{"QR"}, AuthError: "WhatsApp requires passkey verification, which wacli cannot safely complete yet; preserve any existing authenticated store and check for an updated wacli release"}, code: codePasskey},
		"passkey confirmation": {plan: plan{Codes: []string{"QR"}, AuthError: "WhatsApp requires passkey confirmation, which wacli cannot safely complete yet; preserve any existing authenticated store and check for an updated wacli release"}, code: codePasskey},
		"no linked devices":    {plan: plan{Codes: []string{"QR"}, AuthError: "QR scanned, but multi-device is not enabled on the phone"}, code: codePhoneUnsupported},
		"quoted passkey":       {plan: plan{AuthError: "QR pairing failed: SYNTHETIC-PRIVATE WhatsApp requires passkey verification, "}, code: codeFailed},
		"quoted phone":         {plan: plan{AuthError: "QR pairing failed: QR scanned, but multi-device is not enabled on the phone"}, code: codeFailed},
		"another refusal":      {plan: plan{AuthError: "SYNTHETIC-PRIVATE QR pairing failed: client outdated"}, code: codeFailed},
	} {
		t.Run(name, func(t *testing.T) {
			r := newRig(t, c.plan)
			r.start()
			r.ask(request{Op: "pair", Gen: 5})
			if c.cancel {
				eventually(t, "pairing did not start", func() bool { return r.count("auth") == 1 })
				r.ask(request{Op: "cancel", Gen: 5})
				r.event("closed", 5)
			} else {
				r.failure(c.code, 5, 0)
			}
			eventually(t, "the folder of a failed attempt is still there", func() bool {
				return slices.Equal(r.folders(), []string{".home"})
			})
			r.ask(request{Op: "resume", Gen: 6})
			r.failure(codeInvalid, 6, 0)
		})
	}
}

func TestPairKeepsAFolderThatOnceConnected(t *testing.T) {
	r := newRig(t, plan{Codes: []string{"QR"}, Scanned: true, NoDevice: true})
	r.start()
	r.ask(request{Op: "pair", Gen: 1})
	r.failure(codeFailed, 1, 0)
	if len(r.folders()) != 2 {
		t.Errorf("folders are %q", r.folders())
	}
}

func TestDiscardLeavesAReplacementAlone(t *testing.T) {
	r := newRig(t, plan{})
	if _, err := prepareRoot(r.root); err != nil {
		t.Fatal(err)
	}
	made, err := newStore(r.root)
	if err != nil {
		t.Fatal(err)
	}
	aside := made.path + "-aside"
	if err := errors.Join(os.Rename(made.path, aside), writeStore(made.path, own, sample())); err != nil {
		t.Fatal(err)
	}
	made.discard()
	if _, err := os.Stat(filepath.Join(made.path, "session.db")); err != nil {
		t.Error("the folder that took its place was emptied")
	}
	if err := errors.Join(os.RemoveAll(made.path), os.Rename(aside, made.path), writeStore(made.path, "", sample())); err != nil {
		t.Fatal(err)
	}
	made.discard()
	if _, err := os.Lstat(made.path); !errors.Is(err, fs.ErrNotExist) {
		t.Error("the folder is still there")
	}
}

func TestSendOutcomes(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	r.online(store)
	send := func(body string, seq uint64, chat, reply string) {
		r.ask(request{Op: "send", Gen: 1, Chat: chat, Body: body, Seq: seq, Reply: reply})
	}
	for i, c := range []struct{ body, chat, reply, code string }{
		{"refuse", alice, "", codeSendFailed},
		{"lose", alice, "", codeUncertain},
		{"strange", alice, "", codeUncertain},
		{"no id", alice, "", codeUncertain},
		{"to another chat", team, "", codeSendFailed},
		{"to nobody we know", "15550109999@s.whatsapp.net", "", codeSendFailed},
		{"unknown reply", alice, "T1", codeSendFailed},
		{" \n", alice, "", codeSendFailed},
	} {
		send(c.body, uint64(i+1), c.chat, c.reply)
		if e := r.failure(c.code, 1, uint64(i+1)); e.Chat != c.chat {
			t.Errorf("%q failed for chat %q", c.body, e.Chat)
		}
	}
	send("once", 100, alice, first)
	send("once", 100, alice, first)
	r.event("sent", 1)
	r.quiet()
	r.ask(request{Op: "send", Gen: 9, Chat: alice, Body: "stale", Seq: 100})
	r.failure(codeSendFailed, 9, 100)
	// A window that starts counting again after a reconnect loses nothing.
	r.ask(request{Op: "reconnect", Gen: 2})
	r.event("online", 2)
	r.ask(request{Op: "refresh", Gen: 2}) // The first list can come before online.
	if got := r.event("messages", 2); got.Chat != alice {
		t.Errorf("reconnect opened %q", got.Chat)
	}
	r.ask(request{Op: "send", Gen: 2, Chat: alice, Body: "again", Seq: 100})
	r.event("sent", 2)
	if want := []string{"refuse", "lose", "strange", "no id", "once", "again"}; !slices.Equal(r.sends(), want) {
		t.Errorf("WhatsApp got %q, want %q", r.sends(), want)
	}
	var sent ownerRequest
	_ = json.Unmarshal([]byte(r.log("sends.log")[4]), &sent)
	if sent.Version != 1 || sent.To != alice || sent.ReplyTo != first || !sent.NoPreview || sent.DeadlineMS == 0 {
		t.Errorf("the request was %+v", sent)
	}
}

func TestStoppingDuringASend(t *testing.T) {
	r := newRig(t, plan{})
	r.online(r.store("mine", own, sample()))
	r.ask(request{Op: "send", Gen: 1, Chat: alice, Body: "slow", Seq: 1})
	r.ask(request{Op: "send", Gen: 1, Chat: alice, Body: "next", Seq: 2})
	eventually(t, "nothing was sent", func() bool { return len(r.sends()) == 1 })
	r.ask(request{Op: "disconnect", Gen: 1})
	// The first had time to finish. The second must not start.
	r.event("sent", 1)
	r.failure(codeSendFailed, 1, 2)
	r.event("closed", 1)

	r.ask(request{Op: "existing", Gen: 2, Path: filepath.Join(r.dir, "mine")})
	r.event("online", 2)
	r.ask(request{Op: "open", Gen: 2, Chat: alice})
	r.event("messages", 2)
	r.ask(request{Op: "send", Gen: 2, Chat: alice, Body: "hang", Seq: 1})
	eventually(t, "nothing was sent", func() bool { return len(r.sends()) == 2 })
	r.ask(request{Op: "cancel", Gen: 2})
	r.failure(codeUncertain, 2, 1)
	r.event("closed", 2)
	if want := []string{"slow", "hang"}; !slices.Equal(r.sends(), want) {
		t.Errorf("WhatsApp got %q", r.sends())
	}
}

func TestASendWithoutAnswerIsUncertain(t *testing.T) {
	r := newRig(t, plan{})
	r.online(r.store("mine", own, sample()))
	r.ask(request{Op: "send", Gen: 1, Chat: alice, Body: "hang", Seq: 1})
	r.failure(codeUncertain, 1, 1)
}

func TestConnectionComesAndGoes(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	r.online(store)
	r.play(store, "drop")
	r.event("offline", 1)
	r.ask(request{Op: "send", Gen: 1, Chat: alice, Body: "offline", Seq: 1})
	r.failure(codeOffline, 1, 1)
	r.play(store, "return")
	r.event("online", 1)
	// The sync can also crash. Another one takes over.
	pids := r.log("pids.log")
	eventually(t, "sync did not restart", func() bool {
		for _, line := range pids {
			if pid, err := strconv.Atoi(line); err == nil {
				_ = syscall.Kill(pid, syscall.SIGKILL)
			}
		}
		return r.count("sync") > 1
	})
	r.event("offline", 1)
	r.event("online", 1)
	if len(r.sends()) != 0 {
		t.Errorf("WhatsApp got %q", r.sends())
	}
}

func TestARemovedDeviceEndsTheConnection(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	r.online(store)
	r.play(store, "remove")
	r.failure(codeRevoked, 1, 0)
	r.ask(request{Op: "send", Gen: 1, Chat: alice, Body: "late", Seq: 1})
	r.failure(codeOffline, 1, 1)
	r.ask(request{Op: "reconnect", Gen: 2})
	r.failure(codeRevoked, 2, 0)
	if len(r.sends()) != 0 {
		t.Errorf("WhatsApp got %q", r.sends())
	}
}

func TestTheUsersOwnSync(t *testing.T) {
	r := newRig(t, plan{})
	// The name looks like one of ours, but the folder is somewhere else.
	store := r.store("0a1b2c3d", own, sample())
	stop := r.owner(store)
	r.online(store)
	r.ask(request{Op: "send", Gen: 1, Chat: alice, Body: "through theirs", Seq: 1})
	r.event("sent", 1)
	if n := r.count("sync"); n != 1 {
		t.Errorf("%d syncs ran beside the user's", n-1)
	}
	r.ask(request{Op: "logout", Gen: 1})
	r.failure(codeLogoutFailed, 1, 0)
	r.quiet()
	r.play(store, "drop")
	r.event("offline", 1)
	r.play(store, "return")
	r.event("online", 1)
	// When it stops, the worker waits for it to come back.
	stop()
	r.event("offline", 1)
	r.quiet()
	if n := r.count("sync"); n != 1 {
		t.Errorf("%d syncs took the place of the user's", n-1)
	}
	stop = r.owner(store)
	r.event("online", 1)
	stop()
	r.event("offline", 1)
	// Only the user can decide to replace it.
	r.ask(request{Op: "reconnect", Gen: 2})
	r.event("online", 2)
	if n := r.count("sync"); n != 3 {
		t.Errorf("sync ran %d times", n)
	}
	r.ask(request{Op: "disconnect", Gen: 2})
	r.event("closed", 2)
	if r.count("auth logout") != 0 {
		t.Error("the worker logged out an account it did not link")
	}
	if _, err := os.Stat(filepath.Join(store, "session.db")); err != nil {
		t.Error("disconnect removed the session")
	}
}

func TestALockedStoreIsBusyUntilItIsFree(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	lock := hold(store, syscall.LOCK_EX)
	r.start()
	r.ask(request{Op: "existing", Gen: 1, Path: store})
	r.failure(codeBusy, 1, 0)
	r.ask(request{Op: "open", Gen: 1, Chat: alice})
	r.event("messages", 1)
	lock.Close()
	r.event("online", 1)
}

func TestExistingStoresThatAreRefused(t *testing.T) {
	r := newRig(t, plan{})
	good := r.store("good", own, sample())
	unlinked := r.store("unlinked", "", sample())
	old := sample()
	old.Old = true
	outdated := r.store("outdated", own, old)
	link := filepath.Join(r.dir, "link")
	shared := r.store("shared", own, sample())
	redirected := r.store("redirected", own, sample())
	writable := r.store("writable", own, sample())
	long := r.store(strings.Repeat("x", 90), own, sample())
	err := errors.Join(os.Symlink(good, link), os.Chmod(shared, 0o750),
		os.Remove(filepath.Join(redirected, "session.db")),
		os.Symlink(filepath.Join(good, "session.db"), filepath.Join(redirected, "session.db")),
		os.Chmod(filepath.Join(writable, "wacli.db"), 0o620))
	if err != nil {
		t.Fatal(err)
	}
	r.start()
	gen := uint64(0)
	for _, path := range []string{"", "good", unlinked, outdated, link, shared, redirected, writable, long,
		filepath.Join(r.dir, "gone"), good + "?mode=rwc", good + "\n", filepath.Join(good, "wacli.db"), "/"} {
		gen++
		r.ask(request{Op: "existing", Gen: gen, Path: path})
		r.failure(codeInvalid, gen, 0)
	}
	if r.count("sync") != 0 {
		t.Error("a refused store was synced")
	}
	if _, err := os.Lstat(filepath.Join(r.dir, "gone")); !errors.Is(err, fs.ErrNotExist) {
		t.Error("a missing folder was made")
	}
	if hasMarker(r.root) {
		t.Error("a refused store can be resumed")
	}
	// macOS has links like /tmp above the folder.
	above := filepath.Join(r.dir, "above")
	if err := os.Symlink(r.dir, above); err != nil {
		t.Fatal(err)
	}
	r.ask(request{Op: "existing", Gen: 99, Path: filepath.Join(above, "good")})
	r.event("online", 99)
}

func TestResumeRefusesAnotherAccount(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	r.online(store)
	r.ask(request{Op: "cancel", Gen: 1})
	r.event("closed", 1)
	r.store("mine", "15550100009@s.whatsapp.net", sample())
	r.ask(request{Op: "resume", Gen: 2})
	r.failure(codeInvalid, 2, 0)
	if r.count("sync") != 1 {
		t.Error("the worker connected another account")
	}
}

func TestListsAndSelection(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	r.start()
	r.ask(request{Op: "existing", Gen: 1, Path: store})
	r.ask(request{Op: "open", Gen: 1, Chat: alice}) // Before the first list.
	want := []chat{
		{ID: team, Title: "Team", Preview: "Alice: in the team", TS: 1767225600, Unread: 2, Group: true, CanSend: true},
		{ID: alice, Title: "Alice", Preview: "again", TS: 1767225600, CanSend: true},
		{ID: left, Title: "Left", TS: 1767225600, Group: true},
		{ID: own, Title: "Me", TS: 1767225600},
	}
	if got := r.event("chats", 1).Chats; !slices.Equal(got, want) {
		t.Errorf("chats are %+v", got)
	}
	r.event("messages", 1)

	a := sample()
	a.Messages = append(a.Messages, text(alice, "A3", 4, "new"))
	r.store("mine", own, a)
	r.expect("the new message", func(e anyEvent) bool {
		return e.Event == "messages" && e.Messages[len(e.Messages)-1].Body == "new"
	})
	a.Messages[len(a.Messages)-1]["Revoked"] = true
	a.Chats = slices.Delete(a.Chats, 1, 2) // Archived on the phone while open.
	r.store("mine", own, a)
	r.expect("the message to go", func(e anyEvent) bool { return e.Event == "messages" && len(e.Messages) == 2 })

	r.ask(request{Op: "open", Gen: 1, Chat: "15550109999@s.whatsapp.net"})
	r.expect("a refusal", func(e anyEvent) bool { return e.Code == codeInvalid && e.Chat == "15550109999@s.whatsapp.net" })
	r.ask(request{Op: "open", Gen: 1, Chat: team})
	if e := r.event("messages", 1); e.Chat != team {
		t.Errorf("got %q after opening the team", e.Chat)
	}
	r.quiet()
	r.ask(request{Op: "refresh", Gen: 1})
	r.event("chats", 1)
}

// paired links a new account with gen 1 and returns its folder.
func (r *rig) paired(p plan) string {
	r.t.Helper()
	p.Codes, p.Scanned = []string{"QR"}, true
	r.plan(p)
	r.start()
	r.ask(request{Op: "pair", Gen: 1})
	if !r.event("online", 1).Managed {
		r.t.Error("a paired store is not managed")
	}
	m, err := readMarker(r.root)
	if err != nil {
		r.t.Fatal(err)
	}
	return m.Store
}

func TestLogoutThatFails(t *testing.T) {
	for name, c := range map[string]struct {
		logout string
		code   string // Of the connection afterwards. Empty if it goes on.
		closed bool
	}{
		"still linked":        {logout: "fail"},
		"session disappeared": {logout: "session", code: codeInvalid},
		"already removed":     {logout: "revoked", closed: true},
	} {
		t.Run(name, func(t *testing.T) {
			r := newRig(t, plan{})
			r.paired(plan{Logout: c.logout})
			r.ask(request{Op: "logout", Gen: 1})
			if c.closed {
				r.event("closed", 1)
			} else {
				r.failure(codeLogoutFailed, 1, 0)
				if c.code != "" {
					r.failure(c.code, 1, 0)
				} else {
					r.event("online", 1)
				}
			}
			if hasMarker(r.root) == c.closed {
				t.Error("the marker does not match")
			}
			if n := r.count("auth logout"); n != 1 {
				t.Errorf("logout ran %d times", n)
			}
		})
	}
}

// Each change happens between a cancel and a logout, while nothing holds the folder.
func TestLogoutLeavesOtherAccountsAlone(t *testing.T) {
	const other = "15550100009@s.whatsapp.net"
	replace := func(r *rig, path, account string) error {
		return errors.Join(os.Rename(path, path+"-aside"), writeStore(path, account, sample()))
	}
	for name, change := range map[string]func(r *rig, path string) error{
		"another account in the same folder": func(r *rig, path string) error { return writeStore(path, other, sample()) },
		"no session":                         func(r *rig, path string) error { return os.Remove(filepath.Join(path, "session.db")) },
		"an unreadable archive":              func(r *rig, path string) error { return os.WriteFile(filepath.Join(path, "wacli.db"), nil, 0o600) },
		"another folder":                     func(r *rig, path string) error { return replace(r, path, own) },
		"a folder with a copied owner file": func(r *rig, path string) error {
			owner, err := os.ReadFile(filepath.Join(path, ownerName))
			return errors.Join(err, replace(r, path, own), os.WriteFile(filepath.Join(path, ownerName), owner, 0o600))
		},
		"a link": func(r *rig, path string) error {
			return errors.Join(os.Rename(path, path+"-aside"), os.Symlink(path+"-aside", path))
		},
		"no owner file": func(r *rig, path string) error { return os.Remove(filepath.Join(path, ownerName)) },
		"another program using it": func(r *rig, path string) error {
			r.owner(path)
			return nil
		},
	} {
		t.Run(name, func(t *testing.T) {
			r := newRig(t, plan{})
			path := r.paired(plan{})
			r.ask(request{Op: "cancel", Gen: 1})
			r.event("closed", 1)
			if err := change(r, path); err != nil {
				t.Fatal(err)
			}
			r.ask(request{Op: "logout", Gen: 1})
			r.failure(codeLogoutFailed, 1, 0)
			if n := r.count("auth logout"); n != 0 {
				t.Errorf("logout ran %d times", n)
			}
			if !hasMarker(r.root) {
				t.Error("the account was forgotten")
			}
		})
	}
}

func TestOnlyAPairedStoreIsManaged(t *testing.T) {
	r := newRig(t, plan{})
	path := r.paired(plan{})
	refused := func(gen uint64) {
		t.Helper()
		if r.event("online", gen).Managed {
			t.Error("the store is managed")
		}
		r.ask(request{Op: "logout", Gen: gen})
		r.failure(codeLogoutFailed, gen, 0)
	}
	// Reconnecting and resuming keep it.
	r.ask(request{Op: "reconnect", Gen: 2})
	if !r.event("online", 2).Managed {
		t.Error("reconnect lost the ownership")
	}
	r.ask(request{Op: "resume", Gen: 3})
	if !r.event("online", 3).Managed {
		t.Error("resume lost the ownership")
	}
	// Choosing the same folder by hand does not give it, now or after a resume.
	r.ask(request{Op: "existing", Gen: 4, Path: path})
	refused(4)
	r.ask(request{Op: "resume", Gen: 5})
	refused(5)
	// Nor does a folder that someone put among ours, even with our file in it.
	copied := filepath.Join(r.root, "0a1b2c3d")
	owner, err := os.ReadFile(filepath.Join(path, ownerName))
	err = errors.Join(err, writeStore(copied, own, sample()), os.WriteFile(filepath.Join(copied, ownerName), owner, 0o600))
	if err != nil {
		t.Fatal(err)
	}
	r.ask(request{Op: "existing", Gen: 6, Path: copied})
	refused(6)
	if n := r.count("auth logout"); n != 0 {
		t.Errorf("logout ran %d times", n)
	}
}

func TestIdleAndMalformedRequests(t *testing.T) {
	r := newRig(t, plan{})
	r.start()
	for _, line := range []string{"{", `{"op":7}`, `{"op":"dance","gen":3}`, `{"op":"send","gen":3}`, strings.Repeat("x", maxLine+1)} {
		_, _ = io.WriteString(r.in, line+"\n")
		r.failure(codeInvalid, 0, 0)
	}
	_, _ = io.WriteString(r.in, "\n"+`{"op":"open","gen":1,"chat":"x","later":[1]}`+"\n")
	r.ask(request{Op: "reconnect", Gen: 3})
	r.failure(codeInvalid, 3, 0)
	r.ask(request{Op: "disconnect", Gen: 4})
	r.event("closed", 4)
	r.ask(request{Op: "logout", Gen: 4})
	r.failure(codeLogoutFailed, 4, 0)
}

func TestWithoutTheHelper(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	if err := os.Remove(filepath.Join(r.dir, helperName)); err != nil {
		t.Fatal(err)
	}
	r.start()
	r.ask(request{Op: "pair", Gen: 1})
	r.failure(codeUnavailable, 1, 0)
	r.ask(request{Op: "existing", Gen: 2, Path: store})
	r.failure(codeUnavailable, 2, 0)
	if !slices.Equal(r.folders(), []string{".home"}) {
		t.Errorf("folders are %q", r.folders())
	}
}

// TestNoHelperOutlivesTheWorker uses a real worker process and helpers that ignore SIGTERM.
func TestNoHelperOutlivesTheWorker(t *testing.T) {
	for _, how := range []string{"end of input", "SIGTERM", "SIGKILL", "closed output"} {
		t.Run(how, func(t *testing.T) {
			r := newRig(t, plan{Stubborn: true})
			store := r.store("mine", own, sample())
			cmd := exec.Command(filepath.Join(r.dir, workerName))
			cmd.Env = []string{"HOME=" + r.home}
			var complaints bytes.Buffer
			cmd.Stderr = &complaints
			out, output, err := os.Pipe()
			if err != nil {
				t.Fatal(err)
			}
			cmd.Stdout = output
			if r.in, err = cmd.StdinPipe(); err != nil {
				t.Fatal(err)
			}
			if err := cmd.Start(); err != nil {
				t.Fatal(err)
			}
			t.Cleanup(func() { _ = cmd.Process.Kill() })
			output.Close()
			go r.collect(out)
			r.ask(request{Op: "existing", Gen: 1, Path: store})
			r.event("online", 1)
			switch how {
			case "end of input":
				r.in.Close()
			case "SIGTERM":
				_ = cmd.Process.Signal(syscall.SIGTERM)
			case "SIGKILL":
				_ = cmd.Process.Kill()
			case "closed output":
				out.Close()
				r.ask(request{Op: "refresh", Gen: 1})
			}
			err = cmd.Wait()
			if how != "SIGKILL" && err != nil {
				t.Errorf("the worker ended with %v", err)
			}
			r.gone()
			if complaints.Len() > 0 {
				t.Errorf("stderr got %q", complaints.String())
			}
		})
	}
}

// TestRealHelper runs the pinned wacli on an empty archive. It uses no command that can connect.
func TestRealHelper(t *testing.T) {
	r := realRig(t)
	home, err := prepareRoot(r.root)
	if err != nil {
		t.Fatal(err)
	}
	h := wacli{launcher{filepath.Join(r.dir, workerName), home}}
	st, err := newStore(r.root)
	if err != nil {
		t.Fatal(err)
	}
	if now, err := h.status(t.Context(), st); err != nil || now.StoreError == "" || now.Linked {
		t.Errorf("an empty folder gives %+v, %v", now, err)
	}
	var made any
	if err := h.call(t.Context(), smallOutput, append(globals(st), "store", "stats"), &made); err != nil {
		t.Fatal(err)
	}
	if now, err := h.status(t.Context(), st); err != nil || now != (status{Searchable: true}) {
		t.Errorf("a new archive gives %+v, %v", now, err)
	}
	if rows, err := h.chats(t.Context(), st, 1); err != nil || len(rows) != 0 {
		t.Errorf("chats: %v, %v", rows, err)
	}
	if rows, err := h.groups(t.Context(), st); err != nil || len(rows) != 0 {
		t.Errorf("groups: %v, %v", rows, err)
	}
	if rows, err := h.messages(t.Context(), st, alice, 1); err != nil || len(rows) != 0 {
		t.Errorf("messages: %v, %v", rows, err)
	}
	if got := h.health(t.Context(), st); got != ownerSilent {
		t.Errorf("health is %d without a sync", got)
	}
	r.start()
	r.ask(request{Op: "existing", Gen: 1, Path: st.path})
	r.failure(codeInvalid, 1, 0)
}
