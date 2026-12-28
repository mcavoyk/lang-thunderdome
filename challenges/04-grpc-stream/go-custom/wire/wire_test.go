package wire

import (
	"bytes"
	"encoding/binary"
	"math"
	"testing"
)

func TestVarints(t *testing.T) {
	for _, value := range []uint64{0, 1, 127, 128, 16_383, 16_384, math.MaxUint32, math.MaxUint64} {
		out := AppendVarint(nil, value)
		if value < 1<<62 && len(out) != VarintSize(int(value)) {
			t.Errorf("%d takes %d bytes", value, len(out))
		}
		for _, after := range []string{"", "\x01", "\xff", "\x01234567", "\xff\xff\xff\xff\xff\xff\xff\xff"} {
			b := append(bytes.Clone(out), after...)
			if got, at := Varint(b, 0); got != value || at != len(out) {
				t.Errorf("Varint(%x) = %d, %d", b, got, at)
			}
			if at := SkipVarint(b, 0); at != len(out) {
				t.Errorf("SkipVarint(%x) = %d", b, at)
			}
		}
	}
	for _, b := range [][]byte{bytes.Repeat([]byte{0xff}, 11), {0x80}, {}} {
		if _, at := Varint(b, 0); at != Bad {
			t.Errorf("Varint(%x) was accepted", b)
		}
		if SkipVarint(b, 0) != Bad {
			t.Errorf("SkipVarint(%x) was accepted", b)
		}
	}
}

func TestBadStaysBad(t *testing.T) {
	b := make([]byte, 20)
	if _, at := Varint(b, Bad); at != Bad {
		t.Error("Varint")
	}
	if _, at := Bytes(b, Bad); at != Bad {
		t.Error("Bytes")
	}
	if _, at := Text(b, Bad); at != Bad {
		t.Error("Text")
	}
	if _, at := Fixed64(b, Bad); at != Bad {
		t.Error("Fixed64")
	}
	if SkipVarint(b, Bad) != Bad {
		t.Error("SkipVarint")
	}
	for tag := range uint64(64) {
		if Skip(b, Bad, tag) != Bad {
			t.Errorf("Skip %d", tag)
		}
	}
}

func TestBytes(t *testing.T) {
	for _, size := range []int{0, 1, 127, 128, 300, 20_000} {
		b := append(binary.AppendUvarint(nil, uint64(size)), make([]byte, size)...)
		if value, at := Bytes(b, 0); len(value) != size || at != len(b) {
			t.Errorf("size %d: got %d, at %d", size, len(value), at)
		}
		if size > 0 {
			if _, at := Bytes(b[:len(b)-1], 0); at != Bad {
				t.Errorf("size %d: accepted when cut off", size)
			}
		}
	}
	if _, at := Bytes(AppendVarint(nil, math.MaxUint64), 0); at != Bad {
		t.Error("accepted a huge length")
	}
}

func TestOpenAndCloseCorrectAnyGuess(t *testing.T) {
	for _, size := range []int{0, 5, 127, 128, 300, 20_000} {
		for _, guess := range []int{0, 127, 128, 70_000} {
			out := Open([]byte{9}, Len1, guess)
			start := len(out)
			out = append(out, bytes.Repeat([]byte{7}, size)...)
			out = Close(out, start, guess)
			want := binary.AppendUvarint([]byte{9, Len1}, uint64(size))
			want = append(want, bytes.Repeat([]byte{7}, size)...)
			if !bytes.Equal(out, want) {
				t.Errorf("size %d, guess %d", size, guess)
			}
		}
	}
}

func TestSkipsUnknownFieldsAndGroups(t *testing.T) {
	// Field 9 as a group that holds field 1 and an empty group 2, then field 1 = 5.
	b := []byte{0x4b, 0x08, 0x01, 0x13, 0x14, 0x4c, 0x08, 0x05}
	if at := Skip(b, 1, 0x4b); at != 6 {
		t.Errorf("stopped at %d", at)
	}
	if at := Skip(b[:5], 1, 0x4b); at != Bad {
		t.Errorf("open group: stopped at %d", at)
	}
	for _, tag := range []uint64{0, 7, endGroup | 8, 6 | 8, 1 << 32} {
		if Skip(b, 1, tag) != Bad {
			t.Errorf("tag %d was accepted", tag)
		}
	}
	if Skip(bytes.Repeat([]byte{0x4b}, 200), 1, 0x4b) != Bad {
		t.Error("too many groups were accepted")
	}
}

func TestText(t *testing.T) {
	valid := func(text []byte) bool {
		b := append(AppendVarint(nil, uint64(len(text))), text...)
		_, at := Text(b, 0)
		return at == len(b)
	}
	for size := range 70 {
		text := bytes.Repeat([]byte{'a'}, size)
		if !valid(text) {
			t.Fatalf("size %d", size)
		}
		for i := range text {
			text[i] = 0xff
			if valid(text) {
				t.Errorf("size %d, byte %d", size, i)
			}
			text[i] = 'a'
		}
	}
	if !valid([]byte("Ω desk, Ω desk, Ω desk")) {
		t.Error("refused text that is not ASCII")
	}
}

func TestLimitsTheLengthOfTags(t *testing.T) {
	// 5 bytes hold a tag of 32 bits. A number may take 10.
	for size := 1; size <= 11; size++ {
		b := append(bytes.Repeat([]byte{0x80}, size-1), 2, 0)
		tagEnd, end := size, size
		if size > 5 {
			tagEnd = Bad
		}
		if size > 10 {
			end = Bad
		}
		if _, at := Tag(b, 0); at != tagEnd {
			t.Errorf("a tag of %d bytes: stopped at %d", size, at)
		}
		if _, at := Varint(b, 0); at != end {
			t.Errorf("a number of %d bytes: stopped at %d", size, at)
		}
		if at := SkipVarint(b, 0); at != end {
			t.Errorf("a number of %d bytes: skipped to %d", size, at)
		}
	}
}
