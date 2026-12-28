//! HPACK (RFC 7541) header compression, reduced to the headers a gRPC server looks at.
//!
//! A table entry stores what a header means, worked out once when it arrives, and not its text.
//! A header that repeats for every call then costs one table lookup.

use std::collections::VecDeque;

const MAX_TABLE: usize = 4096;
/// The largest list of headers accepted, counted as HTTP/2 does.
pub const MAX_HEADER_LIST: usize = 16 << 10;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    /// The client's compression state is lost, which ends the connection.
    Compression,
    /// The headers take too much memory.
    TooLarge,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Name {
    Method,
    Path,
    Scheme,
    Authority,
    ContentType,
    ContentLength,
    Te,
    GrpcEncoding,
    GrpcTimeout,
    Other,
    /// Not allowed in an HTTP/2 request.
    Forbidden,
}

/// What a header means.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
enum Field {
    Method { post: bool },
    Path { method: Option<u8> },
    Scheme,
    Authority,
    ContentType { grpc: bool },
    ContentLength(u64),
    Compressed,
    BadTimeout,
    Other,
    Forbidden,
}

#[derive(Clone, Copy)]
struct Entry {
    name: Name,
    name_size: usize,
    field: Field,
    size: usize,
}

/// The headers of one call.
#[derive(Clone, Copy, Debug, Default, PartialEq, Eq)]
pub struct Head {
    pub post: bool,
    /// The index of the method, if it is a known one.
    pub method: Option<u8>,
    pub grpc: bool,
    pub compressed: bool,
    pub bad_timeout: bool,
    pub content_length: Option<u64>,
    /// Breaks HTTP/2's rules for requests.
    pub malformed: bool,
}

/// The paths of the methods, as they are and Huffman-coded.
pub struct Paths(Vec<(&'static [u8], Vec<u8>)>);

impl Paths {
    pub fn new(paths: &[&'static str]) -> Self {
        Self(
            paths
                .iter()
                .map(|path| (path.as_bytes(), huffman_encode(path.as_bytes())))
                .collect(),
        )
    }

    fn find(&self, path: &[u8]) -> Option<u8> {
        self.0.iter().position(|p| p.0 == path).map(|i| i as u8)
    }

    /// Finds a path that is still Huffman-coded, and its length when decoded.
    fn find_coded(&self, path: &[u8]) -> Option<(u8, usize)> {
        let i = self.0.iter().position(|p| p.1 == path)?;
        Some((i as u8, self.0[i].0.len()))
    }
}

fn name(name: &[u8]) -> Name {
    match name {
        b":method" => Name::Method,
        b":path" => Name::Path,
        b":scheme" => Name::Scheme,
        b":authority" => Name::Authority,
        b"content-type" => Name::ContentType,
        b"content-length" => Name::ContentLength,
        b"te" => Name::Te,
        b"grpc-encoding" => Name::GrpcEncoding,
        b"grpc-timeout" => Name::GrpcTimeout,
        b"connection" | b"keep-alive" | b"proxy-connection" | b"transfer-encoding" | b"upgrade"
        | b"" => Name::Forbidden,
        _ if name
            .iter()
            .all(|&b| b.is_ascii_graphic() && !b.is_ascii_uppercase() && b != b':') =>
        {
            Name::Other
        }
        _ => Name::Forbidden,
    }
}

fn field(name: Name, value: &[u8], paths: &Paths) -> Field {
    if value.iter().any(|&b| (b < b' ' && b != b'\t') || b == 0x7f) {
        return Field::Forbidden;
    }
    match name {
        Name::Method => Field::Method {
            post: value == b"POST",
        },
        Name::Path if value.is_empty() => Field::Forbidden,
        Name::Path => Field::Path {
            method: paths.find(value),
        },
        Name::Scheme => Field::Scheme,
        Name::Authority => Field::Authority,
        Name::ContentType => Field::ContentType {
            grpc: matches!(
                value.strip_prefix(b"application/grpc"),
                Some([] | [b';', ..] | b"+proto" | [b'+', b'p', b'r', b'o', b't', b'o', b';', ..])
            ),
        },
        Name::ContentLength => {
            let digits = value.len() <= 18 && value.iter().all(u8::is_ascii_digit);
            match std::str::from_utf8(value).map(str::parse) {
                Ok(Ok(size)) if digits => Field::ContentLength(size),
                _ => Field::Forbidden,
            }
        }
        Name::Te if value == b"trailers" => Field::Other,
        Name::Te => Field::Forbidden,
        Name::GrpcEncoding if value == b"identity" => Field::Other,
        Name::GrpcEncoding => Field::Compressed,
        Name::GrpcTimeout => match value {
            [digits @ .., b'H' | b'M' | b'S' | b'm' | b'u' | b'n']
                if (1..=8).contains(&digits.len()) && digits.iter().all(u8::is_ascii_digit) =>
            {
                Field::Other
            }
            _ => Field::BadTimeout,
        },
        Name::Other => Field::Other,
        Name::Forbidden => Field::Forbidden,
    }
}

pub struct Decoder {
    fixed: Vec<Entry>,
    /// Newest first.
    entries: VecDeque<Entry>,
    size: usize,
    max_size: usize,
    scratch: Vec<u8>,
}

enum Text<'a> {
    Plain(&'a [u8]),
    Huffman(&'a [u8]),
}

impl Decoder {
    pub fn new(paths: &Paths) -> Self {
        Self {
            fixed: STATIC.iter().map(|&(n, v)| entry(n, v, paths)).collect(),
            entries: VecDeque::new(),
            size: 0,
            max_size: MAX_TABLE,
            scratch: Vec::new(),
        }
    }

    fn get(&self, index: usize) -> Result<Entry, Error> {
        match index.checked_sub(1) {
            Some(i) if i < STATIC.len() => Ok(self.fixed[i]),
            Some(i) => self
                .entries
                .get(i - STATIC.len())
                .copied()
                .ok_or(Error::Compression),
            None => Err(Error::Compression),
        }
    }

    fn shrink_to(&mut self, limit: usize) {
        while self.size > limit {
            self.size -= self.entries.pop_back().map_or(self.size, |e| e.size);
        }
    }

    /// Reads all headers of a request.
    pub fn decode(&mut self, mut block: &[u8], paths: &Paths) -> Result<Head, Error> {
        let mut head = Head::default();
        let (mut method, mut path, mut scheme, mut authority) = (0, 0, 0, 0);
        let mut regular = false;
        let mut first = true;
        let mut total = 0;
        while let Some(&byte) = block.first() {
            let entry = if byte & 0x80 != 0 {
                self.get(integer(&mut block, 7)?)?
            } else if byte & 0xe0 == 0x20 {
                let size = integer(&mut block, 5)?;
                if !first || size > MAX_TABLE {
                    return Err(Error::Compression);
                }
                self.max_size = size;
                self.shrink_to(size);
                continue;
            } else {
                let keep = byte & 0x40 != 0;
                let entry = self.literal(&mut block, if keep { 6 } else { 4 }, paths)?;
                if keep {
                    self.shrink_to(self.max_size.saturating_sub(entry.size));
                    if entry.size <= self.max_size {
                        self.size += entry.size;
                        self.entries.push_front(entry);
                    }
                }
                entry
            };
            first = false;
            total += entry.size;
            if total > MAX_HEADER_LIST {
                return Err(Error::TooLarge);
            }
            let mut pseudo = true;
            match entry.field {
                Field::Method { post } => {
                    method += 1;
                    head.post = post;
                }
                Field::Path { method } => {
                    path += 1;
                    head.method = method;
                }
                Field::Scheme => scheme += 1,
                Field::Authority => authority += 1,
                other => {
                    pseudo = false;
                    match other {
                        Field::ContentType { grpc } => head.grpc = grpc,
                        Field::ContentLength(size) => {
                            head.malformed |= head.content_length.is_some_and(|s| s != size);
                            head.content_length = Some(size);
                        }
                        Field::Compressed => head.compressed = true,
                        Field::BadTimeout => head.bad_timeout = true,
                        Field::Forbidden => head.malformed = true,
                        _ => {}
                    }
                }
            }
            head.malformed |= pseudo && regular;
            regular |= !pseudo;
        }
        head.malformed |= method != 1 || path != 1 || scheme != 1 || authority > 1;
        Ok(head)
    }

    fn literal(&mut self, block: &mut &[u8], prefix: u32, paths: &Paths) -> Result<Entry, Error> {
        let index = integer(block, prefix)?;
        let (name, name_size) = if index == 0 {
            match text(block)? {
                Text::Plain(plain) => (name(plain), plain.len()),
                Text::Huffman(coded) => {
                    huffman_decode(coded, &mut self.scratch)?;
                    (name(&self.scratch), self.scratch.len())
                }
            }
        } else {
            let entry = self.get(index)?;
            (entry.name, entry.name_size)
        };
        let (field, value_size) = match text(block)? {
            Text::Plain(plain) => (field(name, plain, paths), plain.len()),
            Text::Huffman(coded) => {
                if name == Name::Path
                    && let Some((method, size)) = paths.find_coded(coded)
                {
                    (
                        Field::Path {
                            method: Some(method),
                        },
                        size,
                    )
                } else {
                    huffman_decode(coded, &mut self.scratch)?;
                    (field(name, &self.scratch, paths), self.scratch.len())
                }
            }
        };
        Ok(Entry {
            name,
            name_size,
            field,
            size: name_size + value_size + 32,
        })
    }
}

fn entry(text: &str, value: &str, paths: &Paths) -> Entry {
    let name = name(text.as_bytes());
    Entry {
        name,
        name_size: text.len(),
        field: field(name, value.as_bytes(), paths),
        size: text.len() + value.len() + 32,
    }
}

fn integer(block: &mut &[u8], prefix: u32) -> Result<usize, Error> {
    let (&first, mut rest) = block.split_first().ok_or(Error::Compression)?;
    let mask = (1 << prefix) - 1;
    let mut value = usize::from(first) & mask;
    if value == mask {
        for shift in [0, 7, 14, 21] {
            let (&byte, after) = rest.split_first().ok_or(Error::Compression)?;
            rest = after;
            value += usize::from(byte & 0x7f) << shift;
            if byte < 0x80 {
                *block = rest;
                return Ok(value);
            }
        }
        return Err(Error::Compression);
    }
    *block = rest;
    Ok(value)
}

fn text<'a>(block: &mut &'a [u8]) -> Result<Text<'a>, Error> {
    let huffman = block.first().is_some_and(|b| b & 0x80 != 0);
    let size = integer(block, 7)?;
    let (value, rest) = block.split_at_checked(size).ok_or(Error::Compression)?;
    *block = rest;
    Ok(if huffman {
        Text::Huffman(value)
    } else {
        Text::Plain(value)
    })
}

/// Writes the few headers a gRPC server sends.
#[derive(Clone, Copy)]
pub struct Encoder {
    /// Whether the client's table holds the content type, and then status 0, which is newer.
    content_type: bool,
    status_ok: bool,
    /// The client's table is too small to use.
    literal: bool,
    /// The smallest table size the client asked for since the last headers, and the current one.
    resize: Option<(usize, usize)>,
}

/// Room for both entries: names, values and 32 bytes each.
const ENCODER_TABLE: usize = 12 + 16 + 32 + 11 + 1 + 32;
const STATUS_200: u8 = 0x88;
const CONTENT_TYPE: usize = 31;

impl Encoder {
    pub const fn new() -> Self {
        Self {
            content_type: false,
            status_ok: false,
            literal: false,
            resize: None,
        }
    }

    /// Follows a change of the table size the client allows.
    pub fn set_table_size(&mut self, size: usize) {
        let size = size.min(MAX_TABLE);
        let least = self.resize.map_or(size, |(least, _)| least.min(size));
        self.resize = Some((least, size));
    }

    fn start(&mut self, out: &mut Vec<u8>) {
        if let Some((least, _)) = self.resize.take() {
            // Staying at the smallest size is always allowed, and it is enough for two entries.
            self.literal |= least < ENCODER_TABLE;
            let size = if self.literal { 0 } else { least };
            put_integer(out, 0x20, 5, size);
            if self.literal {
                (self.content_type, self.status_ok) = (false, false);
            }
        }
    }

    pub fn response(&mut self, out: &mut Vec<u8>) {
        self.start(out);
        out.push(STATUS_200);
        if self.content_type {
            out.push(0x80 | (62 + u8::from(self.status_ok)));
        } else if self.literal {
            put_integer(out, 0, 4, CONTENT_TYPE);
            put_text(out, b"application/grpc");
        } else {
            put_integer(out, 0x40, 6, CONTENT_TYPE);
            put_text(out, b"application/grpc");
            self.content_type = true;
        }
    }

    pub fn trailers(&mut self, out: &mut Vec<u8>, code: u8, message: &str) {
        self.start(out);
        if code == 0 && self.status_ok {
            out.push(0x80 | 62);
            return;
        }
        // Status 0 must stay the newest entry, after the content type.
        let keep = code == 0 && self.content_type;
        out.push(if keep { 0x40 } else { 0 });
        self.status_ok |= keep;
        put_text(out, b"grpc-status");
        put_text(out, crate::proto::Decimal::new(code.into()).bytes());
        if !message.is_empty() {
            out.push(0);
            put_text(out, b"grpc-message");
            put_text(out, message.as_bytes());
        }
    }

    /// A reply to something that is not gRPC.
    pub fn plain_status(&mut self, out: &mut Vec<u8>, status: &[u8; 3]) {
        self.start(out);
        put_integer(out, 0, 4, 8);
        put_text(out, status);
    }
}

fn put_integer(out: &mut Vec<u8>, first: u8, prefix: u32, value: usize) {
    let mask = (1 << prefix) - 1;
    if value < mask {
        out.push(first | value as u8);
        return;
    }
    out.push(first | mask as u8);
    let mut rest = value - mask;
    while rest >= 0x80 {
        out.push(rest as u8 | 0x80);
        rest >>= 7;
    }
    out.push(rest as u8);
}

fn put_text(out: &mut Vec<u8>, text: &[u8]) {
    put_integer(out, 0, 7, text.len());
    out.extend_from_slice(text);
}

// --- Huffman coding ---

/// The length of the code of every byte, and of the end marker. The codes follow from these:
/// they count up from the shortest to the longest, in byte order within a length.
const CODE_LENGTHS: [u8; 257] = [
    13, 23, 28, 28, 28, 28, 28, 28, 28, 24, 30, 28, 28, 30, 28, 28, 28, 28, 28, 28, 28, 28, 30, 28,
    28, 28, 28, 28, 28, 28, 28, 28, 6, 10, 10, 12, 13, 6, 8, 11, 10, 10, 8, 11, 8, 6, 6, 6, 5, 5,
    5, 6, 6, 6, 6, 6, 6, 6, 7, 8, 15, 6, 12, 10, 13, 6, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7, 7,
    7, 7, 7, 7, 7, 7, 7, 7, 8, 7, 8, 13, 19, 13, 14, 6, 15, 5, 6, 5, 6, 5, 6, 6, 6, 5, 7, 7, 6, 6,
    6, 5, 6, 7, 6, 5, 5, 6, 7, 7, 7, 7, 7, 15, 11, 14, 13, 28, 20, 22, 20, 20, 22, 22, 22, 23, 22,
    23, 23, 23, 23, 23, 24, 23, 24, 24, 22, 23, 24, 23, 23, 23, 23, 21, 22, 23, 22, 23, 23, 24, 22,
    21, 20, 22, 22, 23, 23, 21, 23, 22, 22, 24, 21, 22, 23, 23, 21, 21, 22, 21, 23, 22, 23, 23, 20,
    22, 22, 22, 23, 22, 22, 23, 26, 26, 20, 19, 22, 23, 22, 25, 26, 26, 26, 27, 27, 26, 24, 25, 19,
    21, 26, 27, 27, 26, 27, 24, 21, 21, 26, 26, 28, 27, 27, 27, 20, 24, 20, 21, 22, 21, 21, 23, 22,
    22, 25, 25, 24, 24, 26, 23, 26, 27, 26, 26, 27, 27, 27, 27, 27, 28, 27, 27, 27, 27, 27, 26, 30,
];
const END: u16 = 256;

struct Huffman {
    codes: [u32; 257],
    /// Symbols in the order of their codes.
    symbols: [u16; 257],
    /// For each length: the end of its codes, as 32 bits from the left, its first code, and the
    /// position of that code's symbol.
    limits: [u64; 31],
    firsts: [u32; 31],
    offsets: [usize; 31],
}

static HUFFMAN: Huffman = {
    let mut h = Huffman {
        codes: [0; 257],
        symbols: [0; 257],
        limits: [0; 31],
        firsts: [0; 31],
        offsets: [0; 31],
    };
    let (mut code, mut at, mut length) = (0u32, 0, 1);
    while length <= 30 {
        code <<= 1;
        h.firsts[length] = code;
        h.offsets[length] = at;
        let mut symbol = 0;
        while symbol < 257 {
            if CODE_LENGTHS[symbol] as usize == length {
                h.codes[symbol] = code;
                h.symbols[at] = symbol as u16;
                code += 1;
                at += 1;
            }
            symbol += 1;
        }
        h.limits[length] = (code as u64) << (32 - length);
        length += 1;
    }
    h
};

fn huffman_encode(text: &[u8]) -> Vec<u8> {
    let mut out = Vec::new();
    let (mut bits, mut count) = (0u64, 0);
    for &byte in text {
        let length = CODE_LENGTHS[usize::from(byte)];
        bits = bits << length | u64::from(HUFFMAN.codes[usize::from(byte)]);
        count += length;
        while count >= 8 {
            count -= 8;
            out.push((bits >> count) as u8);
        }
    }
    if count > 0 {
        out.push((bits << (8 - count)) as u8 | 0xff >> count);
    }
    out
}

fn huffman_decode(mut coded: &[u8], out: &mut Vec<u8>) -> Result<(), Error> {
    out.clear();
    // `count` bits, from the left. Ones follow them, like the padding at the end of a string.
    let (mut bits, mut count) = (u64::MAX, 0);
    loop {
        while count <= 32
            && let Some((&byte, rest)) = coded.split_first()
        {
            bits = bits & !(0xff << (56 - count)) | u64::from(byte) << (56 - count);
            count += 8;
            coded = rest;
        }
        if count < 8 && bits == u64::MAX {
            return Ok(());
        }
        let next = bits >> 32;
        let length = (5..=30)
            .find(|&l| next < HUFFMAN.limits[l])
            .ok_or(Error::Compression)?;
        let index = (next >> (32 - length)) as usize - HUFFMAN.firsts[length] as usize;
        let symbol = HUFFMAN.symbols[HUFFMAN.offsets[length] + index];
        if symbol == END || length > count {
            return Err(Error::Compression);
        }
        out.push(symbol as u8);
        bits = bits << length | ((1 << length) - 1);
        count -= length;
    }
}

const STATIC: [(&str, &str); 61] = [
    (":authority", ""),
    (":method", "GET"),
    (":method", "POST"),
    (":path", "/"),
    (":path", "/index.html"),
    (":scheme", "http"),
    (":scheme", "https"),
    (":status", "200"),
    (":status", "204"),
    (":status", "206"),
    (":status", "304"),
    (":status", "400"),
    (":status", "404"),
    (":status", "500"),
    ("accept-charset", ""),
    ("accept-encoding", "gzip, deflate"),
    ("accept-language", ""),
    ("accept-ranges", ""),
    ("accept", ""),
    ("access-control-allow-origin", ""),
    ("age", ""),
    ("allow", ""),
    ("authorization", ""),
    ("cache-control", ""),
    ("content-disposition", ""),
    ("content-encoding", ""),
    ("content-language", ""),
    ("content-length", ""),
    ("content-location", ""),
    ("content-range", ""),
    ("content-type", ""),
    ("cookie", ""),
    ("date", ""),
    ("etag", ""),
    ("expect", ""),
    ("expires", ""),
    ("from", ""),
    ("host", ""),
    ("if-match", ""),
    ("if-modified-since", ""),
    ("if-none-match", ""),
    ("if-range", ""),
    ("if-unmodified-since", ""),
    ("last-modified", ""),
    ("link", ""),
    ("location", ""),
    ("max-forwards", ""),
    ("proxy-authenticate", ""),
    ("proxy-authorization", ""),
    ("range", ""),
    ("referer", ""),
    ("refresh", ""),
    ("retry-after", ""),
    ("server", ""),
    ("set-cookie", ""),
    ("strict-transport-security", ""),
    ("transfer-encoding", ""),
    ("user-agent", ""),
    ("vary", ""),
    ("via", ""),
    ("www-authenticate", ""),
];

#[cfg(test)]
mod tests {
    use super::*;

    const PATHS: [&str; 2] = ["/shop/GetUser", "/shop/Quote"];

    fn decoded(coded: &[u8]) -> Result<Vec<u8>, Error> {
        let mut out = Vec::new();
        huffman_decode(coded, &mut out).map(|()| out)
    }

    #[test]
    fn huffman_matches_the_rfc() {
        // RFC 7541, C.4.1 and C.6.1.
        let coded = [
            0xf1, 0xe3, 0xc2, 0xe5, 0xf2, 0x3a, 0x6b, 0xa0, 0xab, 0x90, 0xf4, 0xff,
        ];
        assert_eq!(huffman_encode(b"www.example.com"), coded);
        assert_eq!(decoded(&[0x64, 0x02]), Ok(b"302".to_vec()));
        let all: Vec<u8> = (0..=255).collect();
        for text in [&all[..], b"", b"a", b"0123456789", &[255; 9]] {
            assert_eq!(decoded(&huffman_encode(text)), Ok(text.to_vec()));
        }
        // More than 7 bits of padding, padding with zeros, and the end marker.
        for bad in [&[0xff][..], &[0x00], &[0xff; 4]] {
            assert_eq!(decoded(bad), Err(Error::Compression), "{bad:?}");
        }
    }

    fn header(out: &mut Vec<u8>, first: u8, name: &str, value: &str, huffman: bool) {
        out.push(first);
        for text in [name, value] {
            if huffman {
                let coded = huffman_encode(text.as_bytes());
                put_integer(out, 0x80, 7, coded.len());
                out.extend(coded);
            } else {
                put_text(out, text.as_bytes());
            }
        }
    }

    fn request(first: u8, path: &str, huffman: bool) -> Vec<u8> {
        let mut block = vec![0x83, 0x86];
        header(&mut block, first, ":path", path, huffman);
        header(
            &mut block,
            first,
            "content-type",
            "application/grpc+proto",
            huffman,
        );
        header(&mut block, first, "te", "trailers", huffman);
        header(&mut block, first, "content-length", "12", huffman);
        block
    }

    #[test]
    fn reads_requests() {
        let paths = Paths::new(&PATHS);
        let want = Head {
            post: true,
            method: Some(1),
            grpc: true,
            content_length: Some(12),
            ..Head::default()
        };
        for huffman in [false, true] {
            let mut decoder = Decoder::new(&paths);
            for first in [0, 0x10, 0x40] {
                let block = request(first, PATHS[1], huffman);
                assert_eq!(decoder.decode(&block, &paths), Ok(want));
            }
            // All from the table now, newest first.
            let block = [0x83, 0x86, 0xc1, 0xc0, 0xbf, 0xbe];
            assert_eq!(decoder.decode(&block, &paths), Ok(want));
            assert_eq!(decoder.decode(&[0xc2], &paths), Err(Error::Compression));
            // Emptying the table forgets them.
            assert_eq!(
                decoder.decode(&[0x20, 0xbe], &paths),
                Err(Error::Compression)
            );
        }
        let unknown = Decoder::new(&paths).decode(&request(0, "/shop/None", true), &paths);
        assert_eq!(unknown.map(|h| (h.method, h.malformed)), Ok((None, false)));
    }

    #[test]
    fn evicts_the_oldest_entries() {
        let paths = Paths::new(&PATHS);
        let mut decoder = Decoder::new(&paths);
        let mut block = Vec::new();
        for i in 0..200 {
            header(&mut block, 0x40, &format!("name-{i:03}"), "value", false);
        }
        assert!(decoder.decode(&block, &paths).is_ok());
        // Each entry takes 8 + 5 + 32 bytes.
        assert_eq!(decoder.entries.len(), 4096 / 45);
        assert_eq!(decoder.size, 4096 / 45 * 45);
        let mut huge = Vec::new();
        header(&mut huge, 0x40, "a", &"b".repeat(5000), false);
        assert!(decoder.decode(&huge, &paths).is_ok());
        assert_eq!((decoder.entries.len(), decoder.size), (0, 0));
    }

    #[test]
    fn refuses_bad_requests() {
        let paths = Paths::new(&PATHS);
        for (name, value) in [
            ("Upper", "x"),
            ("connection", "close"),
            ("te", "gzip"),
            ("x", "a\nb"),
            (":status", "200"),
            (":path", "/again"),
            ("content-length", "13"),
        ] {
            let mut block = request(0, PATHS[0], false);
            header(&mut block, 0, name, value, false);
            let head = Decoder::new(&paths).decode(&block, &paths);
            assert_eq!(head.map(|h| h.malformed), Ok(true), "{name}: {value}");
        }
        let mut large = request(0, PATHS[0], false);
        header(&mut large, 0, "x", &"y".repeat(MAX_HEADER_LIST), false);
        let head = Decoder::new(&paths).decode(&large, &paths);
        assert_eq!(head, Err(Error::TooLarge));
        for cut in [
            &[0xff][..],
            &[0x40, 0x05, b'a'],
            &[0x80],
            &[0xff, 0xff, 0xff, 0xff, 0xff, 1],
        ] {
            let head = Decoder::new(&paths).decode(cut, &paths);
            assert_eq!(head, Err(Error::Compression));
        }
    }

    #[test]
    fn writes_short_replies() {
        let mut encoder = Encoder::new();
        let (mut first, mut second, mut third) = (Vec::new(), Vec::new(), Vec::new());
        encoder.response(&mut first);
        encoder.response(&mut second);
        assert_eq!(second, [0x88, 0xbe]);
        encoder.trailers(&mut third, 0, "");
        assert_eq!(third, b"\x40\x0bgrpc-status\x010");
        third.clear();
        encoder.trailers(&mut third, 0, "");
        encoder.response(&mut third);
        assert_eq!(third, [0xbe, 0x88, 0xbf]);
        third.clear();
        encoder.set_table_size(50);
        encoder.set_table_size(4096);
        encoder.response(&mut third);
        assert_eq!(third, b"\x20\x88\x0f\x10\x10application/grpc");
    }
}
