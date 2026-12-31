package main

import (
	"database/sql"
	"errors"
	"os"
	"path/filepath"
	"slices"
	"strings"
	"testing"
	"testing/iotest"

	"github.com/openclaw/wacli/internal/sqliteutil"
	"github.com/openclaw/wacli/internal/store"
)

func TestPrivateArguments(t *testing.T) {
	argv := []string{"wblood-wacli"}
	for _, test := range []struct {
		input string
		want  []string
	}{
		{`[]`, []string{}},
		{" [\"--json\", \"\", \"Olá 👋\\n\", \"\\ud83d\\udc4b\", \"--\"]\n", []string{"--json", "", "Olá 👋\n", "👋", "--"}},
		{`["` + strings.Repeat("x", maxArgumentBytes-4) + `"]`, []string{strings.Repeat("x", maxArgumentBytes-4)}},
		{"[" + strings.Repeat(`"",`, maxArguments-1) + `""]`, make([]string, maxArguments)},
	} {
		// cobra falls back to os.Args when it gets nil.
		got, err := readPrivateArguments(argv, strings.NewReader(test.input))
		if err != nil || got == nil || !slices.Equal(got, test.want) {
			t.Errorf("input of %d bytes: got %d arguments, error %v", len(test.input), len(got), err)
		}
	}
}

func TestPrivateArgumentsRejects(t *testing.T) {
	const secret = "SECRET"
	argv := []string{"wblood-wacli"}
	for name, input := range map[string]string{
		"empty":          ``,
		"null":           `null`,
		"string":         `"SECRET"`,
		"object":         `{"SECRET":1}`,
		"number":         `["SECRET",1]`,
		"null element":   `["SECRET",null]`,
		"nested":         `["SECRET",["x"]]`,
		"truncated":      `["SECRET"`,
		"trailing comma": `["SECRET",]`,
		"second value":   `["SECRET"] ["x"]`,
		"trailing text":  `["SECRET"] SECRET`,
		"bad escape":     `["SECRET\q"]`,
		"invalid UTF-8":  "[\"SECRET\xff\"]",
		"lone surrogate": `["SECRET\ud800"]`,
		"raw newline":    "[\"SECRET\n\"]",
		"NUL":            `["SECRET\u0000"]`,
		"byte limit":     `["` + strings.Repeat("x", maxArgumentBytes-3) + `"]`,
		"padded":         `["SECRET"]` + strings.Repeat(" ", maxArgumentBytes),
		"count limit":    "[" + strings.Repeat(`"",`, maxArguments) + `""]`,
	} {
		args, err := readPrivateArguments(argv, strings.NewReader(input))
		if err == nil || args != nil {
			t.Errorf("%s: accepted", name)
		} else if strings.Contains(err.Error(), secret) {
			t.Errorf("%s: the error quotes the input", name)
		}
	}
	if _, err := readPrivateArguments([]string{"wblood-wacli", secret}, strings.NewReader(`[]`)); err == nil || strings.Contains(err.Error(), secret) {
		t.Errorf("argv: got %v", err)
	}
	if _, err := readPrivateArguments(argv, iotest.ErrReader(errors.New(secret))); err == nil || strings.Contains(err.Error(), secret) {
		t.Errorf("read error: got %v", err)
	}
}

// madeStore lets upstream make an archive, then runs statements on it.
func madeStore(t *testing.T, name string, statements ...string) string {
	t.Helper()
	dir := filepath.Join(t.TempDir(), name)
	path := filepath.Join(dir, "wacli.db")
	made, err := store.Open(path)
	if err != nil {
		t.Fatal(err)
	}
	if err := made.Close(); err != nil {
		t.Fatal(err)
	}
	db, err := sql.Open("sqlite3", sqliteutil.FileURI(path, ""))
	if err != nil {
		t.Fatal(err)
	}
	defer db.Close()
	var newest int
	if err := db.QueryRow(`SELECT max(version) FROM schema_migrations`).Scan(&newest); err != nil || newest != newestMigration {
		t.Fatalf("upstream's newest migration is %d, not %d (%v)", newest, newestMigration, err)
	}
	for _, statement := range statements {
		if _, err := db.Exec(statement); err != nil {
			t.Fatal(err)
		}
	}
	return dir
}

const upgrade = `INSERT INTO schema_migrations VALUES (53, 'made up', 1)`

func TestPrivateArgumentsRefuseNewerStore(t *testing.T) {
	current, newer := madeStore(t, "Loja é 100%41"), madeStore(t, "Loja é 100%42", upgrade)
	// Only --store counts, so these must not lead to a refusal.
	t.Setenv("HOME", t.TempDir())
	t.Setenv("WACLI_STORE_DIR", newer)
	for _, test := range []struct {
		args []string
		want error
	}{
		{[]string{"--store", newer, "sync", "--follow"}, errNewerStore},
		{[]string{"sync", "--follow", "--store=" + newer}, errNewerStore},
		{[]string{"--store", current, "--read-only", "doctor", "--store", newer}, errNewerStore},
		{[]string{"--store", newer, "--read-only", "doctor", "--store", current}, nil},
		{[]string{"--store", current, "send", "text", "--to", "x", "--message=--store=" + newer}, nil},
		{[]string{"--store", current, "messages", "search", "--", "--store=" + newer}, nil},
		{[]string{"--store", newer + " missing", "store", "stats"}, nil},
		{[]string{"doctor"}, nil},
		{[]string{"--version"}, nil},
		{[]string{}, nil},
		// Upstream answers these without opening a store.
		{[]string{"--store", newer, "sync", "--help"}, nil},
		{[]string{"--store", newer, "sync", "--no-such-flag"}, nil},
		{[]string{"--store", newer, "--account", "x", "sync"}, nil},
		{[]string{"--store"}, nil},
	} {
		got := checkStore(test.args)
		if (got == nil) != (test.want == nil) || got != nil && got.err != test.want {
			t.Errorf("%q: got %+v, want %v", test.args, got, test.want)
		}
	}
	if _, err := os.Stat(newer + " missing"); err == nil {
		t.Error("a missing store was created")
	}
}

func TestPrivateArgumentsCheckSchema(t *testing.T) {
	file := func(content string) string {
		dir := t.TempDir()
		if err := os.WriteFile(filepath.Join(dir, "wacli.db"), []byte(content), 0o600); err != nil {
			t.Fatal(err)
		}
		return dir
	}
	folder := t.TempDir()
	if err := os.Mkdir(filepath.Join(folder, "wacli.db"), 0o700); err != nil {
		t.Fatal(err)
	}
	for name, test := range map[string]struct {
		dir  string
		want error
	}{
		"current":        {madeStore(t, "store"), nil},
		"older":          {madeStore(t, "store", `DELETE FROM schema_migrations WHERE version>40`), nil},
		"no table":       {madeStore(t, "store", `DROP TABLE schema_migrations`), nil},
		"empty file":     {file(""), nil},
		"newer":          {madeStore(t, "store", upgrade), errNewerStore},
		"question mark":  {madeRenamed(t, "a?mode=rwc#b", upgrade), errNewerStore},
		"changed table":  {madeStore(t, "store", `ALTER TABLE schema_migrations RENAME COLUMN version TO v`), errUnreadableStore},
		"not a database": {file(strings.Repeat("SECRET", 1000)), errUnreadableStore},
		"folder":         {folder, errUnreadableStore},
	} {
		if err := checkSchema(filepath.Join(test.dir, "wacli.db")); err != test.want {
			t.Errorf("%s: got %v, want %v", name, err, test.want)
		}
	}
}

// The commands are only checked here, never run.
func TestPrivateArgumentsLeftoverLog(t *testing.T) {
	for name, test := range map[string]struct {
		dir  string
		want error
	}{
		"current": {madeStore(t, "store"), nil},
		"newer":   {madeStore(t, "store", upgrade), errNewerStore},
	} {
		path := filepath.Join(test.dir, "wacli.db")
		if err := os.WriteFile(path+"-wal", nil, 0o600); err != nil {
			t.Fatal(err)
		}
		before, err := os.ReadFile(path)
		if err != nil {
			t.Fatal(err)
		}
		for _, args := range [][]string{
			{"--read-only", "doctor"}, {"--read-only", "chats", "list"}, {"store", "stats"},
			{"sync", "--follow"}, {"auth", "logout"},
		} {
			got := checkStore(append([]string{"--store", test.dir}, args...))
			if (got == nil) != (test.want == nil) || got != nil && got.err != test.want {
				t.Errorf("%s, %q: got %+v, want %v", name, args, got, test.want)
			}
		}
		after, err := os.ReadFile(path)
		files, _ := filepath.Glob(filepath.Join(test.dir, "*"))
		log, logErr := os.Stat(path + "-wal")
		if err != nil || !slices.Equal(before, after) || len(files) != 2 || logErr != nil || log.Size() != 0 {
			t.Errorf("%s: the store changed: %q", name, files)
		}
	}
}

// madeRenamed is madeStore for names that upstream refuses.
func madeRenamed(t *testing.T, name string, statements ...string) string {
	t.Helper()
	dir := madeStore(t, "store", statements...)
	renamed := filepath.Join(filepath.Dir(dir), name)
	if err := os.Rename(dir, renamed); err != nil {
		t.Fatal(err)
	}
	return renamed
}
