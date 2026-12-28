package shop

import (
	"grpc-stream/custom/rpc"
	"grpc-stream/custom/wire"
	"grpc-stream/internal/core"
)

const maxCategoryDepth = 8

// repricing is what copying a catalog adds up.
type repricing struct {
	changeBps int32
	count     uint32
	total     int64
	// Something in the catalog is invalid. The rest is still read, as it may be malformed.
	invalid bool
}

// reprice answers RepriceCatalog. The reply is almost the request, so this copies the request and
// replaces only what changes: the prices, and the lengths of the messages around them.
func reprice(b, out []byte) ([]byte, *rpc.Status) {
	// The change and the revision may come after the catalog, so find them first.
	var state repricing
	var revision uint64
	found := false
	at := 0
	for at < len(b) {
		var tag, value uint64
		tag, at = wire.Tag(b, at)
		switch tag {
		case wire.Uint1:
			value, at = wire.Varint(b, at)
			state.changeBps = wire.Sint32(value)
		case wire.Len2:
			found = true
			var catalog []byte
			catalog, at = wire.Bytes(b, at)
			in := 0
			for in < len(catalog) {
				tag, in = wire.Tag(catalog, in)
				if tag == wire.Uint1 {
					revision, in = wire.Varint(catalog, in)
				} else {
					in = wire.Skip(catalog, in, tag)
				}
			}
			if in != len(catalog) {
				return out, rpc.Malformed
			}
		default:
			at = wire.Skip(b, at, tag)
		}
	}
	if at != len(b) {
		return out, rpc.Malformed
	}
	state.invalid = !found || state.changeBps < -10_000 || state.changeBps > 10_000
	out = wire.AppendUint(out, wire.Uint1, revision+1)
	for at = 0; at < len(b); {
		var tag uint64
		tag, at = wire.Tag(b, at)
		if tag != wire.Len2 {
			at = wire.Skip(b, at, tag)
			continue
		}
		var catalog []byte
		catalog, at = wire.Bytes(b, at)
		for in := 0; in < len(catalog); {
			var nested []byte
			tag, in = wire.Tag(catalog, in)
			ok := true
			switch tag {
			case wire.Len2:
				nested, in = wire.Bytes(catalog, in)
				out = wire.Open(out, wire.Len2, len(nested))
				start := len(out)
				out, ok = state.category(nested, out, 1)
				out = wire.Close(out, start, len(nested))
			case wire.Len4:
				nested, in = wire.Bytes(catalog, in)
				ok = new(money).read(nested)
			default:
				in = wire.Skip(catalog, in, tag)
			}
			if !ok {
				return out, rpc.Malformed
			}
		}
	}
	if state.invalid {
		return out, invalid
	}
	out = wire.AppendUint(out, wire.Uint3, uint64(state.count))
	return appendUSD(out, wire.Len4, state.total), nil
}

// category copies a Category message. It returns false if it is malformed.
func (r *repricing) category(b, out []byte, depth int) ([]byte, bool) {
	r.invalid = r.invalid || depth > maxCategoryDepth
	if depth > wire.MaxDepth {
		return out, false
	}
	at := 0
	for at < len(b) {
		var tag uint64
		var nested []byte
		tag, at = wire.Tag(b, at)
		ok := true
		switch tag {
		case wire.Len1:
			nested, at = wire.Text(b, at)
			out = append(wire.AppendVarint(append(out, wire.Len1), uint64(len(nested))), nested...)
		case wire.Len2:
			nested, at = wire.Bytes(b, at)
			out = wire.Open(out, wire.Len2, len(nested))
			start := len(out)
			out, ok = r.product(nested, out)
			out = wire.Close(out, start, len(nested))
		case wire.Len3:
			nested, at = wire.Bytes(b, at)
			out = wire.Open(out, wire.Len3, len(nested))
			start := len(out)
			out, ok = r.category(nested, out, depth+1)
			out = wire.Close(out, start, len(nested))
		default:
			at = wire.Skip(b, at, tag)
		}
		if !ok {
			return out, false
		}
	}
	return out, at == len(b)
}

func (r *repricing) product(b, out []byte) ([]byte, bool) {
	var price money
	// The fields before the price end at before, and those after it start at after.
	before, after, prices := 0, 0, 0
	at := 0
	for at < len(b) {
		var tag uint64
		var nested []byte
		field := at
		tag, at = wire.Tag(b, at)
		ok := true
		switch tag {
		case wire.Len1, wire.Len2:
			_, at = wire.Text(b, at)
		case wire.Len3:
			nested, at = wire.Bytes(b, at)
			ok = price.read(nested)
			before, after = field, at
			prices++
		case wire.Len4:
			nested, at = wire.Bytes(b, at)
			ok = checkDimensions(nested)
		case wire.Len5:
			nested, at = wire.Bytes(b, at)
			ok = checkAttribute(nested)
		default:
			at = wire.Skip(b, at, tag)
		}
		if !ok {
			return out, false
		}
	}
	if at != len(b) {
		return out, false
	}
	cents, err := core.Reprice(price.price(), r.changeBps)
	if err != nil {
		r.invalid = true
		return out, true
	}
	r.count++
	r.total += cents
	if prices > 1 {
		return appendUSD(appendWithoutPrices(out, b), wire.Len3, cents), true
	}
	out = append(out, b[:before]...)
	out = appendUSD(out, wire.Len3, cents)
	return append(out, b[after:]...), true
}

// appendWithoutPrices copies a product whose price came in parts, which is rare.
func appendWithoutPrices(out, b []byte) []byte {
	for at := 0; at < len(b); {
		field := at
		var tag uint64
		tag, at = wire.Tag(b, at)
		at = wire.Skip(b, at, tag)
		if tag != wire.Len3 {
			out = append(out, b[field:at]...)
		}
	}
	return out
}

func checkDimensions(b []byte) bool {
	at := 0
	for at < len(b) {
		var tag uint64
		tag, at = wire.Tag(b, at)
		switch tag {
		case wire.Uint1, wire.Uint2, wire.Uint3:
			at = wire.SkipVarint(b, at)
		case wire.Fixed4:
			_, at = wire.Fixed64(b, at)
		default:
			at = wire.Skip(b, at, tag)
		}
	}
	return at == len(b)
}

func checkAttribute(b []byte) bool {
	at := 0
	for at < len(b) {
		var tag uint64
		tag, at = wire.Tag(b, at)
		switch tag {
		case wire.Len1, wire.Len2:
			_, at = wire.Text(b, at)
		default:
			at = wire.Skip(b, at, tag)
		}
	}
	return at == len(b)
}
