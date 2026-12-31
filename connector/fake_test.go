package main

import (
	"bufio"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"net"
	"os"
	"os/signal"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"syscall"
	"testing"
	"time"
)

// The test binary also plays the worker, its guards and wacli, depending on the name it runs under.
// newRig puts copies with those names in a folder for each test.
func TestMain(m *testing.M) {
	switch filepath.Base(os.Args[0]) {
	case helperName:
		os.Exit(fakeWacli())
	case workerName:
		shorten()
		main()
		os.Exit(0)
	}
	shorten()
	os.Exit(m.Run())
}

const workerName = "wblood-connector"

func shorten() {
	helperGrace, exitWait = time.Second, time.Second
	readLimit, healthLimit, sendLimit, logoutLimit = 10*time.Second, time.Second, time.Second, 5*time.Second
	pairLimit, historyLimit, sendDrain = 3*time.Second, time.Second, 500*time.Millisecond
	watchEvery, readRest = 20*time.Millisecond, 10*time.Millisecond
	probeFirst, probeSlow, probeOnline = 10*time.Millisecond, 50*time.Millisecond, 50*time.Millisecond
	retryFirst, retrySlow = 20*time.Millisecond, 100*time.Millisecond
	openLimit, connectLimit = time.Minute, 2*time.Second
}

const (
	own   = "15550100000@s.whatsapp.net"
	alice = "15550100001@s.whatsapp.net"
	team  = "120363000000000001@g.us"
	left  = "120363000000000002@g.us"
	first = "3A5550100001AAAAAA01"
)

// plan is what the fake reads beside itself.
type plan struct {
	Codes     []string
	Scanned   bool
	NoDevice  bool   // auth says connected but leaves no account
	Stubborn  bool   // auth and sync ignore SIGTERM
	Logout    string // auth logout fails, and first removes the "session" or writes that it was "revoked"
	SyncError string // sync ends with this
	SyncLog   string // sync logs this line, which is not an event, and then waits without a word
	SyncStale bool   // sync never gets past a dead connection
	AuthLog   string // auth logs this line after the codes, and then waits without a word
	AuthError string // auth ends with this after the codes
}

// archive stands in for wacli.db, and session.db holds the account.
type archive struct {
	Old      bool // Written by a wacli from before 0.30.2.
	Newer    bool // Written by a wacli that does not exist yet.
	Chats    []map[string]any
	Groups   []map[string]any
	Messages []map[string]any // Oldest first.
}

func text(chat, id string, at int, body string, more ...any) map[string]any {
	m := map[string]any{"ChatJID": chat, "MsgID": id, "SenderJID": alice, "SenderName": "Alice",
		"Timestamp": time.Unix(1767225600+int64(at), 0).UTC(), "Text": body, "DisplayText": body}
	for i := 0; i < len(more); i += 2 {
		m[more[i].(string)] = more[i+1]
	}
	return m
}

func sample() archive {
	at := time.Unix(1767225600, 0).UTC()
	return archive{
		Chats: []map[string]any{
			{"jid": team, "kind": "group", "name": "Team", "last_message_ts": at, "unread_count": 2},
			{"jid": alice, "kind": "dm", "name": "Alice", "last_message_ts": at},
			{"jid": left, "kind": "group", "name": "Left", "last_message_ts": at},
			{"jid": own, "kind": "dm", "name": "Me", "last_message_ts": at},
			{"jid": "status@broadcast", "kind": "broadcast", "name": "Status", "last_message_ts": at},
		},
		Groups:   []map[string]any{{"JID": team, "Name": "Team", "IsParent": false}},
		Messages: []map[string]any{text(alice, first, 1, "hello"), text(team, "T1", 2, "in the team"), text(alice, "A2", 3, "again")},
	}
}

func writeStore(dir, account string, a archive) error {
	data, err := json.Marshal(a)
	if err != nil {
		return err
	}
	if err := os.MkdirAll(dir, 0o700); err != nil {
		return err
	}
	// Like SQLite, this keeps the files, and nobody reads half a change.
	db, err := os.OpenFile(filepath.Join(dir, "wacli.db"), os.O_CREATE|os.O_WRONLY, 0o600)
	if err != nil {
		return err
	}
	defer db.Close()
	if err := errors.Join(syscall.Flock(int(db.Fd()), syscall.LOCK_EX), db.Truncate(0)); err != nil {
		return err
	}
	if _, err := db.Write(data); err != nil {
		return err
	}
	session := filepath.Join(dir, "session.db")
	if now, err := os.ReadFile(session); err == nil && string(now) == account {
		return nil
	}
	return os.WriteFile(session, []byte(account), 0o600)
}

func readArchive(store string) (a archive, err error) {
	db, err := os.Open(filepath.Join(store, "wacli.db"))
	if err != nil {
		return a, err
	}
	defer db.Close()
	if err := syscall.Flock(int(db.Fd()), syscall.LOCK_SH); err != nil {
		return a, err
	}
	return a, json.NewDecoder(db).Decode(&a)
}

// While this file is beside the fake, every list waits just before it opens the archive.
const holdLists = "lists.hold"

func waitToList(beside string) {
	path := filepath.Join(beside, holdLists)
	if _, err := os.Lstat(path); err != nil {
		return
	}
	appendLine(filepath.Join(beside, "held.log"), strconv.Itoa(os.Getpid()))
	for end := time.Now().Add(8 * time.Second); time.Now().Before(end); time.Sleep(2 * time.Millisecond) {
		if _, err := os.Lstat(path); err != nil {
			return
		}
	}
}

func appendLine(path, line string) {
	f, err := os.OpenFile(path, os.O_APPEND|os.O_CREATE|os.O_WRONLY, 0o600)
	if err == nil {
		_, _ = f.WriteString(line + "\n")
		f.Close()
	}
}

func fakeEvent(name string, data map[string]any) {
	line, _ := json.Marshal(map[string]any{"event": name, "data": data, "ts": 1})
	_, _ = os.Stderr.Write(append(line, '\n'))
}

func fakeSuccess(data any) int {
	line, _ := json.Marshal(map[string]any{"success": true, "data": data, "error": nil})
	_, _ = os.Stdout.Write(append(line, '\n'))
	return 0
}

func fakeFailure(message string) int {
	line, _ := json.Marshal(map[string]any{"success": false, "data": nil, "error": message})
	fmt.Fprintln(os.Stderr, "a warning that is not JSON")
	_, _ = os.Stderr.Write(append(line, '\n'))
	return 1
}

func hold(store string, how int) *os.File {
	f, err := os.OpenFile(filepath.Join(store, "LOCK"), os.O_CREATE|os.O_RDWR, 0o600)
	if err != nil {
		return nil
	}
	if syscall.Flock(int(f.Fd()), how|syscall.LOCK_NB) != nil {
		f.Close()
		return nil
	}
	// Upstream writes this each time, and tests find a suspended owner by it.
	_ = f.Truncate(0)
	fmt.Fprintf(f, "pid=%d\nacquired_at=%s\n", os.Getpid(), time.Now().Format(time.RFC3339Nano))
	return f
}

func fakeWacli() int {
	// wacli gives every file and its socket to the user alone.
	syscall.Umask(0o077)
	self, _ := os.Executable()
	beside := filepath.Dir(self)
	var p plan
	data, _ := os.ReadFile(filepath.Join(beside, "plan.json"))
	_ = json.Unmarshal(data, &p)
	var args []string
	if json.NewDecoder(os.Stdin).Decode(&args) != nil || len(os.Args) != 1 {
		return 64
	}
	store, chat, limit, words := "", "", 0, []string(nil)
	for i, arg := range args {
		switch {
		case arg == "--store":
			store = args[i+1]
		case i > 0 && args[i-1] == "--store":
		case strings.HasPrefix(arg, "--chat="):
			chat = arg[len("--chat="):]
		case strings.HasPrefix(arg, "--limit="):
			limit, _ = strconv.Atoi(arg[len("--limit="):])
		case !strings.HasPrefix(arg, "-"):
			words = append(words, arg)
		}
	}
	command := strings.Join(words, " ")
	appendLine(filepath.Join(beside, "calls.log"), command)
	appendLine(filepath.Join(beside, "pids.log"), strconv.Itoa(os.Getpid()))
	appendLine(filepath.Join(beside, "environ.log"), strings.Join(os.Environ(), "\n"))

	if strings.HasSuffix(command, " list") {
		waitToList(beside)
	}
	account, _ := os.ReadFile(filepath.Join(store, "session.db"))
	_, notRevoked := os.Lstat(filepath.Join(store, revokedName))
	linked := len(account) > 0 && notRevoked != nil
	a, broken := readArchive(store)
	switch command {
	case "auth":
		return fakeAuth(store, p)
	case "sync":
		return fakeSync(beside, store, p)
	case "auth logout":
		if p.Logout != "" {
			switch p.Logout {
			case "session":
				_ = os.Remove(filepath.Join(store, "session.db"))
			case "revoked":
				_ = os.WriteFile(filepath.Join(store, revokedName), nil, 0o600)
			}
			return fakeFailure("not connected")
		}
		_ = os.Remove(filepath.Join(store, "session.db"))
		return fakeSuccess(map[string]any{"logged_out": true})
	}
	if !slices.Contains(args, "--read-only") {
		appendLine(filepath.Join(beside, "refused.log"), command)
		return fakeFailure("the fake refuses this")
	}
	if a.Newer {
		// Nothing else is read then.
		if command == "doctor" {
			return fakeSuccess(map[string]any{"store_error": newerStore})
		}
		return fakeFailure(newerStore)
	}
	if command == "doctor" {
		report := map[string]any{"authenticated": linked, "session_revoked": notRevoked == nil, "fts_enabled": broken == nil && !a.Old}
		if linked {
			report["linked_jid"] = string(account)
		}
		if broken != nil {
			report["store_error"] = "SYNTHETIC-PRIVATE " + broken.Error()
		}
		if f, err := os.OpenFile(filepath.Join(store, "LOCK"), os.O_RDWR, 0); err == nil {
			report["lock_held"] = syscall.Flock(int(f.Fd()), syscall.LOCK_EX|syscall.LOCK_NB) != nil
			f.Close()
		}
		return fakeSuccess(report)
	}
	if broken != nil {
		return fakeFailure(broken.Error())
	}
	switch command {
	case "chats list":
		return fakeSuccess(a.Chats[:min(len(a.Chats), limit)])
	case "groups list":
		return fakeSuccess(a.Groups)
	case "messages list":
		var found []map[string]any
		for _, m := range slices.Backward(a.Messages) {
			if (chat == "" || m["ChatJID"] == chat) && len(found) < limit {
				found = append(found, m)
			}
		}
		return fakeSuccess(map[string]any{"messages": found, "fts": true})
	}
	return fakeFailure("unknown command")
}

func stopSignal(p plan) chan os.Signal {
	stop := make(chan os.Signal, 1)
	if p.Stubborn {
		signal.Ignore(syscall.SIGTERM)
	} else {
		signal.Notify(stop, syscall.SIGTERM)
	}
	return stop
}

func fakeAuth(store string, p plan) int {
	stop := stopSignal(p)
	lock := hold(store, syscall.LOCK_EX)
	defer lock.Close()
	fakeEvent("auth_starting", nil)
	for _, code := range p.Codes {
		fakeEvent("qr_code", map[string]any{"code": code})
	}
	switch {
	case p.AuthLog != "":
		fmt.Fprintln(os.Stderr, p.AuthLog)
		<-stop
		return 1
	case p.AuthError != "":
		fakeEvent("error", map[string]any{"message": p.AuthError})
		return 1
	}
	if !p.Scanned {
		if len(p.Codes) == 0 {
			<-stop
			return 1
		}
		fakeEvent("error", map[string]any{"message": "QR code timed out; run `wacli auth` again"})
		return 1
	}
	account := own
	if p.NoDevice {
		account = ""
	}
	if writeStore(store, account, sample()) != nil {
		return 1
	}
	fakeEvent("connected", nil)
	fakeEvent("history_sync", map[string]any{"conversations": 2})
	return fakeSuccess(map[string]any{"authenticated": true})
}

// fakeSync holds the store like `wacli sync --follow`. The body of a text decides how it answers,
// and a request of kind "test" plays an event from WhatsApp.
func fakeSync(beside, store string, p plan) int {
	stop := stopSignal(p)
	if p.SyncError != "" {
		fakeEvent("error", map[string]any{"message": p.SyncError})
		return 1
	}
	lock := hold(store, syscall.LOCK_EX)
	if lock == nil {
		fakeEvent("error", map[string]any{"message": "store is locked (another wacli is running?)"})
		return 1
	}
	defer lock.Close()
	fakeEvent("warning", map[string]any{"code": "sync_storage_uncapped"})
	if p.SyncLog != "" || p.SyncStale {
		if p.SyncStale {
			fakeEvent("stale", nil)
		} else {
			fmt.Fprintln(os.Stderr, p.SyncLog)
		}
		<-stop
		fakeEvent("stopping", nil)
		return 0
	}
	socket := filepath.Join(store, helperSocket)
	_ = os.Remove(socket)
	fakeEvent("connected", nil)
	// Upstream also opens the socket a little after this event.
	time.Sleep(30 * time.Millisecond)
	listener, err := net.Listen("unix", socket)
	if err != nil {
		return 1
	}
	defer listener.Close()
	online, deaf, removed := true, false, make(chan struct{})
	go func() {
		for sent := 1; ; {
			conn, err := listener.Accept()
			if err != nil {
				return
			}
			if deaf {
				conn.Close()
				continue
			}
			line, _ := bufio.NewReader(conn).ReadBytes('\n')
			var r ownerRequest
			_ = json.Unmarshal(line, &r)
			answer := map[string]any{"ok": false, "error": "SYNTHETIC-PRIVATE unknown"}
			switch r.Kind {
			case "test":
				switch r.Message {
				case "drop":
					online = false
					fakeEvent("disconnected", nil)
				case "mute": // The connection is gone, and nothing has noticed.
					online = false
				case "deaf": // From now on nobody gets an answer.
					deaf = true
				case "return":
					online = true
					fakeEvent("connected", nil)
				case "remove":
					_ = os.WriteFile(filepath.Join(store, revokedName), nil, 0o600)
					fakeEvent("logged_out", nil)
					close(removed)
				}
			case "sync_health":
				answer = map[string]any{"ok": true, "health": map[string]any{"version": 1, "nonce": r.HealthNonce,
					"connection_generation": 3, "scope": "transport"}}
				if !online {
					answer = map[string]any{"ok": false, "error": "sync transport health failed: not connected"}
				}
			case "text":
				appendLine(filepath.Join(beside, "sends.log"), string(line[:len(line)-1]))
				switch r.Message {
				case "hang":
					continue
				case "lose":
					answer = nil
				case "refuse":
					answer["error"] = "request timed out in the send queue before dispatch; it was not sent"
				case "strange":
				case "no id":
					answer = map[string]any{"ok": true, "sent": true}
				default:
					if r.Message == "slow" {
						time.Sleep(200 * time.Millisecond)
					}
					answer = map[string]any{"ok": true, "sent": true, "to": r.To, "id": fmt.Sprintf("3EB0%d", sent)}
					sent++
				}
			}
			if answer != nil {
				_ = json.NewEncoder(conn).Encode(answer)
			}
			conn.Close()
		}
	}()
	select {
	case <-stop:
		fakeEvent("stopping", nil)
	case <-removed:
	}
	return 0
}

// place copies an executable to path. macOS can kill a launch while a parallel test removes another
// hard link to the same executable.
func place(from, path string) error {
	in, err := os.Open(from)
	if err != nil {
		return err
	}
	defer in.Close()
	// A child started now would hold the copy open for writing, and launching it would fail.
	syscall.ForkLock.RLock()
	defer syscall.ForkLock.RUnlock()
	out, err := os.OpenFile(path, os.O_CREATE|os.O_EXCL|os.O_WRONLY, 0o700)
	if err != nil {
		return err
	}
	_, err = io.Copy(out, in)
	if closing := out.Close(); err == nil {
		err = closing
	}
	return err
}
