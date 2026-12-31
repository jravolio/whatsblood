package main

// askedChats is how many chats wacli is asked for. It stops counting before it joins the phone number and
// the LID of one contact, so only a list that is still longer than maxChats after that can have been cut.
const askedChats = 2*maxChats + 1

// chatLines encodes the whole list as one event, or as several when it does not fit in one line. They stay
// together, so that nothing else can come between them.
func chatLines(gen uint64, rows []chat, truncated bool) ([]byte, error) {
	var lines []byte
	size, part := len(rows), uint64(0)
	for {
		size = min(size, len(rows))
		more := size < len(rows)
		line, err := encode(chatsEvent{Event: "chats", Gen: gen, Chats: rows[:size], Part: part, More: more, Truncated: truncated && !more})
		if err == errLineTooLong && size > 1 {
			size /= 2
			continue
		}
		if err != nil {
			return nil, err
		}
		lines = append(lines, line...)
		if !more {
			return lines, nil
		}
		rows = rows[size:]
		part++
	}
}
