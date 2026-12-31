package main

import (
	"context"
	"regexp"
	"slices"
	"strconv"
	"strings"
	"time"
	"unicode"
	"unicode/utf8"
)

const (
	maxChats    = 10000
	maxMessages = 200
	maxGroups   = maxChats
	maxTitle    = 120
	maxPreview  = 160
	maxQuote    = 300
	maxBody     = 65536
	personHost  = "@s.whatsapp.net"
	hiddenHost  = "@lid"
	groupHost   = "@g.us"
)

var (
	chatID    = regexp.MustCompile(`^[0-9A-Za-z._-]{1,64}@(s\.whatsapp\.net|lid|g\.us|broadcast)$`)
	messageID = regexp.MustCompile(`^[0-9A-Za-z._:=+/-]{1,128}$`)
)

type chat struct {
	ID          string `json:"id"`
	Title       string `json:"title"`
	Preview     string `json:"preview"`
	PreviewKind string `json:"preview_kind"`
	TS          uint64 `json:"ts"`
	Unread      uint64 `json:"unread"`
	Group       bool   `json:"group"`
	CanSend     bool   `json:"can_send"`
}

type message struct {
	ID      string `json:"id"`
	Sender  string `json:"sender"`
	Body    string `json:"body"`
	TS      uint64 `json:"ts"`
	Mine    bool   `json:"mine"`
	Kind    string `json:"kind"`
	Quote   string `json:"quote"`
	NoReply bool   `json:"no_reply"`
}

// The parts of wacli's JSON that are used. Most message keys are Go names there.
type storedChat struct {
	JID           string    `json:"jid"`
	Name          string    `json:"name"`
	LastMessageTS time.Time `json:"last_message_ts"`
	Unread        bool      `json:"unread"`
	UnreadCount   int64     `json:"unread_count"`
}

type storedGroup struct {
	JID      string
	IsParent bool
}

type storedMessage struct {
	Diagnostic *struct {
		Detail string `json:"detail"`
	} `json:"diagnostic"`
	ChatJID       string
	MsgID         string
	SenderJID     string
	SenderName    string
	Timestamp     time.Time
	FromMe        bool
	Text          string
	DisplayText   string
	ReactionToID  string
	ReactionEmoji string
	MediaType     string
	MediaCaption  string
	Filename      string
	MimeType      string
	DirectPath    string
	Buttons       []struct{}
	Revoked       bool
	DeletedForMe  bool
	DeletedAt     *time.Time `json:"deleted_at"`
	PurgedAt      *time.Time `json:"payload_purged_at"`
	QuotedText    string     `json:"quoted_text"`
}

func (h wacli) chats(ctx context.Context, s store, limit int) ([]storedChat, error) {
	var chats []storedChat
	err := h.read(ctx, s, &chats, "chats", "list", "--no-archived", "--limit="+strconv.Itoa(limit))
	return chats, err
}

// groups lists the groups this account is still in.
func (h wacli) groups(ctx context.Context, s store) ([]storedGroup, error) {
	var groups []storedGroup
	err := h.read(ctx, s, &groups, "groups", "list", "--limit="+strconv.Itoa(maxGroups))
	return groups, err
}

// messages returns the newest messages first, of one chat or of all.
func (h wacli) messages(ctx context.Context, s store, chat string, limit int) ([]storedMessage, error) {
	var page struct {
		Messages []storedMessage `json:"messages"`
	}
	var flags []string
	if chat != "" {
		flags = append(flags, "--chat="+chat)
	}
	err := h.fitting(ctx, s, &page, limit, flags...)
	if err == errTooMuchOutput {
		return nil, nil
	}
	return page.Messages, err
}

func (h wacli) fitting(ctx context.Context, s store, page any, limit int, flags ...string) error {
	for {
		command := append([]string{"messages", "list", "--limit=" + strconv.Itoa(limit)}, flags...)
		err := h.read(ctx, s, page, command...)
		if err != errTooMuchOutput || limit <= 1 {
			return err
		}
		limit /= 2
	}
}

// row converts a stored message. False means it has no place in a conversation: deleted messages,
// reactions and view-once messages that are marked as such.
func (m storedMessage) row() (message, bool) {
	if m.Revoked || m.DeletedForMe || m.DeletedAt != nil || m.PurgedAt != nil || m.MsgID == "" ||
		m.ReactionToID != "" || m.ReactionEmoji != "" ||
		m.Diagnostic != nil && strings.Contains(m.Diagnostic.Detail, "view_once") {
		return message{}, false
	}
	row := message{ID: m.MsgID, TS: seconds(m.Timestamp), Mine: m.FromMe, Quote: oneLine(m.QuotedText, maxQuote)}
	if !m.FromMe {
		row.Sender = oneLine(m.SenderName, maxTitle)
		if row.Sender == "" {
			row.Sender = phoneNumber(m.SenderJID)
		}
	}
	text := m.Text
	switch media := strings.ToLower(m.MediaType); {
	case media != "":
		row.Kind = mediaKind(media)
		if m.MediaCaption != "" {
			text = m.MediaCaption
		}
		if text == "" {
			text = m.Filename
		}
	case text != "":
		row.Kind = "text"
	case strings.HasPrefix(m.DisplayText, "WhatsApp ") && strings.Contains(m.DisplayText, "call"):
		row.Kind, text = "call", m.DisplayText
	default:
		row.Kind, row.Quote = "unavailable", ""
	}
	row.Body = clean(text, maxBody)
	row.NoReply = !m.answerable()
	return row, true
}

// answerable follows what wacli 0.31.0 accepts as a quoted message. It also needs the keys of an
// attachment, which its lists leave out, so it can still refuse one that passes here.
func (m storedMessage) answerable() bool {
	if !messageID.MatchString(m.MsgID) || len(m.Buttons) > 0 ||
		!m.FromMe && m.SenderJID == "" && strings.HasSuffix(m.ChatJID, groupHost) {
		return false
	}
	switch strings.ToLower(strings.TrimSpace(m.MediaType)) {
	case "":
		return strings.TrimSpace(m.Text) != ""
	case "image", "video", "gif", "audio", "document", "sticker":
		return strings.TrimSpace(m.DirectPath) != "" && strings.TrimSpace(m.MimeType) != ""
	}
	return false
}

func mediaKind(media string) string {
	switch media {
	case "image", "video", "gif", "audio", "document", "sticker", "location", "contact":
		return media
	case "live_location":
		return "location"
	case "contacts":
		return "contact"
	}
	return "other"
}

// preview returns someone's own words, after their name in a group. A message without any gives its
// kind, for the window to name in its language, and text is then the name alone.
func (m message) preview(group bool) (text, kind string) {
	words := oneLine(m.Body, maxPreview)
	if group {
		text = m.Sender
	}
	switch {
	// wacli wrote the English words of a call.
	case m.Kind == "call", words == "" && m.Kind != "text":
		return text, m.Kind
	case words == "" || text == "":
		return words, ""
	}
	return oneLine(text+": "+words, maxPreview), ""
}

func (c storedChat) row() (chat, bool) {
	if !chatID.MatchString(c.JID) || c.JID == "status@broadcast" {
		return chat{}, false
	}
	row := chat{ID: c.JID, Title: oneLine(c.Name, maxTitle), TS: seconds(c.LastMessageTS),
		Unread: uint64(max(c.UnreadCount, 0)), Group: strings.HasSuffix(c.JID, groupHost)}
	if row.Unread == 0 && c.Unread {
		row.Unread = 1
	}
	// Without a name or a number the title stays empty, and the window says so in its language.
	if row.Title == "" || row.Title == c.JID {
		row.Title = phoneNumber(c.JID)
	}
	return row, true
}

// ascending converts newest-first messages and keeps the newest that fit in one line.
func ascending(gen uint64, chat string, stored []storedMessage) (messagesEvent, []byte, error) {
	rows := make([]message, 0, len(stored))
	for _, m := range stored {
		if row, ok := m.row(); ok {
			rows = append(rows, row)
		}
	}
	slices.Reverse(rows)
	for {
		event := messagesEvent{Event: "messages", Gen: gen, Chat: chat, Messages: rows}
		line, err := encode(event)
		if err != errLineTooLong || len(rows) == 0 {
			return event, line, err
		}
		rows = rows[(len(rows)+3)/4:]
	}
}

func seconds(t time.Time) uint64 { return uint64(max(t.Unix(), 0)) }

func phoneNumber(jid string) string {
	number, found := strings.CutSuffix(jid, personHost)
	if !found || number == "" || strings.Trim(number, "0123456789") != "" {
		return ""
	}
	return "+" + number
}

// accountEnd returns the last four digits of an account's number, or nothing if that would be all of it.
func accountEnd(jid string) string {
	number := strings.TrimPrefix(phoneNumber(jid), "+")
	if len(number) <= 4 {
		return ""
	}
	return number[len(number)-4:]
}

// clean drops control characters other than line breaks and tabs, and shortens the text.
func clean(text string, limit int) string {
	text = strings.Map(func(r rune) rune {
		if unicode.IsControl(r) && r != '\n' && r != '\t' {
			return -1
		}
		return r
	}, text)
	if utf8.RuneCountInString(text) <= limit {
		return text
	}
	return string([]rune(text)[:limit-1]) + "…"
}

func oneLine(text string, limit int) string {
	// A long message does not need to be split into words to show its start.
	if len(text) > 8*limit {
		text = strings.ToValidUTF8(text[:8*limit], "")
	}
	return clean(strings.Join(strings.Fields(text), " "), limit)
}

// sendable accepts what WhatsApp takes as one text message.
func sendable(body string) bool {
	return strings.TrimSpace(body) != "" && !strings.ContainsRune(body, 0) && utf8.RuneCountInString(body) <= maxBody
}
