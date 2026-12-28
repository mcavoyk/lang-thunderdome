// Package shop is the Shop service. Each call reads its request field by field and writes its reply
// directly, without building either in memory.
//
// A message can break the protobuf rules and the rules of the call at once. The first matters more,
// so handlers read the whole message before they check what it says.
package shop

import (
	"encoding/binary"
	"errors"
	"math"
	"slices"
	"strconv"

	"grpc-stream/custom/rpc"
	"grpc-stream/custom/wire"
	"grpc-stream/internal/core"
)

var (
	first      = [8]string{"Ada", "Bo", "Chidi", "Dana", "Elif", "Femi", "Grace", "Hiro"}
	firstLower = [8]string{"ada", "bo", "chidi", "dana", "elif", "femi", "grace", "hiro"}
	last       = [8]string{"Ito", "Jones", "Khan", "Lopez", "Moreau", "Novak", "Okafor", "Park"}
	lastLower  = [8]string{"ito", "jones", "khan", "lopez", "moreau", "novak", "okafor", "park"}
	city       = [8]string{"Austin", "Boston", "Chicago", "Denver", "Fresno", "New York", "Portland", "Seattle"}
	region     = [8]string{"TX", "MA", "IL", "CO", "CA", "NY", "OR", "WA"}
	adjective  = [8]string{"Bright", "Compact", "Durable", "Folding", "Heavy", "Light", "Quiet", "Smart"}
	noun       = [8]string{"Backpack", "Camera", "Desk", "Fan", "Kettle", "Lamp", "Mixer", "Speaker"}
	color      = [8]string{"amber", "black", "blue", "green", "grey", "red", "teal", "white"}
)

var (
	invalid      = &rpc.Status{Code: 3, Message: "invalid argument"}
	notFound     = &rpc.Status{Code: 5, Message: "not found"}
	precondition = &rpc.Status{Code: 9, Message: "failed precondition"}
)

func statusOf(err error) *rpc.Status {
	switch {
	case err == nil:
		return nil
	case errors.Is(err, core.ErrNotFound):
		return notFound
	case errors.Is(err, core.ErrPrecondition):
		return precondition
	}
	return invalid
}

// Methods lists the calls, each at the index that Service knows it by.
var Methods = []string{
	getUser:        "/arena.shop.v1.Shop/GetUser",
	searchProducts: "/arena.shop.v1.Shop/SearchProducts",
	quoteCart:      "/arena.shop.v1.Shop/QuoteCart",
	placeOrder:     "/arena.shop.v1.Shop/PlaceOrder",
	repriceCatalog: "/arena.shop.v1.Shop/RepriceCatalog",
	watchPrices:    "/arena.shop.v1.Shop/WatchPrices",
	recordEvents:   "/arena.shop.v1.Shop/RecordEvents",
	syncStock:      "/arena.shop.v1.Shop/SyncStock",
}

const (
	getUser = iota
	searchProducts
	quoteCart
	placeOrder
	repriceCatalog
	watchPrices
	recordEvents
	syncStock
)

// Service answers the calls of one event loop. It keeps the state of finished streams to use again.
type Service struct {
	watches   []*watch
	summaries []*summary
	syncs     []*stockSync
}

func New() rpc.Service { return new(Service) }

func pop[T any](old *[]*T) *T {
	n := len(*old)
	if n == 0 {
		return new(T)
	}
	x := (*old)[n-1]
	*old = (*old)[:n-1]
	return x
}

func (s *Service) Open(method int) rpc.Stream {
	switch method {
	case watchPrices:
		w := pop(&s.watches)
		*w = watch{service: s}
		return w
	case recordEvents:
		e := pop(&s.summaries)
		*e = summary{service: s, checksum: core.FNV0}
		return e
	case syncStock:
		t := pop(&s.syncs)
		*t = stockSync{service: s}
		return t
	}
	return nil
}

func (s *Service) Unary(method int, request, reply []byte) ([]byte, *rpc.Status) {
	switch method {
	case getUser:
		return replyUser(request, reply)
	case searchProducts:
		return replyProducts(request, reply)
	case quoteCart:
		return replyQuote(request, reply)
	case placeOrder:
		return replyOrder(request, reply)
	}
	return reprice(request, reply)
}

// money is a Money message. Several of them for one field count as one, whose fields are the last
// ones that were set.
type money struct {
	cents    int64
	usd, set bool
}

func (m *money) read(b []byte) bool {
	cents, usd := m.cents, m.usd
	at := 0
	for at < len(b) {
		var tag, value uint64
		tag, at = wire.Tag(b, at)
		switch tag {
		case wire.Uint1:
			value, at = wire.Varint(b, at)
			cents = int64(value)
		case wire.Len2:
			var text []byte
			text, at = wire.Text(b, at)
			usd = string(text) == "USD"
		default:
			at = wire.Skip(b, at, tag)
		}
	}
	*m = money{cents, usd, true}
	return at == len(b)
}

// price is the amount, or one that is not valid if it is missing or not in USD.
func (m *money) price() int64 {
	if !m.usd {
		return -1
	}
	return m.cents
}

// appendUSD adds a Money field. Its parts have fixed places in an array, which is faster than adding
// them one by one. cents is never negative, and below 2^56.
func appendUSD(out []byte, tag byte, cents int64) []byte {
	n := len(out)
	out = slices.Grow(out, 16)
	b := (*[16]byte)(out[n : n+16])
	b[0] = tag
	at := 2
	if cents != 0 {
		b[2] = wire.Uint1
		at = 3
		rest := uint64(cents)
		for rest >= 0x80 && at < 10 {
			b[at] = byte(rest) | 0x80
			rest >>= 7
			at++
		}
		b[at&15] = byte(rest)
		at++
	}
	copy(b[at:], "\x12\x03USD")
	at += 5
	b[1] = byte(at - 2)
	return out[:n+at]
}

func replyUser(b, out []byte) ([]byte, *rpc.Status) {
	var id, address uint64
	at := 0
	for at < len(b) {
		var tag uint64
		tag, at = wire.Tag(b, at)
		switch tag {
		case wire.Uint1:
			id, at = wire.Varint(b, at)
		case wire.Uint2:
			address, at = wire.Varint(b, at)
		default:
			at = wire.Skip(b, at, tag)
		}
	}
	if at != len(b) {
		return out, rpc.Malformed
	}
	if err := core.CheckUser(id); err != nil {
		return out, statusOf(err)
	}
	h := core.Mix(id)
	f, l := h%8, (h>>8)%8
	out = wire.AppendUint(out, wire.Uint1, id)
	out = append(out, wire.Len2, byte(len(first[f])+1+len(last[l])))
	out = append(out, first[f]...)
	out = append(out, ' ')
	out = append(out, last[l]...)
	// All of these lengths are far below 128.
	out = append(out, wire.Len3, 0)
	start := len(out)
	out = append(out, firstLower[f]...)
	out = append(out, '.')
	out = append(out, lastLower[l]...)
	out = append(out, '.')
	out = strconv.AppendUint(out, id, 10)
	out = append(out, "@example.com"...)
	out[start-1] = byte(len(out) - start)
	out = append(out, wire.Uint4, byte(1+(h>>16)%3))
	out = append(out, "\x2a\x05buyer"...)
	if h>>24&1 == 1 {
		out = append(out, "\x2a\x08reviewer"...)
	}
	if h>>25&1 == 1 {
		out = append(out, "\x2a\x06seller"...)
	}
	out = wire.AppendUint(out, wire.Uint6, 1_600_000_000_000+h%100_000_000_000)
	if address != 0 {
		out = append(out, wire.Len7, 0)
		start := len(out)
		out = append(out, wire.Len1, 0)
		out = strconv.AppendUint(out, 1+(h>>32)%999, 10)
		out = append(out, " Main St"...)
		out[start+1] = byte(len(out) - start - 2)
		out = wire.AppendText(out, wire.Len2, city[(h>>40)%8])
		out = wire.AppendText(out, wire.Len3, region[(h>>40)%8])
		out = append(out, wire.Len4, 5)
		for code, unit := (h>>44)%100_000, uint64(10_000); unit > 0; unit /= 10 {
			out = append(out, '0'+byte(code/unit%10))
		}
		out = append(out, "\x2a\x02US"...)
		out[start-1] = byte(len(out) - start)
	}
	return out, nil
}

func appendAttribute[T string | []byte](out []byte, key string, value T) []byte {
	out = wire.Open(out, wire.Len5, 0)
	start := len(out)
	out = wire.AppendText(out, wire.Len1, key)
	out = wire.AppendText(out, wire.Len2, value)
	return wire.Close(out, start, 0)
}

func appendProduct(out []byte, p uint64, cents int64, category []byte) []byte {
	out = append(out, "\x0a\x0cSKU-"...)
	for shift := 28; shift >= 0; shift -= 4 {
		out = append(out, "0123456789ABCDEF"[p>>shift&15])
	}
	a, n := adjective[(p>>32)%8], noun[(p>>40)%8]
	out = append(out, wire.Len2, byte(len(a)+1+len(n)))
	out = append(out, a...)
	out = append(out, ' ')
	out = append(out, n...)
	out = appendUSD(out, wire.Len3, cents)
	out = append(out, wire.Len4, 0)
	start := len(out)
	out = wire.AppendUint(out, wire.Uint1, 10+(p>>4)%990)
	out = wire.AppendUint(out, wire.Uint2, 10+(p>>14)%990)
	out = wire.AppendUint(out, wire.Uint3, 10+(p>>24)%990)
	out = wire.AppendFixed64(out, wire.Fixed4, math.Float64bits(float64((p>>34)%10_000)/8))
	out[start-1] = byte(len(out) - start)
	out = appendAttribute(out, "color", color[(p>>48)%8])
	if len(category) > 0 {
		out = appendAttribute(out, "category", category)
	}
	return out
}

func replyProducts(b, out []byte) ([]byte, *rpc.Status) {
	var query, category []byte
	var page, pageSize uint32
	maxCents := int64(math.MaxInt64)
	at := 0
	for at < len(b) {
		var tag, value uint64
		tag, at = wire.Tag(b, at)
		switch tag {
		case wire.Len1:
			query, at = wire.Text(b, at)
		case wire.Uint2:
			value, at = wire.Varint(b, at)
			page = uint32(value)
		case wire.Uint3:
			value, at = wire.Varint(b, at)
			pageSize = uint32(value)
		case wire.Len4:
			category, at = wire.Text(b, at)
		case wire.Uint5:
			value, at = wire.Varint(b, at)
			maxCents = int64(value)
		default:
			at = wire.Skip(b, at, tag)
		}
	}
	if at != len(b) {
		return out, rpc.Malformed
	}
	if len(query) < 1 || len(query) > 100 || pageSize < 1 || pageSize > 100 {
		return out, invalid
	}
	q := core.FNV(core.FNV0, query)
	total := 20 + q%180
	from := uint64(page) * uint64(pageSize)
	end := from + uint64(pageSize)
	for i := from; i < min(end, total); i++ {
		p := core.Mix(q + i)
		if cents := int64(100 + (p>>8)%100_000); cents <= maxCents {
			out = wire.Open(out, wire.Len1, 0)
			start := len(out)
			out = appendProduct(out, p, cents, category)
			out = wire.Close(out, start, 0)
		}
	}
	out = wire.AppendUint(out, wire.Uint2, total)
	if end < total {
		out = wire.AppendUint(out, wire.Uint3, uint64(page)+1)
	}
	return out, nil
}

const (
	noDiscount = iota
	percentOff
	amountOff
)

type discount struct {
	kind    uint8
	percent uint32
	amount  money
}

// prices is the parts of a cart that prices depend on.
type prices struct {
	cart  core.Cart
	lines int
	// Discounts apply to the sum of all lines, so they wait until the end.
	discounts     [10]discount
	discountCount int
	region        []byte
	// Some line is invalid.
	invalid bool
}

func (p *prices) read(b []byte) bool {
	at := 0
	for at < len(b) {
		var tag uint64
		var nested []byte
		tag, at = wire.Tag(b, at)
		ok := true
		switch tag {
		case wire.Len1:
			nested, at = wire.Bytes(b, at)
			ok = p.readLine(nested)
		case wire.Len2:
			nested, at = wire.Bytes(b, at)
			ok = p.readDiscount(nested)
		case wire.Len3:
			nested, at = wire.Bytes(b, at)
			ok = p.readAddress(nested)
		default:
			at = wire.Skip(b, at, tag)
		}
		if !ok {
			return false
		}
	}
	return at == len(b)
}

func (p *prices) readAddress(b []byte) bool {
	at := 0
	for at < len(b) {
		var tag uint64
		tag, at = wire.Tag(b, at)
		switch tag {
		case wire.Len3:
			p.region, at = wire.Text(b, at)
		case wire.Len1, wire.Len2, wire.Len4, wire.Len5:
			_, at = wire.Text(b, at)
		default:
			at = wire.Skip(b, at, tag)
		}
	}
	return at == len(b)
}

func (p *prices) readLine(b []byte) bool {
	var quantity uint32
	var unit money
	at := 0
	for at < len(b) {
		var tag uint64
		tag, at = wire.Tag(b, at)
		switch tag {
		case wire.Len1:
			_, at = wire.Text(b, at)
		case wire.Uint2:
			var value uint64
			value, at = wire.Varint(b, at)
			quantity = uint32(value)
		case wire.Len3:
			var nested []byte
			nested, at = wire.Bytes(b, at)
			if !unit.read(nested) {
				return false
			}
		default:
			at = wire.Skip(b, at, tag)
		}
	}
	p.lines++
	// Stopping at the limit also keeps the sum from overflowing.
	p.invalid = p.invalid || p.lines > 1000 || p.cart.AddLine(quantity, unit.price()) != nil
	return at == len(b)
}

func (p *prices) readDiscount(b []byte) bool {
	var d discount
	at := 0
	for at < len(b) {
		var tag uint64
		tag, at = wire.Tag(b, at)
		switch tag {
		case wire.Uint1:
			var value uint64
			value, at = wire.Varint(b, at)
			d = discount{kind: percentOff, percent: uint32(value)}
		case wire.Len2:
			var nested []byte
			nested, at = wire.Bytes(b, at)
			d.kind = amountOff
			if !d.amount.read(nested) {
				return false
			}
		default:
			at = wire.Skip(b, at, tag)
		}
	}
	if p.discountCount < len(p.discounts) {
		p.discounts[p.discountCount] = d
	}
	p.discountCount++
	return at == len(b)
}

func (p *prices) totals() (core.Totals, bool) {
	if p.invalid || p.lines == 0 || p.discountCount > len(p.discounts) {
		return core.Totals{}, false
	}
	for i := range p.discounts[:p.discountCount] {
		err := core.ErrInvalid
		switch d := &p.discounts[i]; d.kind {
		case percentOff:
			err = p.cart.PercentOff(d.percent)
		case amountOff:
			err = p.cart.AmountOff(d.amount.price())
		}
		if err != nil {
			return core.Totals{}, false
		}
	}
	// Only the listed regions matter, and they are all short.
	return p.cart.Totals(string(p.region[:min(len(p.region), 3)])), true
}

func appendQuote(out []byte, t *core.Totals) []byte {
	out = appendUSD(out, wire.Len1, t.Subtotal)
	out = appendUSD(out, wire.Len2, t.Discount)
	out = appendUSD(out, wire.Len3, t.Tax)
	return appendUSD(out, wire.Len4, t.Total)
}

func replyQuote(b, out []byte) ([]byte, *rpc.Status) {
	var p prices
	if !p.read(b) {
		return out, rpc.Malformed
	}
	totals, ok := p.totals()
	if !ok {
		return out, invalid
	}
	return appendQuote(out, &totals), nil
}

func replyOrder(b, out []byte) ([]byte, *rpc.Status) {
	var userID uint64
	var p prices
	var hasCart bool
	var payment uint64
	var method, key []byte
	at := 0
	for at < len(b) {
		var tag uint64
		var nested []byte
		tag, at = wire.Tag(b, at)
		switch tag {
		case wire.Uint1:
			userID, at = wire.Varint(b, at)
		case wire.Len2:
			nested, at = wire.Bytes(b, at)
			hasCart = true
			if !p.read(nested) {
				return out, rpc.Malformed
			}
		case wire.Len3:
			nested, at = wire.Bytes(b, at)
			in := 0
			for in < len(nested) {
				tag, in = wire.Tag(nested, in)
				switch tag {
				case wire.Len1, wire.Len2:
					payment = tag
					method, in = wire.Text(nested, in)
				default:
					in = wire.Skip(nested, in, tag)
				}
			}
			if in != len(nested) {
				return out, rpc.Malformed
			}
		case wire.Len4:
			key, at = wire.Bytes(b, at)
		default:
			at = wire.Skip(b, at, tag)
		}
	}
	if at != len(b) {
		return out, rpc.Malformed
	}
	totals, ok := p.totals()
	if !hasCart || !ok || len(key) != 16 {
		return out, invalid
	}
	label := "wallet"
	switch payment {
	case wire.Len1:
		if len(method) != 4 || slices.ContainsFunc(method, func(c byte) bool { return c < '0' || c > '9' }) {
			return out, invalid
		}
		label = "card ****"
	case wire.Len2:
		if len(method) == 0 {
			return out, invalid
		}
		method = nil
	default:
		return out, invalid
	}
	if err := core.CheckUser(userID); err != nil {
		return out, statusOf(err)
	}
	if totals.Total > core.MaxCents {
		return out, precondition
	}
	halves := binary.LittleEndian.Uint64(key) ^ binary.LittleEndian.Uint64(key[8:])
	out = wire.AppendFixed64(out, wire.Fixed1, core.Mix(userID^uint64(totals.Total)^halves))
	out = wire.AppendUint(out, wire.Uint2, userID)
	out = append(out, wire.Uint3, 1)
	out = wire.Open(out, wire.Len4, 0)
	start := len(out)
	out = appendQuote(out, &totals)
	out = wire.Close(out, start, 0)
	out = append(out, wire.Len5, byte(len(label)+len(method)))
	out = append(out, label...)
	return append(out, method...), nil
}
