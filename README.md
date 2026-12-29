# lang-thunderdome

> *Toolchains enter, one binary leaves.*

A reproducible, multi-challenge, multi-target benchmark arena for comparing modern systems languages and compilers on the metrics that matter in the AI-coding era: clean and incremental build speed, stripped binary size, memory footprint, runtime throughput/latency, and compiler-enforced safety.

## Scoring Rubric

All challenges and contenders are evaluated against a frozen v1.0 rubric (see [`RUBRIC.md`](RUBRIC.md) for the full specification):

| Area | Rule |
| :--- | :--- |
| **Zero `unsafe`** | `safe = true` contenders forbid `unsafe` blocks/raw pointer casts in app code (compiler-enforced preferred). Unsafe languages (e.g. C++20) are `safe = false` reference ceilings only. |
| **Runtime & Memory** | Warmup + **median of 3 or more runs** (set per challenge), reporting throughput (`MB/s` or `req/s`), latency (`µs`, servers only), and Peak RSS (`MB`). |
| **Dev Profile** | Warm dependencies, apply a 1-line no-op edit at the challenge's edit marker, and time the incremental rebuild in `ms` (plus dedicated `check_cmd` if available). |
| **Release Profile** | Clean release outputs (warm package cache, no network) and measure clean build time (`s`) and stripped binary sizes (`MB`). |
| **AI Handoff Survivability** | Evaluated on compiler strictness, diagnostic clarity, and edit → check → test loop speed for AI models. |
| **Pure Core Logic** | Core logic lives in an isolated module with zero I/O and zero heap allocations (compiler-enforced `#![no_std]` / empty `needs {}` preferred). |
| **Output Checks** | Every contender must pass full output checks before it is benchmarked. During a benchmark, the harness checks what it can without distorting the measurement, and any failure it detects rejects that result. Each challenge's `SPEC.md` states what is checked and when. |
| **Target Architectures** | Target-aware (`--target`) across `linux-x64`, `linux-arm64` (native or cross-compile), and `wasm32`. |

## Challenges

More challenges are planned and will be added under `challenges/` using the same manifest + workload driver pattern.

| Challenge | Description | Contenders | Spec | Latest Results |
| :--- | :--- | :--- | :--- | :--- |
| `01-log-stats` | Command-line program that summarizes 4 GiB of access logs, on 1 and 8 CPUs | Go, Rust (LLVM & Forge), Blood, C++ (Fil-C & ftlc), Rattle (unproved) | [`SPEC.md`](challenges/01-log-stats/SPEC.md) | [`01-log-stats-linux-x64.md`](results/01-log-stats-linux-x64.md) |
| `02-scale-rebuild` | Generated 256-module DAG incremental rebuild & edit → test loop | Rust (LLVM & Forge), Blood, Go, C++ (Fil-C & ftlc), Rattle (unproved session & proved) | [`SPEC.md`](challenges/02-scale-rebuild/SPEC.md) | [`02-scale-rebuild-linux-x64.md`](results/02-scale-rebuild-linux-x64.md) |
| `03-graph-index` | In-memory graph index: lookups, updates, expiry and eviction, at about 100 MB of linked nodes on 1 and 8 CPUs, and 2 GB on 8 CPUs | Go, Rust (LLVM), Blood, Rattle (unproved) | [`SPEC.md`](challenges/03-graph-index/SPEC.md) | [`03-graph-index-linux-x64.md`](results/03-graph-index-linux-x64.md) |
| `04-grpc-stream` | gRPC server on 2 CPUs: small calls, two-way streams with a slow reader, and large nested messages | Go (grpc-go & custom), Rust (LLVM, tuned & custom), Blood, C++ (Fil-C & ftlc) | [`SPEC.md`](challenges/04-grpc-stream/SPEC.md) | [`04-grpc-stream-linux-x64.md`](results/04-grpc-stream-linux-x64.md) |

## Quick Start

Requires [`mise`](https://mise.jdx.dev/), Python 3.11+, and whichever contender toolchains you want to benchmark. `04-grpc-stream` also needs [`uv`](https://docs.astral.sh/uv/) and, for `bench`, `h2load` 1.68.0 (Ubuntu package `nghttp2-client`).

```sh
mise trust && mise install

# List registered challenges
mise run list

# Build release binaries for a challenge
mise run build 01-log-stats

# Run unit tests across contenders
mise run test 01-log-stats

# Run the full standardized benchmark suite, then publish it
mise run bench 01-log-stats
mise run compare 01-log-stats
mise run accept 01-log-stats

# Re-render a Markdown table from a saved JSON snapshot
mise run render results/01-log-stats-linux-x64.json

# Filter contenders or target another architecture
mise run build 02-scale-rebuild -- --target linux-arm64
mise run bench 01-log-stats -- --only go,rust-llvm
```

## Publishing Results

`bench` never touches `results/`. It writes a complete candidate to `results/.pending/` (gitignored) and prints how it compares with the published snapshot.

```sh
mise run bench 02-scale-rebuild                  # all contenders, one after another
mise run bench 02-scale-rebuild -- --only blood  # re-run Blood; keep the other rows
mise run compare 02-scale-rebuild                # published vs pending
mise run accept 02-scale-rebuild                 # copy pending into results/ (no git)
```

- A full run starts a new candidate. An `--only` run merges into the pending candidate, or into the published snapshot if there is none.
- A merge is refused before benchmarking if the target, CPU count, host, run count or `[workload]` settings differ, or if a row would be missing. Do a full run.
- An `--only` run also measures the `reference_contender` to show how far the machine has drifted. Its row is not replaced.
- A metric counts as changed only if the old and new sample ranges do not overlap. Single samples are not judged. If the reference contender moved in the same `--only` run, changes are reported as unclear: re-run.
- `[challenge] cpus` sets the default CPU count; `--cpus` overrides it.
- For experiments, use `--out-dir <dir>`. It writes only the selected contenders there. `--runs`, `--no-clean`, `--skip-dev` and `--skip-runtime` require it.

## Findings

Benchmarking real workloads often uncovers actionable compiler, linker, or standard library bottlenecks. Reproducible findings and minimal reproducers are tracked under [`findings/`](findings/) (currently [`findings/blood/`](findings/blood/)).

## Extending the Arena

Adding a new challenge (such as `05-wasm-transform`), a new compiler/language contender, or a new target architecture requires **zero rewrites** to the core harness:

1. Create `challenges/<id>/SPEC.md`, `challenges/<id>/challenge.toml`, and per-language subdirectories.
2. Add a workload driver in `harness/workloads/` only if introducing a new benchmark pattern.
3. Run `mise run build <id>`, `mise run test <id>`, `mise run bench <id>`, and `mise run accept <id>`.

See [`RUBRIC.md`](RUBRIC.md#5-plugging-in-new-challenges-contenders-and-targets) for the full extension guide.

## Repository Structure

All challenge implementations live under `challenges/<challenge-id>/` so new challenges can be added side-by-side without duplicating harness code.

```text
lang-thunderdome/
├── AGENTS.md                    # Guidance for AI coding agents
├── README.md
├── RUBRIC.md                    # Frozen scoring rubric, units, safety guardrails & extension guide
├── mise.toml                    # Tool pins + generic build/test/bench/compare/accept tasks
├── harness/
│   ├── thunderdome.py           # Generic multi-challenge, multi-target CLI runner
│   ├── launch.c, launcher.py    # Run a program on chosen CPUs and measure time & memory
│   ├── snapshots.py             # Merge, compare, render and publish result snapshots
│   ├── tests/                   # Harness unit tests (mise run test-harness)
│   └── workloads/               # Pluggable runtime workload drivers (e.g. log_stats.py)
├── challenges/
│   ├── 01-log-stats/            # Challenge 01: parallel access log statistics
│   │   ├── SPEC.md              # Contract, canonical test vectors & acceptance criteria
│   │   ├── challenge.toml       # Challenge manifest, workload config & contender definitions
│   │   ├── blood/               # Blood implementation
│   │   ├── cpp/                 # C++20 implementation (Fil-C & ftlc)
│   │   ├── generator/           # Writes the logs, edge cases & expected reports to generated/
│   │   ├── go/                  # Go implementation
│   │   └── rust/                # Rust implementation (LLVM & Forge)
│   ├── 03-graph-index/          # Challenge 03: in-memory graph of linked nodes
│   │   ├── SPEC.md, challenge.toml
│   │   ├── generator/           # Slow reference implementation the tests compare against
│   │   └── go/, rust/
│   └── 04-grpc-stream/          # Challenge 04: gRPC server over HTTP/2
│       ├── SPEC.md, challenge.toml
│       ├── proto/               # The schema every server uses
│       ├── generator/           # Request bodies, correctness client & code generation
│       ├── go/                  # Go implementation
│       └── rust/                # Rust implementation
│   # └── 05-<next-challenge>/   # Future challenges plug in here
├── results/                     # Machine-readable JSON snapshots + rendered Markdown tables
│   ├── 01-log-stats-linux-x64.json
│   ├── 01-log-stats-linux-x64.md
│   └── ...
└── findings/                    # Reproducible upstream compiler/stdlib issues found while benchmarking
    └── blood/                   # Drafted issue reports with minimal reproducers
```
