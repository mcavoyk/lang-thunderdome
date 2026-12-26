#![no_std]
#![forbid(unsafe_code)]

/// Deterministic, allocation-free, wrapping 64-bit mixing loop.
/// `#![no_std]` with zero dependencies enforces pure math (no I/O possible).
pub fn compute(seed: u64, iterations: u64) -> u64 {
    const GAMMA: u64 = 0x9e37_79b9_7f4a_7c15;
    const MUL1: u64 = 0xbf58_476d_1ce4_e5b9;
    const MUL2: u64 = 0x94d0_49bb_1331_11eb;

    // BENCH_EDIT_MARKER
    let mut state = seed ^ GAMMA;
    let mut i = 0u64;
    while i < iterations {
        state = state.wrapping_add(GAMMA);
        let mut z = state;
        z = (z ^ (z >> 30)).wrapping_mul(MUL1);
        z = (z ^ (z >> 27)).wrapping_mul(MUL2);
        state = z ^ (z >> 31) ^ i;
        i += 1;
    }
    state
}

#[cfg(test)]
mod tests {
    use super::*;

    #[test]
    fn compute_is_deterministic() {
        let a = compute(42, 1000);
        let b = compute(42, 1000);
        assert_eq!(a, b);
        assert_eq!(compute(42, 0), 42 ^ 0x9e37_79b9_7f4a_7c15);
        assert_ne!(a, compute(43, 1000));
    }
}
