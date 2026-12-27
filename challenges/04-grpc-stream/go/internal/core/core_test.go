package core

import (
	"errors"
	"testing"
)

// Published SplitMix64 output for seed 0, and FNV-1a test vectors.
func TestHashes(t *testing.T) {
	if got := Mix(0); got != 0xE220A8397B1DCDAF {
		t.Errorf("Mix(0) = %#x", got)
	}
	if got := FNV(FNV0, "foobar"); got != 0x85944171F73967E8 {
		t.Errorf("FNV(foobar) = %#x", got)
	}
}

func TestCart(t *testing.T) {
	var c Cart
	for _, err := range []error{c.AddLine(3, 1999), c.AddLine(1, 501), c.PercentOff(1000), c.AmountOff(849)} {
		if err != nil {
			t.Fatal(err)
		}
	}
	// 6498 - 649 = 5849; - 849 = 5000; 7.25% tax = 362.5, rounded down.
	if got, want := c.Totals("CA"), (Totals{6498, 1498, 362, 5362}); got != want {
		t.Errorf("got %+v, want %+v", got, want)
	}
	if err := c.AddLine(0, 1); !errors.Is(err, ErrInvalid) {
		t.Errorf("quantity 0: %v", err)
	}
}

func TestReprice(t *testing.T) {
	if got, err := Reprice(999, -250); got != 974 || err != nil {
		t.Errorf("got %d, %v", got, err)
	}
	if _, err := Reprice(1, 10_001); !errors.Is(err, ErrInvalid) {
		t.Errorf("change above 100%%: %v", err)
	}
}

func TestStock(t *testing.T) {
	var s Stock
	if level, err := s.Apply(0, 15, 9); err != nil || level.OnHand != 9 || !level.Low {
		t.Errorf("got %+v, %v", level, err)
	}
	if _, err := s.Apply(2, 0, 1); !errors.Is(err, ErrInvalid) {
		t.Errorf("skipped sequence: %v", err)
	}
	if _, err := s.Apply(1, 15, -10); !errors.Is(err, ErrPrecondition) {
		t.Errorf("negative stock: %v", err)
	}
}

func TestNoAllocation(t *testing.T) {
	allocs := testing.AllocsPerRun(100, func() {
		var s Stock
		var c Cart
		_, _ = s.Apply(0, 1, 5)
		_ = c.AddLine(2, 100)
		_ = c.Totals("NY")
		_ = FNV(FNV0, "query")
	})
	if allocs != 0 {
		t.Errorf("%v allocations", allocs)
	}
}
