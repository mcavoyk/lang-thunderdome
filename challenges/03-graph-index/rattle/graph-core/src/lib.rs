//! The arithmetic of SPEC.md sections 4, 7 and 8. No I/O and no allocation.
#![no_std]

pub const PARTITIONS: usize = 64;
pub const MAX_EDGES: usize = 16;

/// Scrambles 64 bits (the output step of SplitMix64).
pub fn mix(mut x: u64) -> u64 {
    x = (x ^ (x >> 30)).wrapping_mul(0xBF58_476D_1CE4_E5B9);
    x = (x ^ (x >> 27)).wrapping_mul(0x94D0_49BB_1331_11EB);
    x ^ (x >> 31)
}

/// SplitMix64.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Rng(pub u64);

impl Rng {
    pub fn next_u64(&mut self) -> u64 {
        self.0 = self.0.wrapping_add(0x9E37_79B9_7F4A_7C15);
        mix(self.0)
    }

    /// A number in `0..n`. `n` must be below 2^32.
    pub fn below(&mut self, n: u64) -> u64 {
        ((self.next_u64() >> 32) * n) >> 32
    }

    /// A number in `0..n`, low ones far more often. `n` must be below 2^32.
    pub fn skewed(&mut self, n: u64) -> u64 {
        let x = self.next_u64() >> 32;
        let cubed = (((x * x) >> 32) * x) >> 32;
        (cubed * n) >> 32
    }

    /// Changes the stream by the weight of an edge a walk follows.
    pub fn steer(&mut self, weight: u32) {
        self.0 ^= u64::from(weight);
    }
}

#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub enum Action {
    Walk { steps: u32 },
    Put { ttl: u32 },
    Delete,
    Link { to: u64, weight: u32 },
    Unlink,
}

/// One operation. `rng` is the rest of its random stream.
#[derive(Clone, Copy, Debug, PartialEq, Eq)]
pub struct Op {
    pub id: u64,
    pub action: Action,
    pub rng: Rng,
}

/// Identifies the operation at `index` in a round.
pub fn version(round: u32, index: u32) -> u64 {
    u64::from(round) << 32 | u64::from(index)
}

/// The operation at `index` in round 0.
pub fn load_op(seed: u64, ttl: u32, index: u32) -> Op {
    let mut rng = Rng(mix(seed ^ mix(u64::from(index))));
    let ttl = 1 + rng.below(ttl.into()) as u32;
    Op {
        id: index.into(),
        action: Action::Put { ttl },
        rng,
    }
}

/// The operation at `index` in any later round.
pub fn round_op(seed: u64, ids: u64, ttl: u32, round: u32, index: u32) -> Op {
    // GRAPH_EDIT_MARKER
    let mut rng = Rng(mix(seed ^ mix(version(round, index))));
    let (id, action) = match rng.below(100) {
        0..50 => (
            rng.skewed(ids),
            Action::Walk {
                steps: 8 + rng.below(9) as u32,
            },
        ),
        50..70 => (
            rng.below(ids),
            Action::Put {
                ttl: 1 + rng.below(ttl.into()) as u32,
            },
        ),
        70..71 => (rng.below(ids), Action::Delete),
        71..95 => {
            let id = rng.skewed(ids);
            (
                id,
                Action::Link {
                    to: rng.below(ids),
                    weight: rng.below(1000) as u32,
                },
            )
        }
        _ => (rng.skewed(ids), Action::Unlink),
    };
    Op { id, action, rng }
}

/// Takes the size of a put's payload from its stream.
pub fn payload_size(rng: &mut Rng) -> usize {
    64 + rng.below(449) as usize
}

/// Takes the payload itself, one word per 8 bytes or part of them.
pub fn fill_payload(rng: &mut Rng, payload: &mut [u8]) {
    for chunk in payload.chunks_mut(8) {
        let word = rng.next_u64().to_le_bytes();
        chunk.copy_from_slice(&word[..chunk.len()]);
    }
}

/// Adds a word to a digest.
pub fn fold(h: u64, word: u64) -> u64 {
    mix(h ^ word)
}

/// Adds the length, then the bytes as little-endian words padded with zeros.
pub fn fold_bytes(h: u64, data: &[u8]) -> u64 {
    let (words, rest) = data.as_chunks::<8>();
    let mut h = fold(h, data.len() as u64);
    for word in words {
        h = fold(h, u64::from_le_bytes(*word));
    }
    if !rest.is_empty() {
        let mut word = [0; 8];
        word[..rest.len()].copy_from_slice(rest);
        h = fold(h, u64::from_le_bytes(word));
    }
    h
}

/// The number of latency buckets that cover every 64-bit duration.
pub const BUCKETS: usize = 59 * 64;

/// The latency bucket of a duration: exact below 128 ns, then 64 per power of two.
pub fn bucket(ns: u64) -> usize {
    let shift = (u64::BITS - ns.leading_zeros()).saturating_sub(7);
    shift as usize * 64 + (ns >> shift) as usize
}

/// The shortest duration in a bucket.
pub fn bucket_start(bucket: usize) -> u64 {
    if bucket < 128 {
        return bucket as u64;
    }
    let shift = bucket / 64 - 1;
    ((bucket - shift * 64) as u64) << shift
}

/// Expected values come from generator/reference.py.
#[cfg(test)]
mod tests {
    extern crate std;
    use super::*;

    #[test]
    fn random_numbers() {
        assert_eq!(mix(1), 0x5692_161d_100b_05e5);
        let mut rng = Rng(42);
        assert_eq!(
            [(); 3].map(|()| rng.next_u64()),
            [
                0xbdd7_3226_2feb_6e95,
                0x28ef_e333_b266_f103,
                0x4752_6757_130f_9f52
            ]
        );
        let (mut below, mut skewed) = (Rng(42), Rng(42));
        assert_eq!(
            [(); 5].map(|()| below.below(1000)),
            [741, 159, 278, 344, 38]
        );
        assert_eq!([(); 5].map(|()| skewed.skewed(1000)), [407, 4, 21, 40, 0]);
    }

    #[test]
    fn operations() {
        let load = Op {
            id: 5,
            action: Action::Put { ttl: 62 },
            rng: Rng(0x3dddfb5d2da7ef6e),
        };
        assert_eq!(load_op(42, 320, 5), load);
        for (index, id, action, state) in [
            (0, 872, Action::Walk { steps: 12 }, 0xb69affe222b48d52),
            (
                5,
                112,
                Action::Link {
                    to: 1444,
                    weight: 524,
                },
                0x1039778fa09bfd02,
            ),
            (6, 795, Action::Put { ttl: 304 }, 0xde2ad3a3c79e77ed),
            (13, 1, Action::Unlink, 0xe6e19edb6bcdff6b),
            (19, 623, Action::Delete, 0x38013bcb39a87f27),
        ] {
            assert_eq!(
                round_op(42, 2000, 320, 1, index),
                Op {
                    id,
                    action,
                    rng: Rng(state)
                },
                "#{index}"
            );
        }
    }

    #[test]
    fn fold_bytes_pads_the_last_word() {
        assert_eq!(
            fold_bytes(0, &[1, 2, 3, 4, 5, 6, 7, 8, 9, 10, 11]),
            0xaabf_d580_1bd7_af9b
        );
    }

    #[test]
    fn latency_buckets() {
        for (ns, start) in [
            (0, 0),
            (127, 127),
            (128, 128),
            (129, 128),
            (130, 130),
            (255, 254),
            (256, 256),
            (259, 256),
            (1_000_000, 999_424),
        ] {
            assert_eq!(bucket_start(bucket(ns)), start, "{ns} ns");
        }
        assert_eq!(bucket(u64::MAX), BUCKETS - 1);
    }
}
