//! The Shop service. Each call reads its request field by field and writes its reply directly,
//! without building either in memory.
//!
//! A message can break the protobuf rules and the rules of the call at once. The first matters
//! more, so handlers read the whole message before they check what it says.

use grpc::proto::tag::*;
use grpc::proto::{Decimal, LEN, Malformed, Reader, VARINT, Write};
use grpc::{Service, Status, reply};
use shop_core::{
    Cart, Error, FNV0, MAX_CENTS, Stock, Totals, check_user, fnv, mix, next_price, require,
};

use crate::catalog;

const FIRST: [&str; 8] = [
    "Ada", "Bo", "Chidi", "Dana", "Elif", "Femi", "Grace", "Hiro",
];
const FIRST_LOWER: [&str; 8] = [
    "ada", "bo", "chidi", "dana", "elif", "femi", "grace", "hiro",
];
const LAST: [&str; 8] = [
    "Ito", "Jones", "Khan", "Lopez", "Moreau", "Novak", "Okafor", "Park",
];
const LAST_LOWER: [&str; 8] = [
    "ito", "jones", "khan", "lopez", "moreau", "novak", "okafor", "park",
];
const CITY: [&str; 8] = [
    "Austin", "Boston", "Chicago", "Denver", "Fresno", "New York", "Portland", "Seattle",
];
const REGION: [&str; 8] = ["TX", "MA", "IL", "CO", "CA", "NY", "OR", "WA"];
const ADJECTIVE: [&str; 8] = [
    "Bright", "Compact", "Durable", "Folding", "Heavy", "Light", "Quiet", "Smart",
];
const NOUN: [&str; 8] = [
    "Backpack", "Camera", "Desk", "Fan", "Kettle", "Lamp", "Mixer", "Speaker",
];
const COLOR: [&str; 8] = [
    "amber", "black", "blue", "green", "grey", "red", "teal", "white",
];

pub const fn status(error: Error) -> Status {
    match error {
        Error::Invalid => Status::new(3, "invalid argument"),
        Error::NotFound => Status::new(5, "not found"),
        Error::Precondition => Status::new(9, "failed precondition"),
    }
}

/// Picks a word using the low 3 bits of `bits`.
fn pick(words: &[&'static str; 8], bits: u64) -> &'static [u8] {
    words[(bits % 8) as usize].as_bytes()
}

/// A `Money` message. Several of them for one field count as one, whose fields are the last ones
/// that were set.
#[derive(Clone, Copy, Default)]
pub struct Money {
    pub cents: i64,
    pub usd: bool,
}

impl Money {
    #[inline]
    pub fn read(&mut self, mut message: Reader) -> Result<(), Malformed> {
        while let Some(field) = message.field()? {
            match field {
                UINT_1 => self.cents = message.int64()?,
                LEN_2 => self.usd = message.text()? == b"USD",
                _ => message.skip(field)?,
            }
        }
        Ok(())
    }

    /// Checks everything except the amount, which `shop_core` checks.
    #[inline]
    pub fn price(money: Option<Self>) -> Result<i64, Error> {
        money
            .filter(|m| m.usd)
            .map(|m| m.cents)
            .ok_or(Error::Invalid)
    }
}

/// Writes a `Money` field. Its parts have fixed places in an array, which is faster than adding
/// them one by one. `cents` is never negative, and below 2^56.
#[inline]
pub fn write_usd(out: &mut Vec<u8>, number: u8, cents: i64) {
    let mut bytes = [0; 16];
    bytes[0] = number << 3 | LEN;
    let mut at = 2;
    if cents != 0 {
        bytes[2] = 1 << 3 | VARINT;
        at = 3;
        let mut rest = cents as u64;
        while rest >= 0x80 && at < 10 {
            bytes[at] = rest as u8 | 0x80;
            rest >>= 7;
            at += 1;
        }
        bytes[at] = rest as u8;
        at += 1;
    }
    bytes[at..at + 5].copy_from_slice(b"\x12\x03USD");
    at += 5;
    bytes[1] = at as u8 - 2;
    out.extend_from_slice(&bytes[..at]);
}

fn get_user(mut request: Reader, out: &mut Vec<u8>) -> Result<(), Status> {
    let (mut id, mut address) = (0, false);
    while let Some(field) = request.field()? {
        match field {
            UINT_1 => id = request.varint()?,
            UINT_2 => address = request.varint()? != 0,
            _ => request.skip(field)?,
        }
    }
    check_user(id).map_err(status)?;
    let h = mix(id);
    out.uint(1, id);
    out.joined(2, &[pick(&FIRST, h), b" ", pick(&LAST, h >> 8)]);
    let (first, last) = (pick(&FIRST_LOWER, h), pick(&LAST_LOWER, h >> 8));
    let digits = Decimal::new(id);
    out.joined(
        3,
        &[first, b".", last, b".", digits.bytes(), b"@example.com"],
    );
    out.uint(4, 1 + (h >> 16) % 3);
    out.text(5, b"buyer");
    if (h >> 24) & 1 == 1 {
        out.text(5, b"reviewer");
    }
    if (h >> 25) & 1 == 1 {
        out.text(5, b"seller");
    }
    out.uint(6, 1_600_000_000_000 + h % 100_000_000_000);
    if address {
        out.nested(7, |out| {
            out.joined(1, &[Decimal::new(1 + (h >> 32) % 999).bytes(), b" Main St"]);
            out.text(2, pick(&CITY, h >> 40));
            out.text(3, pick(&REGION, h >> 40));
            out.text(4, Decimal::new((h >> 44) % 100_000).padded(5));
            out.text(5, b"US");
        });
    }
    Ok(())
}

fn write_product(out: &mut Vec<u8>, p: u64, cents: i64, category: &[u8]) {
    let mut sku = *b"SKU-00000000";
    for (i, digit) in sku[4..].iter_mut().enumerate() {
        *digit = b"0123456789ABCDEF"[(p >> (28 - 4 * i)) as usize & 15];
    }
    out.text(1, &sku);
    out.joined(2, &[pick(&ADJECTIVE, p >> 32), b" ", pick(&NOUN, p >> 40)]);
    write_usd(out, 3, cents);
    out.nested(4, |out| {
        out.uint(1, 10 + (p >> 4) % 990);
        out.uint(2, 10 + (p >> 14) % 990);
        out.uint(3, 10 + (p >> 24) % 990);
        out.fixed64(4, (((p >> 34) % 10_000) as f64 / 8.0).to_bits());
    });
    let mut attribute = |key: &[u8], value: &[u8]| {
        out.nested(5, |out| {
            out.text(1, key);
            out.text(2, value);
        });
    };
    attribute(b"color", pick(&COLOR, p >> 48));
    if !category.is_empty() {
        attribute(b"category", category);
    }
}

fn search_products(mut request: Reader, out: &mut Vec<u8>) -> Result<(), Status> {
    let (mut query, mut category): (&[u8], &[u8]) = (b"", b"");
    let (mut page, mut page_size) = (0, 0);
    let mut max_cents = i64::MAX;
    while let Some(field) = request.field()? {
        match field {
            LEN_1 => query = request.text()?,
            UINT_2 => page = request.uint32()?,
            UINT_3 => page_size = request.uint32()?,
            LEN_4 => category = request.text()?,
            UINT_5 => max_cents = request.int64()?,
            _ => request.skip(field)?,
        }
    }
    require((1..=100).contains(&query.len()) && (1..=100).contains(&page_size)).map_err(status)?;
    let q = fnv(FNV0, query);
    let total = 20 + q % 180;
    let start = u64::from(page) * u64::from(page_size);
    let end = start + u64::from(page_size);
    for i in start..end.min(total) {
        let p = mix(q.wrapping_add(i));
        let cents = 100 + ((p >> 8) % 100_000) as i64;
        if cents <= max_cents {
            out.nested(1, |out| write_product(out, p, cents, category));
        }
    }
    out.uint(2, total);
    if end < total {
        out.uint(3, u64::from(page) + 1);
    }
    Ok(())
}

/// The parts of a cart that prices depend on.
#[derive(Default)]
struct Prices<'a> {
    cart: Cart,
    lines: usize,
    /// Discounts apply to the sum of all lines, so they wait until the end.
    discounts: [Option<Discount>; 10],
    discount_count: usize,
    region: &'a [u8],
    /// Some line is invalid.
    invalid: bool,
}

#[derive(Clone, Copy)]
enum Discount {
    Percent(u32),
    Amount(Money),
}

impl<'a> Prices<'a> {
    fn read(&mut self, mut cart: Reader<'a>) -> Result<(), Malformed> {
        while let Some(field) = cart.field()? {
            match field {
                LEN_1 => self.line(cart.message()?)?,
                LEN_2 => self.discount(cart.message()?)?,
                LEN_3 => {
                    let mut address = cart.message()?;
                    while let Some(field) = address.field()? {
                        match field {
                            LEN_3 => self.region = address.text()?,
                            LEN_1 | LEN_2 | LEN_4 | LEN_5 => drop(address.text()?),
                            _ => address.skip(field)?,
                        }
                    }
                }
                _ => cart.skip(field)?,
            }
        }
        Ok(())
    }

    fn line(&mut self, mut line: Reader) -> Result<(), Malformed> {
        let (mut quantity, mut money) = (0, None);
        while let Some(field) = line.field()? {
            match field {
                LEN_1 => drop(line.text()?),
                UINT_2 => quantity = line.uint32()?,
                LEN_3 => money
                    .get_or_insert_with(Money::default)
                    .read(line.message()?)?,
                _ => line.skip(field)?,
            }
        }
        self.lines += 1;
        // Stopping at the limit also keeps the sum from overflowing.
        self.invalid |= self.lines > 1000
            || Money::price(money)
                .and_then(|cents| self.cart.add_line(quantity, cents))
                .is_err();
        Ok(())
    }

    fn discount(&mut self, mut message: Reader) -> Result<(), Malformed> {
        let mut discount = None;
        while let Some(field) = message.field()? {
            match field {
                UINT_1 => discount = Some(Discount::Percent(message.uint32()?)),
                LEN_2 => {
                    let mut money = match discount {
                        Some(Discount::Amount(money)) => money,
                        _ => Money::default(),
                    };
                    money.read(message.message()?)?;
                    discount = Some(Discount::Amount(money));
                }
                _ => message.skip(field)?,
            }
        }
        if let Some(slot) = self.discounts.get_mut(self.discount_count) {
            *slot = discount;
        }
        self.discount_count += 1;
        Ok(())
    }

    fn totals(mut self) -> Result<Totals, Error> {
        require(!self.invalid && self.lines > 0)?;
        let discounts = self
            .discounts
            .get(..self.discount_count)
            .ok_or(Error::Invalid)?;
        for discount in discounts {
            match discount {
                Some(Discount::Percent(bps)) => self.cart.percent_off(*bps)?,
                Some(Discount::Amount(money)) => {
                    self.cart.amount_off(Money::price(Some(*money))?)?;
                }
                None => return Err(Error::Invalid),
            }
        }
        // Only the listed regions matter, and they are all valid text.
        Ok(self
            .cart
            .totals(std::str::from_utf8(self.region).unwrap_or("")))
    }
}

fn write_quote(out: &mut Vec<u8>, totals: &Totals) {
    write_usd(out, 1, totals.subtotal);
    write_usd(out, 2, totals.discount);
    write_usd(out, 3, totals.tax);
    write_usd(out, 4, totals.total);
}

fn quote_cart(request: Reader, out: &mut Vec<u8>) -> Result<(), Status> {
    let mut prices = Prices::default();
    prices.read(request)?;
    write_quote(out, &prices.totals().map_err(status)?);
    Ok(())
}

#[derive(Clone, Copy)]
enum Payment<'a> {
    Card(&'a [u8]),
    Wallet(&'a [u8]),
}

fn place_order(mut request: Reader, out: &mut Vec<u8>) -> Result<(), Status> {
    let mut user_id = 0;
    let mut prices = None;
    let mut payment = None;
    let mut key: &[u8] = b"";
    while let Some(field) = request.field()? {
        match field {
            UINT_1 => user_id = request.varint()?,
            LEN_2 => prices
                .get_or_insert_with(Prices::default)
                .read(request.message()?)?,
            LEN_3 => {
                let mut message = request.message()?;
                while let Some(field) = message.field()? {
                    match field {
                        LEN_1 => payment = Some(Payment::Card(message.text()?)),
                        LEN_2 => payment = Some(Payment::Wallet(message.text()?)),
                        _ => message.skip(field)?,
                    }
                }
            }
            LEN_4 => key = request.bytes()?,
            _ => request.skip(field)?,
        }
    }
    let invalid = status(Error::Invalid);
    let totals = prices.ok_or(invalid)?.totals().map_err(status)?;
    let label: [&[u8]; 2] = match payment {
        Some(Payment::Card(digits))
            if digits.len() == 4 && digits.iter().all(u8::is_ascii_digit) =>
        {
            [b"card ****", digits]
        }
        Some(Payment::Wallet(token)) if !token.is_empty() => [b"wallet", b""],
        _ => return Err(invalid),
    };
    let key = u128::from_le_bytes(key.try_into().map_err(|_| invalid)?);
    check_user(user_id).map_err(status)?;
    if totals.total > MAX_CENTS {
        return Err(status(Error::Precondition));
    }
    let halves = key as u64 ^ (key >> 64) as u64;
    out.fixed64(1, mix(user_id ^ totals.total as u64 ^ halves));
    out.uint(2, user_id);
    out.uint(3, 1);
    out.nested(4, |out| write_quote(out, &totals));
    out.joined(5, &label);
    Ok(())
}

/// The state of a streaming call.
pub enum Call {
    Watch(Watch),
    Record(Summary),
    Sync(Stock),
}

#[derive(Default)]
pub struct Watch {
    asked: bool,
    price: i64,
    seed: u64,
    next: u32,
    count: u32,
}

impl Watch {
    fn ask(&mut self, mut request: Reader) -> Result<(), Status> {
        if self.asked {
            return Err(Status::new(13, "expected exactly one message"));
        }
        self.asked = true;
        let mut sku: &[u8] = b"";
        while let Some(field) = request.field()? {
            match field {
                LEN_1 => sku = request.text()?,
                UINT_2 => self.price = request.int64()?,
                UINT_3 => self.count = request.uint32()?,
                UINT_4 => self.seed = request.varint()?,
                _ => request.skip(field)?,
            }
        }
        let valid = !sku.is_empty()
            && (1..=MAX_CENTS).contains(&self.price)
            && (1..=100_000).contains(&self.count);
        require(valid).map_err(status)
    }

    fn ticks(&mut self, replies: &mut Vec<u8>) -> Result<bool, Status> {
        if !self.asked {
            return Err(Status::new(13, "expected exactly one message"));
        }
        for i in (self.next..self.count).take(256) {
            let price = next_price(self.price, self.seed, i.into());
            reply(replies, |out| {
                out.uint(1, i.into());
                write_usd(out, 2, price);
                out.sint32(3, (price - self.price) as i32);
            });
            self.price = price;
            self.next = i + 1;
        }
        Ok(self.next == self.count)
    }
}

pub struct Summary {
    count: u32,
    payload_bytes: u64,
    checksum: u64,
    value_sum: f64,
    kinds: [u32; 3],
}

impl Summary {
    fn add(&mut self, mut event: Reader) -> Result<(), Status> {
        let (mut sequence, mut kind, mut value) = (0, 0, 0.0);
        let mut payload: &[u8] = b"";
        while let Some(field) = event.field()? {
            match field {
                UINT_1 => sequence = event.uint32()?,
                UINT_2 => kind = event.uint32()?,
                FIXED_4 => value = event.double()?,
                LEN_3 => payload = event.bytes()?,
                _ => event.skip(field)?,
            }
        }
        let invalid = status(Error::Invalid);
        let kind = kind.checked_sub(1).ok_or(invalid)? as usize;
        let kind = self.kinds.get_mut(kind).ok_or(invalid)?;
        require(sequence == self.count).map_err(status)?;
        *kind += 1;
        self.count += 1;
        self.payload_bytes += payload.len() as u64;
        self.checksum = fnv(self.checksum, payload);
        self.value_sum += value;
        Ok(())
    }

    fn write(&self, out: &mut Vec<u8>) {
        out.uint(1, self.count.into());
        out.uint(2, self.payload_bytes);
        out.fixed64(3, self.checksum);
        out.fixed64(4, self.value_sum.to_bits());
        out.nested(5, |out| {
            for kind in self.kinds {
                out.varint(kind.into());
            }
        });
    }
}

#[inline]
fn sync(stock: &mut Stock, mut update: Reader, replies: &mut Vec<u8>) -> Result<(), Status> {
    let (mut sequence, mut warehouse, mut delta) = (0, 0, 0);
    let mut sku: &[u8] = b"";
    while let Some(field) = update.field()? {
        match field {
            UINT_1 => sequence = update.uint32()?,
            LEN_2 => sku = update.text()?,
            UINT_3 => warehouse = update.uint32()?,
            UINT_4 => delta = update.sint32()?,
            _ => update.skip(field)?,
        }
    }
    require(!sku.is_empty()).map_err(status)?;
    let level = stock.apply(sequence, warehouse, delta).map_err(status)?;
    reply(replies, |out| {
        out.uint(1, sequence.into());
        out.text(2, sku);
        out.uint(3, level.on_hand as u64);
        out.uint(4, level.low.into());
        out.fixed64(5, level.checksum);
    });
    Ok(())
}

pub struct Shop;

impl Service for Shop {
    type Call = Call;

    const METHODS: &'static [&'static str] = &[
        "/arena.shop.v1.Shop/GetUser",
        "/arena.shop.v1.Shop/SearchProducts",
        "/arena.shop.v1.Shop/QuoteCart",
        "/arena.shop.v1.Shop/PlaceOrder",
        "/arena.shop.v1.Shop/RepriceCatalog",
        "/arena.shop.v1.Shop/WatchPrices",
        "/arena.shop.v1.Shop/RecordEvents",
        "/arena.shop.v1.Shop/SyncStock",
    ];

    fn open(method: usize) -> Option<Call> {
        match method {
            5 => Some(Call::Watch(Watch::default())),
            6 => Some(Call::Record(Summary {
                count: 0,
                payload_bytes: 0,
                checksum: FNV0,
                value_sum: 0.0,
                kinds: [0; 3],
            })),
            7 => Some(Call::Sync(Stock::default())),
            _ => None,
        }
    }

    fn unary(method: usize, request: &[u8], reply: &mut Vec<u8>) -> Result<(), Status> {
        let request = Reader::new(request);
        match method {
            0 => get_user(request, reply),
            1 => search_products(request, reply),
            2 => quote_cart(request, reply),
            3 => place_order(request, reply),
            _ => catalog::reprice(request, reply),
        }
    }

    #[inline]
    fn message(call: &mut Call, message: &[u8], replies: &mut Vec<u8>) -> Result<(), Status> {
        let message = Reader::new(message);
        match call {
            Call::Watch(watch) => watch.ask(message),
            Call::Record(summary) => summary.add(message),
            Call::Sync(stock) => sync(stock, message, replies),
        }
    }

    fn finish(call: &mut Call, replies: &mut Vec<u8>) -> Result<bool, Status> {
        match call {
            Call::Watch(watch) => return watch.ticks(replies),
            Call::Record(summary) => reply(replies, |out| summary.write(out)),
            Call::Sync(_) => {}
        }
        Ok(true)
    }
}
