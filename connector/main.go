// Command wblood-connector links one WhatsApp account through the wblood-wacli helper beside it and
// passes chats to the window. README.md has the protocol.
package main

import (
	"os"
	"os/signal"
	"syscall"
)

func main() {
	// Nothing goes to stderr and nothing is left in a core file: both could hold messages.
	_ = syscall.Setrlimit(syscall.RLIMIT_CORE, &syscall.Rlimit{})
	syscall.Umask(0o077)
	if len(os.Args) == 2 && os.Args[1] == guardMode {
		os.Exit(runGuard())
	}
	if len(os.Args) != 1 {
		os.Exit(64)
	}
	// A closed socket then fails the write instead of ending the process halfway through. Caught, not
	// ignored, because helpers would inherit an ignored signal.
	signal.Notify(make(chan os.Signal, 1), syscall.SIGPIPE)
	self, err := os.Executable()
	if err != nil {
		os.Exit(70)
	}
	home, _ := os.UserHomeDir()
	w := newWorker(self, liveRoot(home), os.Stdout)
	stop := make(chan os.Signal, 1)
	signal.Notify(stop, syscall.SIGTERM, syscall.SIGINT, syscall.SIGHUP)
	go func() {
		<-stop
		w.close()
	}()
	go w.read(os.Stdin)
	w.run()
}
