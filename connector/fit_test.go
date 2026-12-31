package main

import (
	"bytes"
	"encoding/json"
	"errors"
	"fmt"
	"io"
	"os"
	"path/filepath"
	"slices"
	"strconv"
	"strings"
	"testing"
)

const (
	fitFile  = "messages.fit"
	failFile = "messages.fail"
)

func init() {
	if filepath.Base(os.Args[0]) != helperName {
		return
	}
	input, err := io.ReadAll(os.Stdin)
	if err != nil {
		os.Exit(64)
	}
	fakeLongList(input)
	in, out, err := os.Pipe()
	if err != nil {
		os.Exit(64)
	}
	_, _ = out.Write(input)
	out.Close()
	os.Stdin = in
}

func fakeLongList(input []byte) {
	var args []string
	if json.Unmarshal(input, &args) != nil || !slices.Contains(args, "messages") {
		return
	}
	self, _ := os.Executable()
	beside := func(name string) string { return filepath.Join(filepath.Dir(self), name) }
	data, err := os.ReadFile(beside(fitFile))
	if err != nil {
		return
	}
	most, _ := strconv.Atoi(string(data))
	limit := 0
	for _, arg := range args {
		if v, ok := strings.CutPrefix(arg, "--limit="); ok {
			limit, _ = strconv.Atoi(v)
		}
	}
	appendLine(beside("limits.log"), strconv.Itoa(limit))
	if limit > most {
		appendLine(beside("pids.log"), strconv.Itoa(os.Getpid()))
		some := bytes.Repeat([]byte(" "), 1<<20)
		for written := 0; written <= listOutput; written += len(some) {
			_, _ = os.Stdout.Write(some)
		}
		os.Exit(0)
	}
	if _, err := os.Lstat(beside(failFile)); err == nil {
		os.Exit(fakeFailure("SYNTHETIC-PRIVATE read"))
	}
}

func (r *rig) fit(most int) {
	r.t.Helper()
	path := filepath.Join(r.dir, fitFile)
	err := os.Remove(path)
	if errors.Is(err, os.ErrNotExist) {
		err = nil
	}
	if most >= 0 {
		err = errors.Join(os.WriteFile(path+".new", []byte(strconv.Itoa(most)), 0o600), os.Rename(path+".new", path))
	}
	if err != nil {
		r.t.Fatal(err)
	}
}

func crowded() archive {
	a := sample()
	a.Messages = append(a.Messages, text(left, "L1", 4, "secret"))
	for i := range 400 {
		a.Messages = append(a.Messages, text(alice, fmt.Sprintf("N%d", i), 5+i, "newer"))
	}
	return a
}

func previews(chats []chat) (alices, lefts string) {
	for _, c := range chats {
		switch c.ID {
		case alice:
			alices = c.Preview
		case left:
			lefts = c.Preview
		}
	}
	return alices, lefts
}

func TestTheListOpensWithoutThePreviewsThatDoNotFit(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, crowded())
	r.fit(300)
	r.start()
	r.ask(request{Op: "existing", Gen: 1, Path: store})
	e := r.event("chats", 1)
	if alices, lefts := previews(e.Chats); len(e.Chats) != 4 || alices != "newer" || lefts != "" {
		t.Errorf("%d chats, with %q and %q", len(e.Chats), alices, lefts)
	}
	r.ask(request{Op: "refresh", Gen: 1})
	r.event("chats", 1)
}

func TestPreviewsThatNoLongerFitAreNotKept(t *testing.T) {
	r := newRig(t, plan{})
	store := r.store("mine", own, crowded())
	s := r.reading(store)
	read := func(most int) (alices, lefts string) {
		t.Helper()
		r.fit(most)
		if err := s.readChats(true); err != nil {
			t.Fatal(err)
		}
		return previews(r.event("chats", 1).Chats)
	}
	for _, step := range []struct {
		most          int
		alices, lefts string
	}{{-1, "newer", "Alice: secret"}, {300, "newer", ""}, {1, "newer", ""}, {0, "", ""}, {-1, "newer", "Alice: secret"}} {
		if alices, lefts := read(step.most); alices != step.alices || lefts != step.lefts {
			t.Errorf("with room for %d the previews are %q and %q", step.most, alices, lefts)
		}
		if _, code := s.open(store, own, ""); code != "" {
			t.Errorf("with room for %d the store gives %q", step.most, code)
		}
	}
}

func TestOnlyTooMuchOutputIsReadAgain(t *testing.T) {
	r := newRig(t, plan{})
	s := r.reading(r.store("mine", own, crowded()))
	if err := os.WriteFile(filepath.Join(r.dir, failFile), nil, 0o600); err != nil {
		t.Fatal(err)
	}
	reads := map[string]func() error{
		"previews": func() error { return s.readChats(true) },
		"a page":   func() error { _, _, err := s.latest(alice); return err },
	}
	for name, read := range reads {
		for most, tries := range map[int]int{1000: 1, 100: 4} {
			r.fit(most)
			_ = os.Remove(filepath.Join(r.dir, "limits.log"))
			err := read()
			var refused *helperError
			if !errors.As(err, &refused) {
				t.Errorf("%s with room for %d gives %v", name, most, err)
			}
			if name == "a page" {
				tries = min(tries, 2)
			}
			if limits := r.log("limits.log"); len(limits) != tries {
				t.Errorf("%s with room for %d asked for %q", name, most, limits)
			}
		}
	}
	if got := r.told(); len(got) != 0 {
		t.Errorf("the window got %q", got)
	}
}

func TestHistoryReachesEveryMessageInSmallerReads(t *testing.T) {
	for name, messages := range map[string][]map[string]any{
		"plain": numbered(330, plain),
		"shared seconds": numbered(330, func(i int) map[string]any {
			second := i / 7
			if i > 150 && i < 190 {
				second = 100
			} else if i >= 190 {
				second += 100
			}
			return text(alice, fmt.Sprintf("M%d", i), second, "x")
		}),
		"hidden": numbered(600, func(i int) map[string]any {
			m := plain(i)
			if i > 100 && i < 420 || i%9 == 0 {
				m["ReactionToID"], m["ReactionEmoji"] = "M1", "👍"
			}
			return m
		}),
	} {
		t.Run(name, func(t *testing.T) {
			w := newWindow(t, messages)
			w.fit(110)
			w.walk(func(step int) {
				if step == 1 {
					w.saved.Messages = append(w.saved.Messages, text(alice, "NEW", 5000, "arrived meanwhile"))
					w.save()
				}
			})
		})
	}
}

func TestASecondThatDoesNotFit(t *testing.T) {
	w := newWindow(t, numbered(250, func(i int) map[string]any {
		second := i
		if i >= 30 && i < 150 {
			second = 30
		}
		return text(alice, fmt.Sprintf("M%d", i), second, "x")
	}))
	want := w.shown()
	stuck := func(op string) (read []string) {
		t.Helper()
		for range want {
			w.ask(request{Op: op, Gen: 1, Chat: alice})
			v := w.answer()
			if v.Event == "messages" {
				if len(v.Messages) == 0 || !v.Earlier || !v.Later {
					t.Fatalf("%s gives %d messages, earlier %v, later %v", op, len(v.Messages), v.Earlier, v.Later)
				}
				if op == opOlder {
					read = append(v.ids(), read...)
				} else {
					read = append(read, v.ids()...)
				}
				continue
			}
			for range readFailures + 1 {
				before := len(w.log("limits.log"))
				w.ask(request{Op: op, Gen: 1, Chat: alice})
				if v = w.answer(); v.Event != "error" || v.Code != codeHistory || v.Chat != alice {
					t.Fatalf("got %+v", v)
				}
				if tries := len(w.log("limits.log")) - before; tries > 4 {
					t.Errorf("one step took %d reads", tries)
				}
			}
			return read
		}
		t.Fatalf("%s never stops", op)
		return nil
	}

	w.fit(110)
	latest := w.page(opLatest).ids()
	above := append(stuck(opOlder), latest...)
	if from := len(want) - len(above); from <= 30 || from >= 150 || !slices.Equal(above, want[from:]) {
		t.Fatalf("older read %d messages, or not in order", len(above))
	}
	w.fit(-1)
	if v := w.page(opOlder); v.Earlier || !slices.Equal(append(v.ids(), above...), want) {
		t.Fatalf("older went on with %d messages", len(v.Messages))
	}

	w.page(opLatest)
	start := w.page(opOlder).ids()
	w.fit(110)
	below := append(start, stuck(opNewer)...)
	if len(below) <= 50 || len(below) >= 150 || !slices.Equal(below, want[:len(below)]) {
		t.Fatalf("newer read %d messages, or not in order", len(below))
	}
	if v := w.page(opLatest); v.Later || !slices.Equal(v.ids(), latest) {
		t.Error("latest does not lead out of it")
	}
}

func TestAPageThatNoLongerFits(t *testing.T) {
	w := newWindow(t, numbered(650, plain))
	w.page(opOlder)
	w.fit(110)
	w.ask(request{Op: "refresh", Gen: 1})
	v := w.answer()
	if len(v.Messages) != 100 || v.Messages[0].ID != "M350" || v.Messages[99].ID != "M449" || !v.Earlier || !v.Later {
		t.Fatalf("the page has %d messages, earlier %v, later %v", len(v.Messages), v.Earlier, v.Later)
	}
	if v = w.page(opOlder); len(v.Messages) == 0 || v.Messages[len(v.Messages)-1].ID != "M349" {
		t.Error("older left a gap")
	}
}

func TestAPageOutOfReachIsNotEmpty(t *testing.T) {
	r := newRig(t, plan{})
	a := sample()
	a.Messages = numbered(300, func(i int) map[string]any { return text(alice, fmt.Sprintf("M%d", i), 5, "x") })
	s := r.reading(r.store("mine", own, a))
	r.fit(110)
	at := uint64(1767225605)
	now := page{ids: map[string]bool{"M3": true}, first: at, last: at, later: true}
	if _, event, err := s.again(alice, now); err != errTooMuchOutput {
		t.Errorf("got %d messages, %v", len(event.Messages), err)
	}
	r.fit(-1)
	if _, event, err := s.again(alice, now); err != nil || len(event.Messages) != 1 || event.Messages[0].ID != "M3" {
		t.Errorf("got %d messages, %v", len(event.Messages), err)
	}
}
