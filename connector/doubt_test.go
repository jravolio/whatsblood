package main

import (
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"
)

// doubtFile makes doctor fail to read the store. It holds how, and for how many looks, -1 for all.
const doubtFile = "doctor.doubt"

// The ways in which wacli fails to read a healthy store.
const (
	unreadSession = "session" // Not linked, without a reason. Only auth status gives the error.
	unreadArchive = "archive" // With a store_error, and nothing else was read.
	noAnswer      = "nothing" // The command itself fails.
)

func init() {
	if filepath.Base(os.Args[0]) != helperName {
		return
	}
	input, err := io.ReadAll(os.Stdin)
	if err != nil {
		os.Exit(64)
	}
	fakeDoubt(input)
	in, out, err := os.Pipe()
	if err != nil {
		os.Exit(64)
	}
	_, _ = out.Write(input)
	out.Close()
	os.Stdin = in
}

func fakeDoubt(input []byte) {
	var args []string
	if json.Unmarshal(input, &args) != nil || !slices.Contains(args, "--read-only") {
		return
	}
	self, _ := os.Executable()
	beside := filepath.Dir(self)
	store := args[slices.Index(args, "--store")+1]
	command := strings.Join(args[slices.Index(args, "--read-only")+1:], " ")
	answer := func(code int) {
		appendLine(filepath.Join(beside, "calls.log"), command)
		appendLine(filepath.Join(beside, "pids.log"), strconv.Itoa(os.Getpid()))
		os.Exit(code)
	}
	switch command {
	case "auth status":
		// Unlike doctor, it gives the error of a session.db that it cannot read.
		if how, _ := doubted(beside, false); how != "" {
			answer(fakeFailure("read auth status: SYNTHETIC-PRIVATE unable to open database file"))
		}
		account, err := os.ReadFile(filepath.Join(store, "session.db"))
		if err != nil && !errors.Is(err, os.ErrNotExist) {
			answer(fakeFailure(err.Error()))
		}
		answer(fakeSuccess(map[string]any{"authenticated": len(account) > 0}))
	case "doctor":
		how, _ := doubted(beside, true)
		held := false
		if f, err := os.OpenFile(filepath.Join(store, "LOCK"), os.O_RDWR, 0); err == nil {
			held = syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB) != nil
			f.Close()
		}
		report := map[string]any{"authenticated": false, "session_revoked": false, "lock_held": held}
		switch how {
		case unreadSession:
			report["fts_enabled"] = true
		case unreadArchive:
			report["store_error"] = "SYNTHETIC-PRIVATE the store's version cannot be read"
		case noAnswer:
			answer(1)
		default:
			return
		}
		answer(fakeSuccess(report))
	}
}

// doubted returns how the next look fails, or nothing. A look uses up one of them.
func doubted(beside string, look bool) (how string, left int) {
	f, err := os.OpenFile(filepath.Join(beside, doubtFile), os.O_RDWR, 0)
	if err != nil {
		return "", 0
	}
	defer f.Close()
	if syscall.Flock(int(f.Fd()), syscall.LOCK_EX) != nil {
		return "", 0
	}
	if _, err := fmt.Fscan(f, &how, &left); err != nil || left == 0 {
		return "", 0
	}
	if look && left > 0 {
		left--
		_ = f.Truncate(0)
		_, _ = f.WriteAt([]byte(fmt.Sprintln(how, left)), 0)
	}
	return how, left
}

func (r *rig) doubt(how string, looks int) {
	r.t.Helper()
	// In one step, because a helper can be reading it.
	path := filepath.Join(r.dir, doubtFile)
	err := errors.Join(os.WriteFile(path+".new", []byte(fmt.Sprintln(how, looks)), 0o600), os.Rename(path+".new", path))
	if err != nil {
		r.t.Fatal(err)
	}
}

func (r *rig) certain() {
	r.t.Helper()
	if err := os.Remove(filepath.Join(r.dir, doubtFile)); err != nil {
		r.t.Fatal(err)
	}
}

// ends returns the error that ended a connection, or online.
func (r *rig) ends(gen uint64) string {
	r.t.Helper()
	for {
		switch e, open := r.next(); {
		case !open:
			r.t.Fatal("the worker stopped")
		case e.Gen != gen || e.Chat != "" || e.Seq != 0:
		case e.Event == "error":
			return e.Code
		case e.Event == "online":
			return e.Event
		}
	}
}

// closed links an account and closes its connection, as a restart of the app does.
func (r *rig) closed() (store string) {
	r.t.Helper()
	store = r.paired(plan{})
	r.ask(request{Op: "cancel", Gen: 1})
	r.event("closed", 1)
	r.gone()
	return store
}

func TestAMomentOfDoubtDoesNotEndTheAccount(t *testing.T) {
	for _, how := range []string{unreadSession, unreadArchive, noAnswer} {
		for _, op := range []string{"resume", "reconnect"} {
			t.Run(how+"/"+op, func(t *testing.T) {
				r := newRig(t, plan{})
				r.closed()
				r.doubt(how, 3)
				r.ask(request{Op: op, Gen: 2})
				if got := r.ends(2); got != "online" {
					t.Errorf("the connection ended with %q", got)
				}
				if n := r.count("auth"); n != 1 {
					t.Errorf("an account was linked %d times", n)
				}
			})
		}
	}
}

func TestLastingDoubtIsNeverARemovedDevice(t *testing.T) {
	for how, want := range map[string]string{unreadSession: codeFailed, unreadArchive: codeInvalid, noAnswer: codeFailed} {
		t.Run(how, func(t *testing.T) {
			r := newRig(t, plan{})
			r.closed()
			syncs, lists := r.count("sync"), r.count("chats list")
			r.doubt(how, -1)
			for gen, op := range []string{"resume", "reconnect"} {
				began := time.Now()
				r.ask(request{Op: op, Gen: uint64(gen) + 2})
				if got := r.ends(uint64(gen) + 2); got != want {
					t.Errorf("%s ended with %q, want %q", op, got, want)
				}
				if took := time.Since(began); took > 2*settleLimit {
					t.Errorf("%s took %s", op, took)
				}
			}
			// It may still be linked, so it must not count as logged out either.
			r.ask(request{Op: "logout", Gen: 3})
			r.failure(codeLogoutFailed, 3, 0)
			if n := r.count("auth logout"); n != 0 {
				t.Errorf("logout ran %d times", n)
			}
			if !hasMarker(r.root) {
				t.Error("the account was forgotten")
			}
			if r.count("sync") != syncs || r.count("chats list") != lists {
				t.Error("something used the store while its account was in doubt")
			}
			r.certain()
			r.ask(request{Op: "reconnect", Gen: 4})
			if got := r.ends(4); got != "online" {
				t.Errorf("the healthy account ended with %q", got)
			}
		})
	}
}

// Proof ends it at the first look, whether or not other looks would fail.
func TestProofIsNotDoubted(t *testing.T) {
	for name, c := range map[string]struct {
		change func(store string) error
		code   string
	}{
		"another account": {func(store string) error { return writeStore(store, intruder, foreign()) }, codeInvalid},
		"removed on the phone": {func(store string) error {
			return os.WriteFile(filepath.Join(store, revokedName), nil, 0o600)
		}, codeRevoked},
		// Another wacli logged out here. It leaves session.db without a device, and no marker.
		"no device": {func(store string) error { return writeStore(store, "", sample()) }, codeRevoked},
		"written by a newer wacli": {func(store string) error {
			a := sample()
			a.Newer = true
			return writeStore(store, own, a)
		}, codeInvalid},
	} {
		t.Run(name, func(t *testing.T) {
			r := newRig(t, plan{})
			store := r.closed()
			if err := c.change(store); err != nil {
				t.Fatal(err)
			}
			syncs := r.count("sync")
			for gen := uint64(2); gen < 4; gen++ {
				looks := r.count("doctor")
				r.ask(request{Op: "resume", Gen: gen})
				if got := r.ends(gen); got != c.code {
					t.Errorf("the connection ended with %q, want %q", got, c.code)
				}
				if n := r.count("doctor") - looks; n != 1 {
					t.Errorf("the store was inspected %d times", n)
				}
			}
			// The same once the doubt is over.
			r.doubt(unreadSession, 2)
			r.ask(request{Op: "resume", Gen: 4})
			if got := r.ends(4); got != c.code {
				t.Errorf("after a doubt the connection ended with %q, want %q", got, c.code)
			}
			if r.count("sync") != syncs {
				t.Error("the store was synced")
			}
		})
	}
}

// The same for a connection that is already running, and for a reply.
func TestANewerArchiveEndsAConnectionAtOnce(t *testing.T) {
	a := sample()
	a.Newer = true
	t.Run("connect", func(t *testing.T) {
		r := newRig(t, plan{})
		s, _ := r.attached(r.store("mine", own, a))
		s.running.Go(s.connect)
		if got := r.ends(1); got != codeInvalid {
			t.Errorf("the connection ended with %q", got)
		}
		s.running.Wait()
		if n := r.count("doctor"); n != 1 {
			t.Errorf("the store was inspected %d times", n)
		}
		if n := r.count("sync"); n != 0 {
			t.Errorf("%d syncs ran", n)
		}
	})
	t.Run("send", func(t *testing.T) {
		r := newRig(t, plan{})
		store := r.store("mine", own, sample())
		s, st := r.attached(store)
		r.owner(store)
		if state, code := s.check(st); state != ownerOnline || code != "" {
			t.Fatalf("the owner gives %d, %q", state, code)
		}
		s.setOnline(-1)
		r.store("mine", own, a)
		if _, code, final := s.sendOne(outgoing{chat: alice, body: "late", seq: 1}); code != codeSendFailed || final != codeInvalid {
			t.Errorf("a reply gives %q, %q", code, final)
		}
		if got := r.sends(); len(got) != 0 {
			t.Errorf("WhatsApp got %q", got)
		}
	})
}

func TestOnlyTheExactRefusalOfANewerStoreIsProof(t *testing.T) {
	const newer = "the store is from a newer wacli; the command was not run"
	for reason, want := range map[string]bool{
		newer: false,
		"the store's version cannot be read; the command was not run": true,
		"SYNTHETIC " + newer:                     true,
		"unable to open database file: " + newer: true,
		"the store is from a newer wacli":        true,
		"database is locked (5) (SQLITE_BUSY)":   true,
	} {
		if got := (status{StoreError: reason}).mayPass(own, codeInvalid); got != want {
			t.Errorf("%q may pass: %v", reason, got)
		}
	}
}

func TestAMissingSessionProvesNoRemoval(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, sample())
	s, st := r.attached(store)
	if err := os.Remove(filepath.Join(store, "session.db")); err != nil {
		t.Fatal(err)
	}
	if now, code := s.inspect(s.ctx, st, own); code != codeFailed || !now.mayPass(own, code) {
		t.Errorf("got %+v, %q", now, code)
	}
}

func TestAConnectionOutlastsDoubt(t *testing.T) {
	for _, how := range []string{unreadSession, unreadArchive, noAnswer} {
		t.Run(how, func(t *testing.T) {
			r := newRig(t, plan{})
			s, _ := r.attached(r.store("mine", own, sample()))
			r.doubt(how, syncTries-1)
			s.running.Go(s.connect)
			if got := r.ends(1); got != "online" {
				t.Errorf("the connection ended with %q", got)
			}
			s.cancel()
			s.running.Wait()
		})
	}
}

func TestAConnectionInLastingDoubtEnds(t *testing.T) {
	for how, want := range map[string]string{unreadSession: codeFailed, unreadArchive: codeInvalid, noAnswer: codeFailed} {
		t.Run(how, func(t *testing.T) {
			r := newRig(t, plan{})
			s, _ := r.attached(r.store("mine", own, sample()))
			r.doubt(how, -1)
			s.running.Go(s.connect)
			if got := r.ends(1); got != want {
				t.Errorf("the connection ended with %q, want %q", got, want)
			}
			s.running.Wait()
			if n := r.count("doctor"); n != syncTries {
				t.Errorf("the store was inspected %d times", n)
			}
			if n := r.count("sync"); n != 0 {
				t.Errorf("%d syncs ran on a store in doubt", n)
			}
		})
	}
}

func TestANewOwnerInDoubtIsAskedAgain(t *testing.T) {
	for _, how := range []string{unreadSession, unreadArchive, noAnswer} {
		t.Run(how, func(t *testing.T) {
			r := newRig(t, plan{})
			store := r.store("mine", own, sample())
			s, st := r.attached(store)
			r.owner(store)
			r.doubt(how, 1)
			if state, code := s.check(st); state != ownerSilent || code != "" {
				t.Errorf("in doubt the owner gives %d, %q", state, code)
			}
			if state, code := s.check(st); state != ownerOnline || code != "" {
				t.Errorf("afterwards the owner gives %d, %q", state, code)
			}
		})
	}
}

func TestNothingIsSentInDoubt(t *testing.T) {
	for _, how := range []string{unreadSession, unreadArchive, noAnswer} {
		t.Run(how, func(t *testing.T) {
			r := newRig(t, plan{})
			store := r.store("mine", own, sample())
			s, st := r.attached(store)
			stop := r.owner(store)
			if state, code := s.check(st); state != ownerOnline || code != "" {
				t.Fatalf("the owner gives %d, %q", state, code)
			}
			s.setOnline(-1)
			try := func(body, want, wantFinal string) {
				t.Helper()
				if _, code, final := s.sendOne(outgoing{chat: alice, body: body, seq: 1}); code != want || final != wantFinal {
					t.Errorf("%q gives %q, %q", body, code, final)
				}
			}
			r.doubt(how, 1)
			try("in doubt", codeSendFailed, "")
			try("certain", "", "")
			// The first look passes and the one for a new owner does not.
			stop()
			stop = r.owner(store)
			r.doubt(how, -1)
			if state, code := s.check(st); state != ownerSilent || code != "" {
				t.Errorf("a new owner gives %d, %q", state, code)
			}
			s.setOnline(-1)
			try("to a new owner in doubt", codeSendFailed, "")
			// Doubt must not hide another account.
			stop()
			r.certain()
			r.store("mine", intruder, foreign())
			r.owner(store)
			s.setOnline(-1)
			try("another account", codeSendFailed, codeInvalid)
			if want := []string{"certain"}; !slices.Equal(r.sends(), want) {
				t.Errorf("WhatsApp got %q", r.sends())
			}
		})
	}
}

func TestCancelInDoubtSaysNothingMore(t *testing.T) {
	r := newRig(t, plan{})
	r.closed()
	r.doubt(unreadSession, -1)
	looks := r.count("doctor")
	r.ask(request{Op: "resume", Gen: 2})
	eventually(t, "the store was not looked at again", func() bool { return r.count("doctor") >= looks+2 })
	began := time.Now()
	r.ask(request{Op: "cancel", Gen: 2})
	r.event("closed", 2)
	if took := time.Since(began); took > settleLimit {
		t.Errorf("the cancel took %s", took)
	}
	r.quiet()
}
