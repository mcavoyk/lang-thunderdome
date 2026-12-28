// Package rpc is a small gRPC server library: cleartext HTTP/2 with one event loop per CPU.
//
// It decodes requests where they were received and encodes replies straight into the output
// buffer. Once its buffers have grown to the size they need, it handles calls without allocating.
// It has no TLS, no compression and no deadlines (a client that gives up resets its call).
package rpc

import "encoding/binary"

// maxMessage is the largest message gRPC allows by default.
const maxMessage = 4 << 20

// Enough is how many bytes of replies a stream may have waiting before it should stop taking
// messages.
const Enough = 16 << 10

// Status says why a call failed. A nil Status means OK.
type Status struct {
	Code uint8
	// Printable ASCII without %, so that it needs no escaping.
	Message string
}

// Malformed is the status of a call whose message is not valid protobuf.
var Malformed = &Status{13, "malformed request message"}

var (
	errOneMessage   = &Status{13, "expected exactly one message"}
	errIncomplete   = &Status{13, "incomplete message"}
	errCompressed   = &Status{13, "compressed message without an encoding"}
	errTooLarge     = &Status{8, "message too large"}
	errEncoding     = &Status{12, "unsupported compression"}
	errTimeout      = &Status{13, "malformed grpc-timeout"}
	errNoSuchMethod = &Status{12, "unknown method"}
)

// Service answers calls. Every event loop has its own, so it needs no locks.
type Service interface {
	// Open returns the state of a new call, or nil if the method takes one message and returns one.
	Open(method int) Stream
	// Unary answers a call that takes one message and returns one: it appends the reply.
	Unary(method int, request, reply []byte) ([]byte, *Status)
}

// Stream is a streaming call. It adds replies with OpenReply and CloseReply.
type Stream interface {
	// Take handles the complete messages at the start of b, found with NextMessage, until there
	// are Enough replies. It returns how many bytes it used.
	Take(b, replies []byte) (int, []byte, *Status)
	// Finish is called once the client has sent everything, and then for as long as it returns
	// false. Each time it should add a few KB of replies.
	Finish(replies []byte) ([]byte, bool, *Status)
	// Release is called when the call is over, so that the next one can use its memory.
	Release()
}

// NextMessage finds the message that starts at offset at. The end is 0 if it is not complete.
func NextMessage(b []byte, at int) (start, end int, status *Status) {
	if len(b)-at < 5 {
		return 0, 0, nil
	}
	size := int(binary.BigEndian.Uint32(b[at+1:]))
	if b[at] != 0 {
		return 0, 0, errCompressed
	}
	if size > maxMessage {
		return 0, 0, errTooLarge
	}
	if start = at + 5; size > len(b)-start {
		return 0, 0, nil
	}
	return start, start + size, nil
}

// OpenReply starts a message of a stream. Pass the size of the result to CloseReply.
func OpenReply(replies []byte) []byte { return append(replies, 0, 0, 0, 0, 0) }

// CloseReply ends the message that started at offset start.
func CloseReply(replies []byte, start int) {
	binary.BigEndian.PutUint32(replies[start-4:], uint32(len(replies)-start))
}

// Counts says how many calls arrived, and how many of them ended with status OK.
type Counts struct{ Calls, Succeeded uint64 }

func (c *Counts) add(other Counts) {
	c.Calls += other.Calls
	c.Succeeded += other.Succeeded
}
