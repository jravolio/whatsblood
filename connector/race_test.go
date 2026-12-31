//go:build race

package main

import (
	"os"
	"path/filepath"
	"syscall"
)

// The race detector keeps a process for one more second at its end. A read waits for two of them.
const leaveAtOnce = "atexit_sleep_ms=0"

// The detector only looks at the environment that a process starts with, and the worker passes on
// nothing of its own. So each process that this binary plays starts itself again, with the same PID,
// and then drops the setting: the tests see the environment that the worker chose. A variable,
// because those are set before any init runs.
var _ = func() bool {
	if name := filepath.Base(os.Args[0]); name != helperName && name != workerName {
		return false
	}
	switch os.Getenv("GORACE") {
	case leaveAtOnce:
		return os.Unsetenv("GORACE") == nil
	case "":
		self, err := os.Executable()
		if err == nil {
			err = syscall.Exec(self, os.Args, append(os.Environ(), "GORACE="+leaveAtOnce))
		}
		panic(err)
	}
	return false
}()

func init() { racing = true }
