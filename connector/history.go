package main

import (
	"slices"
	"time"
)

const (
	opOlder        = "older"
	opNewer        = "newer"
	opLatest       = "latest"
	maxHiddenReads = 10
)

type page struct {
	ids            map[string]bool
	first, last    uint64
	earlier, later bool
}

func (s *session) turn(op, chat string) {
	s.mu.Lock()
	defer s.mu.Unlock()
	switch {
	case !chatID.MatchString(chat):
	case s.ended || chat != s.active:
		s.w.emit(errorEvent{Event: "error", Gen: s.gen, Code: codeHistory, Chat: chat})
	case s.turning == "" || op == opLatest && s.turning != opLatest:
		s.turning = op
		s.picks++
		wake(s.rowsNow)
	}
}

func (s *session) load(chat, op string, now page) (page, messagesEvent, error) {
	if op == opOlder && now.ids == nil {
		// After reconnect the window can ask before this session has read a page. Answering with the latest
		// one would look like a repeat of what it shows, and it would go on waiting.
		latest, event, err := s.latest(chat)
		if err != nil || !latest.earlier {
			return latest, event, err
		}
		now = latest
	}
	atStart := false
	switch {
	case op == opOlder && len(now.ids) > 0:
		next, event, err := s.step(chat, now, false)
		if err != nil || len(event.Messages) > 0 || next.earlier {
			return next, event, err
		}
		atStart = true
	case op == opNewer && now.later:
		next, event, err := s.step(chat, now, true)
		if err != nil || next.later {
			return next, event, err
		}
		latest, latestEvent, err := s.latest(chat)
		if err != nil {
			return latest, latestEvent, err
		}
		for id := range next.ids {
			if len(event.Messages) > 0 && !latest.ids[id] {
				next.later = true
				return next, event, nil
			}
		}
		return latest, latestEvent, nil
	}
	read := s.latest
	if now.later && op != opLatest {
		read = func(chat string) (page, messagesEvent, error) { return s.again(chat, now) }
	}
	next, event, err := read(chat)
	if atStart {
		next.earlier = false
	}
	return next, event, err
}

func (s *session) latest(chat string) (page, messagesEvent, error) {
	found, more, err := s.list(chat, maxMessages+1)
	if err != nil {
		return page{}, messagesEvent{}, err
	}
	p, event, err := s.fill(chat, found, more, false)
	p.later = false
	return p, event, err
}

func (s *session) step(chat string, p page, newer bool) (page, messagesEvent, error) {
	var event messagesEvent
	for range maxHiddenReads {
		found, more, err := s.beside(chat, p, newer)
		if err != nil {
			return p, event, err
		}
		p, event, err = s.fill(chat, found, more, newer)
		if err != nil || len(event.Messages) > 0 || !p.earlier || !p.later {
			return p, event, err
		}
	}
	return p, event, nil
}

func (s *session) beside(chat string, p page, newer bool) (found []storedMessage, more bool, err error) {
	edge, flags := p.first, []string{"--before=" + clock(p.first, 1)}
	if newer {
		edge, flags = p.last, []string{"--asc", "--after=" + clock(p.last, -1)}
	}
	for limit := maxMessages + 1; ; limit *= 2 {
		if found, more, err = s.list(chat, limit, flags...); err != nil {
			return nil, false, err
		}
		dropped := 0
		for i, m := range found {
			if p.ids[m.MsgID] && seconds(m.Timestamp) == edge {
				dropped = i + 1
			}
		}
		left := len(found) - dropped
		cut := more && len(found) < limit
		passed := dropped > 0 || more && seconds(found[len(found)-1].Timestamp) != edge
		if !more || passed && (left >= maxMessages/2 || cut && left > 0) {
			return found[dropped:], more, nil
		}
		if cut {
			return nil, false, errTooMuchOutput
		}
	}
}

func (s *session) again(chat string, p page) (page, messagesEvent, error) {
	flags := []string{"--before=" + clock(p.last, 1)}
	if p.earlier {
		flags = append(flags, "--after="+clock(p.first, -1))
	}
	for limit := 2 * (maxMessages + 1); ; limit *= 2 {
		found, more, err := s.list(chat, limit, flags...)
		if err != nil {
			return p, messagesEvent{}, err
		}
		cut := more && len(found) < limit
		unread := more && seconds(found[len(found)-1].Timestamp) >= p.first
		if unread && !cut {
			continue
		}
		from, to := 0, 0
		for i, m := range found {
			if p.ids[m.MsgID] {
				if to == 0 {
					from = i
				}
				to = i + 1
			}
		}
		if unread && to == 0 {
			return p, messagesEvent{}, errTooMuchOutput
		}
		next, event, err := s.fill(chat, found[from:to], false, false)
		if to == 0 {
			next.ids, next.first, next.last = p.ids, p.first, p.last
		}
		next.earlier = next.earlier || p.earlier || more || slices.ContainsFunc(found[to:], shown)
		return next, event, err
	}
}

func (s *session) fill(chat string, nearest []storedMessage, more, newer bool) (page, messagesEvent, error) {
	kept := nearest[:min(len(nearest), maxMessages)]
	for {
		newestFirst := slices.Clone(kept)
		if newer {
			slices.Reverse(newestFirst)
		}
		event, _, err := ascending(s.gen, chat, newestFirst)
		if err != nil {
			return page{}, event, err
		}
		room := len(event.Messages)
		full := slices.IndexFunc(kept, func(m storedMessage) bool {
			if shown(m) {
				room--
			}
			return room < 0
		})
		if full >= 0 {
			kept = kept[:full]
			continue
		}
		more = more || slices.ContainsFunc(nearest[len(kept):], shown)
		p := page{ids: make(map[string]bool, len(kept)), earlier: newer || more, later: !newer || more}
		for _, m := range kept {
			p.ids[m.MsgID] = true
		}
		if len(newestFirst) > 0 {
			p.first, p.last = seconds(newestFirst[len(newestFirst)-1].Timestamp), seconds(newestFirst[0].Timestamp)
		}
		return p, event, nil
	}
}

func (s *session) list(chat string, limit int, flags ...string) (found []storedMessage, more bool, err error) {
	var result struct {
		Messages []storedMessage `json:"messages"`
		Page     struct {
			HasMore bool `json:"has_more"`
		} `json:"page"`
	}
	err = s.helper.fitting(s.ctx, s.profile.store, &result, limit, append([]string{"--chat=" + chat}, flags...)...)
	return result.Messages, result.Page.HasMore && len(result.Messages) > 0, err
}

func shown(m storedMessage) bool {
	_, ok := m.row()
	return ok
}

func clock(second uint64, shift int64) string {
	return time.Unix(int64(second)+shift, 0).UTC().Format(time.RFC3339)
}
