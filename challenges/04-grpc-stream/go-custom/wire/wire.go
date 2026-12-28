// Package wire reads and writes the protobuf wire format.
//
// Reading functions take a message and an offset, and return the offset after what they read, or
// Bad if the bytes are not valid. Reading at Bad gives Bad again, so a loop over the fields of a
// message only has to check at its end that it stopped exactly there:
//
//	for at < len(b) {
//		var tag uint64
//		tag, at = wire.Tag(b, at)
//		switch tag {
//		case wire.Uint1:
//			id, at = wire.Varint(b, at)
//		default:
//			at = wire.Skip(b, at, tag)
//		}
//	}
//	return at == len(b)
package wire

import (
	"encoding/binary"
	"math/bits"
	"slices"
	"unicode/utf8"
)

// Bad is the offset after something that is not valid. It is beyond every message.
const Bad = 1 << 62

// MaxDepth is the nesting protobuf libraries accept by default.
const MaxDepth = 100

// The tags of the first fields: number and wire type. Names say what the field holds: an integer,
// 8 bytes like a double, or anything with a length (text, bytes or a message).
const (
	Uint1  = 1<<3 | varint
	Uint2  = 2<<3 | varint
	Uint3  = 3<<3 | varint
	Uint4  = 4<<3 | varint
	Uint5  = 5<<3 | varint
	Uint6  = 6<<3 | varint
	Len1   = 1<<3 | length
	Len2   = 2<<3 | length
	Len3   = 3<<3 | length
	Len4   = 4<<3 | length
	Len5   = 5<<3 | length
	Len7   = 7<<3 | length
	Fixed1 = 1<<3 | fixed64
	Fixed3 = 3<<3 | fixed64
	Fixed4 = 4<<3 | fixed64
	Fixed5 = 5<<3 | fixed64
)

const (
	varint = iota
	fixed64
	length
	group
	endGroup
	fixed32
)

// high has the highest bit of each byte.
const high = 0x8080808080808080

// Varint reads an integer. Like most protobuf libraries, it ignores bits above the 64th.
func Varint(b []byte, at int) (uint64, int) {
	if uint(at) < uint(len(b)) && b[at] < 0x80 {
		return uint64(b[at]), at + 1
	}
	return longVarint(b, at)
}

// Tag reads the tag of a field. at must be inside b. Tags that are not valid match no field, and Skip
// refuses them. This is just short enough to be inlined, which Varint is not.
func Tag(b []byte, at int) (tag uint64, next int) {
	tag, next = uint64(b[at]), at+1
	if tag >= 0x80 {
		tag, next = longTag(b, at)
	}
	return
}

// longTag is kept out of Tag so that Tag itself can be inlined.
//
//go:noinline
func longTag(b []byte, at int) (uint64, int) {
	tag, next := longVarint(b, at)
	if next-at > 5 {
		return 0, Bad
	}
	return tag, next
}

func longVarint(b []byte, at int) (uint64, int) {
	if at > len(b) {
		return 0, Bad
	}
	rest := b[at:]
	if len(rest) >= 2 && rest[0] >= 0x80 && rest[1] < 0x80 {
		return uint64(rest[0]&0x7f) | uint64(rest[1])<<7, at + 2
	}
	var value uint64
	for i, c := range rest[:min(len(rest), 10)] {
		value |= uint64(c&0x7f) << (7 * i)
		if c < 0x80 {
			return value, at + i + 1
		}
	}
	return 0, Bad
}

// SkipVarint moves past an integer. Its length often varies from one message to the next, so this
// finds the last byte without a branch for each.
func SkipVarint(b []byte, at int) int {
	if at <= len(b)-8 {
		if last := ^binary.LittleEndian.Uint64(b[at:]) & high; last != 0 {
			return at + bits.TrailingZeros64(last)/8 + 1
		}
	}
	_, at = longVarint(b, at)
	return at
}

// Sint32 undoes the zigzag coding of a sint32 field.
func Sint32(value uint64) int32 {
	n := uint32(value)
	return int32(n>>1) ^ -int32(n&1)
}

func Fixed64(b []byte, at int) (uint64, int) {
	if at > len(b)-8 {
		return 0, Bad
	}
	return binary.LittleEndian.Uint64(b[at:]), at + 8
}

// Bytes reads anything with a length.
func Bytes(b []byte, at int) ([]byte, int) {
	if uint(at) < uint(len(b)) {
		start := at + 1
		if end := start + int(b[at]); b[at] < 0x80 && end <= len(b) {
			return b[start:end], end
		}
	}
	return longBytes(b, at)
}

func longBytes(b []byte, at int) ([]byte, int) {
	size, at := longVarint(b, at)
	if at > len(b) || size > uint64(len(b)-at) {
		return nil, Bad
	}
	end := at + int(size)
	return b[at:end], end
}

// Text reads a string, which must be UTF-8.
func Text(b []byte, at int) ([]byte, int) {
	value, at := Bytes(b, at)
	if !validText(value) {
		return nil, Bad
	}
	return value, at
}

// validText is utf8.Valid, but faster for the short strings that messages are full of.
func validText(text []byte) bool {
	if n := len(text); n >= 8 {
		all := binary.LittleEndian.Uint64(text[n-8:])
		for rest := text; len(rest) > 8; rest = rest[8:] {
			all |= binary.LittleEndian.Uint64(rest)
		}
		if all&high == 0 {
			return true
		}
	} else if n >= 4 {
		if (binary.LittleEndian.Uint32(text)|binary.LittleEndian.Uint32(text[n-4:]))&(high>>32) == 0 {
			return true
		}
	} else if n == 3 && (text[0]|text[1]|text[2]) < 0x80 {
		return true
	}
	return utf8.Valid(text)
}

// Skip moves past the value of a field that is not in the schema.
func Skip(b []byte, at int, tag uint64) int { return skip(b, at, tag, 0) }

func skip(b []byte, at int, tag uint64, depth int) int {
	if tag < 8 || tag > 1<<32-1 {
		return Bad
	}
	switch tag & 7 {
	case varint:
		return SkipVarint(b, at)
	case fixed64:
		_, at = Fixed64(b, at)
		return at
	case length:
		_, at = Bytes(b, at)
		return at
	case fixed32:
		if at > len(b)-4 {
			return Bad
		}
		return at + 4
	case group:
		for depth < MaxDepth && at < len(b) {
			var inner uint64
			inner, at = Tag(b, at)
			if inner == tag+endGroup-group && at != Bad {
				return at
			}
			at = skip(b, at, inner, depth+1)
		}
	}
	return Bad
}

// --- Writing ---

// AppendVarint is binary.AppendUvarint, but short enough to be inlined for one byte.
func AppendVarint(out []byte, value uint64) []byte {
	if value < 0x80 {
		return append(out, byte(value))
	}
	return binary.AppendUvarint(out, value)
}

// AppendUint adds an integer field. Like every proto3 library, it leaves out zero.
func AppendUint(out []byte, tag byte, value uint64) []byte {
	if value == 0 {
		return out
	}
	return AppendVarint(append(out, tag), value)
}

// AppendFixed64 adds a field of 8 bytes, unless they are all zero.
func AppendFixed64(out []byte, tag byte, value uint64) []byte {
	if value == 0 {
		return out
	}
	return binary.LittleEndian.AppendUint64(append(out, tag), value)
}

// AppendText adds a string or bytes field, unless it is empty.
func AppendText[T string | []byte](out []byte, tag byte, value T) []byte {
	if len(value) == 0 {
		return out
	}
	return append(AppendVarint(append(out, tag), uint64(len(value))), value...)
}

// VarintSize is how many bytes a length takes.
func VarintSize(value int) int { return (bits.Len64(uint64(value)|1) + 6) / 7 }

// Open starts something with a length: it adds the tag and leaves room for the length. expected is
// a guess at the length; a guess with as many digits as the real length saves moving the bytes
// afterwards. Pass the size of out after this, and the same guess, to Close.
func Open(out []byte, tag byte, expected int) []byte {
	if expected < 0x80 {
		return append(out, tag, 0)
	}
	var room [10]byte
	return append(append(out, tag), room[:VarintSize(expected)]...)
}

// Close fills in the length of what was added since Open.
func Close(out []byte, start, expected int) []byte {
	size := len(out) - start
	if size < 0x80 && expected < 0x80 {
		out[start-1] = byte(size)
		return out
	}
	return closeLong(out, start, expected)
}

func closeLong(out []byte, start, expected int) []byte {
	size, guess := len(out)-start, VarintSize(expected)
	at, width := start-guess, VarintSize(size)
	if width != guess {
		out = slices.Grow(out, 10)
		out = out[:at+width+size]
		copy(out[at+width:], out[start:start+size:cap(out)])
	}
	for i := range width - 1 {
		out[at+i] = byte(size) | 0x80
		size >>= 7
	}
	out[at+width-1] = byte(size)
	return out
}
