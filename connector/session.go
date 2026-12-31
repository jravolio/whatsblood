package main

import (
	"bytes"
	"context"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"sync"
	"sync/atomic"
	"time"
)

// Variables so that tests can shorten them.
var (
	readLimit   = 20 * time.Second
	healthLimit = 5 * time.Second
	sendLimit   = 60 * time.Second
	logoutLimit = 45 * time.Second
	// wacli shows up to three rounds of codes, about eight minutes in total.
	pairLimit = 10 * time.Minute
	// History can take hours. After this long, sync receives the rest.
	historyLimit = time.Minute
	// A send already in progress gets this long before the connection stops.
	sendDrain = 3 * time.Second

	watchEvery  = time.Second
	rereadEvery = time.Minute
	readRest    = 2 * time.Second
	probeFirst  = 500 * time.Millisecond
	probeSlow   = 15 * time.Second
	probeOnline = time.Minute
	retryFirst  = 2 * time.Second
	retrySlow   = time.Minute
)

const (
	maxWaitingSends = 32
	previewMessages = 600
	readFailures    = 5
	// Other wacli commands hold the store for a moment. This many silent tries are more than that.
	silentTries = 3
	// How long open looks again at an account that cannot be read, and its first rest in between.
	settleLimit = 2 * time.Second
	settleFirst = 100 * time.Millisecond
	// The whole store_error for errNewerStore in packaging/connector/private_arguments.go.
	newerStore = "the store is from a newer wacli; the command was not run"
)

// profile is a confirmed account in a checked store.
type profile struct {
	store   store
	account string
	active  string
	page    page // Of the active chat, as the window shows it.
}

type outgoing struct {
	chat, body, reply string
	seq               uint64
	group             bool
}

// session is one connection with one gen. Its goroutines run until stop or a final error.
type session struct {
	w       *worker
	helper  wacli
	gen     uint64
	ctx     context.Context
	cancel  context.CancelFunc
	running sync.WaitGroup

	sends     chan outgoing
	sendsDone chan struct{}
	chatsWake chan struct{}
	chatsNow  chan struct{}
	rowsWake  chan struct{}
	rowsNow   chan struct{}
	bootstrap *stream

	checking sync.Mutex // One health check at a time, because wacli refuses a second.
	holder   holder     // The last one that passed inspect. Needs checking.

	mu        sync.Mutex
	profile   *profile
	footing   footing // Of the last inspect that found the account.
	ended     bool
	closing   bool
	state     string
	busy      bool
	connected bool
	drops     int
	known     map[string]chat
	joined    map[string]bool // Groups that accept messages, listed or not.
	listed    bool
	active    string
	quotable  map[string]bool
	chatsLine []byte
	rowsLine  []byte
	page      page
	turning   string
	picks     int
}

func newSession(w *worker, helper wacli, gen uint64) *session {
	ctx, cancel := context.WithCancel(context.Background())
	return &session{
		w: w, helper: helper, gen: gen, ctx: ctx, cancel: cancel,
		sends: make(chan outgoing, maxWaitingSends), sendsDone: make(chan struct{}),
		chatsWake: make(chan struct{}, 1), chatsNow: make(chan struct{}, 1),
		rowsWake: make(chan struct{}, 1), rowsNow: make(chan struct{}, 1),
		known: map[string]chat{}, quotable: map[string]bool{},
	}
}

// start runs acquire, which returns a confirmed account or the code to end with, then connects.
func (s *session) start(acquire func() (*profile, string)) {
	s.running.Go(func() {
		confirmed, code := acquire()
		if code != "" {
			s.fail(code)
			return
		}
		s.mu.Lock()
		s.profile = confirmed
		// The window can already have chosen a chat.
		if s.active == "" {
			s.active, s.page = confirmed.active, confirmed.page
		}
		s.mu.Unlock()
		if err := writeMarker(s.w.root, confirmed.store, confirmed.account); err != nil {
			s.fail(codeUnavailable)
			return
		}
		s.setOffline()
		s.running.Go(s.watch)
		s.running.Go(func() { s.keepReading(s.chatsWake, s.chatsNow, s.readChats) })
		s.running.Go(func() { s.keepReading(s.rowsWake, s.rowsNow, s.readMessages) })
		s.running.Go(func() {
			defer close(s.sendsDone)
			s.keepSending()
		})
		s.connect()
	})
}

// stop ends every goroutine and process, once. Nothing is emitted for this session afterwards.
func (s *session) stop(drain bool) {
	s.mu.Lock()
	s.closing = true
	close(s.sends)
	started := s.profile != nil && !s.ended
	s.mu.Unlock()
	if drain && started {
		// keepSending returns once the send in progress has finished.
		select {
		case <-s.sendsDone:
		case <-time.After(sendDrain):
		}
	}
	s.cancel()
	done := make(chan struct{})
	go func() {
		s.running.Wait()
		close(done)
	}()
	select {
	case <-done:
		return
	case <-s.w.ctx.Done():
	}
	select {
	case <-done:
	case <-time.After(exitWait):
	}
}

// fail ends the session with an error, unless it is stopping anyway.
func (s *session) fail(code string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.ctx.Err() != nil || s.ended {
		return
	}
	s.ended = true
	s.w.emit(errorEvent{Event: "error", Gen: s.gen, Code: code})
	s.cancel()
}

func (s *session) sleep(d time.Duration) bool {
	timer := time.NewTimer(d)
	defer timer.Stop()
	select {
	case <-timer.C:
		return true
	case <-s.ctx.Done():
		return false
	}
}

func wake(signal chan struct{}) {
	select {
	case signal <- struct{}{}:
	default:
	}
}

// inspect confirms that the store is the same folder, still linked and still this account.
// An empty account accepts any, for the first look.
func (s *session) inspect(ctx context.Context, st store, account string) (status, string) {
	if !st.unchanged() {
		return status{}, codeInvalid
	}
	before := footingOf(st)
	now, err := s.helper.status(ctx, st)
	switch {
	case errors.Is(err, errNoHelper):
		return now, codeUnavailable
	case err != nil:
		return now, codeFailed
	case now.Revoked:
		return now, codeRevoked
	case now.StoreError != "":
		return now, codeInvalid
	case !now.Linked && account != "":
		if s.deviceGone(ctx, st, before) {
			return now, codeRevoked
		}
		return now, codeFailed
	case !now.Linked, !chatID.MatchString(now.Account), account != "" && now.Account != account:
		return now, codeInvalid
	// A writable open upgrades an older archive in place. That is fine for ours. This index changed
	// last in 0.30.2, so without it the store belongs to an older wacli and stays untouched.
	case !st.managed() && !now.Searchable:
		return now, codeInvalid
	}
	if before == footingOf(st) {
		s.mu.Lock()
		s.footing = before
		s.mu.Unlock()
	}
	return now, ""
}

// deviceGone reports whether session.db could be read and holds no device. doctor cannot tell, because
// it also says "not linked" when it fails to read the file, as it does for a moment while the last
// writer closes it. This command gives that error. Without the file it would say "not linked" too.
func (s *session) deviceGone(ctx context.Context, st store, before footing) bool {
	var now status
	err := s.helper.read(ctx, st, &now, "auth", "status")
	return err == nil && !now.Linked && before.session != 0 && before == footingOf(st)
}

// mayPass reports whether a failed inspect of a confirmed account proves nothing against it, because
// the helper or the store could not be read just now. Until a later one passes, nothing may use the
// store. A store from a newer wacli was read, and stays that way.
func (now status) mayPass(account, code string) bool {
	another := now.Linked && now.Account != account
	unread := now.StoreError != "" && now.StoreError != newerStore
	return code == codeFailed || code == codeInvalid && unread && !another
}

// open checks a store that already exists, without changing it. account and owner are empty for a
// folder that the user chose. An account that was confirmed before gets a few more looks if the store
// cannot be read at first.
func (s *session) open(path, account, owner string) (*profile, string) {
	st, err := openStore(path)
	if err != nil {
		return nil, codeInvalid
	}
	if st.madeHere(s.w.root, owner) {
		st.owner = owner
	}
	end := time.Now().Add(settleLimit)
	for wait := settleFirst; ; wait *= 2 {
		now, code := s.inspect(s.ctx, st, account)
		again := now.mayPass(account, code)
		if code == "" {
			// Both lists name every column this version needs.
			_, err := s.helper.chats(s.ctx, st, 1)
			if err == nil {
				_, err = s.helper.messages(s.ctx, st, "", 1)
			}
			if err == nil {
				return &profile{store: st, account: now.Account}, ""
			}
			code, again = codeInvalid, true
		}
		if account == "" || !again || time.Now().Add(wait).After(end) || !s.sleep(wait) {
			return nil, code
		}
	}
}

func (s *session) resume() (*profile, string) {
	last, err := readMarker(s.w.root)
	if err != nil {
		return nil, codeInvalid
	}
	return s.open(last.Store, last.Account, last.Owner)
}

// pair links a new account in a new store. The helper keeps running afterwards to receive history,
// and connect takes it over.
func (s *session) pair() (*profile, string) {
	st, err := newStore(s.w.root)
	if err != nil {
		return nil, codeUnavailable
	}
	linked := make(chan struct{}, 1)
	var connected, outdated atomic.Bool
	helper, err := s.helper.follow(s.ctx, globals(st, "--events", "auth", "--idle-exit=5s"), func(event, code string) {
		switch event {
		case "qr_code":
			s.w.emit(qrEvent{Event: "qr", Gen: s.gen, QR: code})
		case "connected", "history_sync":
			connected.Store(true)
			wake(linked)
		case eventOutdated:
			outdated.Store(true)
			wake(linked)
		}
	})
	if err != nil {
		st.discard()
		return nil, codeUnavailable
	}
	limit := time.NewTimer(pairLimit)
	defer limit.Stop()
	expired := false
	for {
		exited := false
		select {
		case <-linked:
			if outdated.Load() {
				helper.stop()
			}
		case <-limit.C:
			expired = true
			helper.stop()
			continue
		case <-helper.done:
			exited = true
		}
		// After a cancel this still has to find out whether the phone linked in the last moment.
		now, code := s.inspect(context.WithoutCancel(s.ctx), st, "")
		if code == "" {
			opened, err := openStore(st.path)
			if err != nil {
				code = codeUnavailable
			}
			st.archive = opened.archive
		}
		if code == "" {
			s.bootstrap = helper
			confirmed := &profile{store: st, account: now.Account}
			if s.ctx.Err() != nil {
				_ = writeMarker(s.w.root, st, now.Account)
			}
			return confirmed, ""
		}
		if !exited {
			continue
		}
		// Only if no account can ever have been in it.
		if !st.has("session.db") || code == codeInvalid && now.StoreError == "" && !now.Linked && !connected.Load() {
			st.discard()
		}
		switch {
		case helper.exit == exitNoHelper || code == codeUnavailable:
			return nil, codeUnavailable
		case now.Revoked:
			return nil, codeRevoked
		case outdated.Load() || helper.failed(refusedPairing...):
			return nil, codeOutdated
		case helper.unfinishable() != "":
			return nil, helper.unfinishable()
		case expired || helper.failed("timed out"):
			return nil, codeExpired
		}
		return nil, codeFailed
	}
}

// connect keeps the account online until the session ends.
func (s *session) connect() {
	st, account := s.profile.store, s.profile.account
	if s.bootstrap != nil {
		s.setOffline()
		select {
		case <-s.bootstrap.done:
		case <-time.After(historyLimit):
			s.bootstrap.stop()
			<-s.bootstrap.done
		}
	}
	// Once someone else's sync has run here, only the user may replace it, with a new connection.
	theirs := false
	retry, silent, broken, unread := retryFirst, 0, 0, 0
	for s.ctx.Err() == nil {
		s.setOffline()
		// Also tells a removed device from a lost network, since wacli exits with 0 after a removal.
		now, code := s.inspect(s.ctx, st, account)
		if code == "" {
			unread = 0
		}
		worked := false
		switch {
		case now.mayPass(account, code):
			// Stays offline, without a sync, until the account can be read again.
			if unread++; unread < syncTries {
				code = ""
			}
		case code != "":
		case now.LockHeld:
			worked, code = s.useOwner(st)
			// A suspended one does not answer, but its socket is still open.
			theirs = theirs || !st.managed() && (worked || listening(st))
			if worked {
				silent = 0
			} else if silent++; silent == silentTries {
				s.setBusy()
			}
		case theirs:
			silent = 0
		default:
			silent = 0
			var ended outcome
			switch ended, code = s.syncOwn(st); ended {
			case ranWell:
				worked, broken = true, 0
			case ranBroken:
				if broken++; broken == syncTries && code == "" {
					code = codeFailed
				}
			}
		}
		if code != "" {
			s.fail(code)
			return
		}
		if worked {
			retry = retryFirst
		}
		longest := retrySlow
		if theirs {
			longest = probeSlow
		}
		if s.rest(st, holderOf(st), retry) {
			retry = retryFirst
		} else {
			retry = min(retry*2, longest)
		}
	}
}

// Variables so that tests can shorten them.
var (
	// Opening an older archive upgrades it first, and wacli says nothing until that is done.
	openLimit = 10 * time.Minute
	// WhatsApp can refuse a login, for a ban or an old version, after which wacli waits forever without
	// a word. A dead network makes it say "stale" within 80 seconds, so longer silence is a refusal.
	connectLimit = 90 * time.Second
)

// syncTries is how often in a row sync may end for a reason other than the network, and how often in a
// row the account may be unreadable before a sync.
const syncTries = 5

// outcome is how one run of sync ended.
type outcome int

const (
	ranBroken  outcome = iota // Possibly for a reason that stays, like a full disk.
	ranBlocked                // The network or another holder of the store kept it out.
	ranWell                   // It was online for a while.
)

// holder tells the process that holds a store from the next one. Every wacli that takes the lock
// writes to LOCK, every sync makes a new socket, and SQLite never replaces a database file.
type holder struct {
	session, lock, socket uint64 // Inodes, 0 without a file.
	locked                time.Time
}

func holderOf(st store) (h holder) {
	look := func(name string) (uint64, time.Time) {
		info, err := os.Lstat(filepath.Join(st.path, name))
		if err != nil {
			return 0, time.Time{}
		}
		_, _, _, ino := identity(info)
		return ino, info.ModTime()
	}
	h.session, _ = look("session.db")
	h.lock, h.locked = look("LOCK")
	h.socket, _ = look(helperSocket)
	return h
}

// footing is what the rows of a read rest on. Linking another account takes the store, which shows in
// LOCK, and copying one over this one shows in session.db. A running wacli writes to that file only now
// and then, because each change goes to its log first.
type footing struct {
	holder // Without its socket. A sync opens that later, and reads do not use it.
	saved  time.Time
}

func footingOf(st store) footing {
	f := footing{holder: holderOf(st)}
	f.socket = 0
	if info, err := os.Lstat(filepath.Join(st.path, "session.db")); err == nil {
		f.saved = info.ModTime()
	}
	return f
}

// errUnsettled means that nobody could say just now whose store it is.
var errUnsettled = errors.New("the store is changing")

// confirm returns the holder of a store that has the account. It costs no helper while nothing has
// changed since the last inspect. Proof of another account or archive ends the session. Anything less
// is left to connect, because wacli also calls an account not linked when it cannot open session.db
// for a moment.
func (s *session) confirm() (holder, error) {
	st, account := s.profile.store, s.profile.account
	known := func() (holder, bool) {
		now := footingOf(st)
		s.mu.Lock()
		defer s.mu.Unlock()
		return now.holder, now.session != 0 && now == s.footing
	}
	now, ok := known()
	switch {
	case st.revoked():
		s.fail(codeRevoked)
		return now, errUnsettled
	case !st.unchanged():
		s.fail(codeInvalid)
		return now, errUnsettled
	case ok:
		return now, nil
	}
	found, _ := s.inspect(s.ctx, st, account)
	switch {
	case found.Revoked:
		s.fail(codeRevoked)
		return now, errUnsettled
	case found.Linked && found.Account != account || !st.unchanged():
		s.fail(codeInvalid)
		return now, errUnsettled
	}
	if now, ok = known(); !ok {
		return now, errUnsettled
	}
	return now, nil
}

// guarded runs a read whose rows count only if the store had the account before and after it. If
// another wacli took the store in between, it reads again. This never waits for a health check.
func (s *session) guarded(read func() error) error {
	for range 3 {
		before, err := s.confirm()
		if err != nil {
			return err
		}
		failed := read()
		after, err := s.confirm()
		if err != nil {
			return err
		}
		if after == before {
			return failed
		}
	}
	return errUnsettled
}

// rest sleeps for d, or until the store has another holder than before. That returns true.
func (s *session) rest(st store, before holder, d time.Duration) bool {
	for end := time.Now().Add(d); s.sleep(min(watchEvery, time.Until(end))); {
		if holderOf(st) != before {
			return true
		}
		if !time.Now().Before(end) {
			return false
		}
	}
	return false
}

// check asks the holder of the store for a live connection. A holder that is new here can have
// brought another account, so it has to pass inspect before its answer counts.
func (s *session) check(st store) (ownerState, string) {
	s.checking.Lock()
	defer s.checking.Unlock()
	now := holderOf(st)
	if now != s.holder {
		s.setOffline()
	}
	state := s.helper.health(s.ctx, st)
	if state == ownerSilent {
		return ownerSilent, ""
	}
	if now != s.holder {
		found, code := s.inspect(s.ctx, st, s.profile.account)
		if found.mayPass(s.profile.account, code) {
			return ownerSilent, ""
		}
		if code != "" || !found.LockHeld {
			return ownerSilent, code
		}
	}
	if holderOf(st) != now {
		return ownerSilent, ""
	}
	s.holder = now
	return state, ""
}

// useOwner follows a sync that something else runs until it stops answering. answered is false if it
// never did. A code is final.
func (s *session) useOwner(st store) (answered bool, code string) {
	for misses := 0; misses < 2 && s.ctx.Err() == nil; {
		before, wait := holderOf(st), probeSlow
		state, code := s.check(st)
		if code != "" {
			return answered, code
		}
		switch state {
		case ownerOnline:
			s.setOnline(-1)
			answered, misses = true, 0
		case ownerOffline:
			s.setOffline()
			answered, misses = true, 0
		default:
			s.setOffline()
			misses++
			wait = probeFirst
		}
		s.rest(st, before, wait)
	}
	return answered, ""
}

// syncOwn runs wacli's sync until it exits. The code is empty when trying again makes sense.
func (s *session) syncOwn(st store) (ended outcome, code string) {
	changed := make(chan struct{}, 1)
	var opened, dropped, outdated atomic.Bool
	loggedOut := false
	lockWait := "--lock-wait=6s"
	if !st.managed() {
		// Waiting could take the store from a sync of the user's that is only restarting.
		lockWait = "--lock-wait=0s"
	}
	// Refreshing groups also shows which ones the account has left.
	args := globals(st, "--events", lockWait, "sync", "--follow", "--presence-mode=quiet",
		"--max-reconnect=0", "--stale-threshold=60s", "--refresh-contacts", "--refresh-groups")
	helper, err := s.helper.follow(s.ctx, args, func(event, _ string) {
		first := !opened.Swap(true)
		switch event {
		case "connected":
			s.setConnected(true)
		case "logged_out":
			loggedOut = true
			s.setConnected(false)
		case "disconnected", "reconnecting", "stale", "stream_replaced", "stopping":
			dropped.Store(true)
			s.setConnected(false)
		case eventOutdated:
			outdated.Store(true)
		default:
			if !first {
				return
			}
		}
		wake(changed)
	})
	if err != nil {
		return ranBroken, codeUnavailable
	}
	defer s.setConnected(false)
	probe := time.NewTimer(time.Hour)
	defer probe.Stop()
	silence, waiting := time.NewTimer(openLimit), false
	defer silence.Stop()
	var onlineSince, checked time.Time
	misses, wait, final := 0, probeFirst, ""
	for {
		select {
		case <-helper.done:
			switch {
			case helper.exit == exitNoHelper:
				return ranBroken, codeUnavailable
			case loggedOut:
				return ranBroken, codeRevoked
			case outdated.Load():
				return ranBroken, codeOutdated
			case final != "":
				return ranBroken, final
			case !onlineSince.IsZero() && time.Since(onlineSince) >= probeOnline:
				return ranWell, ""
			case helper.failed(keptOut...):
				return ranBlocked, ""
			}
			return ranBroken, ""
		case <-changed:
			connected, _, _ := s.link()
			switch {
			case outdated.Load():
				helper.stop()
			case connected:
				silence.Stop()
				waiting, misses, wait = false, 0, probeFirst
				probe.Reset(0)
			case !waiting:
				waiting = true
				silence.Reset(connectLimit)
			}
		case <-silence.C:
			if connected, _, _ := s.link(); connected {
				continue
			}
			// After a drop, starting again tells a lost network from a refusal.
			if !dropped.Load() {
				final = codeFailed
			}
			helper.stop()
		case <-probe.C:
			connected, drops, online := s.link()
			if !connected {
				continue
			}
			// Looking more often than asking notices sooner that a send found no connection.
			if online && time.Since(checked) < probeOnline {
				probe.Reset(min(probeSlow, probeOnline))
				continue
			}
			state, code := s.check(st)
			// The socket opens some time after "connected", so the first tries can fail.
			switch {
			case code != "":
				final = code
				helper.stop()
			case state == ownerOnline:
				s.setOnline(drops)
				checked = time.Now()
				if onlineSince.IsZero() {
					onlineSince = checked
				}
				misses, wait = 0, probeFirst
				probe.Reset(min(probeSlow, probeOnline))
			case online && misses == 0:
				misses++
				probe.Reset(min(time.Second, probeOnline))
			default:
				s.setOffline()
				probe.Reset(wait)
				wait = min(wait*2, probeSlow)
			}
		}
	}
}

func (s *session) link() (connected bool, drops int, online bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	return s.connected, s.drops, s.state == "online"
}

func (s *session) setConnected(connected bool) {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.connected = connected
	if !connected {
		s.drops++
		s.setState("offline")
	}
}

func (s *session) setOffline() {
	s.mu.Lock()
	defer s.mu.Unlock()
	s.setState("offline")
}

// setOnline ignores a health check that began before the last drop. -1 is for someone else's sync.
func (s *session) setOnline(drops int) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if drops >= 0 && (drops != s.drops || !s.connected) {
		return
	}
	s.busy = false
	if s.setState("online") {
		wake(s.chatsWake)
		wake(s.rowsWake)
	}
}

// setState needs s.mu, so that events leave in the order in which the state changed.
func (s *session) setState(state string) bool {
	if s.state == state || s.ended || s.ctx.Err() != nil {
		return false
	}
	s.state = state
	s.w.emit(stateEvent{Event: state, Gen: s.gen, Managed: s.profile.store.managed(), Account: accountEnd(s.profile.account)})
	return true
}

func (s *session) setBusy() {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.busy || s.ended || s.ctx.Err() != nil {
		return
	}
	s.busy = true
	s.w.emit(errorEvent{Event: "error", Gen: s.gen, Code: codeBusy})
}

// watch notices archive writes from any process by the size and time of two files, and a removed
// device by the file wacli leaves behind.
func (s *session) watch() {
	st := s.profile.store
	type mark struct {
		size int64
		time time.Time
	}
	look := func() (marks [2]mark) {
		for i, name := range []string{"wacli.db", "wacli.db-wal"} {
			if info, err := os.Lstat(filepath.Join(st.path, name)); err == nil {
				marks[i] = mark{info.Size(), info.ModTime()}
			}
		}
		return marks
	}
	before, last := look(), time.Now()
	wake(s.chatsWake)
	wake(s.rowsWake)
	for s.sleep(watchEvery) {
		if st.revoked() {
			s.fail(codeRevoked)
			return
		}
		if now := look(); now != before || time.Since(last) >= rereadEvery {
			before, last = now, time.Now()
			wake(s.chatsWake)
			wake(s.rowsWake)
		}
	}
}

// keepReading rests between reads for longer when they are slow. A signal on now skips the rest.
func (s *session) keepReading(signal, now chan struct{}, read func(force bool) error) {
	failures := 0
	for {
		force := false
		select {
		case <-s.ctx.Done():
			return
		case <-signal:
		case <-now:
			force = true
		}
		for {
			began := time.Now()
			err := read(force)
			if s.ctx.Err() != nil {
				return
			}
			if err == nil {
				failures = 0
			} else if failures++; failures == readFailures {
				s.fail(codeFailed)
				return
			} else {
				wake(signal)
			}
			rest := time.NewTimer(max(readRest, min(4*time.Since(began), probeSlow)))
			select {
			case <-s.ctx.Done():
				rest.Stop()
				return
			case <-now:
				rest.Stop()
				force = true
				continue
			case <-rest.C:
			}
			break
		}
	}
}

func (s *session) readChats(force bool) error {
	st, account := s.profile.store, s.profile.account
	var stored []storedChat
	var groups []storedGroup
	var recent []storedMessage
	err := s.guarded(func() (err error) {
		if stored, err = s.helper.chats(s.ctx, st, askedChats); err != nil {
			return err
		}
		if groups, err = s.helper.groups(s.ctx, st); err != nil {
			return err
		}
		// The chat list has no text, so previews come from the newest messages of all chats. None is kept
		// from an earlier read, because its message can have been deleted since.
		recent, err = s.helper.messages(s.ctx, st, "", previewMessages)
		return err
	})
	if err != nil {
		if force {
			// The next read still owes the answer, even if nothing changed.
			s.mu.Lock()
			s.chatsLine = nil
			s.mu.Unlock()
		}
		return err
	}
	truncated := len(stored) > maxChats
	stored = stored[:min(len(stored), maxChats)]
	last := map[string]message{}
	for _, m := range recent {
		if _, found := last[m.ChatJID]; !found {
			if row, ok := m.row(); ok {
				last[m.ChatJID] = row
			}
		}
	}
	joined := make(map[string]bool, len(groups))
	for _, group := range groups {
		joined[group.JID] = !group.IsParent
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.ended {
		return nil
	}
	rows := make([]chat, 0, len(stored))
	for _, c := range stored {
		row, ok := c.row()
		if !ok {
			continue
		}
		if m, ok := last[row.ID]; ok {
			row.Preview, row.PreviewKind = m.preview(row.Group)
		}
		switch {
		case row.Group:
			// wacli leaves out groups the account has left, and ones it has not looked up yet.
			row.CanSend = joined[row.ID]
		case strings.HasSuffix(row.ID, "@broadcast"):
		default:
			// wacli refuses messages to the linked account itself.
			row.CanSend = row.ID != account
		}
		rows = append(rows, row)
	}
	line, err := chatLines(s.gen, rows, truncated)
	if err != nil {
		return err
	}
	next := make(map[string]chat, len(rows))
	for _, row := range rows {
		next[row.ID] = row
	}
	// The open chat stays usable when it leaves the list, for example after archiving it.
	if open, ok := s.known[s.active]; ok {
		if _, listed := next[s.active]; !listed {
			if open.Group {
				open.CanSend = joined[open.ID]
			}
			next[s.active] = open
		}
	}
	s.known, s.joined = next, joined
	first := !s.listed
	s.listed = true
	switch behind := s.chatsLine != nil && len(line) > maxLine+1 && len(s.w.events) > 0; {
	case !force && bytes.Equal(line, s.chatsLine):
	case !force && behind:
		// Copies of a long list must not pile up for a window that is not reading. The next read tries again.
		wake(s.chatsWake)
	default:
		s.chatsLine = line
		s.w.emitLine(line)
	}
	if first && s.active != "" {
		wake(s.rowsNow)
	}
	return nil
}

func (s *session) readMessages(force bool) error {
	s.mu.Lock()
	// This read answers every request up to here. A signal left from one would send the page twice.
	select {
	case <-s.rowsNow:
		force = true
	default:
	}
	active, listed := s.active, s.listed
	op, now, picks := s.turning, s.page, s.picks
	_, known := s.known[active]
	if listed && active != "" && !known {
		// An open that came before the list, or an earlier selection that is gone.
		s.active = ""
		s.w.emit(errorEvent{Event: "error", Gen: s.gen, Code: codeInvalid, Chat: active})
	}
	s.mu.Unlock()
	if !listed || !known {
		return nil
	}
	var next page
	var event messagesEvent
	err := s.guarded(func() (err error) {
		next, event, err = s.load(active, op, now)
		return err
	})
	var line []byte
	if err == nil {
		event.Earlier, event.Later = next.earlier, next.later
		line, err = encode(event)
	}
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.picks != picks || s.ended || s.ctx.Err() != nil {
		// Another chat or page was chosen meanwhile, and its own signal is waiting.
		return nil
	}
	if op != "" {
		s.turning, force = "", true
		if err != nil {
			s.w.emit(errorEvent{Event: "error", Gen: s.gen, Code: codeHistory, Chat: active})
			return nil
		}
	}
	if err != nil {
		if force {
			// The next read still owes the answer, even if nothing changed.
			s.rowsLine = nil
		}
		return err
	}
	s.page = next
	s.quotable = make(map[string]bool, len(event.Messages))
	for _, row := range event.Messages {
		s.quotable[row.ID] = !row.NoReply && messageID.MatchString(row.ID)
	}
	if force || !bytes.Equal(line, s.rowsLine) {
		s.rowsLine = line
		s.w.emitLine(line)
	}
	return nil
}

func (s *session) openChat(id string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.ended || !chatID.MatchString(id) {
		s.w.emit(errorEvent{Event: "error", Gen: s.gen, Code: codeInvalid, Chat: id})
		return
	}
	if _, known := s.known[id]; s.listed && !known {
		s.w.emit(errorEvent{Event: "error", Gen: s.gen, Code: codeInvalid, Chat: id})
		return
	}
	s.active, s.rowsLine = id, nil
	s.page, s.turning = page{}, ""
	s.picks++
	clear(s.quotable)
	wake(s.rowsNow)
}

func (s *session) refresh() {
	wake(s.chatsNow)
	wake(s.rowsNow)
}

// queue accepts a send or answers why not. Only the open chat can get one.
func (s *session) queue(r request) {
	s.mu.Lock()
	defer s.mu.Unlock()
	target, known := s.known[r.Chat]
	code := ""
	switch {
	case s.ended || s.closing || s.state != "online":
		code = codeOffline
	case !known || r.Chat != s.active || !target.CanSend || !sendable(r.Body) || r.Reply != "" && !s.quotable[r.Reply]:
		code = codeSendFailed
	default:
		select {
		case s.sends <- outgoing{r.Chat, r.Body, r.Reply, r.Seq, target.Group}:
		default:
			code = codeBusy
		}
	}
	if code != "" {
		s.w.emit(errorEvent{Event: "error", Gen: s.gen, Code: code, Chat: r.Chat, Seq: r.Seq})
	}
}

func (s *session) keepSending() {
	for next := range s.sends {
		taken, code, final := s.sendOne(next)
		if code != "" {
			s.w.emit(errorEvent{Event: "error", Gen: s.gen, Code: code, Chat: next.chat, Seq: next.seq})
		} else {
			s.w.emit(sentEvent{Event: "sent", Gen: s.gen, Chat: next.chat, Seq: next.seq, ID: taken.id, Unsaved: taken.unsaved})
			wake(s.rowsNow)
			wake(s.chatsWake)
		}
		if final != "" {
			s.fail(final)
		}
	}
}

// sendOne tries each send once. Nothing here or in wacli repeats a message that may have gone out.
// final ends the session, because the store no longer holds the account that the user chose.
func (s *session) sendOne(next outgoing) (taken accepted, code, final string) {
	ready := func() bool {
		s.mu.Lock()
		defer s.mu.Unlock()
		// The account can leave a group while a message to it waits. Another chat can be open by then.
		return !s.closing && !s.ended && s.ctx.Err() == nil && (!next.group || s.joined[next.chat])
	}
	if !ready() {
		return accepted{}, codeSendFailed, ""
	}
	st := s.profile.store
	now, code := s.inspect(s.ctx, st, s.profile.account)
	if (code == codeRevoked || code == codeInvalid) && !now.mayPass(s.profile.account, code) {
		return accepted{}, codeSendFailed, code
	}
	if code != "" || !ready() {
		return accepted{}, codeSendFailed, ""
	}
	if _, _, online := s.link(); !online || !now.LockHeld {
		return accepted{}, codeOffline, ""
	}
	// Being online can be a minute old, so ask again before every message.
	checked := holderOf(st)
	state, code := s.check(st)
	if code == codeRevoked || code == codeInvalid {
		return accepted{}, codeSendFailed, code
	}
	if code != "" || !ready() {
		return accepted{}, codeSendFailed, ""
	}
	if state != ownerOnline {
		s.setOffline()
	} else if next.group && !s.member(next.chat) {
		return accepted{}, codeSendFailed, ""
	}
	if _, _, online := s.link(); !online {
		return accepted{}, codeOffline, ""
	}
	taken, code = s.helper.send(s.ctx, st, checked, next.chat, next.body, next.reply, ready)
	return taken, code, ""
}

// member asks the archive whether a group accepts messages, because the account can have left it since
// the last list. A read that fails counts as a no.
func (s *session) member(group string) bool {
	var groups []storedGroup
	err := s.guarded(func() (err error) {
		groups, err = s.helper.groups(s.ctx, s.profile.store)
		return err
	})
	return err == nil && slices.ContainsFunc(groups, func(g storedGroup) bool { return g.JID == group && !g.IsParent })
}

func (s *session) current() *profile {
	s.mu.Lock()
	defer s.mu.Unlock()
	if s.profile == nil {
		return nil
	}
	return &profile{store: s.profile.store, account: s.profile.account, active: s.active, page: s.page}
}
