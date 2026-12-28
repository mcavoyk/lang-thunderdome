package rpc

import (
	"encoding/binary"
	"slices"
)

const (
	preface = "PRI * HTTP/2.0\r\n\r\nSM\r\n\r\n"
	// maxFrame is the largest frame accepted and sent, HTTP/2's default.
	maxFrame         = 16_384
	maxFlows         = 256
	maxBlock         = 64 << 10
	flowWindow       = 1 << 20
	connectionWindow = 4 << 20
	defaultWindow    = 65_535
	largestWindow    = 1<<31 - 1

	// A streaming call computes replies until it has Enough that its client has no room for, and
	// continues when fewer than lowReplies are left.
	lowReplies = 4 << 10
	// Calls stop computing replies while the socket is this many bytes behind.
	highUnsent = 256 << 10
	// Nothing more is read while the socket is this many bytes behind.
	maxUnsent = 1 << 20
	// Buffers kept for the next calls of a connection.
	maxSpare = 8
)

const (
	frameData = iota
	frameHeaders
	framePriority
	frameReset
	frameSettings
	framePushPromise
	framePing
	frameGoAway
	frameWindowUpdate
	frameContinuation
)

const (
	flagAck        = 0x1
	flagEndStream  = 0x1
	flagEndHeaders = 0x4
	flagPadded     = 0x8
	flagPriority   = 0x20
)

// h2Error is an HTTP/2 error code. Zero means that there is no error.
type h2Error uint32

const (
	errProtocol     h2Error = 1
	errFlowControl  h2Error = 3
	errStreamClosed h2Error = 5
	errFrameSize    h2Error = 6
	errRefused      h2Error = 7
	errCompression  h2Error = 9
	errCalmDown     h2Error = 11
)

// flow is a call that is not finished.
type flow struct {
	id     uint32
	method uint8
	// The client has sent everything.
	ended       bool
	headersSent bool
	// The call ends with status once all replies are sent.
	done bool
	// Should be looked at by pump.
	dirty  bool
	status *Status
	// Nil for a method that takes one message and returns one.
	stream Stream
	// How many bytes the client has room for.
	window int
	// Bytes received that the client was not yet given room for again.
	unacked  int
	received int64
	// The announced size of the request, or -1.
	contentLength int64
	// Bytes received but not handled, from bodyAt.
	body   []byte
	bodyAt int
	// Replies not sent, from repliesAt.
	replies   []byte
	repliesAt int
}

// connection is one HTTP/2 connection (RFC 9113) and its gRPC calls, without any I/O: bytes
// received go into receive, and the bytes to send collect in out.
type connection struct {
	service Service
	// Bytes to send, from sent.
	out  []byte
	sent int

	flows  []*flow
	lastID uint32
	// Some flow is dirty.
	dirty       bool
	greeted     bool
	hasSettings bool
	// How many bytes the client has room for in total, and at first for each call.
	window      int
	firstWindow int
	unacked     int

	// The DATA frame being received, if any of it is left.
	incoming struct {
		id            uint32
		end           bool
		left, padding int
	}
	// The headers being received, if they came in parts.
	block struct {
		id    uint32
		open  bool
		end   bool
		bytes []byte
	}
	// Bytes received that wait for the rest of their frame, or for the socket to catch up.
	partial []byte

	spare    [][]byte
	oldFlows []*flow
	counts   Counts
	encoder  encoder
	decoder  decoder
}

func newConnection(service Service, paths []methodPath, static *staticTable) *connection {
	c := &connection{
		service: service,
		window:  defaultWindow, firstWindow: defaultWindow,
		decoder: decoder{paths: paths, static: static, maxSize: maxTable},
	}
	settings := [...]struct {
		id    uint16
		value uint32
	}{{3, maxFlows}, {4, flowWindow}, {6, maxHeaderList}}
	c.out = appendFrame(c.out, 6*len(settings), frameSettings, 0, 0)
	for _, s := range settings {
		c.out = binary.BigEndian.AppendUint16(c.out, s.id)
		c.out = binary.BigEndian.AppendUint32(c.out, s.value)
	}
	c.windowUpdate(0, connectionWindow-defaultWindow)
	return c
}

func putFrame(to *[9]byte, size int, kind, flags byte, id uint32) {
	// The size and the kind together are 4 bytes.
	binary.BigEndian.PutUint32(to[:], uint32(size)<<8|uint32(kind))
	to[4] = flags
	binary.BigEndian.PutUint32(to[5:], id)
}

func appendFrame(out []byte, size int, kind, flags byte, id uint32) []byte {
	var header [9]byte
	putFrame(&header, size, kind, flags, id)
	return append(out, header[:]...)
}

// openHeaders starts a HEADERS frame. closeHeaders fills in its size.
func (c *connection) openHeaders(id uint32, end bool) int {
	flags := byte(flagEndHeaders)
	if end {
		flags |= flagEndStream
	}
	c.out = appendFrame(c.out, 0, frameHeaders, flags, id)
	return len(c.out)
}

func (c *connection) closeHeaders(start int) {
	// These are far below 256 bytes, as status messages are short constants.
	c.out[start-7] = byte(len(c.out) - start)
}

func (c *connection) response(id uint32) {
	start := c.openHeaders(id, false)
	c.out = c.encoder.response(c.out)
	c.closeHeaders(start)
}

// finish ends a call.
func (c *connection) finish(id uint32, headersSent bool, status *Status) {
	start := c.openHeaders(id, true)
	if !headersSent {
		c.out = c.encoder.response(c.out)
	}
	c.out = c.encoder.trailers(c.out, status)
	c.closeHeaders(start)
}

func (c *connection) reset(id uint32, err h2Error) {
	c.out = appendFrame(c.out, 4, frameReset, 0, id)
	c.out = binary.BigEndian.AppendUint32(c.out, uint32(err))
}

func (c *connection) windowUpdate(id uint32, size int) {
	c.out = appendFrame(c.out, 4, frameWindowUpdate, 0, id)
	c.out = binary.BigEndian.AppendUint32(c.out, uint32(size))
}

func (c *connection) unsent() int { return len(c.out) - c.sent }

// isFull says that too many bytes wait to be sent to read any more.
func (c *connection) isFull() bool { return c.unsent() >= maxUnsent }

// canResume says that there is work to continue with now that bytes were sent.
func (c *connection) canResume() bool {
	return c.unsent() < highUnsent && (c.dirty || len(c.partial) > 0)
}

// receive handles received bytes. If it returns false, the connection should be closed once out is
// sent.
func (c *connection) receive(b []byte) bool {
	if err := c.takeBytes(b); err != 0 {
		c.out = appendFrame(c.out, 8, frameGoAway, 0, 0)
		c.out = binary.BigEndian.AppendUint32(c.out, c.lastID)
		c.out = binary.BigEndian.AppendUint32(c.out, uint32(err))
		return false
	}
	if c.dirty {
		c.pumpAll()
	}
	return true
}

func (c *connection) takeBytes(b []byte) h2Error {
	for len(c.partial) > 0 {
		missing := min(max(c.nextSize(c.partial)-len(c.partial), 0), len(b))
		c.partial = append(c.partial, b[:missing]...)
		b = b[missing:]
		used, err := c.takeFrames(c.partial)
		if err != 0 {
			return err
		}
		c.partial = c.partial[:copy(c.partial, c.partial[used:])]
		if (used == 0 && len(b) == 0) || c.isFull() {
			c.partial = append(c.partial, b...)
			return 0
		}
	}
	used, err := c.takeFrames(b)
	c.partial = append(c.partial, b[used:]...)
	return err
}

// nextSize is how many bytes takeFrames needs to make progress.
func (c *connection) nextSize(b []byte) int {
	switch {
	case !c.greeted:
		return len(preface)
	case c.incoming.left+c.incoming.padding > 0:
		return 1
	case len(b) >= 5 && b[3] == frameData:
		return 9 + int(b[4]&flagPadded)/flagPadded
	case len(b) >= 9:
		return 9 + int(binary.BigEndian.Uint32(b)>>8)
	}
	return 9
}

// takeFrames handles everything that is complete. It returns how many bytes it used.
func (c *connection) takeFrames(b []byte) (int, h2Error) {
	at := 0
	if !c.greeted {
		size := min(len(b), len(preface))
		if string(b[:size]) != preface[:size] {
			return 0, errProtocol
		}
		if size < len(preface) {
			return 0, 0
		}
		c.greeted = true
		at = size
	}
	for !c.isFull() {
		rest := b[at:]
		if in := &c.incoming; in.left+in.padding > 0 {
			size := min(len(rest), in.left)
			skip := min(len(rest)-size, in.padding)
			if size+skip == 0 {
				break
			}
			in.left -= size
			in.padding -= skip
			// The end is reported once, before any padding.
			end := in.end && in.left == 0
			if end {
				in.end = false
			}
			at += size + skip
			if size > 0 || end {
				c.data(in.id, rest[:size], end)
			}
			continue
		}
		if len(rest) < 9 {
			break
		}
		start := binary.BigEndian.Uint32(rest)
		size, kind, flags := int(start>>8), byte(start), rest[4]
		id := binary.BigEndian.Uint32(rest[5:]) & (1<<31 - 1)
		payload := rest[9:]
		if size > maxFrame {
			return at, errFrameSize
		}
		if !c.hasSettings && (kind != frameSettings || flags&flagAck != 0) {
			return at, errProtocol
		}
		if c.block.open && (kind != frameContinuation || c.block.id != id) {
			return at, errProtocol
		}
		if kind == frameData {
			left, padding := size, 0
			at += 9
			if flags&flagPadded != 0 {
				if len(payload) == 0 {
					at -= 9
					break
				}
				padding = int(payload[0])
				left -= padding + 1
				at++
			}
			if err := c.dataHeader(id, size); err != 0 {
				return at, err
			}
			if left < 0 {
				return at, errProtocol
			}
			end := flags&flagEndStream != 0
			if left == 0 && end {
				c.data(id, nil, true)
			}
			c.incoming.id, c.incoming.end = id, end && left > 0
			c.incoming.left, c.incoming.padding = left, padding
			continue
		}
		if size > len(payload) {
			break
		}
		at += 9 + size
		var err h2Error
		if kind == frameHeaders {
			err = c.headers(id, flags, payload[:size])
		} else {
			err = c.control(kind, flags, id, payload[:size])
		}
		if err != 0 {
			return at, err
		}
	}
	return at, 0
}

func (c *connection) control(kind, flags byte, id uint32, payload []byte) h2Error {
	switch kind {
	case frameWindowUpdate:
		return c.moreRoom(id, payload)
	case frameContinuation:
		if !c.block.open {
			return errProtocol
		}
		c.block.bytes = append(c.block.bytes, payload...)
		if len(c.block.bytes) > maxBlock {
			return errCalmDown
		}
		if flags&flagEndHeaders != 0 {
			c.block.open = false
			return c.head(id, c.block.end, c.block.bytes)
		}
	case frameSettings:
		switch {
		case id != 0:
			return errProtocol
		case flags&flagAck == 0:
			return c.settings(payload)
		case len(payload) > 0:
			return errFrameSize
		}
	case framePing:
		if id != 0 {
			return errProtocol
		}
		if len(payload) != 8 {
			return errFrameSize
		}
		if flags&flagAck == 0 {
			c.out = appendFrame(c.out, 8, framePing, flagAck, 0)
			c.out = append(c.out, payload...)
		}
	case frameReset:
		if id == 0 || id > c.lastID {
			return errProtocol
		}
		if len(payload) != 4 {
			return errFrameSize
		}
		if i := c.find(id); i >= 0 {
			c.remove(i)
		}
	case framePriority:
		if id == 0 {
			return errProtocol
		}
		if len(payload) != 5 {
			return errFrameSize
		}
	case frameGoAway:
		// The client may finish its calls after this.
		if id != 0 {
			return errProtocol
		}
	case framePushPromise:
		return errProtocol
	}
	return 0
}

func (c *connection) settings(payload []byte) h2Error {
	c.hasSettings = true
	if len(payload)%6 != 0 {
		return errFrameSize
	}
	for setting := range slices.Chunk(payload, 6) {
		value := binary.BigEndian.Uint32(setting[2:])
		switch binary.BigEndian.Uint16(setting) {
		case 1:
			c.encoder.setTableSize(value)
		case 2:
			if value > 1 {
				return errProtocol
			}
		case 4:
			if value > largestWindow {
				return errFlowControl
			}
			change := int(value) - c.firstWindow
			c.firstWindow = int(value)
			for _, f := range c.flows {
				f.window += change
				f.dirty = true
				if f.window > largestWindow {
					return errFlowControl
				}
			}
			c.dirty = true
		case 5:
			if value < 1<<14 || value >= 1<<24 {
				return errProtocol
			}
		}
	}
	c.out = appendFrame(c.out, 0, frameSettings, flagAck, 0)
	return 0
}

// moreRoom handles a WINDOW_UPDATE frame.
func (c *connection) moreRoom(id uint32, payload []byte) h2Error {
	if len(payload) != 4 {
		return errFrameSize
	}
	size := int(binary.BigEndian.Uint32(payload) & (1<<31 - 1))
	if id == 0 {
		if size == 0 {
			return errProtocol
		}
		// Only flows that had no room left were waiting for this.
		if c.window <= 0 {
			for _, f := range c.flows {
				f.dirty = true
			}
			c.dirty = true
		}
		if c.window += size; c.window > largestWindow {
			return errFlowControl
		}
		return 0
	}
	i := c.find(id)
	if i < 0 {
		if id > c.lastID {
			return errProtocol
		}
		return 0
	}
	f := c.flows[i]
	f.window += size
	f.dirty = true
	c.dirty = true
	if size == 0 {
		c.abort(i, errProtocol)
	} else if f.window > largestWindow {
		c.abort(i, errFlowControl)
	}
	return 0
}

func (c *connection) headers(id uint32, flags byte, payload []byte) h2Error {
	if flags&flagPadded != 0 {
		if len(payload) == 0 {
			return errFrameSize
		}
		size := len(payload) - 1 - int(payload[0])
		if size < 0 {
			return errProtocol
		}
		payload = payload[1 : 1+size]
	}
	if flags&flagPriority != 0 {
		if len(payload) < 5 {
			return errFrameSize
		}
		payload = payload[5:]
	}
	end := flags&flagEndStream != 0
	if flags&flagEndHeaders != 0 {
		return c.head(id, end, payload)
	}
	c.block.id, c.block.open, c.block.end = id, true, end
	c.block.bytes = append(c.block.bytes[:0], payload...)
	return 0
}

// head handles the headers that start a call, or the trailers that end a request.
func (c *connection) head(id uint32, end bool, block []byte) h2Error {
	h, err := c.decoder.decode(block)
	if err != 0 {
		return err
	}
	if id%2 == 0 {
		return errProtocol
	}
	if id <= c.lastID {
		// If there is no such call, it ended while these were on their way.
		if i := c.find(id); i >= 0 {
			switch {
			case !end:
				c.abort(i, errProtocol)
			case c.flows[i].ended:
				c.abort(i, errStreamClosed)
			default:
				c.data(id, nil, true)
			}
		}
		return 0
	}
	c.lastID = id
	switch {
	case len(c.flows) >= maxFlows:
		c.reset(id, errRefused)
	case h.malformed || end && h.contentLength > 0:
		c.reset(id, errProtocol)
	case !h.post || !h.grpc:
		status := "405"
		if h.post {
			status = "415"
		}
		start := c.openHeaders(id, true)
		c.out = c.encoder.plainStatus(c.out, status)
		c.closeHeaders(start)
		if !end {
			c.reset(id, 0)
		}
	default:
		c.call(id, end, &h)
	}
	return 0
}

func (c *connection) call(id uint32, end bool, h *head) {
	c.counts.Calls++
	f := c.newFlow()
	f.id, f.method, f.ended = id, h.method, end
	f.window, f.contentLength = c.firstWindow, h.contentLength
	switch {
	case h.compressed:
		f.status = errEncoding
	case h.badTimeout:
		f.status = errTimeout
	case h.method == unknownMethod:
		f.status = errNoSuchMethod
	default:
		f.stream = c.service.Open(int(h.method))
		// Only a streaming call may have no message.
		if end && f.stream == nil {
			f.status = errOneMessage
		}
	}
	f.done = f.status != nil
	f.dirty = end || f.done
	c.dirty = c.dirty || f.dirty
	c.flows = append(c.flows, f)
}

func (c *connection) newFlow() *flow {
	n := len(c.oldFlows)
	if n == 0 {
		return new(flow)
	}
	f := c.oldFlows[n-1]
	c.oldFlows = c.oldFlows[:n-1]
	return f
}

func (c *connection) find(id uint32) int {
	for i := len(c.flows) - 1; i >= 0; i-- {
		if c.flows[i].id == id {
			return i
		}
	}
	return -1
}

func (c *connection) buffer() []byte {
	n := len(c.spare)
	if n == 0 {
		return nil
	}
	b := c.spare[n-1]
	c.spare = c.spare[:n-1]
	return b
}

func (c *connection) recycle(b []byte) {
	if cap(b) > 0 && len(c.spare) < maxSpare {
		c.spare = append(c.spare, b[:0])
	}
}

func (c *connection) remove(i int) {
	f := c.flows[i]
	last := len(c.flows) - 1
	c.flows[i] = c.flows[last]
	c.flows = c.flows[:last]
	c.recycle(f.body)
	c.recycle(f.replies)
	if f.stream != nil {
		f.stream.Release()
	}
	*f = flow{}
	c.oldFlows = append(c.oldFlows, f)
}

// close ends all calls when the connection is gone.
func (c *connection) close() {
	for len(c.flows) > 0 {
		c.remove(len(c.flows) - 1)
	}
}

// abort ends a call because the client broke HTTP/2's rules.
func (c *connection) abort(i int, err h2Error) {
	c.reset(c.flows[i].id, err)
	c.remove(i)
}

// dataHeader accounts for the size of a DATA frame, with its padding.
func (c *connection) dataHeader(id uint32, size int) h2Error {
	c.unacked += size
	if c.unacked > connectionWindow {
		return errFlowControl
	}
	// The window of each call limits what is kept, so this one can open again at once.
	if c.unacked >= connectionWindow/2 {
		c.windowUpdate(0, c.unacked)
		c.unacked = 0
	}
	if id == 0 || id > c.lastID {
		return errProtocol
	}
	if i := c.find(id); i >= 0 {
		f := c.flows[i]
		f.unacked += size
		if f.ended {
			c.abort(i, errStreamClosed)
		} else if f.unacked > flowWindow {
			c.abort(i, errFlowControl)
		}
	}
	return 0
}

// data handles part of a request. end says that it is the last part.
func (c *connection) data(id uint32, b []byte, end bool) {
	i := c.find(id)
	if i < 0 {
		// The call ended while this was on its way.
		return
	}
	f := c.flows[i]
	f.received += int64(len(b))
	f.ended = end
	if size := f.contentLength; size >= 0 && (f.received > size || end && f.received != size) {
		c.abort(i, errProtocol)
		return
	}
	if f.done {
		return
	}
	if f.stream == nil {
		if end {
			c.unary(i, b)
			return
		}
		c.keep(f, b)
		if _, _, status := NextMessage(f.body, 0); status != nil {
			f.end(status)
			f.dirty = true
			c.dirty = true
		} else if f.unacked >= flowWindow/2 {
			c.windowUpdate(id, f.unacked)
			f.unacked = 0
		}
		return
	}
	f.dirty = true
	c.dirty = true
	if len(f.body) == 0 && len(f.replies)-f.repliesAt < lowReplies && c.unsent() < highUnsent {
		f.dropSent()
		if cap(f.replies) == 0 {
			f.replies = c.buffer()
		}
		used, replies, status := f.stream.Take(b, f.replies)
		f.replies = replies
		if status != nil {
			f.end(status)
			return
		}
		b = b[used:]
	}
	if len(b) > 0 {
		c.keep(f, b)
	}
}

// keep stores part of a request that can't be handled yet.
func (c *connection) keep(f *flow, b []byte) {
	if cap(f.body) == 0 {
		f.body = c.buffer()
	}
	f.body = append(f.body, b...)
}

// unary answers a complete request that has one message. b is its last part.
func (c *connection) unary(i int, b []byte) {
	f := c.flows[i]
	if len(f.body) > 0 {
		f.body = append(f.body, b...)
		b = f.body
	}
	start, encoder := len(c.out), c.encoder
	c.response(f.id)
	// Room for the headers of the frame and of the message.
	data := len(c.out)
	c.out = append(c.out, make([]byte, 14)...)
	from, to, status := NextMessage(b, 0)
	if status == nil {
		if to == 0 || to != len(b) {
			status = errOneMessage
		} else {
			c.out, status = c.service.Unary(int(f.method), b[from:to], c.out)
		}
	}
	if status != nil {
		c.out, c.encoder = c.out[:start], encoder
		c.finish(f.id, false, status)
		c.remove(i)
		return
	}
	size := len(c.out) - data - 9
	binary.BigEndian.PutUint32(c.out[data+10:], uint32(size-5))
	if size <= min(f.window, c.window) {
		c.window -= size
		c.splitIntoFrames(data, f.id)
		c.finish(f.id, true, nil)
		c.counts.Succeeded++
		c.remove(i)
		return
	}
	f.headersSent = true
	f.done = true
	f.dirty = true
	c.dirty = true
	f.replies = append(c.buffer(), c.out[data+9:]...)
	c.out = c.out[:data]
}

// splitIntoFrames turns the payload after start + 9 into DATA frames. The first header goes to
// start.
func (c *connection) splitIntoFrames(start int, id uint32) {
	first := start + 9
	size := len(c.out) - first
	last := (size - 1) / maxFrame
	if last > 0 {
		c.out = slices.Grow(c.out, 9*last)[:len(c.out)+9*last]
	}
	out := c.out
	// From the last to the first, because each moves to where the next one was.
	for i := last; i >= 0; i-- {
		from := first + i*maxFrame
		part := min(size-i*maxFrame, maxFrame)
		to := from + 9*i
		if i > 0 {
			copy(out[to:], out[from:from+part])
		}
		putFrame((*[9]byte)(out[to-9:]), part, frameData, 0, id)
	}
}

// pumpAll continues all calls that something changed for.
func (c *connection) pumpAll() {
	c.dirty = false
	for i := 0; i < len(c.flows); {
		if c.flows[i].dirty {
			if c.unsent() >= highUnsent {
				c.dirty = true
				// Whoever waits longest goes first next time.
				slices.Reverse(c.flows[:i])
				slices.Reverse(c.flows[i:])
				slices.Reverse(c.flows)
				return
			}
			if c.pump(c.flows[i]) {
				c.remove(i)
				continue
			}
		}
		i++
	}
}

// pump sends and computes replies of one call as far as possible. It returns whether the call is
// finished.
func (c *connection) pump(f *flow) bool {
	f.dirty = false
	if cap(f.replies) == 0 && f.stream != nil && !f.done {
		f.replies = c.buffer()
	}
	blocked := false
	for {
		for f.repliesAt < len(f.replies) {
			size := min(len(f.replies)-f.repliesAt, f.window, c.window, maxFrame)
			if size <= 0 {
				break
			}
			if !f.headersSent {
				f.headersSent = true
				c.response(f.id)
			}
			c.out = appendFrame(c.out, size, frameData, 0, f.id)
			c.out = append(c.out, f.replies[f.repliesAt:f.repliesAt+size]...)
			f.repliesAt += size
			f.window -= size
			c.window -= size
		}
		left := len(f.replies) - f.repliesAt
		if f.done {
			if left > 0 {
				return false
			}
			c.finish(f.id, f.headersSent, f.status)
			if f.status == nil {
				c.counts.Succeeded++
			}
			if !f.ended {
				// The rest of the request is not needed.
				c.reset(f.id, 0)
			}
			return true
		}
		if left >= lowReplies {
			blocked = true
			break
		}
		if c.unsent() >= highUnsent {
			f.dirty = true
			c.dirty = true
			blocked = true
			break
		}
		if !f.produce() {
			break
		}
	}
	// Requests that wait for the client to read replies hold up the client. An incomplete message
	// does not, as it may be larger than the window.
	free := f.unacked
	if blocked {
		free -= len(f.body) - f.bodyAt
	}
	if !f.ended && free >= flowWindow/2 {
		c.windowUpdate(f.id, free)
		f.unacked -= free
	}
	return false
}

func (f *flow) dropSent() {
	if f.repliesAt > 0 {
		f.replies = f.replies[:copy(f.replies, f.replies[f.repliesAt:])]
		f.repliesAt = 0
	}
}

func (f *flow) end(status *Status) {
	f.done, f.status = true, status
	f.body, f.bodyAt = f.body[:0], 0
}

// produce computes more replies. It returns whether anything changed.
func (f *flow) produce() bool {
	if f.stream == nil {
		return false
	}
	f.dropSent()
	b := f.body[f.bodyAt:]
	used, status := 0, (*Status)(nil)
	if len(b) > 0 && len(f.replies) < Enough {
		used, f.replies, status = f.stream.Take(b, f.replies)
	}
	switch {
	case status != nil:
		f.end(status)
	case used > 0:
		f.bodyAt += used
		if f.bodyAt == len(f.body) {
			f.body, f.bodyAt = f.body[:0], 0
		} else if f.bodyAt > len(f.body)/2 {
			f.body = f.body[:copy(f.body, f.body[f.bodyAt:])]
			f.bodyAt = 0
		}
	case !f.ended || len(f.replies) >= Enough:
		return false
	case len(b) > 0:
		f.end(errIncomplete)
	default:
		var done bool
		if f.replies, done, status = f.stream.Finish(f.replies); done || status != nil {
			f.end(status)
		}
	}
	return true
}
