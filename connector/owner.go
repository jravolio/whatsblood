package main

import (
	"context"
	"crypto/rand"
	"encoding/hex"
	"encoding/json"
	"io"
	"net"
	"strings"
	"time"
)

// ownerRequest and ownerReply are the parts used here of wacli's own protocol between its commands
// and a running sync, version 1. Each connection carries one line in each direction.
//
// `wacli send text` speaks it too, but opens its own connection to WhatsApp if the sync has just
// stopped, and does not look for a removed device. Talking to the socket directly can do neither.
type ownerRequest struct {
	Version       int    `json:"version"`
	Kind          string `json:"kind"`
	To            string `json:"to,omitempty"`
	Message       string `json:"message,omitempty"`
	ReplyTo       string `json:"reply_to,omitempty"`
	NoPreview     bool   `json:"no_preview,omitempty"`
	HealthVersion int    `json:"health_version,omitempty"`
	HealthNonce   string `json:"health_nonce,omitempty"`
	TimeoutMS     int64  `json:"timeout_ms"`
	DeadlineMS    int64  `json:"deadline_unix_ms"`
}

type ownerReply struct {
	OK           bool   `json:"ok"`
	Error        string `json:"error"`
	Sent         bool   `json:"sent"`
	To           string `json:"to"`
	ID           string `json:"id"`
	StoreWarning string `json:"store_warning"`
	Health       struct {
		Version    int    `json:"version"`
		Nonce      string `json:"nonce"`
		Generation uint64 `json:"connection_generation"`
		Scope      string `json:"scope"`
	} `json:"health"`
}

const (
	dialLimit = 2 * time.Second
	// The owner answers just before the deadline it was given.
	replyMargin = 2 * time.Second
)

// ask sends one request to the process that holds the store. Until written is true, nothing can
// have come of it. ready has the last word once the connection stands, because from then on no other
// process can get the request.
func (h wacli) ask(ctx context.Context, s store, limit time.Duration, r ownerRequest, ready func() bool) (reply ownerReply, written bool, err error) {
	dialer := net.Dialer{Timeout: dialLimit}
	conn, err := dialer.DialContext(ctx, "unix", s.path+helperSocket)
	if err != nil {
		return reply, false, err
	}
	defer conn.Close()
	// Closing also withdraws a request that the owner has not started on.
	defer context.AfterFunc(ctx, func() { conn.Close() })()
	deadline := time.Now().Add(limit)
	_ = conn.SetDeadline(deadline.Add(replyMargin))
	r.Version, r.TimeoutMS, r.DeadlineMS = 1, limit.Milliseconds(), deadline.UnixMilli()
	line, err := json.Marshal(r)
	if err != nil {
		return reply, false, err
	}
	// The last look before a message leaves this process.
	if s.revoked() || ctx.Err() != nil || !ready() {
		return reply, false, errUnusableStore
	}
	n, err := conn.Write(append(line, '\n'))
	if err != nil {
		return reply, n > 0, err
	}
	err = json.NewDecoder(io.LimitReader(conn, smallOutput)).Decode(&reply)
	return reply, true, err
}

type ownerState int

const (
	ownerSilent ownerState = iota
	ownerOffline
	ownerOnline
)

// health asks the owner for one round trip to WhatsApp.
func (h wacli) health(ctx context.Context, s store) ownerState {
	var random [16]byte
	_, _ = rand.Read(random[:])
	nonce := hex.EncodeToString(random[:])
	reply, _, err := h.ask(ctx, s, healthLimit, ownerRequest{Kind: "sync_health", HealthVersion: 1, HealthNonce: nonce},
		func() bool { return true })
	switch {
	case err != nil:
	case reply.OK && reply.Health.Version == 1 && reply.Health.Nonce == nonce &&
		reply.Health.Generation > 0 && reply.Health.Scope == "transport":
		return ownerOnline
	case !reply.OK && strings.HasPrefix(reply.Error, "sync transport health "):
		return ownerOffline
	}
	return ownerSilent
}

type accepted struct {
	id      string
	unsaved bool
}

// send returns the ID WhatsApp accepted, or the code to report. Only the holder that was checked gets
// the message, not one that has taken the store since. ready must not take long. If it says no, nothing
// is sent.
func (h wacli) send(ctx context.Context, s store, checked holder, chat, body, reply string, ready func() bool) (taken accepted, code string) {
	answer, written, err := h.ask(ctx, s, sendLimit,
		ownerRequest{Kind: "text", To: chat, Message: body, ReplyTo: reply, NoPreview: true},
		func() bool { return s.unchanged() && holderOf(s) == checked && ready() })
	switch {
	case !written:
		return accepted{}, codeSendFailed
	case err != nil:
		return accepted{}, codeUncertain
	case answer.OK && answer.Sent && answer.ID != "":
		moved := answer.To != "" && answer.To != chat
		return accepted{id: answer.ID, unsaved: moved || answer.StoreWarning != ""}, ""
	case !answer.OK && refusedBeforeSending(answer.Error):
		return accepted{}, codeSendFailed
	}
	return accepted{}, codeUncertain
}
