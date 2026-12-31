package main

import (
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"errors"
	"io"
	"io/fs"
	"os"
	"path/filepath"
	"regexp"
	"strings"
	"syscall"
	"unicode"
	"unicode/utf8"
)

const (
	markerName = "last-account.json"
	// sun_path holds 104 bytes on macOS with its NUL. The helper binds this name in the store.
	maxSocketPath = 103
	helperSocket  = "/.send.sock"
	revokedName   = "SESSION_REVOKED"
	// newStore puts this in the folders it makes. The marker repeats what is in it.
	ownerName = ".whatsblood-owner"
)

var (
	errUnusableStore = errors.New("unusable store")
	managedName      = regexp.MustCompile(`^[0-9a-f]{8}$`)
)

func liveRoot(home string) string {
	return filepath.Join(home, "Library", "Application Support", "WhatsBlood Live")
}

// store is a folder that passed openStore. The device and inodes notice a folder or an archive swapped
// later. wacli never replaces wacli.db, and nothing in it says whose messages it holds.
type store struct {
	path     string
	dev, ino uint64
	archive  uint64 // The inode of wacli.db. 0 before there is one.
	// owner is what ownerName holds if this worker linked the account here, and empty otherwise.
	owner string
}

// managed reports whether the worker may log this account out.
func (s store) managed() bool { return s.owner != "" }

type marker struct {
	Version int    `json:"v"`
	Store   string `json:"store"`
	Account string `json:"account"`
	Owner   string `json:"owner,omitempty"`
}

func identity(info fs.FileInfo) (owner uint32, links, dev, ino uint64) {
	st := info.Sys().(*syscall.Stat_t)
	return st.Uid, uint64(st.Nlink), uint64(st.Dev), uint64(st.Ino)
}

func private(info fs.FileInfo) bool {
	owner, _, _, _ := identity(info)
	return int(owner) == os.Geteuid() && info.Mode().Perm()&0o077 == 0
}

// prepareRoot makes the worker's own folders. They are the only ones whose modes it changes.
func prepareRoot(root string) (home string, err error) {
	if !filepath.IsAbs(root) {
		return "", errUnusableStore
	}
	if err := os.MkdirAll(filepath.Dir(root), 0o700); err != nil {
		return "", err
	}
	home = filepath.Join(root, ".home")
	for _, dir := range []string{root, home, filepath.Join(home, "tmp")} {
		if err := os.Mkdir(dir, 0o700); err != nil && !errors.Is(err, fs.ErrExist) {
			return "", err
		}
		info, err := os.Lstat(dir)
		if err != nil {
			return "", err
		}
		if owner, _, _, _ := identity(info); !info.IsDir() || int(owner) != os.Geteuid() {
			return "", errUnusableStore
		}
		if info.Mode().Perm() != 0o700 {
			if err := os.Chmod(dir, 0o700); err != nil {
				return "", err
			}
		}
	}
	return home, nil
}

// newStore makes an empty folder for one pairing attempt.
func newStore(root string) (store, error) {
	var name [4]byte
	_, _ = rand.Read(name[:])
	root, err := filepath.EvalSymlinks(root)
	if err != nil {
		return store{}, err
	}
	path := filepath.Join(root, hex.EncodeToString(name[:]))
	if len(path)+len(helperSocket) > maxSocketPath {
		return store{}, errUnusableStore
	}
	// Mkdir fails if the name is taken, so an older account is never reused.
	if err := os.Mkdir(path, 0o700); err != nil {
		return store{}, err
	}
	made, err := statStore(path)
	if err != nil {
		return store{}, err
	}
	made.owner = rand.Text()
	file, err := os.OpenFile(filepath.Join(path, ownerName), os.O_WRONLY|os.O_CREATE|os.O_EXCL|syscall.O_NOFOLLOW, 0o600)
	if err == nil {
		_, err = file.WriteString(made.owner)
		err = errors.Join(err, file.Sync(), file.Close())
	}
	if err != nil {
		made.discard()
		return store{}, err
	}
	return made, nil
}

func statStore(path string) (store, error) {
	info, err := os.Lstat(path)
	if err != nil {
		return store{}, err
	}
	if !info.IsDir() || !private(info) {
		return store{}, errUnusableStore
	}
	_, _, dev, ino := identity(info)
	return store{path: path, dev: dev, ino: ino}, nil
}

// madeHere reports whether newStore made this folder with this owner. A copy elsewhere, or a folder
// that someone put here, is not ours to log out.
func (s store) madeHere(root, owner string) bool {
	live, err := os.Stat(root)
	if err != nil {
		return false
	}
	parent, err := os.Stat(filepath.Dir(s.path))
	if err != nil || !os.SameFile(live, parent) || !managedName.MatchString(filepath.Base(s.path)) {
		return false
	}
	written, err := readPrivate(filepath.Join(s.path, ownerName))
	return err == nil && owner != "" && string(written) == owner && s.unchanged()
}

// openStore accepts a folder that only this user can reach and that already holds a session. It
// changes nothing. Whether the session is linked and readable is up to the helper. The result is not
// managed, wherever the folder is.
func openStore(path string) (store, error) {
	if !filepath.IsAbs(path) || !utf8.ValidString(path) || strings.ContainsAny(path, "?#") ||
		strings.ContainsFunc(path, unicode.IsControl) {
		return store{}, errUnusableStore
	}
	// The folder itself must not be a link, which statStore checks. macOS has some above it, like /tmp.
	path = filepath.Clean(path)
	parent, err := filepath.EvalSymlinks(filepath.Dir(path))
	if err != nil {
		return store{}, err
	}
	path = filepath.Join(parent, filepath.Base(path))
	if len(path)+len(helperSocket) > maxSocketPath {
		return store{}, errUnusableStore
	}
	for dir := filepath.Dir(path); ; dir = filepath.Dir(dir) {
		info, err := os.Lstat(dir)
		if err != nil {
			return store{}, err
		}
		owner, _, _, _ := identity(info)
		shared := info.Mode().Perm()&0o002 != 0 && info.Mode()&fs.ModeSticky == 0
		if owner != 0 && int(owner) != os.Geteuid() || shared {
			return store{}, errUnusableStore
		}
		if dir == filepath.Dir(dir) {
			break
		}
	}
	opened, err := statStore(path)
	if err != nil {
		return store{}, err
	}
	// Every file the helper opens by name. A link here could send its writes somewhere else.
	names := []string{"session.db", "wacli.db"}
	for _, database := range names[:2] {
		names = append(names, database+"-wal", database+"-shm", database+"-journal")
	}
	names = append(names, "LOCK", revokedName, "HEARTBEAT", ".last-send-at", helperSocket[1:])
	for i, name := range names {
		info, err := os.Lstat(filepath.Join(path, name))
		if errors.Is(err, fs.ErrNotExist) && i >= 2 {
			continue
		}
		if err != nil {
			return store{}, err
		}
		owner, links, _, ino := identity(info)
		expected := info.Mode().IsRegular() && links == 1
		if name == helperSocket[1:] {
			expected = info.Mode().Type() == fs.ModeSocket
		}
		// Others cannot get past the folder, so a file they could read there is no reason to refuse.
		if !expected || int(owner) != os.Geteuid() || info.Mode().Perm()&0o022 != 0 {
			return store{}, errUnusableStore
		}
		if name == "wacli.db" {
			opened.archive = ino
		}
	}
	return opened, nil
}

// unchanged reports whether the path still names the folder that was checked, with the same archive.
func (s store) unchanged() bool {
	now, err := statStore(s.path)
	if err != nil || now.dev != s.dev || now.ino != s.ino {
		return false
	}
	if s.archive == 0 {
		return true
	}
	info, err := os.Lstat(filepath.Join(s.path, "wacli.db"))
	if err != nil {
		return false
	}
	_, _, _, ino := identity(info)
	return ino == s.archive
}

// revoked looks for the file wacli writes when the phone removes this device.
func (s store) revoked() bool { return s.has(revokedName) }

// has reports whether a name exists in the folder. If that cannot be told, the answer is yes.
func (s store) has(name string) bool {
	_, err := os.Lstat(filepath.Join(s.path, name))
	return !errors.Is(err, fs.ErrNotExist)
}

// discard deletes a folder that newStore made. It works from an open handle, so a folder that has
// taken this one's place is left alone.
func (s store) discard() {
	dir, err := os.OpenRoot(s.path)
	if err != nil {
		return
	}
	defer dir.Close()
	info, err := dir.Stat(".")
	if err != nil {
		return
	}
	if _, _, dev, ino := identity(info); dev != s.dev || ino != s.ino {
		return
	}
	entries, _ := fs.ReadDir(dir.FS(), ".")
	for _, entry := range entries {
		_ = dir.RemoveAll(entry.Name())
	}
	// Removes nothing but an empty folder.
	_ = os.Remove(s.path)
}

// hasMarker looks at the name only.
func hasMarker(root string) bool {
	info, err := os.Lstat(filepath.Join(root, markerName))
	return err == nil && info.Mode().IsRegular()
}

// readPrivate reads a small file that the worker wrote itself.
func readPrivate(path string) ([]byte, error) {
	// O_NONBLOCK so that a pipe with this name cannot hold the worker.
	file, err := os.OpenFile(path, os.O_RDONLY|syscall.O_NOFOLLOW|syscall.O_NONBLOCK, 0)
	if err != nil {
		return nil, err
	}
	defer file.Close()
	info, err := file.Stat()
	if err != nil {
		return nil, err
	}
	if !info.Mode().IsRegular() || !private(info) {
		return nil, errUnusableStore
	}
	return io.ReadAll(io.LimitReader(file, 4<<10))
}

func readMarker(root string) (marker, error) {
	var m marker
	data, err := readPrivate(filepath.Join(root, markerName))
	if err != nil {
		return m, err
	}
	if err := json.Unmarshal(data, &m); err != nil {
		return m, err
	}
	if m.Version != 1 || m.Store == "" || m.Account == "" {
		return m, errUnusableStore
	}
	return m, nil
}

func writeMarker(root string, s store, account string) error {
	data, err := json.Marshal(marker{Version: 1, Store: s.path, Account: account, Owner: s.owner})
	if err != nil {
		return err
	}
	file, err := os.CreateTemp(root, ".last-account-*")
	if err != nil {
		return err
	}
	_, err = file.Write(append(data, '\n'))
	err = errors.Join(err, file.Sync(), file.Close())
	if err == nil {
		err = os.Rename(file.Name(), filepath.Join(root, markerName))
	}
	if err != nil {
		_ = os.Remove(file.Name())
	}
	return err
}

func clearMarker(root string) error {
	if err := os.Remove(filepath.Join(root, markerName)); !errors.Is(err, fs.ErrNotExist) {
		return err
	}
	return nil
}
