# `[compiler]` 1-line `pub const` edit triggers `fallback_full_stage` (~419 ms, +223 MiB RSS) — ~6× slower in `stage` than a cold build from an empty store

> **Upstream Status:** Already tracked in **[#5920](https://github.com/anomalyco/blood/issues/5920)** (OPEN, `P1`: *"`[compiler] blood check` after changing a constant or a struct is slower than a check from an empty store (patch included)"*) and related to **[#4181](https://github.com/anomalyco/blood/issues/4181)** (OPEN, `has-pr`: *"`[compiler] check` stages the whole workspace again after an added, removed or misspelled name"*). Kept here as a standalone Linux x86-64 reproducer covering `blood build --dev` (including unreferenced `pub const` edits where `check` does 0 checks and `emit` does 0 units).

> **0.0.25 re-test (2026-12-27):** Fixed for `pub const` value edits. The warm unused-const `build --dev` no longer hits `fallback_full_stage`: wall 408.5 → 33.5 ms, `stage` 351.4 → 18.6 ms against 0.0.23 on the same machine. Struct edits were not re-tested. Measurements below are from 0.0.23.

## Summary

Editing the value of a single top-level `pub const`—even an **unreferenced** constant where `check` performs `0` checks (`~3 ms`) and `emit`/`link` perform `0` work (`0.0 ms`)—causes `checkout_edit` (`compiler/drive/session/edit.blood`) to return `.None` (`query.fallback = "non_fn_edit"`) and falls through to `fallback_full_stage`.

Because `QueryStd.overlay` (`compiler/drive/std_sysroot/model.blood`) declines when `owner.owner().generation.value != 0`, `fallback_full_stage` re-imports all of `std` instead of binding only the project's files against the sealed standard library. As a result, a 1-line `pub const` edit on a warm store takes **418.7 ms** (`+223.3 MiB` RSS) in `stage` (**6.4× slower** and **4.3× more RSS** than a cold `stage` from an empty store, and slower end-to-end than a cold dev build) — even on a 2-file, 10-line package.

Splitting a larger multi-module package into a multi-package workspace (`workspace.blood`) does not mitigate this overhead because `QueryStd.overlay` still falls back to the full `std` import.

## Version & Platform

- **Version:** `blood 0.0.23 (#304e45c1, store vintage #ce5d0f30)`
- **Platform:** Linux x86-64 (8 CPUs)

## Minimal Reproducer

Create a minimal 2-file package:

`package.blood`:

```blood
Package {
    name: "repro"
    version: "0.1.0"
    entry: "repro.main.main"
}
```

`consts.blood`:

```blood
namespace repro.consts

pub const UNUSED_REV: u64 = 1
```

`main.blood`:

```blood
namespace repro.main

pub fn main() -> u8 {
    let x: u64 = 1
    let _ = x
    0
}
```

Run:

```sh
DB=/tmp/blood-fallback-stage-repro
rm -rf "$DB"

# 1. Cold dev build from empty store
blood --db "$DB" --self-profile build --dev repro.main.main -o /tmp/repro-dev

# 2. Warm 1-line function-body edit (incremental checkout_edit fast path)
sed -i 's/let x: u64 = 1/let x: u64 = 2/' main.blood
blood --db "$DB" --self-profile build --dev repro.main.main -o /tmp/repro-dev

# 3. Warm 1-line unused `pub const` edit (triggers fallback_full_stage)
sed -i 's/UNUSED_REV: u64 = 1/UNUSED_REV: u64 = 2/' consts.blood
blood --db "$DB" --self-profile build --dev repro.main.main -o /tmp/repro-dev
```

## Observed Results

| Step | Regime (`blood build --dev`) | Wall | `stage` | `fallback_full_stage` | `check` | `emit` | `query.fallback` | `stage` RSS delta |
|---|---|---:|---:|---:|---:|---:|---|---:|
| 1 | Cold build (empty store) | `401.1 ms` | `65.7 ms` | `0.0 ms` | `39.9 ms` | `42.5 ms` | `"cold_store"` | `+51.8 MiB` |
| 2 | Warm 1-line fn-body edit (`main.blood`) | `157.0 ms` | `14.3 ms` | `0.0 ms` | `11.5 ms` | `36.5 ms` | `"none"` | `+28.6 MiB` |
| 3 | Warm 1-line unused `pub const` edit (`consts.blood`) | `513.7 ms` | **`418.7 ms`** | **`208.5 ms`** | `1.2 ms` | `0.0 ms` | `"non_fn_edit"` | **`+223.3 MiB`** |

## Expected Behavior

1. When `checkout_edit` declines on a non-empty store (`generation != 0`), `QueryStd.overlay` should still bind only the project's files against the sealed `std` library (as proposed in [#5920](https://github.com/anomalyco/blood/issues/5920)), rather than re-importing `std` and making a warm 1-line edit ~4× slower than a cold build.
2. Ideally, editing only the RHS value of an existing `pub const` (without changing item names, visibility, or module structure) should stay on an incremental edit path without full workspace restaging.
