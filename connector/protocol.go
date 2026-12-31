package main

import (
	"bufio"
	"bytes"
	"encoding/json"
	"errors"
	"io"
)

// maxLine is the most a line may hold before its newline, in both directions.
const maxLine = 1 << 20

type request struct {
	Op    string `json:"op"`
	Gen   uint64 `json:"gen"`
	Path  string `json:"path"`
	Chat  string `json:"chat"`
	Body  string `json:"body"`
	Reply string `json:"reply"`
	Seq   uint64 `json:"seq"`
}

// The codes a window can get. The text of an underlying error never leaves this process.
const (
	codeUnavailable  = "unavailable"
	codeInvalid      = "invalid"
	codeBusy         = "busy"
	codeExpired      = "expired"
	codeRevoked      = "revoked"
	codeOffline      = "offline"
	codeFailed       = "failed"
	codeSendFailed   = "send_failed"
	codeUncertain    = "uncertain"
	codeLogoutFailed = "logout_failed"
	codeHistory      = "history"

	codePasskey          = "passkey"
	codePhoneUnsupported = "phone_unsupported"
)

type availableEvent struct {
	Event string `json:"event"`
	Gen   uint64 `json:"gen"`
	Last  bool   `json:"last"`
}

type qrEvent struct {
	Event string `json:"event"`
	Gen   uint64 `json:"gen"`
	QR    string `json:"qr"`
}

type stateEvent struct {
	Event   string `json:"event"`
	Gen     uint64 `json:"gen"`
	Managed bool   `json:"managed"`
	// The last digits of the linked number, so that two accounts can be told apart. Never all of it.
	Account string `json:"account"`
}

type chatsEvent struct {
	Event string `json:"event"`
	Gen   uint64 `json:"gen"`
	Chats []chat `json:"chats"`
	// Only for a list that takes several lines. Part 0 starts it and the last one has no more.
	Part uint64 `json:"part,omitempty"`
	More bool   `json:"more,omitempty"`
	// The account has more chats than the list holds. Only in its last part.
	Truncated bool `json:"truncated,omitempty"`
}

type messagesEvent struct {
	Event    string    `json:"event"`
	Gen      uint64    `json:"gen"`
	Chat     string    `json:"chat"`
	Earlier  bool      `json:"earlier"`
	Later    bool      `json:"later"`
	Messages []message `json:"messages"`
}

type sentEvent struct {
	Event   string `json:"event"`
	Gen     uint64 `json:"gen"`
	Chat    string `json:"chat"`
	Seq     uint64 `json:"seq"`
	ID      string `json:"id"`
	Unsaved bool   `json:"unsaved"`
}

type errorEvent struct {
	Event string `json:"event"`
	Gen   uint64 `json:"gen"`
	Code  string `json:"code"`
	Chat  string `json:"chat,omitempty"`
	Seq   uint64 `json:"seq,omitempty"`
}

type closedEvent struct {
	Event string `json:"event"`
	Gen   uint64 `json:"gen"`
}

// encode returns one line with its newline.
func encode(event any) ([]byte, error) {
	var line bytes.Buffer
	encoder := json.NewEncoder(&line)
	encoder.SetEscapeHTML(false)
	if err := encoder.Encode(event); err != nil {
		return nil, err
	}
	if line.Len() > maxLine+1 {
		return nil, errLineTooLong
	}
	return line.Bytes(), nil
}

var errLineTooLong = errors.New("line too long")

// readLines calls yield with each line. A longer one is skipped to its end and passed as nil.
func readLines(input io.Reader, limit int, yield func([]byte)) error {
	reader := bufio.NewReaderSize(input, 64<<10)
	var line []byte
	tooLong := false
	for {
		part, err := reader.ReadSlice('\n')
		complete := err == nil
		if complete {
			part = part[:len(part)-1]
		}
		if tooLong = tooLong || len(line)+len(part) > limit; !tooLong {
			line = append(line, part...)
		}
		if err != nil && err != bufio.ErrBufferFull {
			return err
		}
		if !complete {
			continue
		}
		if tooLong {
			yield(nil)
		} else if len(line) > 0 {
			yield(line)
		}
		line, tooLong = line[:0], false
	}
}
