package main

import (
	"bytes"
	"context"
	"encoding/json"
	"errors"
	"io"
	"net"
	"regexp"
	"strings"
	"sync"
	"time"
)

// Limits on one helper command. Lists are far smaller in practice.
const (
	smallOutput = 1 << 20
	listOutput  = 32 << 20
)

var errNoHelper = errors.New("helper missing")

// helperError carries wacli's own message, which can quote numbers and IDs. Match on it, never pass it on.
type helperError struct{ message string }

func (e *helperError) Error() string { return "helper failed" }

type wacli struct{ launcher }

func globals(s store, flags ...string) []string {
	return append([]string{"--store", s.path, "--json"}, flags...)
}

// call runs one wacli command that answers with a JSON envelope and decodes its data.
func (h wacli) call(ctx context.Context, limit int, args []string, data any) error {
	result, err := h.run(ctx, limit, args)
	if result.started && result.exit == exitNoHelper {
		return errNoHelper
	}
	if err != nil {
		return err
	}
	var envelope struct {
		Success bool            `json:"success"`
		Data    json.RawMessage `json:"data"`
		Error   *string         `json:"error"`
	}
	if result.exit != 0 {
		// Warnings can come first, one per line.
		for line := range bytes.Lines(result.stderr) {
			if json.Unmarshal(line, &envelope) == nil && envelope.Error != nil {
				return &helperError{*envelope.Error}
			}
		}
		return &helperError{}
	}
	if err := json.Unmarshal(result.stdout, &envelope); err != nil {
		return err
	}
	if !envelope.Success || len(envelope.Data) == 0 {
		return errors.New("helper gave no result")
	}
	return json.Unmarshal(envelope.Data, data)
}

// read is call for commands that must leave the store as it is.
func (h wacli) read(ctx context.Context, s store, data any, command ...string) error {
	ctx, cancel := context.WithTimeout(ctx, readLimit)
	defer cancel()
	return h.call(ctx, listOutput, append(globals(s, "--read-only"), command...), data)
}

type status struct {
	Linked     bool   `json:"authenticated"`
	Revoked    bool   `json:"session_revoked"`
	Account    string `json:"linked_jid"`
	LockHeld   bool   `json:"lock_held"`
	Searchable bool   `json:"fts_enabled"`
	StoreError string `json:"store_error"`
}

// status reads local files only. A linked account can still have been removed on the phone.
func (h wacli) status(ctx context.Context, s store) (status, error) {
	var result status
	err := h.read(ctx, s, &result, "doctor")
	return result, err
}

// refusedBeforeSending lists the wacli 0.31.0 failures that prove nothing was accepted. Anything
// else, including an unknown message, might have been sent.
func refusedBeforeSending(message string) bool {
	for _, doubt := range []string{"may still have gone through", "check before retrying"} {
		if strings.Contains(message, doubt) {
			return false
		}
	}
	// Only the bare text comes from wacli's own look before sending. The library also says "websocket
	// not connected" when it loses the connection halfway.
	if message == "not connected" {
		return true
	}
	for _, refusal := range []string{
		"it was not sent",
		"unsupported send ",
		"store is locked",
		"not authenticated",
		"read-only mode",
		"send text to the linked account itself",
		"cannot quote message",
		"not found in local store for chat",
		"lookup quoted message:",
		"stored quoted sender is invalid",
		"--reply-to-sender is required because",
		"linked account JID is unavailable for quoted",
		"linked account LID is unavailable for quoted",
		"get group info for quoted outgoing message",
		"last send marker",
		// WhatsApp answered and said no.
		"server returned error",
		// Lookups that come before the message goes out.
		"failed to send usync query",
		"failed to get user info",
		"failed to get device list",
		"failed to get group members",
	} {
		if strings.Contains(message, refusal) {
			return true
		}
	}
	return false
}

func (h wacli) logout(ctx context.Context, s store) error {
	ctx, cancel := context.WithTimeout(ctx, logoutLimit+10*time.Second)
	defer cancel()
	var result struct {
		LoggedOut bool `json:"logged_out"`
	}
	args := globals(s, "--lock-wait=6s", "--timeout="+logoutLimit.String())
	if err := h.call(ctx, smallOutput, append(args, "auth", "logout"), &result); err != nil {
		return err
	}
	if !result.LoggedOut {
		return errors.New("not logged out")
	}
	return nil
}

// codeOutdated ends a connection when WhatsApp no longer accepts this version of the helper.
const codeOutdated = "outdated"

// eventOutdated is not one of wacli's events. Its sync only logs this refusal, and follow turns that
// line into an event. The log can hold private text, so nothing else in it is looked at.
const eventOutdated = "client_outdated"

var outdatedLine = regexp.MustCompile(
	`^\d\d:\d\d:\d\d\.\d{3} \[Client ERROR\] Client outdated \(405\) connect failure \(client version: [\d.]+\)$`)

// refusedPairing is how wacli ends a pairing after the same refusal. It says so once for the code and
// once for the login.
var refusedPairing = []string{"WhatsApp client outdated; ", "WhatsApp client is outdated; "}

// unfinishable lists how wacli 0.31.0 ends a pairing that another code cannot help. Each is the start
// of the whole error, because a general pairing error can quote anything after its own first words.
var unfinishable = []struct{ start, code string }{
	{"WhatsApp requires passkey verification, ", codePasskey},
	{"WhatsApp requires passkey confirmation, ", codePasskey},
	{"QR scanned, but multi-device is not enabled on the phone", codePhoneUnsupported},
}

// keptOut lists the errors with which sync ends when there is no network, or when another process
// took the store first.
var keptOut = []string{
	"failed to dial whatsapp web websocket",
	"timed out waiting for handshake response",
	"frame socket is closed",
	"store is locked",
}

// listening reports whether a sync has its socket open, even if it no longer answers.
func listening(s store) bool {
	conn, err := net.DialTimeout("unix", s.path+helperSocket, dialLimit)
	if err != nil {
		return false
	}
	conn.Close()
	return true
}

// stream is a long-running command that reports lifecycle events.
type stream struct {
	*helperProcess
	mu      sync.Mutex
	failure string
}

// follow starts wacli with --events and calls handle from one goroutine. Other output is dropped,
// because it can name people and messages.
func (h wacli) follow(ctx context.Context, args []string, handle func(event, code string)) (*stream, error) {
	s := &stream{}
	discard := func(r io.Reader) { _, _ = io.Copy(io.Discard, r) }
	p, err := h.start(args, discard, func(r io.Reader) {
		_ = readLines(r, maxDiagnostics, func(line []byte) {
			var event struct {
				Event string `json:"event"`
				Data  struct {
					Code    string `json:"code"`
					Message string `json:"message"`
				} `json:"data"`
			}
			if line == nil {
				return
			}
			if json.Unmarshal(line, &event) != nil || event.Event == "" {
				if outdatedLine.Match(line) {
					handle(eventOutdated, "")
				}
				return
			}
			if event.Event == "error" {
				s.mu.Lock()
				s.failure = event.Data.Message
				s.mu.Unlock()
			}
			handle(event.Event, event.Data.Code)
		})
	})
	if err != nil {
		return nil, err
	}
	s.helperProcess = p
	context.AfterFunc(ctx, p.stop)
	return s, nil
}

// failed reports whether the final error contains any of these texts. Call it after done.
func (s *stream) failed(texts ...string) bool {
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, text := range texts {
		if strings.Contains(s.failure, text) {
			return true
		}
	}
	return false
}

// unfinishable returns the code for a pairing that the phone or this helper cannot complete, or
// nothing. Call it after done.
func (s *stream) unfinishable() string {
	s.mu.Lock()
	defer s.mu.Unlock()
	for _, refusal := range unfinishable {
		if strings.HasPrefix(s.failure, refusal.start) {
			return refusal.code
		}
	}
	return ""
}
