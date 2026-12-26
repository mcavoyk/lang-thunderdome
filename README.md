# lang-thunderdome

> *Toolchains enter, one binary leaves.*

A generic, reproducible multi-challenge and multi-target benchmark arena for comparing modern systems languages and compilers on the metrics that matter in the AI-coding era.

See [`RUBRIC.md`](RUBRIC.md) for the frozen scoring rubric, standardized units, safety & AI-era guardrails, and instructions for plugging in new challenges, languages/compilers, and architecture targets (`linux-x64`, `linux-arm64`, `wasm32`).

## Repository Layout

```text
lang-thunderdome/
├── RUBRIC.md              # Frozen scoring rubric, units, safety guardrails & extension guide
├── mise.toml              # Tool pins + generic build/test/bench tasks
├── harness/
│   ├── thunderdome.py     # Generic multi-challenge, multi-target CLI runner
│   └── workloads/         # Pluggable runtime workload drivers (e.g. http_math.py)
├── challenges/
│   └── 01-http-math/      # Challenge 01: SPEC.md, challenge.toml, and contender implementations
└── results/               # Machine-readable JSON snapshots + rendered Markdown tables
```

## Quick Start

Requires [`mise`](https://mise.jdx.dev/), Python 3.11+, and whichever contender toolchains you want to benchmark.

```sh
mise trust && mise install

# List available challenges
mise run list

# Build release binaries for a challenge
mise run build 01-http-math

# Run unit tests across contenders
mise run test 01-http-math

# Run the full standardized benchmark suite (median of 3 runs)
mise run bench 01-http-math

# Filter contenders or target another architecture
mise run build 01-http-math -- --target linux-arm64
mise run bench 01-http-math -- --only go,rust-llvm
```

## Challenges

| Challenge | Description | Spec | Latest Snapshot |
| :--- | :--- | :--- | :--- |
| `01-http-math` | HTTP/1.1 JSON math server + concurrent load-generator CLI | [`SPEC.md`](challenges/01-http-math/SPEC.md) | [`01-http-math-linux-x64.md`](results/01-http-math-linux-x64.md) |

## Extending the Arena

Adding a new challenge (such as `02-grpc-stream`, `03-wasm-transform`, or `04-scale-rebuild`), a new compiler/language contender, or a new target architecture requires **zero rewrites** to the core harness — declare it in `challenges/<id>/challenge.toml` (and add a workload driver in `harness/workloads/` only if introducing a new benchmark pattern). See [`RUBRIC.md`](RUBRIC.md#5-plugging-in-new-challenges-contenders-and-targets) for details.
