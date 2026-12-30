# lang-thunderdome

> *Toolchains enter, one binary leaves.*

A reproducible benchmark arena comparing modern systems languages and compilers — Go, Rust (LLVM & Forge), Blood, C++, and Rattle — on runtime performance, memory footprint, binary size, build/rebuild speed, and compiler-enforced safety.

## What are we comparing?

"Which language is faster?" is really three different questions:

1. **How fast *can* it go?** The runtime, memory model, and how much control you have.
2. **How fast is it *by default*?** The standard library and ecosystem you actually ship with.
3. **How fast can I *change* it?** The language design and compiler.

Most benchmarks measure the second question and get read as the first. For our takeaways across all four challenges — custom vs stock libraries, GC vs safe ownership on pointer-heavy heaps, incremental build loops, and what coding agents might change — read **[`docs/language-comparison.md`](docs/language-comparison.md)**.

## Scoring Rubric

Every challenge and contender is evaluated against a frozen v1.0 rubric (full specification in [`RUBRIC.md`](RUBRIC.md)):

| Area | Rule |
| :--- | :--- |
| **Zero `unsafe`** | `safe = true` contenders forbid `unsafe` blocks and raw pointer casts in app code. Unsafe languages (e.g. C++20) are `safe = false` reference ceilings only. |
| **Runtime & Memory** | Warmup + **median of 3+ runs**, reporting throughput, tail latency (`µs`, where applicable), CPU time, and Peak RSS (`MB`). |
| **Dev Profile** | Warm dependencies, apply a 1-line edit at the challenge's marker, and time the incremental rebuild (`ms`, plus `check` if available). |
| **Release Profile** | Clean release outputs (warm package cache, no network) measuring clean build time (`s`) and stripped binary size (`MB`). |
| **Pure Core Logic** | Core math lives in an isolated module with zero I/O and zero heap allocations. |
| **Output Checks** | Every contender must pass full correctness checks before benchmarking; the harness rejects any run whose checksum or output fails. |

## Challenges

| Challenge | What it tests | Contenders | Spec | Results |
| :--- | :--- | :--- | :--- | :--- |
| `01-log-stats` | Summarizing 4 GiB of access logs on 1 and 8 CPUs | Go, Rust (LLVM & Forge), Blood, C++ (Fil-C & ftlc), Rattle (unproved) | [`SPEC.md`](challenges/01-log-stats/SPEC.md) | [`linux-x64`](results/01-log-stats-linux-x64.md) |
| `02-scale-rebuild` | 256-module DAG incremental rebuild & edit → test loop | Rust (LLVM & Forge), Blood, Go, C++ (Fil-C & ftlc), Rattle (session & proved) | [`SPEC.md`](challenges/02-scale-rebuild/SPEC.md) | [`linux-x64`](results/02-scale-rebuild-linux-x64.md) |
| `03-graph-index` | Pointer-heavy in-memory graph with updates, TTL & LRU eviction (100 MB & 2 GB) | Go, Rust (LLVM), Blood, Rattle (unproved) | [`SPEC.md`](challenges/03-graph-index/SPEC.md) | [`linux-x64`](results/03-graph-index-linux-x64.md) |
| `04-grpc-stream` | gRPC server on 2 CPUs: unary calls, backpressured streams & large payloads | Go (`grpc-go` & custom), Rust (`tonic`, tuned & custom), Blood, C++ (Fil-C & ftlc) | [`SPEC.md`](challenges/04-grpc-stream/SPEC.md) | [`linux-x64`](results/04-grpc-stream-linux-x64.md) |

---

- **Running benchmarks & contributing:** See [`CONTRIBUTING.md`](CONTRIBUTING.md) for local setup, `mise` commands, publishing results, adding challenges/contenders, and repo layout.
- **Upstream findings:** Reproducible compiler and stdlib bottlenecks discovered while benchmarking live in [`findings/`](findings/).
