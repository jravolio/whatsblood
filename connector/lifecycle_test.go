package main

import (
	"errors"
	"fmt"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"syscall"
	"testing"
)

const (
	outdatedLog = "15:04:05.000 [Client ERROR] Client outdated (405) connect failure (client version: 2.3000.1030000000)"
	noNetwork   = "failed to dial whatsapp web websocket: SYNTHETIC-PRIVATE lookup web.whatsapp.com: no such host"
)

// signalOwner reaches the process that holds the store, which wrote its number into LOCK.
func (r *rig) signalOwner(store string, sig syscall.Signal) {
	r.t.Helper()
	pid := 0
	data, _ := os.ReadFile(filepath.Join(store, "LOCK"))
	if _, err := fmt.Sscanf(string(data), "pid=%d", &pid); err != nil || pid <= 1 || pid == os.Getpid() {
		r.t.Fatalf("LOCK holds %q", data)
	}
	if err := syscall.Kill(pid, sig); err != nil {
		r.t.Fatal(err)
	}
}

// attached is a session on a store with none of its goroutines, so that a test can call one step.
func (r *rig) attached(store string) (*session, store) {
	r.t.Helper()
	home, err := prepareRoot(r.root)
	if err != nil {
		r.t.Fatal(err)
	}
	st, err := openStore(store)
	if err != nil {
		r.t.Fatal(err)
	}
	s := newSession(r.start(), wacli{launcher{filepath.Join(r.dir, workerName), home}}, 1)
	r.t.Cleanup(s.cancel)
	s.profile = &profile{store: st, account: own}
	return s, st
}

func TestALoginThatIsRefusedInSilence(t *testing.T) {
	for name, c := range map[string]struct{ log, code string }{
		"outdated": {outdatedLog, codeOutdated},
		// A ban is not logged, and neither is any other refusal.
		"no reason": {"", codeFailed},
		// These only mention it.
		"someone else's words": {"15:04:05.000 [Client ERROR] Failed to handle SYNTHETIC-PRIVATE Client outdated (405) connect failure", codeFailed},
		"another part":         {strings.Replace(outdatedLog, "Client ERROR", "Database ERROR", 1), codeFailed},
	} {
		t.Run(name, func(t *testing.T) {
			p := plan{SyncLog: c.log}
			if c.log == "" {
				p.SyncLog = "SYNTHETIC-PRIVATE"
			}
			r := newRig(t, p)
			store := r.store("mine", own, sample())
			r.start()
			r.ask(request{Op: "existing", Gen: 1, Path: store})
			r.failure(c.code, 1, 0)
			r.gone()
			r.quiet()
			if n := r.count("sync"); n != 1 {
				t.Errorf("the refused login was tried %d times", n)
			}
			// It can be over by the time the user tries again.
			r.plan(plan{})
			r.ask(request{Op: "reconnect", Gen: 2})
			r.event("online", 2)
		})
	}
}

func TestNoNetworkIsNeverFinal(t *testing.T) {
	r := newRig(t, plan{SyncError: noNetwork})
	store := r.store("mine", own, sample())
	r.start()
	r.ask(request{Op: "existing", Gen: 1, Path: store})
	eventually(t, "sync was not tried again", func() bool { return r.count("sync") > syncTries })
	r.plan(plan{})
	r.event("online", 1)
}

func TestSyncThatKeepsFailing(t *testing.T) {
	r := newRig(t, plan{SyncError: "SYNTHETIC-PRIVATE database or disk is full"})
	store := r.store("mine", own, sample())
	r.start()
	r.ask(request{Op: "existing", Gen: 1, Path: store})
	r.failure(codeFailed, 1, 0)
	r.quiet()
	if n := r.count("sync"); n != syncTries {
		t.Errorf("sync ran %d times", n)
	}
	r.plan(plan{})
	r.ask(request{Op: "reconnect", Gen: 2})
	r.event("online", 2)
}

func TestHowARunOfSyncEnds(t *testing.T) {
	for name, c := range map[string]struct {
		plan plan
		want outcome
		code string
	}{
		"no network":      {plan{SyncError: noNetwork}, ranBlocked, ""},
		"another holder":  {plan{SyncError: "store is locked (another wacli is running?): store locked"}, ranBlocked, ""},
		"full disk":       {plan{SyncError: "database or disk is full"}, ranBroken, ""},
		"dead connection": {plan{SyncStale: true}, ranBroken, ""},
		"silence":         {plan{SyncLog: "x"}, ranBroken, codeFailed},
		"old version":     {plan{SyncLog: outdatedLog}, ranBroken, codeOutdated},
	} {
		t.Run(name, func(t *testing.T) {
			r := newRig(t, c.plan)
			s, st := r.attached(r.store("mine", own, sample()))
			if ended, code := s.syncOwn(st); ended != c.want || code != c.code {
				t.Errorf("got %d, %q", ended, code)
			}
		})
	}
}

func TestADropThatStaysSilentStartsSyncAgain(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	r.online(store)
	r.play(store, "drop")
	r.event("offline", 1)
	r.event("online", 1)
	if n := r.count("sync"); n != 2 {
		t.Errorf("sync ran %d times", n)
	}
	// If the login is refused by then, that ends it.
	r.plan(plan{SyncLog: "SYNTHETIC-PRIVATE"})
	r.play(store, "drop")
	r.failure(codeFailed, 1, 0)
}

func TestASuspendedOwnerIsNotReplaced(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	stop := r.owner(store)
	r.online(store)
	r.signalOwner(store, syscall.SIGSTOP)
	awake := false
	defer func() {
		if !awake {
			r.signalOwner(store, syscall.SIGCONT)
		}
	}()
	r.event("offline", 1)
	r.ask(request{Op: "send", Gen: 1, Chat: alice, Body: "too late", Seq: 1})
	r.failure(codeOffline, 1, 1)
	r.signalOwner(store, syscall.SIGCONT)
	awake = true
	r.event("online", 1)
	stop()
	r.event("offline", 1)
	r.quiet()
	if n := r.count("sync"); n != 1 || len(r.sends()) != 0 {
		t.Errorf("sync ran %d times, WhatsApp got %q", n, r.sends())
	}
}

// Its socket is all that tells it from a short command.
func TestAnOwnerThatNeverAnswers(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	s, st := r.attached(store)
	r.owner(store)
	r.play(store, "deaf")
	s.running.Go(s.connect)
	r.failure(codeBusy, 1, 0)
	r.signalOwner(store, syscall.SIGKILL)
	eventually(t, "the owner is still there", func() bool { return !listening(st) })
	r.quiet()
	if n := r.count("sync"); n != 1 {
		t.Errorf("%d syncs took the place of the user's", n-1)
	}
	r.owner(store)
	r.event("online", 1)
	s.cancel()
	s.running.Wait()
}

func TestANewOwnerHasToPassInspect(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	stop := r.owner(store)
	s, st := r.attached(store)
	expect := func(what string, wantState ownerState, wantCode string, looks int) {
		t.Helper()
		before := r.count("doctor")
		if state, code := s.check(st); state != wantState || code != wantCode {
			t.Errorf("%s gives %d, %q", what, state, code)
		}
		if n := r.count("doctor") - before; n != looks {
			t.Errorf("%s was inspected %d times", what, n)
		}
	}
	expect("the first owner", ownerOnline, "", 1)
	expect("the same owner", ownerOnline, "", 0)
	stop()
	expect("no owner", ownerSilent, "", 0)
	stop = r.owner(store)
	expect("a new owner", ownerOnline, "", 1)
	stop()
	r.store("mine", "15550100009@s.whatsapp.net", sample())
	stop = r.owner(store)
	s.setOnline(-1)
	r.event("online", 1)
	expect("an owner with another account", ownerSilent, codeInvalid, 1)
	r.event("offline", 1)
	stop()
	if err := errors.Join(os.Remove(filepath.Join(store, "session.db")), os.WriteFile(filepath.Join(store, "session.db"), nil, 0o600)); err != nil {
		t.Fatal(err)
	}
	r.owner(store)
	expect("an owner without an account", ownerSilent, codeRevoked, 1)
}

func TestEverySendAsksForALiveConnection(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	s, st := r.attached(store)
	r.owner(store)
	try := func(body, want, wantFinal string) {
		t.Helper()
		if _, code, final := s.sendOne(outgoing{chat: alice, body: body, seq: 1}); code != want || final != wantFinal {
			t.Errorf("%q gives %q, %q", body, code, final)
		}
	}
	s.setOnline(-1)
	try("to an owner that was not checked", codeOffline, "")
	if state, code := s.check(st); state != ownerOnline || code != "" {
		t.Fatalf("the owner gives %d, %q", state, code)
	}
	s.setOnline(-1)
	try("live", "", "")
	r.play(store, "mute")
	try("stale", codeOffline, "")
	if _, _, online := s.link(); online {
		t.Error("still online after a send found no connection")
	}
	r.play(store, "return")
	try("not yet online again", codeOffline, "")
	s.setOnline(-1)
	try("back", "", "")
	r.store("mine", "15550100009@s.whatsapp.net", sample())
	try("another account", codeSendFailed, codeInvalid)
	if want := []string{"live", "back"}; !slices.Equal(r.sends(), want) {
		t.Errorf("WhatsApp got %q", r.sends())
	}
}

func TestRefusedQuotesAndDoubts(t *testing.T) {
	for message, want := range map[string]bool{
		"not connected": true,
		"linked account LID is unavailable for quoted outgoing message 3A":             true,
		"linked account JID is unavailable for quoted outgoing message 3A":             true,
		"get group info for quoted outgoing message: not connected":                    true,
		"lookup quoted message: database is locked":                                    true,
		"stored quoted sender is invalid: too many dots":                               true,
		"--reply-to-sender is required because the stored group message has no sender": true,
		"request timed out in the send queue before dispatch; it was not sent":         true,
		"failed to get user info for 1 to fill LID cache: x; reconnect failed: y":      true,
		"":                                   false,
		"websocket not connected":            false,
		"not connected; reconnect failed: x": false,
		"send timed out after 45s":           false,
		"info query timed out":               false,
		"SYNTHETIC-PRIVATE unknown":          false,
		"lookup quoted messages":             false,
		"delegated text failed after dispatch and may still have gone through; check before retrying: get group info for quoted outgoing message: context deadline exceeded": false,
		"it was not sent, or may still have gone through": false,
	} {
		if got := refusedBeforeSending(message); got != want {
			t.Errorf("%q gives %v", message, got)
		}
	}
}

// TestRealSync checks sync's flags and errors. Without a linked account it ends before connecting.
func TestRealSync(t *testing.T) {
	built := os.Getenv("WBLOOD_TEST_WACLI")
	if built == "" {
		t.Skip("WBLOOD_TEST_WACLI is not set")
	}
	r := newRig(t, plan{})
	program, err := os.ReadFile(built)
	if err != nil {
		t.Fatal(err)
	}
	path := filepath.Join(r.dir, helperName)
	if err := errors.Join(os.Remove(path), os.WriteFile(path, program, 0o700)); err != nil {
		t.Fatal(err)
	}
	s, st := r.attached(r.store("empty", "", archive{}))
	if err := errors.Join(os.Remove(filepath.Join(st.path, "wacli.db")), os.Remove(filepath.Join(st.path, "session.db"))); err != nil {
		t.Fatal(err)
	}
	ends := func(what string, want outcome) holder {
		t.Helper()
		// Had it been stopped for saying nothing, the code would be failed.
		if ended, code := s.syncOwn(st); ended != want || code != "" {
			t.Errorf("%s gives %d, %q", what, ended, code)
		}
		return holderOf(st)
	}
	before := ends("no account", ranBroken)
	if after := ends("no account again", ranBroken); after == before {
		t.Error("a second holder looks like the first")
	}
	lock := hold(st.path, syscall.LOCK_EX)
	defer lock.Close()
	if now, err := s.helper.status(t.Context(), st); err != nil || !now.LockHeld {
		t.Errorf("a held store gives %+v, %v", now, err)
	}
	ends("a held store", ranBlocked)
}
