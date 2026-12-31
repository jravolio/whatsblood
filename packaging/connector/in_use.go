package sqliteutil

import (
	"errors"
	"io/fs"
	"os"
	"syscall"
)

// inUse reports whether the file beside a database means that reading it takes SQLite's locks.
// ReadOnlyURI asks about -journal, -wal and -shm, in that order, and skips the locks if all are false.
//
// An empty -wal alone holds no data. SQLite leaves one behind when a read-only open comes just after the
// database's last user deleted both files, and then refuses every read-only open that takes locks.
// Anything doubtful counts as in use.
func inUse(path, suffix string) bool {
	info, err := os.Lstat(path + suffix)
	if err != nil {
		return !errors.Is(err, fs.ErrNotExist)
	}
	if suffix != "-wal" || !info.Mode().IsRegular() || info.Size() != 0 {
		return true
	}
	// Whoever uses the log has an -shm, or holds a lock while making one or doing without.
	if _, err := os.Lstat(path + "-shm"); !errors.Is(err, fs.ErrNotExist) {
		return true
	}
	return locked(path)
}

// locked reports whether another process holds a lock on the file. Closing the file drops this process's
// own locks on it. That is safe here: if this process had the database open, there would be an -shm.
func locked(path string) bool {
	file, err := os.Open(path)
	if err != nil {
		return true
	}
	defer file.Close()
	lock := syscall.Flock_t{Type: syscall.F_WRLCK} // Zeros stand for the whole file.
	return syscall.FcntlFlock(file.Fd(), syscall.F_GETLK, &lock) != nil || lock.Type != syscall.F_UNLCK
}
