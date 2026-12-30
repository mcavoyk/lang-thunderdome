# Running & Contributing

How to build, test, and benchmark contenders locally, publish results, and add new challenges or toolchains.

For the full scoring rules and extension contract, see [`RUBRIC.md`](RUBRIC.md). For AI coding agent guidelines, see [`AGENTS.md`](AGENTS.md).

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
├── CONTRIBUTING.md              # Local setup, running benchmarks, publishing & extending
├── README.md                    # Overview, rubric summary, challenges & results
├── RUBRIC.md                    # Frozen scoring rubric, units, safety guardrails & extension guide
├── mise.toml                    # Tool pins + generic build/test/bench/compare/accept tasks
├── docs/
│   └── language-comparison.md   # Write-up and takeaways across challenges
├── harness/
│   ├── thunderdome.py           # Generic multi-challenge, multi-target CLI runner
│   ├── launch.c, launcher.py    # Run a program on chosen CPUs and measure time & memory
│   ├── snapshots.py             # Merge, compare, render and publish result snapshots
│   ├── tests/                   # Harness unit tests (mise run test-harness)
│   └── workloads/               # Pluggable runtime workload drivers (e.g. log_stats.py)
├── challenges/
│   ├── 01-log-stats/            # Challenge 01: parallel access log statistics
│   ├── 02-scale-rebuild/        # Challenge 02: 256-module DAG incremental rebuild
│   ├── 03-graph-index/          # Challenge 03: in-memory graph of linked nodes
│   └── 04-grpc-stream/          # Challenge 04: gRPC server over HTTP/2
│       ├── SPEC.md              # Contract, canonical test vectors & acceptance criteria
│       ├── challenge.toml       # Challenge manifest, workload config & contender definitions
│       ├── generator/           # Inputs, reference implementations & codegen
│       └── <contender>/         # Per-language implementations
├── results/                     # Machine-readable JSON snapshots + rendered Markdown tables
│   ├── 01-log-stats-linux-x64.json
│   ├── 01-log-stats-linux-x64.md
│   └── ...
└── findings/                    # Reproducible upstream compiler/stdlib issues found while benchmarking
    └── blood/                   # Drafted issue reports with minimal reproducers
```
