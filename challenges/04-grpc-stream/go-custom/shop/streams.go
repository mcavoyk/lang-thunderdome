package shop

import (
	"encoding/binary"
	"math"
	"slices"

	"grpc-stream/custom/rpc"
	"grpc-stream/custom/wire"
	"grpc-stream/internal/core"
)

var oneMessage = &rpc.Status{Code: 13, Message: "expected exactly one message"}

// watch is a WatchPrices call.
type watch struct {
	service     *Service
	asked       bool
	price       int64
	seed        uint64
	next, count uint32
}

func (w *watch) Release() { w.service.watches = append(w.service.watches, w) }

func (w *watch) Take(b, replies []byte) (int, []byte, *rpc.Status) {
	used := 0
	for {
		start, end, status := rpc.NextMessage(b, used)
		if end == 0 {
			return used, replies, status
		}
		used = end
		if status = w.ask(b[start:end]); status != nil {
			return used, replies, status
		}
	}
}

func (w *watch) ask(b []byte) *rpc.Status {
	if w.asked {
		return oneMessage
	}
	w.asked = true
	var sku []byte
	at := 0
	for at < len(b) {
		var tag, value uint64
		tag, at = wire.Tag(b, at)
		switch tag {
		case wire.Len1:
			sku, at = wire.Text(b, at)
		case wire.Uint2:
			value, at = wire.Varint(b, at)
			w.price = int64(value)
		case wire.Uint3:
			value, at = wire.Varint(b, at)
			w.count = uint32(value)
		case wire.Uint4:
			w.seed, at = wire.Varint(b, at)
		default:
			at = wire.Skip(b, at, tag)
		}
	}
	if at != len(b) {
		return rpc.Malformed
	}
	if len(sku) == 0 || w.price < 1 || w.price > core.MaxCents || w.count < 1 || w.count > 100_000 {
		return invalid
	}
	return nil
}

func (w *watch) Finish(out []byte) ([]byte, bool, *rpc.Status) {
	if !w.asked {
		return out, false, oneMessage
	}
	for range min(256, w.count-w.next) {
		price := core.NextPrice(w.price, w.seed, uint64(w.next))
		change := int32(price - w.price)
		out = rpc.OpenReply(out)
		start := len(out)
		out = wire.AppendUint(out, wire.Uint1, uint64(w.next))
		out = appendUSD(out, wire.Len2, price)
		out = wire.AppendUint(out, wire.Uint3, uint64(uint32(change<<1^change>>31)))
		rpc.CloseReply(out, start)
		w.price = price
		w.next++
	}
	return out, w.next == w.count, nil
}

// summary is a RecordEvents call.
type summary struct {
	service      *Service
	count        uint32
	payloadBytes uint64
	checksum     uint64
	valueSum     float64
	kinds        [3]uint32
}

func (s *summary) Release() { s.service.summaries = append(s.service.summaries, s) }

func (s *summary) Take(b, replies []byte) (int, []byte, *rpc.Status) {
	used := 0
	for {
		start, end, status := rpc.NextMessage(b, used)
		if end == 0 {
			return used, replies, status
		}
		used = end
		if status = s.add(b[start:end]); status != nil {
			return used, replies, status
		}
	}
}

func (s *summary) add(b []byte) *rpc.Status {
	var sequence, kind uint32
	var bits uint64
	var payload []byte
	at := 0
	for at < len(b) {
		var tag, value uint64
		tag, at = wire.Tag(b, at)
		switch tag {
		case wire.Uint1:
			value, at = wire.Varint(b, at)
			sequence = uint32(value)
		case wire.Uint2:
			value, at = wire.Varint(b, at)
			kind = uint32(value)
		case wire.Len3:
			payload, at = wire.Bytes(b, at)
		case wire.Fixed4:
			bits, at = wire.Fixed64(b, at)
		default:
			at = wire.Skip(b, at, tag)
		}
	}
	if at != len(b) {
		return rpc.Malformed
	}
	if kind < 1 || kind > 3 || sequence != s.count {
		return invalid
	}
	s.kinds[kind-1]++
	s.count++
	s.payloadBytes += uint64(len(payload))
	s.checksum = core.FNV(s.checksum, payload)
	s.valueSum += math.Float64frombits(bits)
	return nil
}

func (s *summary) Finish(out []byte) ([]byte, bool, *rpc.Status) {
	out = rpc.OpenReply(out)
	start := len(out)
	out = wire.AppendUint(out, wire.Uint1, uint64(s.count))
	out = wire.AppendUint(out, wire.Uint2, s.payloadBytes)
	out = wire.AppendFixed64(out, wire.Fixed3, s.checksum)
	out = wire.AppendFixed64(out, wire.Fixed4, math.Float64bits(s.valueSum))
	out = wire.Open(out, wire.Len5, 0)
	kinds := len(out)
	for _, kind := range s.kinds {
		out = wire.AppendVarint(out, uint64(kind))
	}
	out = wire.Close(out, kinds, 0)
	rpc.CloseReply(out, start)
	return out, true, nil
}

// stockSync is a SyncStock call.
type stockSync struct {
	service *Service
	stock   core.Stock
}

func (s *stockSync) Release() { s.service.syncs = append(s.service.syncs, s) }

func (s *stockSync) Finish(replies []byte) ([]byte, bool, *rpc.Status) { return replies, true, nil }

func (s *stockSync) Take(b, out []byte) (int, []byte, *rpc.Status) {
	used := 0
	for len(out) < rpc.Enough {
		start, end, status := rpc.NextMessage(b, used)
		if end == 0 {
			return used, out, status
		}
		used = end
		message := b[start:end]
		var sequence, warehouse uint32
		var delta int32
		var sku []byte
		at := 0
		for at < len(message) {
			var tag, value uint64
			tag, at = wire.Tag(message, at)
			switch tag {
			case wire.Uint1:
				value, at = wire.Varint(message, at)
				sequence = uint32(value)
			case wire.Len2:
				sku, at = wire.Text(message, at)
			case wire.Uint3:
				value, at = wire.Varint(message, at)
				warehouse = uint32(value)
			case wire.Uint4:
				value, at = wire.Varint(message, at)
				delta = wire.Sint32(value)
			default:
				at = wire.Skip(message, at, tag)
			}
		}
		if at != len(message) {
			return used, out, rpc.Malformed
		}
		if len(sku) == 0 {
			return used, out, invalid
		}
		level, err := s.stock.Apply(sequence, warehouse, delta)
		if err != nil {
			return used, out, statusOf(err)
		}
		out = appendLevel(out, sequence, sku, &level)
	}
	return used, out, nil
}

// appendLevel adds a reply to SyncStock. It makes room for everything but the sku once, which is
// faster than checking the room for each field.
func appendLevel(out []byte, sequence uint32, sku []byte, level *core.Level) []byte {
	const most = 5 + 1 + 5 + 1 + 5 + 1 + 10 + 2 + 9
	n := len(out)
	out = slices.Grow(out, most+len(sku))
	b := out[n : n+most+len(sku)]
	at := 5
	if sequence != 0 {
		b[at] = wire.Uint1
		at = putVarint(b, at+1, uint64(sequence))
	}
	b[at] = wire.Len2
	at = putVarint(b, at+1, uint64(len(sku)))
	at += copy(b[at:], sku)
	if level.OnHand != 0 {
		b[at] = wire.Uint3
		at = putVarint(b, at+1, uint64(level.OnHand))
	}
	if level.Low {
		b[at], b[at+1] = wire.Uint4, 1
		at += 2
	}
	if level.Checksum != 0 {
		b[at] = wire.Fixed5
		binary.LittleEndian.PutUint64(b[at+1:], level.Checksum)
		at += 9
	}
	b[0] = 0
	binary.BigEndian.PutUint32(b[1:], uint32(at-5))
	return out[:n+at]
}

func putVarint(b []byte, at int, value uint64) int {
	for value >= 0x80 {
		b[at] = byte(value) | 0x80
		value >>= 7
		at++
	}
	b[at] = byte(value)
	return at + 1
}
