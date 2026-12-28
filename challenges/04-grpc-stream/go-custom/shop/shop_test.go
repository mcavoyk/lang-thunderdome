package shop

import (
	"bytes"
	"testing"

	"grpc-stream/custom/rpc"
	"grpc-stream/custom/wire"
)

// message joins fields that are already encoded.
func message(fields ...[]byte) []byte { return bytes.Join(fields, nil) }

func number(tag byte, value uint64) []byte { return wire.AppendUint(nil, tag, value) }

func nested(tag byte, content []byte) []byte { return wire.AppendText(nil, tag, content) }

func text(tag byte, value string) []byte { return nested(tag, []byte(value)) }

func usd(cents uint64) []byte { return message(number(wire.Uint1, cents), text(wire.Len2, "USD")) }

func product(title string, cents uint64) []byte {
	return message(
		text(wire.Len1, "sku"), text(wire.Len2, title), nested(wire.Len3, usd(cents)),
		nested(wire.Len5, message(text(wire.Len1, "color"), text(wire.Len2, "blåbær"))),
	)
}

func catalogRequest(bps uint64, products ...[]byte) []byte {
	category := text(wire.Len1, "a")
	for _, p := range products {
		category = append(category, nested(wire.Len2, p)...)
	}
	return message(number(wire.Uint1, bps), nested(wire.Len2, message(number(wire.Uint1, 6), nested(wire.Len2, category))))
}

func TestRepricesProductsWhoseLengthsChange(t *testing.T) {
	// The change is +100%, so 64 cents take one more byte. That also makes the product and the
	// category long enough for another byte in their own lengths.
	for size := range 200 {
		title := string(bytes.Repeat([]byte{'t'}, size))
		got, status := reprice(catalogRequest(20_000, product(title, 64), product("b", 1)), nil)
		want := message(
			number(wire.Uint1, 7),
			nested(wire.Len2, message(
				text(wire.Len1, "a"), nested(wire.Len2, product(title, 128)), nested(wire.Len2, product("b", 2)),
			)),
			number(wire.Uint3, 2),
			nested(wire.Len4, usd(130)),
		)
		if status != nil || !bytes.Equal(got, want) {
			t.Fatalf("title of %d bytes: %v\n got %x\nwant %x", size, status, got, want)
		}
	}
}

func TestJoinsAPriceThatComesInParts(t *testing.T) {
	split := message(nested(wire.Len3, number(wire.Uint1, 50)), text(wire.Len1, "sku"), nested(wire.Len3, text(wire.Len2, "USD")))
	got, status := reprice(catalogRequest(0, split), nil)
	if want := message(text(wire.Len1, "sku"), nested(wire.Len3, usd(50))); status != nil || !bytes.Contains(got, want) {
		t.Errorf("got %x, %v", got, status)
	}
}

func TestAnswersWithoutAllocating(t *testing.T) {
	line := message(text(wire.Len1, "sku"), number(wire.Uint2, 3), nested(wire.Len3, usd(1999)))
	cart := message(nested(wire.Len1, line), nested(wire.Len2, number(wire.Uint1, 100)), nested(wire.Len3, text(wire.Len3, "NY")))
	service := New()
	reply := make([]byte, 0, 1<<20)
	unary := func(method int, request []byte) func() *rpc.Status {
		return func() *rpc.Status {
			_, status := service.Unary(method, request, reply)
			return status
		}
	}
	stream := func(method int, messages ...[]byte) func() *rpc.Status {
		var request []byte
		for _, m := range messages {
			start := len(request) + 5
			request = append(rpc.OpenReply(request), m...)
			rpc.CloseReply(request, start)
		}
		return func() *rpc.Status {
			s := service.Open(method)
			defer s.Release()
			if used, _, status := s.Take(request, reply); status != nil || used != len(request) {
				return rpc.Malformed
			}
			_, _, status := s.Finish(reply)
			return status
		}
	}
	for name, call := range map[string]func() *rpc.Status{
		"GetUser":        unary(getUser, message(number(wire.Uint1, 5), number(wire.Uint2, 1))),
		"SearchProducts": unary(searchProducts, message(text(wire.Len1, "lamp"), number(wire.Uint3, 100))),
		"QuoteCart":      unary(quoteCart, cart),
		"PlaceOrder": unary(placeOrder, message(
			number(wire.Uint1, 5), nested(wire.Len2, cart), nested(wire.Len3, text(wire.Len1, "1234")), text(wire.Len4, "0123456789abcdef"),
		)),
		"RepriceCatalog": unary(repriceCatalog, catalogRequest(500, product("a", 5), product("b", 1<<20))),
		"WatchPrices":    stream(watchPrices, message(text(wire.Len1, "sku"), number(wire.Uint2, 500), number(wire.Uint3, 50))),
		"RecordEvents":   stream(recordEvents, number(wire.Uint2, 1), message(number(wire.Uint1, 1), number(wire.Uint2, 2))),
		"SyncStock":      stream(syncStock, message(text(wire.Len2, "sku"), number(wire.Uint4, 8))),
	} {
		if status := call(); status != nil {
			t.Errorf("%s: %+v", name, status)
		}
		if allocs := testing.AllocsPerRun(100, func() { call() }); allocs != 0 {
			t.Errorf("%s: %v allocations", name, allocs)
		}
	}
}
