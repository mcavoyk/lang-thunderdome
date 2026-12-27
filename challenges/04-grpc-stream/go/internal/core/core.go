// Package core holds the numeric rules of SPEC.md section 3. It does no I/O and no allocation.
package core

import "errors"

const (
	MaxCents = 100_000_000
	MaxUser  = 1_000_000_000

	FNV0 uint64 = 0xCBF29CE484222325
)

var (
	ErrInvalid      = errors.New("invalid argument")
	ErrNotFound     = errors.New("not found")
	ErrPrecondition = errors.New("failed precondition")
)

// Mix is the SplitMix64 step.
func Mix(x uint64) uint64 {
	x += 0x9E3779B97F4A7C15
	x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9
	x = (x ^ (x >> 27)) * 0x94D049BB133111EB
	return x ^ (x >> 31)
}

// FNV continues a 64-bit FNV-1a hash.
func FNV[T string | []byte](h uint64, data T) uint64 {
	for i := range len(data) {
		h = (h ^ uint64(data[i])) * 0x100000001B3
	}
	return h
}

func ValidCents(cents int64) bool { return 0 <= cents && cents <= MaxCents }

func CheckUser(id uint64) error {
	if id == 0 {
		return ErrInvalid
	}
	if id > MaxUser {
		return ErrNotFound
	}
	return nil
}

// Cart adds up lines, then discounts, then tax. Callers check the line and discount counts.
type Cart struct {
	subtotal, left int64
}

func (c *Cart) AddLine(quantity uint32, cents int64) error {
	if quantity < 1 || quantity > 1000 || !ValidCents(cents) {
		return ErrInvalid
	}
	c.subtotal += int64(quantity) * cents
	c.left = c.subtotal
	return nil
}

func (c *Cart) PercentOff(bps uint32) error {
	if bps > 10_000 {
		return ErrInvalid
	}
	c.left -= c.left * int64(bps) / 10_000
	return nil
}

func (c *Cart) AmountOff(cents int64) error {
	if !ValidCents(cents) {
		return ErrInvalid
	}
	c.left -= min(c.left, cents)
	return nil
}

type Totals struct {
	Subtotal, Discount, Tax, Total int64
}

func (c *Cart) Totals(region string) Totals {
	var bps int64
	switch region {
	case "CA":
		bps = 725
	case "NY":
		bps = 400
	case "TX":
		bps = 625
	}
	tax := c.left * bps / 10_000
	return Totals{Subtotal: c.subtotal, Discount: c.subtotal - c.left, Tax: tax, Total: c.left + tax}
}

func Reprice(cents int64, changeBps int32) (int64, error) {
	if !ValidCents(cents) || changeBps < -10_000 || changeBps > 10_000 {
		return 0, ErrInvalid
	}
	return cents * (10_000 + int64(changeBps)) / 10_000, nil
}

// NextPrice returns the price after tick i of a walk.
func NextPrice(price int64, seed, i uint64) int64 {
	step := int64(Mix(seed+i)%201) - 100
	return min(max(price+step, 1), MaxCents)
}

// Stock is the state of one SyncStock call.
type Stock struct {
	onHand   [16]int64
	checksum uint64
	next     uint32
}

type Level struct {
	OnHand   int64
	Low      bool
	Checksum uint64
}

func (s *Stock) Apply(sequence, warehouse uint32, delta int32) (Level, error) {
	// CORE_EDIT_MARKER
	if sequence != s.next || warehouse >= uint32(len(s.onHand)) {
		return Level{}, ErrInvalid
	}
	s.next++
	s.onHand[warehouse] += int64(delta)
	now := s.onHand[warehouse]
	if now < 0 {
		return Level{}, ErrPrecondition
	}
	s.checksum = Mix(s.checksum ^ uint64(now) ^ uint64(sequence))
	return Level{OnHand: now, Low: now < 10, Checksum: s.checksum}, nil
}
