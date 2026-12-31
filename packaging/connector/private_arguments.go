package main

import (
	"database/sql"
	"encoding/json/v2"
	"errors"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"strings"
	"time"

	"github.com/openclaw/wacli/internal/out"
	"github.com/openclaw/wacli/internal/sqliteutil"
)

const (
	maxArgumentBytes = 1 << 20
	maxArguments     = 256
	// The last entry of schemaMigrations in internal/store/migrations.go, which nothing exports.
	newestMigration  = 52
	exitRefusedStore = 65
)

// Fixed text, because SQLite's own errors can name files.
var (
	errNewerStore      = errors.New("the store is from a newer wacli; the command was not run")
	errUnreadableStore = errors.New("the store's version cannot be read; the command was not run")
)

// privateArguments reads the command line as one JSON string array from stdin, up to EOF.
// Other processes can read argv, so message text, store paths and JIDs must not appear there.
// It exits here if the command names a store that this version must not open.
func privateArguments() []string {
	args, err := readPrivateArguments(os.Args, os.Stdin)
	if err != nil {
		_, _ = os.Stderr.WriteString("wblood-wacli: " + err.Error() + "\n")
		os.Exit(64)
	}
	if refused := checkStore(args); refused != nil {
		os.Exit(refused.report())
	}
	return args
}

// refusal is a command that must not run, with the flags that say how to report it.
type refusal struct {
	flags    *rootFlags
	storeDir string
	doctor   bool
	err      error
}

// checkStore looks at the store that --store names, because upstream repairs the schema of any store
// it opens for writing, even one from a newer release. Without --store it opens nothing, so it never
// touches a default profile. Whatever upstream refuses by itself is left to upstream.
func checkStore(args []string) *refusal {
	root, flags := newRootCmd()
	root.SetOut(io.Discard)
	root.SetErr(io.Discard)
	if help, err := checkArguments(root, args); help != nil || err != nil {
		return nil
	}
	// The same two steps that Execute takes, so both see the same --store.
	cmd, rest, err := root.Find(args)
	if err != nil || cmd.ParseFlags(rest) != nil || flags.storeDir == "" {
		return nil
	}
	storeDir, err := resolveStoreDir(flags)
	if err != nil {
		return nil
	}
	if err := checkSchema(filepath.Join(storeDir, "wacli.db")); err != nil {
		return &refusal{flags, storeDir, cmd.CommandPath() == "wacli doctor", err}
	}
	return nil
}

// checkSchema tries again for a moment, because a good store cannot be read while its last user is
// closing it.
func checkSchema(path string) error {
	err := readSchema(path)
	for end := time.Now().Add(250 * time.Millisecond); err == errUnreadableStore && time.Now().Before(end); {
		time.Sleep(25 * time.Millisecond)
		err = readSchema(path)
	}
	return err
}

// readSchema changes nothing, not even the files beside the database. An archive that is missing,
// empty or older than the migrations table is fine.
func readSchema(path string) error {
	if _, err := os.Stat(path); errors.Is(err, fs.ErrNotExist) {
		return nil
	}
	db, err := sql.Open("sqlite3", sqliteutil.ReadOnlyURI(path, false))
	if err != nil {
		return errUnreadableStore
	}
	defer db.Close()
	var found bool
	if db.QueryRow(`SELECT EXISTS(SELECT 1 FROM sqlite_master WHERE name='schema_migrations')`).Scan(&found) != nil {
		return errUnreadableStore
	}
	if !found {
		return nil
	}
	if db.QueryRow(`SELECT EXISTS(SELECT 1 FROM schema_migrations WHERE version>?)`, newestMigration).Scan(&found) != nil {
		return errUnreadableStore
	}
	if found {
		return errNewerStore
	}
	return nil
}

// report writes what upstream would for a failure and returns the exit status. A read-only doctor
// succeeds with store_error, as it does for any store that it cannot open. Nothing else was read, so
// its other fields say nothing.
func (r *refusal) report() int {
	if r.doctor && r.flags.asJSON && r.flags.isReadOnly() {
		if out.WriteJSON(os.Stdout, doctorReport{
			StoreDir: r.storeDir, ConnectionState: "disconnected", StoreError: r.err.Error(),
		}) != nil {
			return 1
		}
		return 0
	}
	writeRootError(*r.flags, r.err)
	return exitRefusedStore
}

// Errors are fixed text because decoder errors can quote the input.
func readPrivateArguments(argv []string, input io.Reader) ([]string, error) {
	if len(argv) != 1 {
		return nil, errors.New("arguments are read from stdin only")
	}
	data, err := io.ReadAll(io.LimitReader(input, maxArgumentBytes+1))
	if err != nil {
		return nil, errors.New("stdin could not be read")
	}
	if len(data) > maxArgumentBytes {
		return nil, errors.New("stdin is over 1 MiB")
	}
	// Pointers tell null apart from an empty string.
	var values []*string
	if json.Unmarshal(data, &values) != nil || values == nil {
		return nil, errors.New("stdin must be one JSON array of strings")
	}
	if len(values) > maxArguments {
		return nil, errors.New("stdin has over 256 arguments")
	}
	args := make([]string, len(values))
	for i, value := range values {
		if value == nil {
			return nil, errors.New("stdin must be one JSON array of strings")
		}
		// A real argv cannot carry NUL, so upstream never expects one.
		if strings.ContainsRune(*value, 0) {
			return nil, errors.New("arguments cannot contain NUL")
		}
		args[i] = *value
	}
	return args, nil
}
