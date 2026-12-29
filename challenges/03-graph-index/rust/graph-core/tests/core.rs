//! Expected values come from generator/reference.py.

use graph_core::*;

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
