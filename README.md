# lang-thunderdome

> *Toolchains enter, one binary leaves.*

A practical, reproducible arena for comparing modern systems languages and compilers on the metrics that actually matter when building high-performance services in the AI-coding era.

## The Rubric

Every contender implements the **exact same** two-part program:
1. **`math-server`** — an HTTP/1.1 JSON server (`GET /health`, `POST /compute`) running a pure, deterministic, wrapping 64-bit SplitMix64 mixing loop (`compute(seed, iterations) -> u64`) with zero I/O or heap allocations in the math core.
2. **`math-cli`** — a concurrent HTTP/1.1 load-generator CLI that blasts requests at `math-server`, verifies every single response matches the expected bit-for-bit `u64`, and reports throughput and p50/p99 latency.

Contenders are evaluated on:
- **Release binary size** (stripped, optimized release builds — measured in `MB`)
- **Dev incremental build speed** (1-line edit inside the HTTP server handler → rebuild — measured in `ms`; dev builds may use a separate fast-iteration config from release builds)
- **Runtime speed & memory** (concurrency-bound tiny requests, math-bound heavy requests, client CLI throughput, and peak RSS)
- **Safety & AI-era guardrails** (memory safety, zero `unsafe` syntax in app code, effect/I/O isolation on the math core, and how well the compiler/test harness protects a codebase when weaker AI models add features)

## Repository Layout

```text
lang-thunderdome/
├── mise.toml      # Tool pins + unified build/test/bench tasks
├── go/            # Go baseline
├── rust/          # Rust workspace (core-math #![no_std], server, cli) — LLVM & Forge targets
├── blood/         # Blood (multi-worker server, multi-task CLI, empty-needs pure math)
├── cpp/           # C++20 reference ceiling — g++ & ftlc targets (unsafe baseline)
└── bench/         # Standardized benchmark & e2e verification runner
```

## Quick Start

Requires [`mise`](https://mise.jdx.dev/) plus the language toolchains you want to run (`go`, `rustup`, `forge`, `blood`, `g++`, `ftlc`).

```sh
mise trust && mise install

# Build all release binaries
mise run build:go
mise run build:rust:llvm
mise run build:rust:forge
mise run build:blood
mise run build:cpp:gpp
mise run build:cpp:ftlc

# Run unit tests
mise run test:go
mise run test:rust
mise run test:blood

# Run the full standardized benchmark suite
mise run bench
```

## Snapshot Results (`x86_64` Linux, 24-core WSL2)

| Target | `math-server` (rel) | `math-cli` (rel) | Dev 1-line inc | Peak RSS | Conc req/s | Math req/s | CLI req/s |
| :--- | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | 6.41 MB | 6.47 MB | 349 ms | 17.44 MB | 34,514 | 16,206 | 17,258 |
| **Rust (LLVM)** | 0.78 MB | 0.82 MB | 433 ms | 5.13 MB | 59,300 | 20,885 | 59,416 |
| **Rust (Forge)** | 0.79 MB | 0.84 MB | 450 ms | 5.16 MB | 63,662 | 17,560 | 61,874 |
| **Blood 0.0.23** | 1.35 MB | 2.23 MB | 1,066 ms *(check: 38 ms)* | 5.46 MB | 21,737 | 15,521 | 42,610 |
| **C++ (`g++`)** | 0.02 MB | 0.03 MB | 485 ms | 4.34 MB | 58,955 | 20,671 | 59,027 |
| **C++ (`ftlc`)** | 0.06 MB | 0.09 MB | 31 ms | 0.81 MB | 58,839 | 22,428 | 57,007 |

*Notes:*
- *All implementations verify bit-for-bit identical `u64` outputs (`7122793472974641328` at 100 iters; `9935159468188454269` at 100k iters).*
- *C++ (`g++` / `ftlc`) is included as a raw speed/size/build-time reference ceiling; it does not satisfy the memory-safety rubric.*
