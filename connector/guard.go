package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"os"
	"os/exec"
	"os/signal"
	"path/filepath"
	"sync"
	"syscall"
	"time"
)

const (
	guardMode      = "guard"
	helperName     = "wblood-wacli"
	guardPipe      = 3
	exitNoHelper   = 119
	maxDiagnostics = 64 << 10
)

// How long a helper gets between SIGTERM and SIGKILL. It says goodbye to WhatsApp in this time.
var helperGrace = 5 * time.Second

// runGuard starts the helper and stops it when the worker closes the pipe or dies. macOS has no
// other way to tie a child to its parent. The helper inherits stdin, stdout and stderr.
func runGuard() int {
	syscall.CloseOnExec(guardPipe)
	worker := os.NewFile(guardPipe, "worker")
	// Caught, not ignored, because the helper would inherit an ignored signal.
	signal.Notify(make(chan os.Signal, 1), syscall.SIGTERM, syscall.SIGINT, syscall.SIGHUP)
	self, err := os.Executable()
	if err != nil {
		return exitNoHelper
	}
	path := filepath.Join(filepath.Dir(self), helperName)
	if info, err := os.Lstat(path); err != nil || !info.Mode().IsRegular() {
		return exitNoHelper
	}
	helper := exec.Command(path)
	helper.Stdin, helper.Stdout, helper.Stderr = os.Stdin, os.Stdout, os.Stderr
	if helper.Start() != nil {
		return exitNoHelper
	}
	go func() {
		_, _ = io.Copy(io.Discard, worker)
		_ = helper.Process.Signal(syscall.SIGTERM)
		time.Sleep(helperGrace)
		_ = helper.Process.Kill()
	}()
	_ = helper.Wait()
	if status, ok := helper.ProcessState.Sys().(syscall.WaitStatus); ok && status.Signaled() {
		return 128 + int(status.Signal())
	}
	return helper.ProcessState.ExitCode()
}

// launcher starts guarded helpers with a fixed program, an empty home and no inherited settings.
type launcher struct {
	self string
	home string
}

func (l launcher) environment() []string {
	return []string{
		"HOME=" + l.home,
		"TMPDIR=" + filepath.Join(l.home, "tmp"),
		"PATH=/usr/bin:/bin:/usr/sbin:/sbin",
		"LANG=en_US.UTF-8",
		"GOTRACEBACK=none",
		"WACLI_DEVICE_LABEL=WhatsBlood",
	}
}

type helperProcess struct {
	cmd      *exec.Cmd
	lifeline *os.File
	stopOnce sync.Once
	done     chan struct{}
	exit     int
}

// start runs the helper until it exits or stop is called. It reads stdout and stderr through the two
// functions, which must return at EOF. args travel through stdin.
func (l launcher) start(args []string, stdout, stderr func(io.Reader)) (*helperProcess, error) {
	input, err := json.Marshal(args)
	if err != nil {
		return nil, err
	}
	var files [3][2]*os.File
	for i := range files {
		if files[i][0], files[i][1], err = os.Pipe(); err != nil {
			closeFiles(files[:i])
			return nil, err
		}
	}
	lifeline, out, diagnostics := files[0], files[1], files[2]
	cmd := exec.Command(l.self, guardMode)
	cmd.Env = l.environment()
	cmd.Dir = l.home
	cmd.Stdin, cmd.Stdout, cmd.Stderr = bytes.NewReader(input), out[1], diagnostics[1]
	cmd.ExtraFiles = []*os.File{lifeline[0]}
	cmd.WaitDelay = time.Second
	// One group for guard and helper, so that nothing survives if the guard itself is killed.
	cmd.SysProcAttr = &syscall.SysProcAttr{Setpgid: true}
	if err := cmd.Start(); err != nil {
		closeFiles(files[:])
		return nil, err
	}
	lifeline[0].Close()
	out[1].Close()
	diagnostics[1].Close()
	var readers sync.WaitGroup
	readers.Go(func() { stdout(out[0]); out[0].Close() })
	readers.Go(func() { stderr(diagnostics[0]); diagnostics[0].Close() })
	p := &helperProcess{cmd: cmd, lifeline: lifeline[1], done: make(chan struct{})}
	go func() {
		_ = cmd.Wait()
		if p.exit = cmd.ProcessState.ExitCode(); p.exit < 0 {
			_ = syscall.Kill(-cmd.Process.Pid, syscall.SIGKILL)
		}
		readers.Wait()
		p.lifeline.Close()
		close(p.done)
	}()
	return p, nil
}

func closeFiles(pairs [][2]*os.File) {
	for _, pair := range pairs {
		pair[0].Close()
		pair[1].Close()
	}
}

// stop asks the guard to end the helper. Wait on done for the result.
func (p *helperProcess) stop() {
	p.stopOnce.Do(func() {
		p.lifeline.Close()
		time.AfterFunc(helperGrace+2*time.Second, func() {
			select {
			case <-p.done:
			default:
				_ = syscall.Kill(-p.cmd.Process.Pid, syscall.SIGKILL)
			}
		})
	})
}

type output struct {
	stdout, stderr []byte
	exit           int
	started        bool
}

var errTooMuchOutput = errors.New("too much output")

// run is start for a command that ends by itself. After ctx ends it still waits for the exit.
func (l launcher) run(ctx context.Context, limit int, args []string) (output, error) {
	if err := ctx.Err(); err != nil {
		return output{}, err
	}
	var result output
	var overflow bool
	p, err := l.start(args, func(r io.Reader) {
		result.stdout, _ = io.ReadAll(io.LimitReader(r, int64(limit)+1))
		overflow = len(result.stdout) > limit
		_, _ = io.Copy(io.Discard, r)
	}, func(r io.Reader) {
		result.stderr, _ = io.ReadAll(io.LimitReader(r, maxDiagnostics))
		_, _ = io.Copy(io.Discard, r)
	})
	if err != nil {
		return output{}, err
	}
	cancel := context.AfterFunc(ctx, p.stop)
	<-p.done
	cancel()
	result.exit, result.started = p.exit, true
	if ctx.Err() != nil && result.exit != 0 {
		return result, ctx.Err()
	}
	if overflow {
		return result, errTooMuchOutput
	}
	return result, nil
}
