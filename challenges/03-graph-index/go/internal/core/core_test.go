package core

import (
	"math"
	"testing"
)

// Expected values come from generator/reference.py.

func TestRandomNumbers(t *testing.T) {
	if got := Mix(1); got != 0x5692161D100B05E5 {
		t.Errorf("Mix(1) = %#x", got)
	}
	r := Rng(42)
	for _, want := range []uint64{0xBDD732262FEB6E95, 0x28EFE333B266F103, 0x47526757130F9F52} {
		if got := r.Next(); got != want {
			t.Errorf("Next() = %#x, want %#x", got, want)
		}
	}
	below, skewed := Rng(42), Rng(42)
	for i, want := range []uint64{741, 159, 278, 344, 38} {
		if got := below.Below(1000); got != want {
			t.Errorf("Below(1000) #%d = %d, want %d", i, got, want)
		}
	}
	for i, want := range []uint64{407, 4, 21, 40, 0} {
		if got := skewed.Skewed(1000); got != want {
			t.Errorf("Skewed(1000) #%d = %d, want %d", i, got, want)
		}
	}
}

func TestOperations(t *testing.T) {
	if got, want := LoadOp(42, 320, 5), (Op{ID: 5, Kind: Put, Arg: 62, Rng: 0x3dddfb5d2da7ef6e}); got != want {
		t.Errorf("LoadOp = %+v, want %+v", got, want)
	}
	for index, want := range map[uint32]Op{
		0:  {Kind: Walk, ID: 872, Arg: 12, Rng: 0xB69AFFE222B48D52},
		5:  {Kind: Link, ID: 112, To: 1444, Arg: 524, Rng: 0x1039778FA09BFD02},
		6:  {Kind: Put, ID: 795, Arg: 304, Rng: 0xDE2AD3A3C79E77ED},
		13: {Kind: Unlink, ID: 1, Rng: 0xE6E19EDB6BCDFF6B},
		19: {Kind: Delete, ID: 623, Rng: 0x38013BCB39A87F27},
	} {
		if got := RoundOp(42, 2000, 320, 1, index); got != want {
			t.Errorf("RoundOp #%d = %+v, want %+v", index, got, want)
		}
	}
}

func TestFoldBytesPadsTheLastWord(t *testing.T) {
	if got := FoldBytes(0, []byte{1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11}); got != 0xAABFD5801BD7AF9B {
		t.Errorf("FoldBytes = %#x", got)
	}
}

func TestLatencyBuckets(t *testing.T) {
	for _, c := range []struct{ ns, start uint64 }{
		{0, 0}, {127, 127}, {128, 128}, {129, 128}, {130, 130}, {255, 254}, {256, 256}, {259, 256}, {1_000_000, 999_424},
	} {
		if got := BucketStart(Bucket(c.ns)); got != c.start {
			t.Errorf("%d ns is in the bucket from %d, want %d", c.ns, got, c.start)
		}
	}
	if got := Bucket(math.MaxUint64); got != Buckets-1 {
		t.Errorf("the longest duration is in bucket %d of %d", got, Buckets)
	}
}
