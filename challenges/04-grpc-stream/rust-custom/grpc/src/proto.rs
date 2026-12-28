//! Reading and writing the protobuf wire format.

/// The bytes are not valid protobuf.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Malformed;

pub const VARINT: u8 = 0;
pub const FIXED64: u8 = 1;
pub const LEN: u8 = 2;
const GROUP: u8 = 3;
const END_GROUP: u8 = 4;
const FIXED32: u8 = 5;

/// The tags of the first fields: their number and wire type. Names say what the field holds: an
/// integer, 8 bytes like a double, or anything with a length (text, bytes or a message).
pub mod tag {
    use super::{FIXED64, LEN, VARINT};

    const fn tag(number: u32, wire: u8) -> u32 {
        number << 3 | wire as u32
    }

    pub const UINT_1: u32 = tag(1, VARINT);
    pub const UINT_2: u32 = tag(2, VARINT);
    pub const UINT_3: u32 = tag(3, VARINT);
    pub const UINT_4: u32 = tag(4, VARINT);
    pub const UINT_5: u32 = tag(5, VARINT);
    pub const LEN_1: u32 = tag(1, LEN);
    pub const LEN_2: u32 = tag(2, LEN);
    pub const LEN_3: u32 = tag(3, LEN);
    pub const LEN_4: u32 = tag(4, LEN);
    pub const LEN_5: u32 = tag(5, LEN);
    pub const FIXED_4: u32 = tag(4, FIXED64);
}

/// The nesting protobuf libraries accept by default.
pub const MAX_DEPTH: u32 = 100;

/// Reads the fields of one message. Callers pass fields they do not know to `skip`.
#[derive(Clone, Copy)]
pub struct Reader<'a> {
    rest: &'a [u8],
}

impl<'a> Reader<'a> {
    #[inline]
    pub const fn new(message: &'a [u8]) -> Self {
        Self { rest: message }
    }

    /// Bytes not read yet.
    #[inline]
    pub const fn left(&self) -> usize {
        self.rest.len()
    }

    #[inline]
    pub const fn rest(&self) -> &'a [u8] {
        self.rest
    }

    /// The tag of the next field, or `None` at the end.
    #[inline]
    pub fn field(&mut self) -> Result<Option<u32>, Malformed> {
        let tag = match self.rest {
            [] => return Ok(None),
            [tag @ 0..0x80, rest @ ..] => {
                self.rest = rest;
                u32::from(*tag)
            }
            _ => u32::try_from(self.varint_slow()?).map_err(|_| Malformed)?,
        };
        if tag < 8 {
            return Err(Malformed);
        }
        Ok(Some(tag))
    }

    #[inline]
    pub fn varint(&mut self) -> Result<u64, Malformed> {
        match self.rest {
            [a @ 0..0x80, rest @ ..] => {
                self.rest = rest;
                Ok(u64::from(*a))
            }
            [a, b @ 0..0x80, rest @ ..] => {
                self.rest = rest;
                Ok(u64::from(a & 0x7f) | u64::from(*b) << 7)
            }
            _ => self.varint_slow(),
        }
    }

    fn varint_slow(&mut self) -> Result<u64, Malformed> {
        let mut value = 0;
        for (i, &byte) in self.rest.iter().take(10).enumerate() {
            value |= u64::from(byte & 0x7f) << (7 * i);
            if byte < 0x80 {
                self.rest = &self.rest[i + 1..];
                return Ok(value);
            }
        }
        Err(Malformed)
    }

    /// Moves past an integer. Its length often varies from one message to the next, so this finds
    /// the last byte without a branch for each.
    #[inline]
    pub fn skip_varint(&mut self) -> Result<(), Malformed> {
        if let Some((bytes, _)) = self.rest.split_first_chunk() {
            let last = !u64::from_le_bytes(*bytes) & HIGH;
            if last != 0 {
                self.rest = &self.rest[last.trailing_zeros() as usize / 8 + 1..];
                return Ok(());
            }
        }
        self.varint_slow().map(drop)
    }

    #[inline]
    pub fn uint32(&mut self) -> Result<u32, Malformed> {
        Ok(self.varint()? as u32)
    }

    #[inline]
    pub fn int64(&mut self) -> Result<i64, Malformed> {
        Ok(self.varint()? as i64)
    }

    #[inline]
    pub fn sint32(&mut self) -> Result<i32, Malformed> {
        let n = self.uint32()?;
        Ok((n >> 1) as i32 ^ -((n & 1) as i32))
    }

    #[inline]
    pub fn fixed64(&mut self) -> Result<u64, Malformed> {
        let (value, rest) = self.rest.split_first_chunk().ok_or(Malformed)?;
        self.rest = rest;
        Ok(u64::from_le_bytes(*value))
    }

    #[inline]
    pub fn double(&mut self) -> Result<f64, Malformed> {
        self.fixed64().map(f64::from_bits)
    }

    #[inline]
    pub fn bytes(&mut self) -> Result<&'a [u8], Malformed> {
        let size = usize::try_from(self.varint()?).map_err(|_| Malformed)?;
        let (value, rest) = self.rest.split_at_checked(size).ok_or(Malformed)?;
        self.rest = rest;
        Ok(value)
    }

    /// The bytes of a string, checked to be UTF-8.
    #[inline]
    pub fn text(&mut self) -> Result<&'a [u8], Malformed> {
        let value = self.bytes()?;
        if is_ascii(value) || std::str::from_utf8(value).is_ok() {
            Ok(value)
        } else {
            Err(Malformed)
        }
    }

    /// The fields of a nested message.
    #[inline]
    pub fn message(&mut self) -> Result<Self, Malformed> {
        self.bytes().map(Self::new)
    }

    /// Skips the value of a field that is not in the schema.
    pub fn skip(&mut self, tag: u32) -> Result<(), Malformed> {
        self.skip_nested(tag, 0)
    }

    fn skip_nested(&mut self, tag: u32, depth: u32) -> Result<(), Malformed> {
        match (tag & 7) as u8 {
            VARINT => self.skip_varint(),
            FIXED64 => self.fixed64().map(drop),
            LEN => self.bytes().map(drop),
            FIXED32 => {
                self.rest = self.rest.get(4..).ok_or(Malformed)?;
                Ok(())
            }
            GROUP if depth < MAX_DEPTH => loop {
                let inner = self.field()?.ok_or(Malformed)?;
                if inner == tag + u32::from(END_GROUP - GROUP) {
                    return Ok(());
                }
                self.skip_nested(inner, depth + 1)?;
            },
            _ => Err(Malformed),
        }
    }
}

/// The highest bit of each byte.
const HIGH: u64 = 0x8080_8080_8080_8080;

/// `[u8]::is_ascii`, but faster for the short strings that messages are full of.
#[inline]
fn is_ascii(text: &[u8]) -> bool {
    if let (Some(last), true) = (text.last_chunk::<8>(), text.len() <= 32) {
        let (words, _) = text.as_chunks::<8>();
        let all = words.iter().fold(u64::from_le_bytes(*last), |all, w| {
            all | u64::from_le_bytes(*w)
        });
        return all & HIGH == 0;
    }
    if let (Some(first), Some(last), true) = (text.first_chunk(), text.last_chunk(), text.len() < 8)
    {
        return (u32::from_le_bytes(*first) | u32::from_le_bytes(*last)) & HIGH as u32 == 0;
    }
    text.is_ascii()
}

/// Writes fields. Like every proto3 library, it leaves out zeros and empty strings.
pub trait Write {
    fn varint(&mut self, value: u64);
    fn tag(&mut self, number: u32, wire: u8);
    fn uint(&mut self, number: u32, value: u64);
    fn sint32(&mut self, number: u32, value: i32);
    fn fixed64(&mut self, number: u32, value: u64);
    /// A string or bytes field.
    fn text(&mut self, number: u32, value: &[u8]);
    /// A string made of `parts`, which must not all be empty.
    fn joined(&mut self, number: u32, parts: &[&[u8]]);
    /// A nested message, which is written even if it is empty.
    fn nested(&mut self, number: u32, write: impl FnOnce(&mut Self));
    /// The length of what `write` writes, and then that. `expected` is a guess at the length: a
    /// guess with as many digits as the real length saves moving the bytes afterwards.
    fn sized<T>(&mut self, expected: usize, write: impl FnOnce(&mut Self) -> T) -> T;
}

const fn varint_size(value: usize) -> usize {
    (value | 1).ilog2() as usize / 7 + 1
}

impl Write for Vec<u8> {
    #[inline]
    fn varint(&mut self, mut value: u64) {
        while value >= 0x80 {
            self.push(value as u8 | 0x80);
            value >>= 7;
        }
        self.push(value as u8);
    }

    #[inline]
    fn tag(&mut self, number: u32, wire: u8) {
        self.varint(u64::from(number << 3) | u64::from(wire));
    }

    #[inline]
    fn uint(&mut self, number: u32, value: u64) {
        if value != 0 {
            self.tag(number, VARINT);
            self.varint(value);
        }
    }

    #[inline]
    fn sint32(&mut self, number: u32, value: i32) {
        self.uint(number, u64::from((value << 1 ^ value >> 31) as u32));
    }

    #[inline]
    fn fixed64(&mut self, number: u32, value: u64) {
        if value != 0 {
            self.tag(number, FIXED64);
            self.extend_from_slice(&value.to_le_bytes());
        }
    }

    #[inline]
    fn text(&mut self, number: u32, value: &[u8]) {
        if !value.is_empty() {
            self.joined(number, &[value]);
        }
    }

    #[inline]
    fn joined(&mut self, number: u32, parts: &[&[u8]]) {
        self.tag(number, LEN);
        self.varint(parts.iter().map(|p| p.len()).sum::<usize>() as u64);
        for part in parts {
            self.extend_from_slice(part);
        }
    }

    #[inline]
    fn nested(&mut self, number: u32, write: impl FnOnce(&mut Self)) {
        self.tag(number, LEN);
        self.sized(0, write);
    }

    #[inline]
    fn sized<T>(&mut self, expected: usize, write: impl FnOnce(&mut Self) -> T) -> T {
        let start = self.len();
        let guess = varint_size(expected);
        self.extend_from_slice(&[0; 10][..guess]);
        let result = write(self);
        let mut size = self.len() - start - guess;
        let width = varint_size(size);
        if width != guess {
            let body = start + guess..start + guess + size;
            if width > guess {
                self.resize(start + width + size, 0);
            }
            self.copy_within(body, start + width);
            self.truncate(start + width + size);
        }
        for byte in &mut self[start..start + width - 1] {
            *byte = size as u8 | 0x80;
            size >>= 7;
        }
        self[start + width - 1] = size as u8;
        result
    }
}

/// The decimal digits of a number.
pub struct Decimal {
    digits: [u8; 20],
    start: usize,
}

impl Decimal {
    #[inline]
    pub fn new(mut value: u64) -> Self {
        let mut digits = [b'0'; 20];
        let mut start = 20;
        for digit in digits.iter_mut().rev() {
            *digit = b'0' + (value % 10) as u8;
            value /= 10;
            start -= 1;
            if value == 0 {
                break;
            }
        }
        Self { digits, start }
    }

    #[inline]
    pub fn bytes(&self) -> &[u8] {
        &self.digits[self.start..]
    }

    /// The last `width` digits, with leading zeros.
    #[inline]
    pub fn padded(&self, width: usize) -> &[u8] {
        &self.digits[20 - width..]
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn varints_round_trip() {
        for value in [
            0,
            1,
            127,
            128,
            16_383,
            16_384,
            u64::from(u32::MAX),
            u64::MAX,
        ] {
            let mut out = Vec::new();
            out.varint(value);
            assert_eq!(out.len(), (value | 1).ilog2() as usize / 7 + 1);
            assert_eq!(Reader::new(&out).varint(), Ok(value));
            out.extend([0xff; 8]);
            let mut reader = Reader::new(&out);
            assert_eq!((reader.skip_varint(), reader.left()), (Ok(()), 8));
        }
        assert_eq!(Reader::new(&[0xff; 11]).varint(), Err(Malformed));
        assert_eq!(Reader::new(&[0x80]).varint(), Err(Malformed));
    }

    #[test]
    fn sized_corrects_any_guess() {
        for size in [0, 5, 127, 128, 300, 20_000] {
            for guess in [0, 127, 128, 70_000] {
                let mut out = vec![9];
                out.sized(guess, |w| w.extend(std::iter::repeat_n(7, size)));
                let mut want = vec![9];
                want.varint(size as u64);
                want.extend(std::iter::repeat_n(7, size));
                assert_eq!(out, want, "size {size}, guess {guess}");
            }
        }
    }

    #[test]
    fn skips_unknown_fields_and_groups() {
        // Field 9 as a group that holds field 1 and an empty group 2, then field 1 = 5.
        let bytes = [0x4b, 0x08, 0x01, 0x13, 0x14, 0x4c, 0x08, 0x05];
        let mut reader = Reader::new(&bytes);
        assert_eq!(reader.field(), Ok(Some(0x4b)));
        assert_eq!(reader.skip(0x4b), Ok(()));
        assert_eq!(reader.field(), Ok(Some(tag::UINT_1)));
        assert_eq!(reader.varint(), Ok(5));
        assert_eq!(reader.field(), Ok(None));
        let mut open = Reader::new(&bytes[..5]);
        assert!(open.field().is_ok());
        assert_eq!(open.skip(0x4b), Err(Malformed));
    }

    #[test]
    fn checks_text() {
        let ok = |text: &[u8]| {
            let mut out = Vec::new();
            out.sized(0, |w| w.extend_from_slice(text));
            Reader::new(&out).text().is_ok()
        };
        for size in 0..70 {
            let mut text = vec![b'a'; size];
            assert!(ok(&text));
            for i in 0..size {
                text[i] = 0xff;
                assert!(!ok(&text), "size {size}, byte {i}");
                text[i] = b'a';
            }
        }
        assert!(ok("Ω desk, Ω desk, Ω desk".as_bytes()));
    }

    #[test]
    fn decimals() {
        assert_eq!(Decimal::new(0).bytes(), b"0");
        assert_eq!(Decimal::new(u64::MAX).bytes(), b"18446744073709551615");
        assert_eq!(Decimal::new(42).padded(5), b"00042");
    }
}
