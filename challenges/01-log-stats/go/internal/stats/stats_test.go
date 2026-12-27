package stats

import "testing"

func TestBuckets(t *testing.T) {
	for _, c := range []struct {
		value  uint32
		bucket int
		floor  uint64
	}{{15, 15, 15}, {16, 16, 16}, {1000, 111, 992}, {90412, 214, 90112}, {999999999, 429, 973078528}} {
		if got := bucketOf(c.value); got != c.bucket {
			t.Errorf("bucketOf(%d) = %d, want %d", c.value, got, c.bucket)
		}
		if got := bucketFloor(c.bucket); got != c.floor {
			t.Errorf("bucketFloor(%d) = %d, want %d", c.bucket, got, c.floor)
		}
	}
}
