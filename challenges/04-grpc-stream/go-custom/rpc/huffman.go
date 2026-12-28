package rpc

// codeLengths has the length of the Huffman code of every byte, and of the end marker. The codes
// follow from these: they count up from the shortest to the longest, in byte order within a length.
var codeLengths = [257]uint8{
	13, 23, 28, 28, 28, 28, 28, 28, 28, 24, 30, 28, 28, 30, 28, 28, 28, 28, 28, 28, 28, 28, 30, 28,
	28, 28, 28, 28, 28, 28, 28, 28, 6, 10, 10, 12, 13, 6, 8, 11, 10, 10, 8, 11, 8, 6, 6, 6,
	5, 5, 5, 6, 6, 6, 6, 6, 6, 6, 7, 8, 15, 6, 12, 10, 13, 6, 7, 7, 7, 7, 7, 7,
	7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 8, 7, 8, 13, 19, 13, 14, 6,
	15, 5, 6, 5, 6, 5, 6, 6, 6, 5, 7, 7, 6, 6, 6, 5, 6, 7, 6, 5, 5, 6, 7, 7,
	7, 7, 7, 15, 11, 14, 13, 28, 20, 22, 20, 20, 22, 22, 22, 23, 22, 23, 23, 23, 23, 23, 24, 23,
	24, 24, 22, 23, 24, 23, 23, 23, 23, 21, 22, 23, 22, 23, 23, 24, 22, 21, 20, 22, 22, 23, 23, 21,
	23, 22, 22, 24, 21, 22, 23, 23, 21, 21, 22, 21, 23, 22, 23, 23, 20, 22, 22, 22, 23, 22, 22, 23,
	26, 26, 20, 19, 22, 23, 22, 25, 26, 26, 26, 27, 27, 26, 24, 25, 19, 21, 26, 27, 27, 26, 27, 24,
	21, 21, 26, 26, 28, 27, 27, 27, 20, 24, 20, 21, 22, 21, 21, 23, 22, 22, 25, 25, 24, 24, 26, 23,
	26, 27, 26, 26, 27, 27, 27, 27, 27, 28, 27, 27, 27, 27, 27, 26, 30,
}

const (
	endMarker     = 256
	shortestCode  = 5
	longestCode   = 30
	paddingAtMost = 7
)

type huffmanTable struct {
	codes [257]uint32
	// Symbols in the order of their codes.
	symbols [257]uint16
	// For each length: the end of its codes, as 32 bits from the left, its first code, and the
	// position of that code's symbol.
	limits  [longestCode + 1]uint64
	firsts  [longestCode + 1]uint32
	offsets [longestCode + 1]int
}

var huffman = func() *huffmanTable {
	h := new(huffmanTable)
	code, at := uint32(0), 0
	for length := 1; length <= longestCode; length++ {
		code <<= 1
		h.firsts[length], h.offsets[length] = code, at
		for symbol, l := range codeLengths {
			if int(l) == length {
				h.codes[symbol] = code
				h.symbols[at] = uint16(symbol)
				code++
				at++
			}
		}
		h.limits[length] = uint64(code) << (32 - length)
	}
	return h
}()

func huffmanEncode(text []byte) []byte {
	var out []byte
	bits, count := uint64(0), 0
	for _, c := range text {
		length := int(codeLengths[c])
		bits = bits<<length | uint64(huffman.codes[c])
		for count += length; count >= 8; {
			count -= 8
			out = append(out, byte(bits>>count))
		}
	}
	if count > 0 {
		out = append(out, byte(bits<<(8-count))|0xff>>count)
	}
	return out
}

// huffmanDecode appends the decoded text to out. It returns false if the code is not valid.
func huffmanDecode(out, coded []byte) ([]byte, bool) {
	// count bits, from the left. Ones follow them, like the padding at the end of a string.
	bits, count := ^uint64(0), 0
	for {
		for count <= 32 && len(coded) > 0 {
			bits = bits&^(0xff<<(56-count)) | uint64(coded[0])<<(56-count)
			count += 8
			coded = coded[1:]
		}
		if count <= paddingAtMost && bits == ^uint64(0) {
			return out, true
		}
		next := bits >> 32
		length := shortestCode
		for length <= longestCode && next >= huffman.limits[length] {
			length++
		}
		if length > longestCode || length > count {
			return out, false
		}
		index := int(next>>(32-length)) - int(huffman.firsts[length])
		symbol := huffman.symbols[huffman.offsets[length]+index]
		if symbol == endMarker {
			return out, false
		}
		out = append(out, byte(symbol))
		bits = bits<<length | (1<<length - 1)
		count -= length
	}
}

var staticHeaders = [61][2]string{
	{":authority", ""},
	{":method", "GET"},
	{":method", "POST"},
	{":path", "/"},
	{":path", "/index.html"},
	{":scheme", "http"},
	{":scheme", "https"},
	{":status", "200"},
	{":status", "204"},
	{":status", "206"},
	{":status", "304"},
	{":status", "400"},
	{":status", "404"},
	{":status", "500"},
	{"accept-charset", ""},
	{"accept-encoding", "gzip, deflate"},
	{"accept-language", ""},
	{"accept-ranges", ""},
	{"accept", ""},
	{"access-control-allow-origin", ""},
	{"age", ""},
	{"allow", ""},
	{"authorization", ""},
	{"cache-control", ""},
	{"content-disposition", ""},
	{"content-encoding", ""},
	{"content-language", ""},
	{"content-length", ""},
	{"content-location", ""},
	{"content-range", ""},
	{"content-type", ""},
	{"cookie", ""},
	{"date", ""},
	{"etag", ""},
	{"expect", ""},
	{"expires", ""},
	{"from", ""},
	{"host", ""},
	{"if-match", ""},
	{"if-modified-since", ""},
	{"if-none-match", ""},
	{"if-range", ""},
	{"if-unmodified-since", ""},
	{"last-modified", ""},
	{"link", ""},
	{"location", ""},
	{"max-forwards", ""},
	{"proxy-authenticate", ""},
	{"proxy-authorization", ""},
	{"range", ""},
	{"referer", ""},
	{"refresh", ""},
	{"retry-after", ""},
	{"server", ""},
	{"set-cookie", ""},
	{"strict-transport-security", ""},
	{"transfer-encoding", ""},
	{"user-agent", ""},
	{"vary", ""},
	{"via", ""},
	{"www-authenticate", ""},
}
