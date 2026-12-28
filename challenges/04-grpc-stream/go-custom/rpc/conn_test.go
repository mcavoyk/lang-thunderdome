package rpc

import (
	"bytes"
	"encoding/binary"
	"slices"
	"testing"
)

// testService has /Echo, which returns its message, /Double, which returns each message twice, and
// /Count, which only counts.
type testService struct{}

var (
	testMethods = []string{"/Echo", "/Double", "/Count"}
	errBad      = &Status{3, "bad"}
)

type testStream struct {
	double bool
	count  byte
}

func (testService) Open(method int) Stream {
	if method == 0 {
		return nil
	}
	return &testStream{double: method == 1}
}

func (testService) Unary(_ int, request, reply []byte) ([]byte, *Status) {
	if string(request) == "bad" {
		return reply, errBad
	}
	return append(reply, request...), nil
}

func (s *testStream) Take(b, replies []byte) (int, []byte, *Status) {
	used := 0
	for len(replies) < Enough {
		start, end, status := NextMessage(b, used)
		if end == 0 {
			return used, replies, status
		}
		used = end
		s.count++
		if s.double {
			replies = appendMessage(appendMessage(replies, b[start:end]), b[start:end])
		}
	}
	return used, replies, nil
}

func (s *testStream) Finish(replies []byte) ([]byte, bool, *Status) {
	if !s.double {
		replies = appendMessage(replies, []byte{s.count})
	}
	return replies, true, nil
}

func (s *testStream) Release() {}

func appendMessage(out, message []byte) []byte {
	out = OpenReply(out)
	start := len(out)
	out = append(out, message...)
	CloseReply(out, start)
	return out
}

func messages(all ...string) []byte {
	var out []byte
	for _, m := range all {
		out = appendMessage(out, []byte(m))
	}
	return out
}

func testConnection() *connection {
	paths := newPaths(testMethods)
	return newConnection(testService{}, paths, newStaticTable(paths))
}

func put(kind, flags byte, id uint32, payload ...byte) []byte {
	return append(appendFrame(nil, len(payload), kind, flags, id), payload...)
}

func number(n uint32) []byte { return binary.BigEndian.AppendUint32(nil, n) }

func hello(window uint32) []byte {
	return append([]byte(preface), put(frameSettings, 0, 0, append([]byte{0, 4}, number(window)...)...)...)
}

func headersFor(path string) []byte {
	block := append([]byte{0x83, 0x86, 0x04, byte(len(path))}, path...)
	return append(block, "\x0f\x10\x10application/grpc"...)
}

func callWith(id uint32, path string, body []byte) []byte {
	return append(put(frameHeaders, flagEndHeaders, id, headersFor(path)...), put(frameData, flagEndStream, id, body...)...)
}

type sentFrame struct {
	kind    byte
	id      uint32
	payload []byte
}

func framesOf(t *testing.T, out []byte) []sentFrame {
	t.Helper()
	var all []sentFrame
	for len(out) > 0 {
		if len(out) < 9 || len(out) < 9+int(binary.BigEndian.Uint32(out)>>8) {
			t.Fatal("the last frame is cut off")
		}
		end := 9 + int(binary.BigEndian.Uint32(out)>>8)
		all = append(all, sentFrame{out[3], binary.BigEndian.Uint32(out[5:]), out[9:end]})
		out = out[end:]
	}
	return all
}

// repliesOf returns all reply bytes of a call.
func repliesOf(t *testing.T, c *connection, id uint32) []byte {
	t.Helper()
	var all []byte
	for _, f := range framesOf(t, c.out) {
		if f.kind == frameData && f.id == id {
			all = append(all, f.payload...)
		}
	}
	return all
}

func mustReceive(t *testing.T, c *connection, b []byte) {
	t.Helper()
	if !c.receive(b) {
		t.Fatal("the connection failed")
	}
}

func checkCounts(t *testing.T, c *connection, calls, succeeded uint64) {
	t.Helper()
	if want := (Counts{calls, succeeded}); c.counts != want {
		t.Errorf("counted %+v, want %+v", c.counts, want)
	}
}

func TestAnswersTheSameHoweverRequestsAreSplit(t *testing.T) {
	one := messages(string(bytes.Repeat([]byte{7}, 40_000)))
	two := messages("ab", "", "c")
	block := headersFor("/Double")
	input := slices.Concat(
		hello(1<<20),
		put(frameWindowUpdate, 0, 0, number(1<<20)...),
		// The headers in three frames, and padded data.
		put(frameHeaders, 0, 1, block[:3]...),
		put(frameContinuation, 0, 1, block[3:5]...),
		put(frameContinuation, flagEndHeaders, 1, block[5:]...),
		put(frameData, flagPadded, 1, slices.Concat([]byte{3}, two[:6], make([]byte, 3))...),
		put(frameHeaders, flagEndHeaders, 3, headersFor("/Echo")...),
		put(frameData, 0, 3, one[:16_384]...),
		put(frameData, flagPadded, 1, 0),
		put(frameData, 0, 3, one[16_384:32_768]...),
		put(frameData, flagPadded|flagEndStream, 1, slices.Concat([]byte{2}, two[6:], make([]byte, 2))...),
		put(frameData, flagEndStream, 3, one[32_768:]...),
		put(framePing, 0, 0, []byte("12345678")...),
		callWith(5, "/Echo", messages("bad")),
		callWith(7, "/Count", two),
	)
	for _, size := range []int{1, 2, 7, 10, 1000, 16_393, len(input)} {
		c := testConnection()
		for part := range slices.Chunk(input, size) {
			mustReceive(t, c, part)
		}
		for id, want := range map[uint32][]byte{
			1: messages("ab", "ab", "", "", "c", "c"), 3: one, 5: nil, 7: messages("\x03"),
		} {
			if !bytes.Equal(repliesOf(t, c, id), want) {
				t.Errorf("parts of %d: wrong replies for call %d", size, id)
			}
		}
		checkCounts(t, c, 4, 3)
		if len(c.flows) > 0 || len(c.partial) > 0 {
			t.Errorf("parts of %d: something is left", size)
		}
	}
}

func TestRespectsTheWindowsOfTheClient(t *testing.T) {
	many := slices.Repeat([]string{string(make([]byte, 1000))}, 60)
	for _, test := range []struct {
		path   string
		body   []byte
		copies int
	}{{"/Double", messages(many...), 2}, {"/Echo", messages(string(make([]byte, 60_000))), 1}} {
		c := testConnection()
		mustReceive(t, c, hello(100))
		mustReceive(t, c, put(frameHeaders, flagEndHeaders, 1, headersFor(test.path)...))
		for at := 0; at < len(test.body); at += maxFrame {
			end := min(at+maxFrame, len(test.body))
			flags := byte(0)
			if end == len(test.body) {
				flags = flagEndStream
			}
			mustReceive(t, c, put(frameData, flags, 1, test.body[at:end]...))
		}
		room := 100
		if got := len(repliesOf(t, c, 1)); got != room {
			t.Errorf("%s: sent %d bytes at first", test.path, got)
		}
		// Only so much is computed ahead.
		if ahead := len(c.flows[0].replies); ahead > 61_000 {
			t.Errorf("%s: %d bytes ahead", test.path, ahead)
		}
		for len(c.flows) > 0 {
			mustReceive(t, c, put(frameWindowUpdate, 0, 1, number(777)...))
			mustReceive(t, c, put(frameWindowUpdate, 0, 0, number(777)...))
			if room += 777; len(repliesOf(t, c, 1)) > room {
				t.Fatalf("%s: sent more than %d bytes", test.path, room)
			}
		}
		if got := len(repliesOf(t, c, 1)); got != len(test.body)*test.copies {
			t.Errorf("%s: sent %d bytes", test.path, got)
		}
		checkCounts(t, c, 1, 1)
	}
}

func TestStopsTakingMessagesWhenRepliesAreStuck(t *testing.T) {
	c := testConnection()
	mustReceive(t, c, hello(0))
	mustReceive(t, c, put(frameHeaders, flagEndHeaders, 1, headersFor("/Double")...))
	part := put(frameData, 0, 1, messages(slices.Repeat([]string{string(make([]byte, 1019))}, 16)...)...)
	for range flowWindow / maxFrame {
		mustReceive(t, c, part)
	}
	// The client got no more room, and going on anyway is an error.
	for _, f := range framesOf(t, c.out) {
		if f.kind == frameWindowUpdate && f.id == 1 {
			t.Error("the client got more room")
		}
	}
	mustReceive(t, c, part)
	sent := framesOf(t, c.out)
	if end := sent[len(sent)-1]; end.kind != frameReset || end.id != 1 || end.payload[3] != byte(errFlowControl) {
		t.Errorf("got %+v", end)
	}
	checkCounts(t, c, 1, 0)
}

func TestRefusesWhatHTTP2DoesNotAllow(t *testing.T) {
	echo := headersFor("/Echo")
	for i, test := range []struct {
		input []byte
		err   h2Error
	}{
		{put(frameData, 0, 0), errProtocol},
		{put(frameData, 0, 9), errProtocol},
		{put(frameData, 0, 1, make([]byte, maxFrame+1)...), errFrameSize},
		{put(frameHeaders, flagEndHeaders, 2, echo...), errProtocol},
		{put(frameHeaders, flagEndHeaders, 1, 0xff), errCompression},
		{put(frameContinuation, flagEndHeaders, 1, echo...), errProtocol},
		{append(put(frameHeaders, 0, 1, echo...), put(framePing, 0, 0, make([]byte, 8)...)...), errProtocol},
		{put(frameSettings, 0, 0, 0, 4, 0xff, 0, 0, 0), errFlowControl},
		{put(frameSettings, 0, 0, 0), errFrameSize},
		{put(framePing, 0, 0, 1, 2, 3), errFrameSize},
		{put(frameReset, 0, 1, number(0)...), errProtocol},
		{put(frameWindowUpdate, 0, 0, number(0)...), errProtocol},
		{put(frameWindowUpdate, 0, 0, number(largestWindow)...), errFlowControl},
		{put(framePushPromise, 0, 1, number(0)...), errProtocol},
	} {
		c := testConnection()
		mustReceive(t, c, hello(100))
		if c.receive(test.input) {
			t.Errorf("case %d was accepted", i)
			continue
		}
		sent := framesOf(t, c.out)
		if end := sent[len(sent)-1]; end.kind != frameGoAway || !bytes.Equal(end.payload[4:], number(uint32(test.err))) {
			t.Errorf("case %d: got %+v", i, end)
		}
	}
	if testConnection().receive([]byte("GET / HTTP/1.1")) {
		t.Error("HTTP/1.1 was accepted")
	}
}

func TestChecksTheMessagesOfUnaryCalls(t *testing.T) {
	ok := messages("fine")
	for _, test := range []struct {
		body      []byte
		succeeded uint64
	}{
		{ok, 1},
		{messages("a", "b"), 0},
		{nil, 0},
		{ok[:7], 0},
		{append([]byte{1}, ok[1:]...), 0},
		{[]byte{0, 1, 0, 0, 0}, 0},
	} {
		c := testConnection()
		mustReceive(t, c, append(hello(100), callWith(1, "/Echo", test.body)...))
		checkCounts(t, c, 1, test.succeeded)
		if len(c.flows) > 0 {
			t.Errorf("%x: the call is not finished", test.body)
		}
	}
}

func TestHandlesCallsWithoutAllocating(t *testing.T) {
	c := testConnection()
	mustReceive(t, c, hello(1<<20))
	id := uint32(1)
	body := messages("some message")
	calls := func() {
		for range 10 {
			c.window = 1 << 20
			c.receive(testCall(id, body))
			id += 2
		}
		c.out = c.out[:0]
	}
	calls()
	if allocs := testing.AllocsPerRun(100, calls); allocs != 0 {
		t.Errorf("%v allocations", allocs)
	}
}

var testInput []byte

// testCall is callWith, but always uses the same memory.
func testCall(id uint32, body []byte) []byte {
	block := testBlock
	testInput = appendFrame(testInput[:0], len(block), frameHeaders, flagEndHeaders, id)
	testInput = append(testInput, block...)
	testInput = appendFrame(testInput, len(body), frameData, flagEndStream, id)
	testInput = append(testInput, body...)
	return testInput
}

var testBlock = headersFor("/Echo")

func FuzzReceive(f *testing.F) {
	f.Add(slices.Concat(callWith(1, "/Echo", messages("a")), callWith(3, "/Double", messages("b", "c"))), 7)
	f.Fuzz(func(t *testing.T, input []byte, size int) {
		size = max(1, size%100)
		whole, parts := testConnection(), testConnection()
		whole.receive(hello(100))
		parts.receive(hello(100))
		ok := whole.receive(input)
		okParts := true
		for part := range slices.Chunk(input, size) {
			if okParts = parts.receive(part); !okParts {
				break
			}
		}
		if ok != okParts {
			t.Errorf("accepted %v as a whole, but %v in parts of %d", ok, okParts, size)
		}
	})
}

func TestAnswersOnceARequestIsComplete(t *testing.T) {
	first, request := hello(1<<20), callWith(1, "/Echo", messages("some message"))
	for cut := range len(request) {
		c := testConnection()
		mustReceive(t, c, append(first[:len(first):len(first)], request[:cut]...))
		mustReceive(t, c, request[cut:])
		if c.counts.Succeeded != 1 {
			t.Errorf("no answer when cut at %d of %d", cut, len(request))
		}
	}
}
