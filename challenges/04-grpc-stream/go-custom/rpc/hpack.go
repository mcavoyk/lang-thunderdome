package rpc

import (
	"bytes"
	"slices"
	"strconv"
)

// HPACK (RFC 7541) header compression, reduced to the headers a gRPC server looks at.
//
// A table entry stores what a header means, worked out once when it arrives, and not its text. A
// header that repeats for every call then costs one table lookup.

const (
	maxTable = 4096
	// maxHeaderList is the largest list of headers accepted, counted as HTTP/2 does.
	maxHeaderList = 16 << 10
)

type nameKind uint8

const (
	nameMethod nameKind = iota
	namePath
	nameScheme
	nameAuthority
	nameContentType
	nameContentLength
	nameTe
	nameEncoding
	nameTimeout
	nameOther
	// Not allowed in an HTTP/2 request.
	nameForbidden
)

type fieldKind uint8

// What a header means. The first four are pseudo headers, which come before all others.
const (
	fieldMethod fieldKind = iota // value: 1 if it is POST
	fieldPath                    // value: the index of the method, or unknownMethod
	fieldScheme
	fieldAuthority
	fieldContentType   // value: 1 if it is gRPC
	fieldContentLength // value: the length
	fieldCompressed
	fieldBadTimeout
	fieldOther
	fieldForbidden
)

const unknownMethod = 255

// An entry has no pointers, so the garbage collector does not look at tables.
type entry struct {
	value    uint64
	size     uint32
	nameSize uint32
	name     nameKind
	field    fieldKind
}

// head is the headers of one call.
type head struct {
	// The announced size of the request, or -1.
	contentLength int64
	// The index of the method, or unknownMethod.
	method     uint8
	post       bool
	grpc       bool
	compressed bool
	badTimeout bool
	// Breaks HTTP/2's rules for requests.
	malformed bool
}

// methodPath is the path of a method, as it is and Huffman-coded.
type methodPath struct{ plain, coded []byte }

func newPaths(methods []string) []methodPath {
	paths := make([]methodPath, len(methods))
	for i, m := range methods {
		paths[i] = methodPath{[]byte(m), huffmanEncode([]byte(m))}
	}
	return paths
}

func headerName(name []byte) nameKind {
	switch string(name) {
	case ":method":
		return nameMethod
	case ":path":
		return namePath
	case ":scheme":
		return nameScheme
	case ":authority":
		return nameAuthority
	case "content-type":
		return nameContentType
	case "content-length":
		return nameContentLength
	case "te":
		return nameTe
	case "grpc-encoding":
		return nameEncoding
	case "grpc-timeout":
		return nameTimeout
	case "connection", "keep-alive", "proxy-connection", "transfer-encoding", "upgrade", "":
		return nameForbidden
	}
	for _, c := range name {
		if c <= ' ' || c >= 0x7f || 'A' <= c && c <= 'Z' || c == ':' {
			return nameForbidden
		}
	}
	return nameOther
}

func onlyDigits(text []byte) bool {
	return !slices.ContainsFunc(text, func(c byte) bool { return c < '0' || c > '9' })
}

func headerField(name nameKind, value []byte, paths []methodPath) (fieldKind, uint64) {
	for _, c := range value {
		if c < ' ' && c != '\t' || c == 0x7f {
			return fieldForbidden, 0
		}
	}
	switch name {
	case nameMethod:
		if string(value) == "POST" {
			return fieldMethod, 1
		}
		return fieldMethod, 0
	case namePath:
		if len(value) == 0 {
			return fieldForbidden, 0
		}
		for i := range paths {
			if bytes.Equal(paths[i].plain, value) {
				return fieldPath, uint64(i)
			}
		}
		return fieldPath, unknownMethod
	case nameScheme:
		return fieldScheme, 0
	case nameAuthority:
		return fieldAuthority, 0
	case nameContentType:
		rest, ok := bytes.CutPrefix(value, []byte("application/grpc"))
		if ok {
			rest = bytes.TrimPrefix(rest, []byte("+proto"))
			if len(rest) == 0 || rest[0] == ';' {
				return fieldContentType, 1
			}
		}
		return fieldContentType, 0
	case nameContentLength:
		size, err := strconv.ParseUint(string(value), 10, 64)
		if err != nil || len(value) > 18 || !onlyDigits(value) {
			return fieldForbidden, 0
		}
		return fieldContentLength, size
	case nameTe:
		if string(value) != "trailers" {
			return fieldForbidden, 0
		}
	case nameEncoding:
		if string(value) != "identity" {
			return fieldCompressed, 0
		}
	case nameTimeout:
		digits := len(value) - 1
		if digits < 1 || digits > 8 || !onlyDigits(value[:digits]) || !bytes.Contains([]byte("HMSmun"), value[digits:]) {
			return fieldBadTimeout, 0
		}
	case nameForbidden:
		return fieldForbidden, 0
	}
	return fieldOther, 0
}

// staticTable is the start of every connection's table.
type staticTable [len(staticHeaders) + 1]entry

func newStaticTable(paths []methodPath) *staticTable {
	table := new(staticTable)
	for i, h := range staticHeaders {
		name := headerName([]byte(h[0]))
		field, value := headerField(name, []byte(h[1]), paths)
		table[i+1] = entry{value, uint32(len(h[0]) + len(h[1]) + 32), uint32(len(h[0])), name, field}
	}
	return table
}

// An entry counts as at least 32 bytes, so this many always fit.
const maxEntries = maxTable / 32

type decoder struct {
	paths   []methodPath
	static  *staticTable
	size    uint32
	maxSize uint32
	// The newest entry is at newest, and older ones follow it, around the end of the ring.
	newest  uint32
	count   uint32
	entries [maxEntries]entry
	scratch []byte
}

func (d *decoder) get(index int) (entry, bool) {
	if uint(index) < uint(len(d.static)) {
		return d.static[index], index > 0
	}
	index -= len(d.static)
	if index >= int(d.count) {
		return entry{}, false
	}
	return d.entries[(int(d.newest)+index)%maxEntries], true
}

func (d *decoder) shrinkTo(limit uint32) {
	for d.size > limit {
		d.count--
		d.size -= d.entries[(d.newest+d.count)%maxEntries].size
	}
}

func (d *decoder) add(e entry) {
	if e.size > d.maxSize {
		d.shrinkTo(0)
		return
	}
	d.shrinkTo(d.maxSize - e.size)
	d.newest = (d.newest + maxEntries - 1) % maxEntries
	d.entries[d.newest] = e
	d.count++
	d.size += e.size
}

// decode reads all headers of a request.
func (d *decoder) decode(block []byte) (head, h2Error) {
	h := head{contentLength: -1, method: unknownMethod}
	var seen [4]uint16
	regular := false
	first := true
	total := uint32(0)
	for at := 0; at < len(block); {
		var e entry
		c := block[at]
		switch {
		case c > 0x80 && c < 0xff:
			at++
			var ok bool
			if e, ok = d.get(int(c & 0x7f)); !ok {
				return h, errCompression
			}
		case c&0x80 != 0:
			index, next := hpackInt(block, at, 7)
			var ok bool
			if e, ok = d.get(index); !ok || next < 0 {
				return h, errCompression
			}
			at = next
		case c&0xe0 == 0x20:
			size, next := hpackInt(block, at, 5)
			if !first || size > maxTable || next < 0 {
				return h, errCompression
			}
			at = next
			d.maxSize = uint32(size)
			d.shrinkTo(d.maxSize)
			continue
		default:
			prefix := 4
			if c&0x40 != 0 {
				prefix = 6
			}
			if e, at = d.literal(block, at, prefix); at < 0 {
				return h, errCompression
			}
			if c&0x40 != 0 {
				d.add(e)
			}
		}
		first = false
		if total += e.size; total > maxHeaderList {
			return h, errCalmDown
		}
		if e.field <= fieldAuthority {
			seen[e.field&3]++
			h.malformed = h.malformed || regular
			switch e.field {
			case fieldMethod:
				h.post = e.value != 0
			case fieldPath:
				h.method = uint8(e.value)
			}
			continue
		}
		regular = true
		switch e.field {
		case fieldContentType:
			h.grpc = e.value != 0
		case fieldContentLength:
			size := int64(e.value)
			h.malformed = h.malformed || h.contentLength >= 0 && h.contentLength != size
			h.contentLength = size
		case fieldCompressed:
			h.compressed = true
		case fieldBadTimeout:
			h.badTimeout = true
		case fieldForbidden:
			h.malformed = true
		}
	}
	h.malformed = h.malformed || seen[fieldMethod] != 1 || seen[fieldPath] != 1 ||
		seen[fieldScheme] != 1 || seen[fieldAuthority] > 1
	return h, 0
}

// literal reads a header that is not in the table. It returns a negative offset if it is not valid.
func (d *decoder) literal(block []byte, at, prefix int) (entry, int) {
	index, at := hpackInt(block, at, prefix)
	if at < 0 {
		return entry{}, -1
	}
	var name nameKind
	var nameSize int
	if index == 0 {
		text, huffman, next := hpackText(block, at)
		if next < 0 {
			return entry{}, -1
		}
		at = next
		if huffman {
			var ok bool
			if d.scratch, ok = huffmanDecode(d.scratch[:0], text); !ok {
				return entry{}, -1
			}
			text = d.scratch
		}
		name, nameSize = headerName(text), len(text)
	} else {
		e, ok := d.get(index)
		if !ok {
			return entry{}, -1
		}
		name, nameSize = e.name, int(e.nameSize)
	}
	text, huffman, at := hpackText(block, at)
	if at < 0 {
		return entry{}, -1
	}
	if huffman && name == namePath {
		for i := range d.paths {
			if bytes.Equal(d.paths[i].coded, text) {
				size := uint32(nameSize + len(d.paths[i].plain) + 32)
				return entry{uint64(i), size, uint32(nameSize), name, fieldPath}, at
			}
		}
	}
	if huffman {
		var ok bool
		if d.scratch, ok = huffmanDecode(d.scratch[:0], text); !ok {
			return entry{}, -1
		}
		text = d.scratch
	}
	field, value := headerField(name, text, d.paths)
	return entry{value, uint32(nameSize + len(text) + 32), uint32(nameSize), name, field}, at
}

// hpackInt reads an integer that starts in the low bits of a byte. It returns a negative offset if
// it is not valid.
func hpackInt(block []byte, at, prefix int) (value, next int) {
	if at >= len(block) {
		return 0, -1
	}
	mask := 1<<prefix - 1
	value = int(block[at]) & mask
	at++
	if value < mask {
		return value, at
	}
	for shift := 0; shift <= 21 && at < len(block); shift += 7 {
		c := block[at]
		at++
		value += int(c&0x7f) << shift
		if c < 0x80 {
			return value, at
		}
	}
	return 0, -1
}

func hpackText(block []byte, at int) (text []byte, huffman bool, next int) {
	if at >= len(block) {
		return nil, false, -1
	}
	huffman = block[at]&0x80 != 0
	size, at := hpackInt(block, at, 7)
	if at < 0 || size > len(block)-at {
		return nil, false, -1
	}
	return block[at : at+size], huffman, at + size
}

// encoder writes the few headers a gRPC server sends.
type encoder struct {
	// Whether the client's table holds the content type, and then status 0, which is newer.
	contentType, statusOK bool
	// The client's table is too small to use.
	literal bool
	// The client changed its table size since the last headers, and this was the smallest one.
	resized bool
	least   uint32
}

const (
	// Room for both entries: names, values and 32 bytes each.
	encoderTable     = 12 + 16 + 32 + 11 + 1 + 32
	indexed200       = 0x88
	contentTypeIndex = 31
	firstDynamic     = 0x80 | 62
	grpcType         = "application/grpc"
)

// setTableSize follows a change of the table size the client allows.
func (e *encoder) setTableSize(size uint32) {
	size = min(size, maxTable)
	if !e.resized || size < e.least {
		e.least = size
	}
	e.resized = true
}

func (e *encoder) start(out []byte) []byte {
	if !e.resized {
		return out
	}
	e.resized = false
	// Staying at the smallest size is always allowed, and it is enough for two entries.
	size := e.least
	if e.literal = e.literal || size < encoderTable; e.literal {
		size = 0
		e.contentType, e.statusOK = false, false
	}
	return appendHpackInt(out, 0x20, 5, int(size))
}

func (e *encoder) response(out []byte) []byte {
	out = e.start(out)
	if e.contentType {
		if e.statusOK {
			return append(out, indexed200, firstDynamic+1)
		}
		return append(out, indexed200, firstDynamic)
	}
	out = append(out, indexed200)
	if e.literal {
		out = appendHpackInt(out, 0, 4, contentTypeIndex)
	} else {
		out = appendHpackInt(out, 0x40, 6, contentTypeIndex)
		e.contentType = true
	}
	return appendHpackText(out, grpcType)
}

func (e *encoder) trailers(out []byte, status *Status) []byte {
	out = e.start(out)
	if status == nil && e.statusOK {
		return append(out, firstDynamic)
	}
	code, message := uint64(0), ""
	if status != nil {
		code, message = uint64(status.Code), status.Message
	}
	// Status 0 must stay the newest entry, after the content type.
	if status == nil && e.contentType {
		out = append(out, 0x40)
		e.statusOK = true
	} else {
		out = append(out, 0)
	}
	out = appendHpackText(out, "grpc-status")
	var digits [20]byte
	out = appendHpackText(out, strconv.AppendUint(digits[:0], code, 10))
	if message != "" {
		out = append(out, 0)
		out = appendHpackText(out, "grpc-message")
		out = appendHpackText(out, message)
	}
	return out
}

// plainStatus is a reply to something that is not gRPC.
func (e *encoder) plainStatus(out []byte, status string) []byte {
	out = appendHpackInt(e.start(out), 0, 4, 8)
	return appendHpackText(out, status)
}

func appendHpackInt(out []byte, first byte, prefix, value int) []byte {
	mask := 1<<prefix - 1
	if value < mask {
		return append(out, first|byte(value))
	}
	out = append(out, first|byte(mask))
	for value -= mask; value >= 0x80; value >>= 7 {
		out = append(out, byte(value)|0x80)
	}
	return append(out, byte(value))
}

func appendHpackText[T string | []byte](out []byte, text T) []byte {
	return append(appendHpackInt(out, 0, 7, len(text)), text...)
}
