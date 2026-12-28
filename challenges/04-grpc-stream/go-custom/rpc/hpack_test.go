package rpc

import (
	"bytes"
	"fmt"
	"strings"
	"testing"
)

var testPaths = []string{"/shop/GetUser", "/shop/Quote"}

func newDecoder(methods []string) *decoder {
	paths := newPaths(methods)
	return &decoder{paths: paths, static: newStaticTable(paths), maxSize: maxTable}
}

func TestHuffmanMatchesTheRFC(t *testing.T) {
	// RFC 7541, C.4.1 and C.6.1.
	coded := []byte{0xf1, 0xe3, 0xc2, 0xe5, 0xf2, 0x3a, 0x6b, 0xa0, 0xab, 0x90, 0xf4, 0xff}
	if got := huffmanEncode([]byte("www.example.com")); !bytes.Equal(got, coded) {
		t.Errorf("got %x", got)
	}
	if got, ok := huffmanDecode(nil, []byte{0x64, 0x02}); !ok || string(got) != "302" {
		t.Errorf("got %q, %v", got, ok)
	}
	all := make([]byte, 256)
	for i := range all {
		all[i] = byte(i)
	}
	for _, text := range [][]byte{all, nil, []byte("a"), []byte("0123456789"), bytes.Repeat([]byte{255}, 9)} {
		if got, ok := huffmanDecode(nil, huffmanEncode(text)); !ok || !bytes.Equal(got, text) {
			t.Errorf("%q became %q, %v", text, got, ok)
		}
	}
	// More than 7 bits of padding, padding with zeros, and the end marker.
	for _, bad := range [][]byte{{0xff}, {0x00}, {0xff, 0xff, 0xff, 0xff}} {
		if _, ok := huffmanDecode(nil, bad); ok {
			t.Errorf("%x was accepted", bad)
		}
	}
}

func appendHeader(out []byte, first byte, name, value string, coded bool) []byte {
	out = append(out, first)
	for _, text := range []string{name, value} {
		if coded {
			c := huffmanEncode([]byte(text))
			out = append(appendHpackInt(out, 0x80, 7, len(c)), c...)
		} else {
			out = appendHpackText(out, text)
		}
	}
	return out
}

func requestBlock(first byte, path string, coded bool) []byte {
	block := []byte{0x83, 0x86}
	block = appendHeader(block, first, ":path", path, coded)
	block = appendHeader(block, first, "content-type", "application/grpc+proto", coded)
	block = appendHeader(block, first, "te", "trailers", coded)
	return appendHeader(block, first, "content-length", "12", coded)
}

func TestReadsRequests(t *testing.T) {
	want := head{post: true, method: 1, grpc: true, contentLength: 12}
	for _, coded := range []bool{false, true} {
		d := newDecoder(testPaths)
		check := func(block []byte) {
			t.Helper()
			if got, err := d.decode(block); got != want || err != 0 {
				t.Errorf("coded %v: got %+v, %v", coded, got, err)
			}
		}
		for _, first := range []byte{0, 0x10, 0x40} {
			check(requestBlock(first, testPaths[1], coded))
		}
		// All from the table now, newest first.
		check([]byte{0x83, 0x86, 0xc1, 0xc0, 0xbf, 0xbe})
		if _, err := d.decode([]byte{0xc2}); err != errCompression {
			t.Errorf("beyond the table: %v", err)
		}
		// Emptying the table forgets them.
		if _, err := d.decode([]byte{0x20, 0xbe}); err != errCompression {
			t.Errorf("after emptying: %v", err)
		}
	}
	h, err := newDecoder(testPaths).decode(requestBlock(0, "/shop/None", true))
	if h.method != unknownMethod || h.malformed || err != 0 {
		t.Errorf("unknown path: %+v, %v", h, err)
	}
}

func TestEvictsTheOldestEntries(t *testing.T) {
	d := newDecoder(testPaths)
	var block []byte
	for i := range 200 {
		block = appendHeader(block, 0x40, fmt.Sprintf("name-%03d", i), "value", false)
	}
	if _, err := d.decode(block); err != 0 {
		t.Fatal(err)
	}
	// Each entry takes 8 + 5 + 32 bytes.
	if d.count != 4096/45 || d.size != 4096/45*45 {
		t.Errorf("%d entries, %d bytes", d.count, d.size)
	}
	if _, err := d.decode(appendHeader(nil, 0x40, "a", strings.Repeat("b", 5000), false)); err != 0 || d.count != 0 || d.size != 0 {
		t.Errorf("%v, %d entries, %d bytes", err, d.count, d.size)
	}
}

func TestRefusesBadRequests(t *testing.T) {
	for _, h := range [][2]string{
		{"Upper", "x"}, {"connection", "close"}, {"te", "gzip"}, {"x", "a\nb"},
		{":status", "200"}, {":path", "/again"}, {"content-length", "13"},
	} {
		block := appendHeader(requestBlock(0, testPaths[0], false), 0, h[0], h[1], false)
		if got, err := newDecoder(testPaths).decode(block); !got.malformed || err != 0 {
			t.Errorf("%q: got %+v, %v", h, got, err)
		}
	}
	large := appendHeader(requestBlock(0, testPaths[0], false), 0, "x", strings.Repeat("y", maxHeaderList), false)
	if _, err := newDecoder(testPaths).decode(large); err != errCalmDown {
		t.Errorf("large: %v", err)
	}
	for _, cut := range [][]byte{{0xff}, {0x40, 0x05, 'a'}, {0x80}, {0xff, 0xff, 0xff, 0xff, 0xff, 1}, {0x40}, {0x3f}} {
		if _, err := newDecoder(testPaths).decode(cut); err != errCompression {
			t.Errorf("%x: %v", cut, err)
		}
	}
}

func TestWritesShortReplies(t *testing.T) {
	var e encoder
	check := func(got []byte, want string) {
		t.Helper()
		if string(got) != want {
			t.Errorf("got %q, want %q", got, want)
		}
	}
	e.response(nil)
	check(e.response(nil), "\x88\xbe")
	check(e.trailers(nil, nil), "\x40\x0bgrpc-status\x010")
	check(e.response(e.trailers(nil, nil)), "\xbe\x88\xbf")
	check(e.trailers(nil, &Status{12, "no"}), "\x00\x0bgrpc-status\x0212\x00\x0cgrpc-message\x02no")
	e.setTableSize(50)
	e.setTableSize(4096)
	check(e.response(nil), "\x20\x88\x0f\x10\x10application/grpc")
}

func FuzzDecoder(f *testing.F) {
	f.Add(requestBlock(0x40, testPaths[1], true), requestBlock(0, testPaths[0], false))
	f.Fuzz(func(_ *testing.T, a, b []byte) {
		d := newDecoder(testPaths)
		if _, err := d.decode(a); err == 0 {
			d.decode(b)
		}
	})
}
