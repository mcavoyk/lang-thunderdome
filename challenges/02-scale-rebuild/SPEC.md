# Challenge `02-scale-rebuild`: Multi-Module DAG Incremental Rebuild Benchmark

## Overview

`02-scale-rebuild` stress-tests **clean builds, incremental rebuilds, and the AI-era edit → check → test loop** across a generated, semantically identical **64-module DAG codebase** (~15k–20k LOC) in every contender language.

Generated source trees live under `generated/` (`.gitignored`) and are materialized on demand by [`generator/generate.py`](generator/generate.py).

---

## 1. Codebase Topology (Default: `N = 64` Modules)

Every contender implements the exact same logical graph with zero external dependencies and zero `unsafe` (for `safe = true` contenders):

1. **`core` module (shared root):**
   - Shared value types: `EventKind` (6-variant enum), `Context`, `Record`, `Summary`.
   - Pure wrapping 64-bit mixing and folding helpers (`mix64`, `kind_weight`, `kind_from_u64`, `combine_record`, `fold_summary`).
   - Exported constant `CORE_REV` (`// CORE_EDIT_MARKER`) imported across all `N` modules.
2. **`mod_000` .. `mod_063` (64 domain modules in an acyclic DAG):**
   - Each module defines 3 local structs, 1 local 4-variant enum, 10 distinct non-inlined step functions, `score_local`, `evaluate`, and a unit test.
   - **DAG edges:** `mod_k` depends on `core` plus `sorted({k - 1, k - 3, k // 2})` filtered to `[0, k)`.
   - `mod_032` exports `MID_REV` (`// MID_EDIT_MARKER`) to stress mid-graph transitive invalidation.
   - `mod_063` contains `// LEAF_EDIT_MARKER` inside `evaluate` (zero downstream dependents).
3. **`scale-app` (top-level runner + verifier):**
   - Dispatches `rounds = 16` seeded iterations across **all 64 modules** (preventing dead-code elimination), folds every output into `Summary`, and prints JSON:
     ```json
     {"modules":64,"rounds":16,"checksum":5226354786568996173}
     ```

### Contender Workspace Structure
- **Rust (LLVM & Forge):** Multi-crate Cargo workspace (`core-types` + 16 domain crates of 4 modules each + `scale-app` = 18 crates).
- **Blood 0.0.23:** Multi-file package (`core.blood`, `mod_000.blood`..`mod_063.blood`, `main.blood`).
- **Go 1.27:** Multi-package module (`internal/core`, `internal/mod000`..`internal/mod063`, `cmd/app`).
- **C++20 (Fil-C & `ftlc`):** Separate `src/core.{hpp,cpp}` + `src/mod_NNN.{hpp,cpp}` + `src/main.cpp` + `src/tests.cpp` with exact header dependency rules in a parallel `Makefile` (`-j$(nproc)`).

---

## 2. Canonical Verification Vector

- `modules = 64`, `funcs = 10`, `seed = 42`, `rounds = 16`
- Expected `u64` checksum: **`5226354786568996173`**

Every release binary is executed and verified bit-for-bit against this checksum.

---

## 3. Incremental Rebuild Regimes (Median of 3 Unique Edits)

Each incremental edit regime injects a **unique nonce per run** (then restores the file and re-warms) so content-addressed build caches (e.g. Go, Rust Forge) genuinely recompile rather than replaying a cached edit:

1. **Clean Release Build (`s`)** + stripped release binary size (`MB`).
2. **Clean Dev Build (`s`)**.
3. **Leaf Edit (`ms`)**: 1-line body edit in `mod_063` (0 downstream dependents).
4. **Mid-DAG Edit (`ms`)**: 1-line exported constant edit (`MID_REV`) in `mod_032` (~half the graph transitively depends on it).
5. **Core Edit (`ms`)**: 1-line exported constant edit (`CORE_REV`) in `core` (all 64 modules depend on it; plus dedicated `check_cmd` when available).
6. **Leaf Test Loop (`ms`)**: 1-line leaf edit → targeted unit test execution.
