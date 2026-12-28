//! `RepriceCatalog`. The reply is almost the request, so this copies the request and replaces
//! only what changes: the prices, and the lengths of the messages around them.

use grpc::Status;
use grpc::proto::tag::*;
use grpc::proto::{LEN, MAX_DEPTH, Malformed, Reader, Write};
use shop_core::require;

use crate::shop::{Money, status, write_usd};

const MAX_CATEGORY_DEPTH: u32 = 8;

/// What the copying adds up.
struct Reprice {
    change_bps: i32,
    count: u32,
    total: i64,
    /// Something in the catalog is invalid. The rest is still read, as it may be malformed.
    invalid: bool,
}

pub fn reprice(request: Reader, out: &mut Vec<u8>) -> Result<(), Status> {
    // The change and the revision may come after the catalog, so find them first.
    let (mut change_bps, mut revision, mut found) = (0, 0u64, false);
    let mut fields = request;
    while let Some(field) = fields.field()? {
        match field {
            UINT_1 => change_bps = fields.sint32()?,
            LEN_2 => {
                found = true;
                let mut catalog = fields.message()?;
                while let Some(field) = catalog.field()? {
                    match field {
                        UINT_1 => revision = catalog.varint()?,
                        _ => catalog.skip(field)?,
                    }
                }
            }
            _ => fields.skip(field)?,
        }
    }
    let mut state = Reprice {
        change_bps,
        count: 0,
        total: 0,
        invalid: !found || !(-10_000..=10_000).contains(&change_bps),
    };
    out.uint(1, revision.wrapping_add(1));
    let mut fields = request;
    while let Some(field) = fields.field()? {
        if field != LEN_2 {
            fields.skip(field)?;
            continue;
        }
        let mut catalog = fields.message()?;
        while let Some(field) = catalog.field()? {
            match field {
                LEN_2 => {
                    let category = catalog.message()?;
                    out.tag(2, LEN);
                    out.sized(category.left(), |out| state.category(category, out, 1))?;
                }
                LEN_4 => Money::default().read(catalog.message()?)?,
                _ => catalog.skip(field)?,
            }
        }
    }
    require(!state.invalid).map_err(status)?;
    out.uint(3, state.count.into());
    write_usd(out, 4, state.total);
    Ok(())
}

impl Reprice {
    fn category(
        &mut self,
        mut from: Reader,
        out: &mut Vec<u8>,
        depth: u32,
    ) -> Result<(), Malformed> {
        self.invalid |= depth > MAX_CATEGORY_DEPTH;
        if depth > MAX_DEPTH {
            return Err(Malformed);
        }
        while let Some(field) = from.field()? {
            match field {
                LEN_1 => {
                    let name = from.text()?;
                    out.joined(1, &[name]);
                }
                LEN_2 => {
                    let product = from.message()?;
                    out.tag(2, LEN);
                    out.sized(product.left(), |out| self.product(product, out))?;
                }
                LEN_3 => {
                    let child = from.message()?;
                    out.tag(3, LEN);
                    out.sized(child.left(), |out| self.category(child, out, depth + 1))?;
                }
                _ => from.skip(field)?,
            }
        }
        Ok(())
    }

    #[inline]
    fn product(&mut self, message: Reader, out: &mut Vec<u8>) -> Result<(), Malformed> {
        let mut from = message;
        let mut money = None;
        // The fields before the price, and those after it.
        let (mut before, mut after) = (message.rest(), message.rest());
        let mut prices = 0;
        loop {
            let at = message.left() - from.left();
            let Some(field) = from.field()? else { break };
            match field {
                LEN_1 | LEN_2 => drop(from.text()?),
                LEN_3 => {
                    money
                        .get_or_insert_with(Money::default)
                        .read(from.message()?)?;
                    prices += 1;
                    before = &message.rest()[..at];
                    after = from.rest();
                }
                LEN_4 => {
                    let mut dimensions = from.message()?;
                    while let Some(field) = dimensions.field()? {
                        match field {
                            UINT_1 | UINT_2 | UINT_3 => dimensions.skip_varint()?,
                            FIXED_4 => drop(dimensions.double()?),
                            _ => dimensions.skip(field)?,
                        }
                    }
                }
                LEN_5 => {
                    let mut attribute = from.message()?;
                    while let Some(field) = attribute.field()? {
                        match field {
                            LEN_1 | LEN_2 => drop(attribute.text()?),
                            _ => attribute.skip(field)?,
                        }
                    }
                }
                _ => from.skip(field)?,
            }
        }
        let new = Money::price(money).and_then(|cents| shop_core::reprice(cents, self.change_bps));
        let Ok(cents) = new else {
            self.invalid = true;
            return Ok(());
        };
        self.count += 1;
        self.total += cents;
        if prices > 1 {
            // Rare: the price came in parts. Leave them all out, and write one at the end.
            let mut from = message;
            loop {
                let rest = from.rest();
                let Some(field) = from.field()? else { break };
                from.skip(field)?;
                if field != LEN_3 {
                    out.extend_from_slice(&rest[..rest.len() - from.left()]);
                }
            }
            after = b"";
        } else {
            out.extend_from_slice(before);
        }
        write_usd(out, 3, cents);
        out.extend_from_slice(after);
        Ok(())
    }
}
