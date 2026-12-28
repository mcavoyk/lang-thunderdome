# Challenge `02-scale-rebuild`: Multi-Module DAG Incremental Rebuild Benchmark

## Overview

`02-scale-rebuild` stress-tests **clean builds, incremental rebuilds, and the AI-era edit → check → test loop** across a generated, semantically identical **256-module DAG codebase** (~85k–91k LOC) in every contender language.

Generated source trees live under `generated/` (`.gitignored`) and are materialized on demand by [`generator/generate.py`](generator/generate.py).

---

## 1. Codebase Topology (Default: `N = 256` Modules)

Every contender implements the exact same logical graph with zero external dependencies and zero `unsafe` (for `safe = true` contenders):

1. **`core` module (shared root):**
   - Shared value types: `EventKind` (6-variant enum), `Context`, `Record`, `Summary`, and generic `Stage` / `Pipeline<A, B, C>` / `run_pipeline`.
   - Pure wrapping 64-bit mixing and folding helpers (`mix64`, `kind_weight`, `kind_from_u64`, `combine_record`, `fold_summary`).
   - Function-body edit marker `// CORE_BODY_EDIT_MARKER` inside `mix64` (used across all 256 modules).
   - Exported constant `CORE_REV` (`// CORE_EDIT_MARKER`) mixed into the checksum of every module's `score_local`, so changing it changes the behavior of all `N` modules (worst-case interface invalidation).
2. **`mod_000` .. `mod_255` (256 domain modules in an acyclic DAG):**
   - Each module defines 3 `Stage` implementations, 3 local structs, 1 local 4-variant enum, 12 distinct non-inlined step functions, `score_local`, `evaluate`, and a unit test.
   - **DAG edges:** `mod_k` depends on `core` plus `sorted({k - 1, k - 3, k // 2})` filtered to `[0, k)`.
   - `mod_128` contains `// MID_BODY_EDIT_MARKER` inside `score_local` (~half the graph transitively depends on `mod_128`).
   - `mod_255` contains `// LEAF_EDIT_MARKER` inside `evaluate` (zero downstream dependents).
3. **`scale-app` (top-level runner + verifier):**
   - Dispatches `rounds = 16` seeded iterations across **all 256 modules** (chunked into 16 helper functions of 16 modules each, preventing dead-code elimination), folds every output into `Summary`, and prints JSON:
     ```json
     {"modules":256,"rounds":16,"checksum":3239791446832001242}
     ```

### Contender Workspace Structure
- **Rust (LLVM & Forge):** Multi-crate Cargo workspace (`core-types` + 16 domain crates of 16 modules each + `scale-app` = 18 crates). Forge runs with `FORGE_POWER=max` to utilize all pinned CPUs fairly.
- **Rattle:** The Rust sources, without `#![no_std]` (Rattle's `core` has no `Debug`), as the same 18 crates. The standard library is built, and for the proved row also proved, beforehand.
  - **Rattle (unproved, session):** built with `--unproved`, so nothing is verified and the row is `safe = false`. `rattle build --incremental` stays running and keeps its state in memory. An edit is timed from asking it to rebuild until it answers `ok`, so process startup is not included (times below 10 ms are given to one decimal), and *Clean Dev* is the time from starting it to its first build. Compare this row with the others with that in mind. `rattle build` cannot build tests, so *Leaf Test* is an ordinary command outside the session: a generated `Makefile` runs Rattle's per-crate steps and skips those whose inputs did not change.
  - **Rattle (proved):** the same sources built with Rattle's Bazel rules, which prove that the program has no undefined behavior and compile it with its proof, so this row is `safe = true`. That rests on what Rattle trusts, such as its front end and its model of x86 and Linux. Running out of stack or heap still aborts. Every time includes the proof. Bazel's server keeps running between edits, as it does in normal use. The leaf test proves and runs all the unit tests of the last crate, because the rules cannot pick one. The release binary is not stripped, since the theorem is about that exact file, so its size includes a symbol table.
- **Blood 0.0.25:** Multi-file package (`core.blood`, `mod_000.blood`..`mod_255.blood`, `main.blood`). Built with Blood's own LLVM, its default, by unsetting `BLOOD_CC`. Dev commands use Blood's own build daemon (`BLOOD_DAEMON=1`), which keeps compiler state in memory. Each edit is still a full `blood` command, timed from start to exit.
- **Go 1.27:** Multi-package module (`internal/core`, `internal/mod000`..`internal/mod255`, `cmd/app`).
- **C++20 (Fil-C & `ftlc`):** Separate `src/core.{hpp,cpp}` + `src/mod_NNN.{hpp,cpp}` + `src/main.cpp` + `src/tests.cpp` with exact header dependency rules in a parallel `Makefile` (`-j$(nproc)`).

---

## 2. Canonical Verification Vector

- `modules = 256`, `funcs = 12`, `seed = 42`, `rounds = 16`
- Expected `u64` checksum: **`3239791446832001242`**

Every release binary is executed and verified bit-for-bit against this checksum. For contenders that set `dev_app`, so is the dev binary, before the edits and after they are undone, and it must print a different checksum after each Core API edit.

---

## 3. Incremental Rebuild Regimes (Median of 3 Unique Edits)

Each incremental edit regime injects a **unique nonce per run** (then restores the file and re-warms) so content-addressed build caches (e.g. Go, Rust Forge) genuinely recompile rather than replaying a cached edit:

1. **Clean Release Build (`s`)** + stripped release binary size (`MB`).
2. **Clean Dev Build (`s`)**.
3. **Leaf Edit (`ms`)**: 1-line body edit in `mod_255::evaluate` (0 downstream dependents).
4. **Mid Body (`ms`)**: 1-line function-body edit in `mod_128::score_local` (~half the graph transitively depends on `mod_128`; tests whether downstream modules/crates needlessly recompile on implementation edits).
5. **Core Body (`ms`)**: 1-line function-body edit in `core::mix64` (all 256 modules call `mix64`; tests whether downstream modules/crates needlessly recompile on root implementation edits).
6. **Core API (`ms`)**: 1-line exported constant edit (`CORE_REV`) in `core` (worst-case transitive invalidation across all 256 modules; plus dedicated `check_cmd` when available).
7. **Leaf Test (`ms`)**: 1-line leaf edit → targeted unit test execution.
