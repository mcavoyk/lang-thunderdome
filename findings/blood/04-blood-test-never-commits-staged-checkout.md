# `[compiler]` `blood test` never advances the staged checkout after a cold store, trapping subsequent function-body edits in `fallback_full_stage`

> **Upstream Status:** Related to **[#6952](https://github.com/anomalyco/blood/issues/6952)** (OPEN, `P1`: *"After an edit, `blood test` saves none of its checking: each rerun does it again until `blood check` runs"*) and **[#5508](https://github.com/anomalyco/blood/issues/5508)** (OPEN, `P1`: *"`[compiler] blood test` never moves the store head, so a test that reaches a definition added since then loses its cached pass on every unrelated addition"*). Kept here as a standalone Linux x86-64 reproducer isolating the `fallback_full_stage` (`query.fallback = "non_fn_edit"`) impact on iterative function-body test loops and showing that `blood build --dev` does not clear it.

> **0.0.25 re-test (2026-12-27):** The slowdown no longer reproduces for `pub const` edits. Test runs after the const edit stay on the incremental path (`stage` ~17–22 ms, no `fallback_full_stage`; 0.0.23 on the same machine: ~350–360 ms). `blood test` still reports `store_commit = 0.000 ms`. Struct-field and signature edits were not re-tested. Measurements below are from 0.0.23.

## Summary

On an empty store, `blood test` commits the initial staged checkout (`store_commit` runs). On any subsequent edit, however, `blood test` prepares the checkout as a read and does not commit the updated staged checkout back to the store (`store_commit = 0.000 ms`, `receipt_write = 0.000 ms` — `was_cold` in `compiler/drive/session/edit.blood`).

As a result, once **any** non-function-body edit occurs anywhere in the package or workspace (such as changing a `pub const`, struct field, or function signature), **every subsequent `blood test` invocation indefinitely** diffs the working tree against the stale pre-edit `k2-cache/staged-checkout`, hits `query.fallback = "non_fn_edit"`, and runs `fallback_full_stage` (~370–415 ms and `+225 MiB` RSS on Linux x86-64) — even when the developer is only making 1-line function-body edits in an unrelated file.

Running `blood build --dev` does **not** clear this state, because `blood build --dev` commits to `k2-cache/build/checkout.{pack,index}` rather than `k2-cache/staged-checkout.{pack,index}`. Only running `blood check` advances `staged-checkout` and restores the incremental `checkout_edit` fast path (`stage ~10–25 ms`, `fallback = "none"`).

## Version & Platform

- **Version:** `blood 0.0.23 (#304e45c1, store vintage #ce5d0f30)`
- **Platform:** Linux x86-64 (8 CPUs)

## Minimal Reproducer

Create a minimal 3-file package:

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

`leaf.blood`:

```blood
namespace repro.leaf

pub fn compute(x: u64) -> u64 {
    let salt: u64 = 1
    let _ = salt
    x + 1
}

test "leaf_ok" {
    assert compute(42) == 43
}
```

`main.blood`:

```blood
namespace repro.main

pub fn main() -> u8 {
    let _ = repro.leaf.compute(42)
    0
}
```

Run:

```sh
DB=/tmp/blood-test-commit-repro
rm -rf "$DB"

# 1. Cold run: commits staged checkout (store_commit > 0)
blood --db "$DB" --self-profile test -k leaf_ok

# 2. Edit an unused pub const -> triggers fallback_full_stage, store_commit = 0.000 ms
sed -i 's/UNUSED_REV: u64 = 1/UNUSED_REV: u64 = 2/' consts.blood
blood --db "$DB" --self-profile test -k leaf_ok

# 3. Even running `blood build --dev` does NOT advance staged-checkout for `blood test`
blood --db "$DB" build --dev repro.main.main -o /tmp/repro-dev

# 4. Pure 1-line function-body edit #1 in leaf.blood -> STILL hits fallback_full_stage
sed -i 's/let salt: u64 = 1/let salt: u64 = 2/' leaf.blood
blood --db "$DB" --self-profile test -k leaf_ok

# 5. Pure 1-line function-body edit #2 in leaf.blood -> STILL hits fallback_full_stage
sed -i 's/let salt: u64 = 2/let salt: u64 = 3/' leaf.blood
blood --db "$DB" --self-profile-json test -k leaf_ok

# 6. Running `blood check` advances staged-checkout; next body edit takes the fast path
blood --db "$DB" check
sed -i 's/let salt: u64 = 3/let salt: u64 = 4/' leaf.blood
blood --db "$DB" --self-profile test -k leaf_ok
```

## Observed Results

| Step | Command | Wall | `stage` | `fallback_full_stage` | `store_commit` | `query.fallback` | `stage` RSS delta |
|---|---|---:|---:|---:|---:|---|---:|
| 1 | Cold `blood test -k leaf_ok` | `1,145.2 ms` | `168.8 ms` | `0.0 ms` | `54.6 ms` | `"cold_store"` | `+58.5 MiB` |
| 2 | Edit `UNUSED_REV` → `blood test` | `528.9 ms` | `395.5 ms` | `206.3 ms` | `0.0 ms` | `"non_fn_edit"` | `+222.8 MiB` |
| 4 | Body edit #1 in `leaf.blood` (after `build --dev`) → `blood test` | `714.0 ms` | `384.4 ms` | `212.9 ms` | `0.0 ms` | `"non_fn_edit"` | `+222.3 MiB` |
| 5 | Body edit #2 in `leaf.blood` → `blood test` | `673.6 ms` | `339.1 ms` | `181.8 ms` | `0.0 ms` | `"non_fn_edit"` | `+221.8 MiB` |
| 6 | Body edit #3 in `leaf.blood` (after `blood check`) → `blood test` | `276.7 ms` | `18.2 ms` | `0.0 ms` | `0.0 ms` | `"none"` | `+30.1 MiB` |

## Expected Behavior

After `blood test` completes a clean stage (especially after `fallback_full_stage`), it should advance the staged checkout in the store—matching `blood check`—so that subsequent function-body edits in a test loop take the incremental `checkout_edit` path (`fallback = "none"`) rather than repeating `fallback_full_stage` on every test run.
