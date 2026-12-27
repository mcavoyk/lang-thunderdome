//! The numeric rules of SPEC.md section 3. `no_std` with no dependencies, so it cannot do I/O or allocate.
#![no_std]

pub const MAX_CENTS: i64 = 100_000_000;
pub const MAX_USER: u64 = 1_000_000_000;
pub const FNV0: u64 = 0xCBF2_9CE4_8422_2325;

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Error {
    Invalid,
    NotFound,
    Precondition,
}

/// The `SplitMix64` step.
pub const fn mix(x: u64) -> u64 {
    let x = x.wrapping_add(0x9E37_79B9_7F4A_7C15);
    let x = (x ^ (x >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
    let x = (x ^ (x >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
    x ^ (x >> 31)
}

/// Continues a 64-bit FNV-1a hash.
pub fn fnv(hash: u64, data: &[u8]) -> u64 {
    data.iter().fold(hash, |h, &byte| {
        (h ^ u64::from(byte)).wrapping_mul(0x100_0000_01B3)
    })
}

/// `Ok` if `ok`, otherwise [`Error::Invalid`].
pub const fn require(ok: bool) -> Result<(), Error> {
    if ok { Ok(()) } else { Err(Error::Invalid) }
}

pub const fn valid_cents(cents: i64) -> bool {
    0 <= cents && cents <= MAX_CENTS
}

pub const fn check_user(id: u64) -> Result<(), Error> {
    match id {
        0 => Err(Error::Invalid),
        1..=MAX_USER => Ok(()),
        _ => Err(Error::NotFound),
    }
}

/// Adds up lines, then discounts, then tax. Callers check the line and discount counts.
#[derive(Default)]
pub struct Cart {
    subtotal: i64,
    left: i64,
}

#[derive(Debug, PartialEq, Eq)]
pub struct Totals {
    pub subtotal: i64,
    pub discount: i64,
    pub tax: i64,
    pub total: i64,
}

impl Cart {
    pub fn add_line(&mut self, quantity: u32, cents: i64) -> Result<(), Error> {
        require((1..=1000).contains(&quantity) && valid_cents(cents))?;
        self.subtotal += i64::from(quantity) * cents;
        self.left = self.subtotal;
        Ok(())
    }

    pub fn percent_off(&mut self, bps: u32) -> Result<(), Error> {
        require(bps <= 10_000)?;
        self.left -= self.left * i64::from(bps) / 10_000;
        Ok(())
    }

    pub fn amount_off(&mut self, cents: i64) -> Result<(), Error> {
        require(valid_cents(cents))?;
        self.left -= self.left.min(cents);
        Ok(())
    }

    pub fn totals(&self, region: &str) -> Totals {
        let bps = match region {
            "CA" => 725,
            "NY" => 400,
            "TX" => 625,
            _ => 0,
        };
        let tax = self.left * bps / 10_000;
        Totals {
            subtotal: self.subtotal,
            discount: self.subtotal - self.left,
            tax,
            total: self.left + tax,
        }
    }
}

pub fn reprice(cents: i64, change_bps: i32) -> Result<i64, Error> {
    require(valid_cents(cents) && (-10_000..=10_000).contains(&change_bps))?;
    Ok(cents * (10_000 + i64::from(change_bps)) / 10_000)
}

/// The price after tick `i` of a walk.
pub fn next_price(price: i64, seed: u64, i: u64) -> i64 {
    let step = (mix(seed.wrapping_add(i)) % 201) as i64 - 100;
    (price + step).clamp(1, MAX_CENTS)
}

/// The state of one `SyncStock` call.
#[derive(Default)]
pub struct Stock {
    on_hand: [i64; 16],
    checksum: u64,
    next: u32,
}

#[derive(Debug, PartialEq, Eq)]
pub struct Level {
    pub on_hand: i64,
    pub low: bool,
    pub checksum: u64,
}

impl Stock {
    pub fn apply(&mut self, sequence: u32, warehouse: u32, delta: i32) -> Result<Level, Error> {
        // CORE_EDIT_MARKER
        require(sequence == self.next)?;
        let on_hand = self
            .on_hand
            .get_mut(warehouse as usize)
            .ok_or(Error::Invalid)?;
        self.next = self.next.wrapping_add(1);
        *on_hand += i64::from(delta);
        let now = u64::try_from(*on_hand).map_err(|_| Error::Precondition)?;
        self.checksum = mix(self.checksum ^ now ^ u64::from(sequence));
        Ok(Level {
            on_hand: *on_hand,
            low: now < 10,
            checksum: self.checksum,
        })
    }
}

#[cfg(test)]
mod tests {
    use super::*;

    /// Published `SplitMix64` output for seed 0, and an FNV-1a test vector.
    #[test]
    fn hashes() {
        assert_eq!(mix(0), 0xE220_A839_7B1D_CDAF);
        assert_eq!(fnv(FNV0, b"foobar"), 0x8594_4171_F739_67E8);
    }

    #[test]
    fn cart() {
        let mut cart = Cart::default();
        assert_eq!(cart.add_line(3, 1999), Ok(()));
        assert_eq!(cart.add_line(1, 501), Ok(()));
        assert_eq!(cart.percent_off(1000), Ok(()));
        assert_eq!(cart.amount_off(849), Ok(()));
        // 6498 - 649 = 5849; - 849 = 5000; 7.25% tax = 362.5, rounded down.
        let want = Totals {
            subtotal: 6498,
            discount: 1498,
            tax: 362,
            total: 5362,
        };
        assert_eq!(cart.totals("CA"), want);
        assert_eq!(cart.add_line(0, 1), Err(Error::Invalid));
    }

    #[test]
    fn reprices() {
        assert_eq!(reprice(999, -250), Ok(974));
        assert_eq!(reprice(1, 10_001), Err(Error::Invalid));
    }

    #[test]
    fn stock() {
        let mut stock = Stock::default();
        assert!(matches!(
            stock.apply(0, 15, 9),
            Ok(Level {
                on_hand: 9,
                low: true,
                ..
            })
        ));
        assert_eq!(stock.apply(2, 0, 1), Err(Error::Invalid));
        assert_eq!(stock.apply(1, 15, -10), Err(Error::Precondition));
    }
}
