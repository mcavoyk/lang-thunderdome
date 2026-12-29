# lang-thunderdome Scoring Rubric

> **Status:** Frozen v1.0 — All challenges and contenders are evaluated against these standardized metrics, units, and safety guardrails.

---

## 1. Build Profiles & Optimization Separation

Contenders **may** maintain distinct Dev and Release build configurations (just as real production teams do), provided both compile the exact same source code and pass all unit and end-to-end tests:

| Profile | Optimization Target | Primary Metrics | Unit |
| :--- | :--- | :--- | :--- |
| **Dev** | Fastest inner-loop edit → rebuild cycle | 1-line incremental rebuild (and optional fast `check`) | `ms` (integer) |
| **Release** | Smallest stripped binary & peak runtime performance | Binary size, clean release build time, throughput, latency, peak RSS | `MB` (2 decimals), `s` (2 decimals), `MB/s` or `req/s`, `µs` |

### Rules for Incremental Dev Builds
1. Warm up the dev build target first so dependency compilation is cached.
2. Apply a 1-line edit that doesn't change behavior at the challenge's edit marker (e.g. `// PARSER_EDIT_MARKER`) in the application's hot code.
3. Time the incremental rebuild to a runnable dev binary in **`ms`**.
4. Restore the source file immediately after measurement (even on failure).
5. If a toolchain offers a dedicated type/borrow check command (`check_cmd`), the harness records it separately alongside the full dev binary rebuild.

### Rules for Clean Release Builds
1. Clean the contender's release output directory for the active target architecture (`clean_cmd`).
2. Time the full release build from clean artifacts in **`s` (2 decimals)** (external package caches remain warm; no network fetches).
3. Measure release artifact sizes on disk in **`MB` (2 decimals)** (`bytes / 1_048_576`).

---

## 2. Runtime Benchmarking Rules

- **Median of 3 or More Runs:** Every runtime benchmark regime is executed **3 consecutive times**, or more if the challenge's `runs` setting says so (after a dedicated warmup phase) and the **median** is reported to smooth out OS scheduler and WSL2 jitter.
- **Control Client / Harness:** When benchmarking servers, a single fixed control load generator (specified in `challenge.toml`) drives every contender so server differences are isolated from client differences.
- **Peak RSS:** For servers, measured from `/proc/<pid>/status` (`VmHWM`) on the live process after its last run. A challenge may use one process for all regimes, or a fresh one for each and report each peak. For programs that run and exit, the kernel's peak for that process (`ru_maxrss`), not counting the harness. Reported in **`MB` (2 decimals)** (`kB / 1024`).
- **Standardized Units Everywhere:**
  - Sizes & Memory: `MB` to **2 decimal places** (e.g. `0.78 MB`, `5.13 MB`)
  - Clean Build Times: `s` to **2 decimal places** (e.g. `14.23 s`)
  - Incremental Dev Build / Check Times: `ms` as **integers** (e.g. `433 ms`)
  - Latency: `µs` (`p50_us`, `p99_us`, and optionally `p999_us`)
  - Throughput: `req/s`, `msg/s`, `MB/s` (or challenge-specific ops/s)

---

## 3. Safety & AI-Era Guardrails

Raw speed alone does not win the thunderdome. Every contender is tagged `safe = true` or `safe = false` in `challenge.toml` and evaluated on four AI-era engineering criteria:

1. **Zero `unsafe` in Application Code:**
   - Memory-safe contenders (`safe = true`) must not use `unsafe` blocks, raw pointer arithmetic, or unchecked memory casts in application code.
   - Compiler-enforced bans (e.g. `#![forbid(unsafe_code)]` in Rust, no `unsafe` package in Go, Blood's safe-by-default semantics) are preferred over convention.
   - Unsafe languages (e.g. C++20 via `g++` / `ftlc`) are welcome as **`safe = false` reference ceilings** to quantify the cost of safety, never as safe-tier winners.
2. **Pure / Isolated Core Logic:**
   - Core computational logic must live in an isolated module/crate/package with **zero I/O, zero network/filesystem access, and zero heap allocations**.
   - Compiler-enforced purity (`#![no_std]` with zero dependencies in Rust, empty `needs {}` effect signature in Blood) scores higher than convention-only isolation.
3. **Output Checks:**
   - Every contender must pass full output checks before it is benchmarked. During a benchmark, the harness checks what it can without distorting the measurement, and any failure it detects rejects that result. Each challenge's `SPEC.md` states what is checked and when.
4. **"Dumber AI" Handoff Survivability:**
   - How resilient is the codebase when a smaller, faster, or less capable AI model is asked to add an endpoint or refactor a module?
   - Evaluated qualitatively by: compiler strictness (exhaustiveness, effect/purity enforcement, lint denials like `unwrap_used`/`panic`), clarity of compiler diagnostics, and speed of the edit → check → unit test loop.

---

## 4. Target Architectures

The harness is target-architecture aware (`--target <arch>`), defaulting to the host architecture:

| Target ID | Description | Build | Runtime Bench |
| :--- | :--- | :--- | :--- |
| `linux-x64` | Native Linux `x86_64` (default on x86_64 hosts) | Native | Native |
| `linux-arm64` | Linux `aarch64` (native on ARM64, cross-compile on x86_64) | Native or cross-compile via `target_overrides.linux-arm64` | Native on ARM64 host; build + size only when cross-compiling |
| `wasm32` | WebAssembly (`wasm32-wasip2` / `wasm32-unknown-unknown`) | Cross-compile | Executed via Wasm runtime (`wasmtime` / host harness) |

When `--target` differs from the host architecture (and is not `wasm32`), the harness automatically runs **build + binary size** benchmarks and skips native execution with a clear note in the snapshot JSON and Markdown report.

---

## 5. Plugging In New Challenges, Contenders, and Targets

The generic runner lives in [`harness/thunderdome.py`](harness/thunderdome.py) and requires **zero edits** to add new languages, targets, or challenges that reuse an existing workload driver.

### Adding a Language or Compiler to an Existing Challenge
1. Create `challenges/<challenge-id>/<lang>/` implementing `SPEC.md`.
2. Add a `[[contenders]]` block to `challenges/<challenge-id>/challenge.toml` with `release`, `dev`, and `test_cmd` fields.
3. Run:
   ```sh
   mise run test <challenge-id> --only <contender-id>
   mise run bench <challenge-id> --only <contender-id>
   mise run accept <challenge-id>
   ```
   The `--only` run adds the new row to the published ones. If it is refused as not comparable, do a full run.

### Adding a New Target Architecture to a Contender
1. Add the target ID (e.g. `"linux-arm64"` or `"wasm32"`) to `targets = [...]` on the contender and `supported_targets` on `[challenge]`.
2. Add a `[contenders.release.target_overrides.<target>]` table with the target-specific `build_cmd`, `clean_cmd`, and `artifacts` map.
3. Run:
   ```sh
   mise run build <challenge-id> --target linux-arm64
   mise run bench <challenge-id> --target linux-arm64
   ```

### Adding a New Challenge (e.g. `05-wasm-transform`)
1. Create `challenges/<id>/SPEC.md` defining the contract, canonical test vectors, and acceptance criteria.
2. Create `challenges/<id>/challenge.toml` declaring `[challenge]`, `[workload]`, and `[[contenders]]`.
3. If the challenge uses a new runtime workload pattern (not one of the existing drivers), add `harness/workloads/<workload>.py` exposing `run_workload(challenge_cfg, contender_artifacts, contenders, runs_override)`, `extract_metrics` and `render_markdown_columns`, and optionally `check_inputs` (runs before a benchmark) and `test_contender` (runs with `test`), and register it in `harness/workloads/__init__.py`.
4. Run `mise run build <id>`, `mise run test <id>`, and `mise run bench <id>`. The candidate goes to `results/.pending/`; `mise run accept <id>` publishes it to `results/<id>-<target>.json` and `results/<id>-<target>.md`.

Optional manifest keys: `sources` per contender (Git path patterns, relative to the challenge folder, of the source files whose lines of code are recorded with each result), `version_cmd` per contender (its first output line is recorded with each result), `failed = "<reason>"` for a contender that cannot be made to work (it is not built, tested or measured, and its published row shows the reason and no measurements), and `cpus` and `reference_contender` in `[challenge]` (default CPU count for `bench`, and the contender re-measured on `--only` runs to show drift).
