package sqliteutil

import (
	"os"
	"path/filepath"
	"testing"
)

// test_connector.py has the cases with another process. Upstream's own test wants locks for an empty -wal.
func TestInUse(t *testing.T) {
	const locks = "_busy_timeout=5000&mode=ro&_query_only=1&readonly_shm=1"
	for name, test := range map[string]struct {
		files map[string]string
		want  string
	}{
		"alone":             {nil, locks + "&immutable=1"},
		"empty log":         {map[string]string{"-wal": ""}, locks + "&immutable=1"},
		"one byte":          {map[string]string{"-wal": "x"}, locks},
		"index":             {map[string]string{"-shm": ""}, locks},
		"empty log, index":  {map[string]string{"-wal": "", "-shm": ""}, locks},
		"journal":           {map[string]string{"-journal": ""}, locks},
		"empty log,journal": {map[string]string{"-wal": "", "-journal": ""}, locks},
	} {
		path := filepath.Join(t.TempDir(), "a?b#c.db")
		write(t, path, "made up")
		for suffix, content := range test.files {
			write(t, path+suffix, content)
		}
		if got := ReadOnlyURI(path, false); got != FileURI(path, test.want) {
			t.Errorf("%s: got %s", name, got)
		}
		if got := ReadOnlyURI(path, true); got != FileURI(path, "_foreign_keys=on&"+test.want) {
			t.Errorf("%s, foreign keys: got %s", name, got)
		}
		if left, err := os.ReadDir(filepath.Dir(path)); err != nil || len(left) != 1+len(test.files) {
			t.Errorf("%s: files changed: %v, %v", name, left, err)
		}
	}
}

func TestInUseWhenInDoubt(t *testing.T) {
	path := filepath.Join(t.TempDir(), "wacli.db")
	write(t, path+"-wal", "")
	if !inUse(path, "-wal") {
		t.Error("a database that cannot be opened")
	}
	write(t, path, "made up")
	if inUse(path, "-wal") {
		t.Error("an empty log beside a free database is in use")
	}
	for name, replace := range map[string]func(string) error{
		"folder": func(log string) error { return os.Mkdir(log, 0o700) },
		"link":   func(log string) error { return os.Symlink(os.DevNull, log) },
		"broken": func(log string) error { return os.Symlink("missing", log) },
	} {
		if err := os.Remove(path + "-wal"); err != nil {
			t.Fatal(err)
		}
		if err := replace(path + "-wal"); err != nil {
			t.Fatal(err)
		}
		if !inUse(path, "-wal") {
			t.Errorf("%s: not in use", name)
		}
	}
	if !inUse(filepath.Join(path, "x"), "-wal") {
		t.Error("a path that cannot be looked at")
	}
}

func write(t *testing.T, path, content string) {
	t.Helper()
	if err := os.WriteFile(path, []byte(content), 0o600); err != nil {
		t.Fatal(err)
	}
}
