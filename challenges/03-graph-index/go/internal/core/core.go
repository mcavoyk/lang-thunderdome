// Package core holds the arithmetic of SPEC.md sections 4, 7 and 8. It does no I/O and no allocation.
package core

import (
	"encoding/binary"
	"math/bits"
)

const (
	Partitions = 64
	MaxEdges   = 16
)

// Mix scrambles 64 bits (the output step of SplitMix64).
func Mix(x uint64) uint64 {
	x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9
	x = (x ^ (x >> 27)) * 0x94D049BB133111EB
	return x ^ (x >> 31)
}

// Rng is SplitMix64.
type Rng uint64

func (r *Rng) Next() uint64 {
	*r += 0x9E3779B97F4A7C15
	return Mix(uint64(*r))
}

// Below returns a number in [0, n). n must be below 2^32.
func (r *Rng) Below(n uint64) uint64 { return (r.Next() >> 32) * n >> 32 }

// Skewed returns a number in [0, n), low ones far more often. n must be below 2^32.
func (r *Rng) Skewed(n uint64) uint64 {
	x := r.Next() >> 32
	cubed := (x * x >> 32) * x >> 32
	return cubed * n >> 32
}

// Steer changes the stream by the weight of an edge a walk follows.
func (r *Rng) Steer(weight uint32) { *r ^= Rng(weight) }

type Kind uint8

const (
	Walk Kind = iota
	Put
	Delete
	Link
	Unlink
)

// Op is one operation. Arg is the steps of a walk, the TTL of a put or the weight of a link.
type Op struct {
	ID   uint64
	To   uint64 // Link only
	Rng  Rng    // the rest of the operation's random stream
	Arg  uint32
	Kind Kind
}

// Version identifies the operation at index in a round.
func Version(round, index uint32) uint64 { return uint64(round)<<32 | uint64(index) }

// LoadOp is the operation at index in round 0.
func LoadOp(seed, ttl uint64, index uint32) Op {
	op := Op{ID: uint64(index), Kind: Put, Rng: Rng(Mix(seed ^ Mix(uint64(index))))}
	op.Arg = uint32(1 + op.Rng.Below(ttl))
	return op
}

// RoundOp is the operation at index in any later round.
func RoundOp(seed, ids, ttl uint64, round, index uint32) Op {
	// GRAPH_EDIT_MARKER
	r := Rng(Mix(seed ^ Mix(Version(round, index))))
	var op Op
	switch kind := r.Below(100); {
	case kind < 50:
		op.Kind, op.ID = Walk, r.Skewed(ids)
		op.Arg = uint32(8 + r.Below(9))
	case kind < 70:
		op.Kind, op.ID = Put, r.Below(ids)
		op.Arg = uint32(1 + r.Below(ttl))
	case kind < 71:
		op.Kind, op.ID = Delete, r.Below(ids)
	case kind < 95:
		op.Kind, op.ID = Link, r.Skewed(ids)
		op.To = r.Below(ids)
		op.Arg = uint32(r.Below(1000))
	default:
		op.Kind, op.ID = Unlink, r.Skewed(ids)
	}
	op.Rng = r
	return op
}

// PayloadSize takes the size of a put's payload from its stream.
func PayloadSize(r *Rng) int { return int(64 + r.Below(449)) }

// FillPayload takes the payload itself, one word per 8 bytes or part of them.
func FillPayload(r *Rng, payload []byte) {
	for len(payload) >= 8 {
		binary.LittleEndian.PutUint64(payload, r.Next())
		payload = payload[8:]
	}
	if len(payload) > 0 {
		word := r.Next()
		for i := range payload {
			payload[i] = byte(word >> (8 * i))
		}
	}
}

// Fold adds a word to a digest.
func Fold(h, word uint64) uint64 { return Mix(h ^ word) }

// FoldBytes adds the length, then the bytes as little-endian words padded with zeros.
func FoldBytes(h uint64, data []byte) uint64 {
	h = Fold(h, uint64(len(data)))
	for len(data) >= 8 {
		h = Fold(h, binary.LittleEndian.Uint64(data))
		data = data[8:]
	}
	if len(data) > 0 {
		var word uint64
		for i, b := range data {
			word |= uint64(b) << (8 * i)
		}
		h = Fold(h, word)
	}
	return h
}

// Buckets is the number of latency buckets that cover every 64-bit duration.
const Buckets = 59 * 64

// Bucket is the latency bucket of a duration: exact below 128 ns, then 64 per power of two.
func Bucket(ns uint64) int {
	shift := max(0, bits.Len64(ns)-7)
	return shift*64 + int(ns>>shift)
}

// BucketStart is the shortest duration in a bucket.
func BucketStart(bucket int) uint64 {
	if bucket < 128 {
		return uint64(bucket)
	}
	shift := bucket/64 - 1
	return uint64(bucket-shift*64) << shift
}
