//! Checks and decodes one log line. `no_std` with no dependencies, so it cannot do I/O or allocate.
#![no_std]

/// The most a [`Key`] can hold: a 32-byte service, a 6-byte method, two tabs and a
/// 128-byte path whose 8 segments may each grow by 2 bytes (`:id`).
const KEY_SIZE: usize = 32 + 1 + 6 + 1 + 128 + 8 * 2;

const MAX_SERVICE: usize = 32;
const MAX_PATH: usize = 128;
const MAX_SEGMENTS: usize = 8;

/// `service\tmethod\troute`. Tab sorts before every byte allowed in the three parts, so
/// comparing whole keys compares service, method, then route.
pub struct Key {
    buf: [u8; KEY_SIZE],
    len: usize,
}

impl Key {
    pub const fn new() -> Self {
        Self { buf: [0; KEY_SIZE], len: 0 }
    }

    pub fn as_bytes(&self) -> &[u8] {
        &self.buf[..self.len]
    }

    fn push(&mut self, byte: u8) {
        self.buf[self.len] = byte;
        self.len += 1;
    }

    fn push_all(&mut self, bytes: &[u8]) {
        self.buf[self.len..self.len + bytes.len()].copy_from_slice(bytes);
        self.len += bytes.len();
    }
}

impl Default for Key {
    fn default() -> Self {
        Self::new()
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Level {
    Debug,
    Info,
    Warn,
    Error,
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Record {
    /// The timestamp's 17 digits, so later times are larger.
    pub time: u64,
    pub level: Level,
    pub status: u32,
    pub latency: u32,
    pub size: u32,
}

const CLASS_SERVICE: u8 = 1; // a-z 0-9 -
const CLASS_PATH: u8 = 2; // A-Z a-z 0-9 . _ -

const CLASSES: [u8; 256] = {
    let mut table = [0; 256];
    let mut i = 0;
    while i < 256 {
        table[i] = match i as u8 {
            b'0'..=b'9' | b'a'..=b'z' | b'-' => CLASS_SERVICE | CLASS_PATH,
            b'A'..=b'Z' | b'.' | b'_' => CLASS_PATH,
            _ => 0,
        };
        i += 1;
    }
    table
};

fn is(byte: u8, class: u8) -> bool {
    CLASSES[byte as usize] & class != 0
}

/// Reads one line, without its newline. Returns `None` if it is malformed; otherwise
/// `key` holds the line's group.
pub fn parse(line: &[u8], key: &mut Key) -> Option<Record> {
    // PARSER_EDIT_MARKER
    let (time, rest) = line.split_first_chunk::<25>()?;
    let time = parse_time(time)?;
    let (level, rest) = parse_level(rest)?;
    key.len = 0;
    let rest = parse_service(rest, key)?;
    let rest = parse_method(rest, key)?;
    let rest = parse_route(rest, key)?;

    let ([a @ b'1'..=b'5', b @ b'0'..=b'9', c @ b'0'..=b'9', b' '], rest) = rest.split_first_chunk::<4>()? else {
        return None;
    };
    let status = u32::from(a - b'0') * 100 + u32::from(b - b'0') * 10 + u32::from(c - b'0');

    let (latency, rest) = parse_number(rest)?;
    let (size, rest) = parse_number(rest.strip_prefix(b"us ")?)?;
    (rest == b"b").then_some(Record { time, level, status, latency, size })
}

/// Reads `YYYY-MM-DDTHH:MM:SS.mmmZ` and the space after it.
fn parse_time(b: &[u8; 25]) -> Option<u64> {
    if [b[4], b[7], b[10], b[13], b[16], b[19], b[23], b[24]] != *b"--T::.Z " {
        return None;
    }
    let year = two_digits(b[0], b[1])? * 100 + two_digits(b[2], b[3])?;
    let month = two_digits(b[5], b[6])?;
    let day = two_digits(b[8], b[9])?;
    let hour = two_digits(b[11], b[12])?;
    let minute = two_digits(b[14], b[15])?;
    let second = two_digits(b[17], b[18])?;
    let milli = two_digits(b[20], b[21])? * 10 + two_digits(b'0', b[22])?;
    if !(1..=12).contains(&month) || !(1..=31).contains(&day) || hour > 23 || minute > 59 || second > 59 {
        return None;
    }
    let date = year * 10_000 + month * 100 + day;
    let clock = (hour * 10_000 + minute * 100 + second) * 1000 + milli;
    Some(date * 1_000_000_000 + clock)
}

fn two_digits(a: u8, b: u8) -> Option<u64> {
    let (a, b) = (a.wrapping_sub(b'0'), b.wrapping_sub(b'0'));
    (a <= 9 && b <= 9).then_some(u64::from(a) * 10 + u64::from(b))
}

fn parse_level(b: &[u8]) -> Option<(Level, &[u8])> {
    match b {
        [b'I', b'N', b'F', b'O', b' ', rest @ ..] => Some((Level::Info, rest)),
        [b'W', b'A', b'R', b'N', b' ', rest @ ..] => Some((Level::Warn, rest)),
        [b'D', b'E', b'B', b'U', b'G', b' ', rest @ ..] => Some((Level::Debug, rest)),
        [b'E', b'R', b'R', b'O', b'R', b' ', rest @ ..] => Some((Level::Error, rest)),
        _ => None,
    }
}

fn parse_service<'a>(b: &'a [u8], key: &mut Key) -> Option<&'a [u8]> {
    if !b.first()?.is_ascii_lowercase() {
        return None;
    }
    for (i, &c) in b.iter().enumerate().take(MAX_SERVICE + 1) {
        if !is(c, CLASS_SERVICE) {
            key.push(b'\t');
            return (c == b' ').then(|| &b[i + 1..]);
        }
        if i < MAX_SERVICE {
            key.push(c);
        }
    }
    None
}

fn parse_method<'a>(b: &'a [u8], key: &mut Key) -> Option<&'a [u8]> {
    let (name, rest): (&[u8], _) = match b {
        [b'G', b'E', b'T', b' ', rest @ ..] => (b"GET\t", rest),
        [b'P', b'O', b'S', b'T', b' ', rest @ ..] => (b"POST\t", rest),
        [b'P', b'U', b'T', b' ', rest @ ..] => (b"PUT\t", rest),
        [b'P', b'A', b'T', b'C', b'H', b' ', rest @ ..] => (b"PATCH\t", rest),
        [b'D', b'E', b'L', b'E', b'T', b'E', b' ', rest @ ..] => (b"DELETE\t", rest),
        _ => return None,
    };
    key.push_all(name);
    Some(rest)
}

/// Checks the path and writes it to `key` with number segments as `:id`.
fn parse_route<'a>(b: &'a [u8], key: &mut Key) -> Option<&'a [u8]> {
    let path = &b[..b.len().min(MAX_PATH + 1)]; // the space after the path must be in here
    let mut i = 0;
    for _ in 0..MAX_SEGMENTS {
        if *path.get(i)? != b'/' {
            return None;
        }
        key.push(b'/');
        i += 1;
        let start = key.len;
        let mut digits = true;
        let end = loop {
            let c = *path.get(i)?;
            if !is(c, CLASS_PATH) {
                break c;
            }
            digits &= c.is_ascii_digit();
            key.push(c);
            i += 1;
        };
        if key.len == start {
            return None;
        }
        if digits {
            key.len = start;
            key.push_all(b":id");
        }
        if end == b' ' {
            return Some(&b[i + 1..]);
        }
    }
    None
}

/// Reads 1 to 9 digits with no leading zero, except `0` itself.
fn parse_number(b: &[u8]) -> Option<(u32, &[u8])> {
    let mut value = 0;
    let mut i = 0;
    while i < 9
        && let Some(c @ b'0'..=b'9') = b.get(i)
    {
        value = value * 10 + u32::from(c - b'0');
        i += 1;
    }
    // A tenth digit is left in the rest, where no unit can match it.
    if i == 0 || (b[0] == b'0' && i > 1) {
        return None;
    }
    Some((value, &b[i..]))
}

#[cfg(test)]
mod tests {
    extern crate std;
    use super::*;
    use std::string::String;
    use std::{assert_eq, format, vec};

    const VALID: &str = "2026-12-27T16:33:17.482Z INFO api-gateway GET /v1/users/48213 200 1834us 5120b";

    fn run(line: &str) -> Option<(Record, String)> {
        let mut key = Key::new();
        let record = parse(line.as_bytes(), &mut key)?;
        Some((record, String::from_utf8_lossy(key.as_bytes()).into_owned()))
    }

    #[test]
    fn valid_line() {
        let record =
            Record { time: 20261227163317482, level: Level::Info, status: 200, latency: 1834, size: 5120 };
        assert_eq!(run(VALID), Some((record, "api-gateway\tGET\t/v1/users/:id".into())));
    }

    #[test]
    fn limits() {
        let service = "a".repeat(32);
        for (path, route) in [
            ("/1/22/333/4444/5/6/7/8".into(), "/:id".repeat(8)),
            (format!("/{}", "9".repeat(127)), "/:id".into()),
            (format!("/{}", "z".repeat(127)), format!("/{}", "z".repeat(127))),
            ("/v1/1a/-/0".into(), "/v1/1a/-/:id".into()),
        ] {
            let line: String = format!("0000-01-31T23:59:59.999Z ERROR {service} DELETE {path} 599 0us 999999999b");
            assert_eq!(run(&line).map(|r| r.1), Some(format!("{service}\tDELETE\t{route}")), "{path}");
        }
    }

    #[test]
    fn malformed() {
        let changes = vec![
            ("2026-12", "2026-13"), ("2026-12", "2026-00"), ("-27T", "-32T"), ("-27T", "-00T"), ("T16", "T24"),
            (":33:", ":60:"), (":17.", ":60."), ("Z INFO", "INFO"), ("482Z", "48Z"), ("INFO", "TRACE"),
            ("INFO", "info"), ("api", "Api"), ("api", "9api"), ("GET", "HEAD"), ("/v1/users/48213", "/"),
            ("/v1/users", "//users"), ("48213 ", "48213/ "), ("/v1", "/1/2/3/4/5/6/v1"), ("/v1", "/v%31"),
            (" 200", " 099"), (" 200", " 600"), (" 200", " 20"), (" 200", " 2000"), ("1834us", "us"),
            ("1834us", "01834us"), ("1834us", "1000000000us"), ("1834us", "+1us"), ("us ", "ms "),
            ("5120b", "00b"), ("5120b", "5120"), ("5120b", "5120b "), ("5120b", "5120b\r"), (" GET", "  GET"),
            (" GET", "\tGET"),
        ];
        for (from, to) in changes {
            let line = VALID.replacen(from, to, 1);
            assert_ne!(line, VALID);
            assert_eq!(run(&line), None, "{line}");
        }
        assert_eq!(run(&VALID.replacen("api-gateway", &"a".repeat(33), 1)), None);
        assert_eq!(run(&VALID.replacen("/v1/users/48213", &format!("/{}", "9".repeat(128)), 1)), None);
        for n in 0..VALID.len() {
            assert_eq!(run(&VALID[..n]), None);
        }
    }
}
