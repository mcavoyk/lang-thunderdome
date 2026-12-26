package mathcore

import "testing"

func TestComputeDeterministic(t *testing.T) {
	a := Compute(42, 1000)
	b := Compute(42, 1000)
	if a != b {
		t.Fatalf("non-deterministic: %d != %d", a, b)
	}
	if Compute(42, 0) != (42 ^ 0x9e3779b97f4a7c15) {
		t.Fatalf("unexpected 0-iteration result: %d", Compute(42, 0))
	}
	if a == Compute(43, 1000) {
		t.Fatalf("expected different seeds to produce different outputs")
	}
}
