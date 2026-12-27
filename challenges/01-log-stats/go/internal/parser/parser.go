// Package parser checks and decodes one log line. It does no I/O and no allocation.
package parser

// KeySize is the most a Key can hold: a 32-byte service, a 6-byte method, two
// tabs and a 128-byte path whose 8 segments may each grow by 2 bytes (":id").
const KeySize = 32 + 1 + 6 + 1 + 128 + 8*2

const (
	maxService  = 32
	maxPath     = 128
	maxSegments = 8
)

// Key is "service\tmethod\troute". Tab sorts before every byte allowed in the
// three parts, so comparing whole keys compares service, method, then route.
type Key struct {
	buf [KeySize]byte
	n   int
}

func (k *Key) Bytes() []byte { return k.buf[:k.n] }

type Record struct {
	Time    uint64 // the timestamp's 17 digits, so later times are larger
	Status  uint32
	Latency uint32
	Size    uint32
	Level   uint8 // index into Levels
}

var Levels = [4]string{"DEBUG", "INFO", "WARN", "ERROR"}

const (
	classService = 1 << iota // a-z 0-9 -
	classPath                // A-Z a-z 0-9 . _ -
)

var classes = func() (t [256]uint8) {
	for c := '0'; c <= '9'; c++ {
		t[c] = classService | classPath
	}
	for c := 'a'; c <= 'z'; c++ {
		t[c] = classService | classPath
	}
	for c := 'A'; c <= 'Z'; c++ {
		t[c] = classPath
	}
	t['-'] = classService | classPath
	t['.'] = classPath
	t['_'] = classPath
	return t
}()

func isDigit(c byte) bool { return c-'0' <= 9 }

// Parse reads one line, without its newline. If the line is valid it returns
// the record and leaves the group key in key.
func Parse(line []byte, key *Key) (rec Record, ok bool) {
	// PARSER_EDIT_MARKER
	if len(line) < 25 || line[24] != ' ' {
		return rec, false
	}
	if rec.Time, ok = parseTime(line[:24]); !ok {
		return rec, false
	}
	rest := line[25:]

	if rec.Level, rest, ok = parseLevel(rest); !ok {
		return rec, false
	}
	n := 0
	if n, rest, ok = parseService(rest, key); !ok {
		return rec, false
	}
	if n, rest, ok = parseMethod(rest, key, n); !ok {
		return rec, false
	}
	if n, rest, ok = parseRoute(rest, key, n); !ok {
		return rec, false
	}
	key.n = n

	if len(rest) < 4 || rest[0] < '1' || rest[0] > '5' || !isDigit(rest[1]) || !isDigit(rest[2]) || rest[3] != ' ' {
		return rec, false
	}
	rec.Status = uint32(rest[0]-'0')*100 + uint32(rest[1]-'0')*10 + uint32(rest[2]-'0')
	rest = rest[4:]

	if rec.Latency, rest, ok = parseNumber(rest); !ok {
		return rec, false
	}
	if len(rest) < 3 || rest[0] != 'u' || rest[1] != 's' || rest[2] != ' ' {
		return rec, false
	}
	if rec.Size, rest, ok = parseNumber(rest[3:]); !ok {
		return rec, false
	}
	return rec, len(rest) == 1 && rest[0] == 'b'
}

// parseTime reads "YYYY-MM-DDTHH:MM:SS.mmmZ".
func parseTime(b []byte) (uint64, bool) {
	if len(b) != 24 || b[4] != '-' || b[7] != '-' || b[10] != 'T' || b[13] != ':' || b[16] != ':' || b[19] != '.' || b[23] != 'Z' {
		return 0, false
	}
	y1, ok1 := twoDigits(b[0], b[1])
	y2, ok2 := twoDigits(b[2], b[3])
	month, ok3 := twoDigits(b[5], b[6])
	day, ok4 := twoDigits(b[8], b[9])
	hour, ok5 := twoDigits(b[11], b[12])
	minute, ok6 := twoDigits(b[14], b[15])
	second, ok7 := twoDigits(b[17], b[18])
	milli, ok8 := twoDigits(b[20], b[21])
	if !(ok1 && ok2 && ok3 && ok4 && ok5 && ok6 && ok7 && ok8 && isDigit(b[22])) {
		return 0, false
	}
	if month < 1 || month > 12 || day < 1 || day > 31 || hour > 23 || minute > 59 || second > 59 {
		return 0, false
	}
	date := (y1*100+y2)*10000 + month*100 + day
	clock := (hour*10000+minute*100+second)*1000 + milli*10 + uint64(b[22]-'0')
	return date*1_000_000_000 + clock, true
}

func twoDigits(a, b byte) (uint64, bool) {
	a, b = a-'0', b-'0'
	return uint64(a)*10 + uint64(b), a <= 9 && b <= 9
}

func parseLevel(b []byte) (uint8, []byte, bool) {
	if len(b) >= 5 {
		switch string(b[:5]) {
		case "INFO ":
			return 1, b[5:], true
		case "WARN ":
			return 2, b[5:], true
		}
	}
	if len(b) >= 6 {
		switch string(b[:6]) {
		case "DEBUG ":
			return 0, b[6:], true
		case "ERROR ":
			return 3, b[6:], true
		}
	}
	return 0, nil, false
}

func parseService(b []byte, key *Key) (int, []byte, bool) {
	if len(b) == 0 || b[0] < 'a' || b[0] > 'z' {
		return 0, nil, false
	}
	for i, c := range b {
		if classes[c]&classService == 0 {
			if c != ' ' {
				return 0, nil, false
			}
			key.buf[i] = '\t'
			return i + 1, b[i+1:], true
		}
		if i == maxService {
			break
		}
		key.buf[i] = c
	}
	return 0, nil, false
}

func parseMethod(b []byte, key *Key, n int) (int, []byte, bool) {
	size := 0
	switch {
	case len(b) >= 4 && string(b[:4]) == "GET ":
		size = 3
	case len(b) >= 5 && string(b[:5]) == "POST ":
		size = 4
	case len(b) >= 4 && string(b[:4]) == "PUT ":
		size = 3
	case len(b) >= 6 && string(b[:6]) == "PATCH ":
		size = 5
	case len(b) >= 7 && string(b[:7]) == "DELETE ":
		size = 6
	default:
		return 0, nil, false
	}
	copy(key.buf[n:], b[:size])
	n += size
	key.buf[n] = '\t'
	return n + 1, b[size+1:], true
}

// parseRoute checks the path and writes it to key with number segments as ":id".
func parseRoute(b []byte, key *Key, n int) (int, []byte, bool) {
	path := b[:min(len(b), maxPath+1)] // the space after the path must be in here
	i := 0
	for range maxSegments {
		if i >= len(path) || path[i] != '/' {
			return 0, nil, false
		}
		key.buf[n] = '/'
		i++
		n++
		start := n
		digits := true
		for i < len(path) && classes[path[i]]&classPath != 0 {
			c := path[i]
			digits = digits && isDigit(c)
			key.buf[n] = c
			i++
			n++
		}
		if n == start || i == len(path) {
			return 0, nil, false
		}
		if digits {
			n = start + copy(key.buf[start:], ":id")
		}
		if path[i] == ' ' {
			return n, b[i+1:], true
		}
	}
	return 0, nil, false
}

// parseNumber reads 1 to 9 digits with no leading zero, except "0" itself.
func parseNumber(b []byte) (uint32, []byte, bool) {
	value := uint32(0)
	i := 0
	for i < len(b) && i < 9 && isDigit(b[i]) {
		value = value*10 + uint32(b[i]-'0')
		i++
	}
	// A tenth digit is left in the rest, where no unit can match it.
	if i == 0 || (b[0] == '0' && i > 1) {
		return 0, nil, false
	}
	return value, b[i:], true
}
