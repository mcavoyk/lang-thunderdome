# What are we comparing when we compare languages?

> **Draft.** Opinions, backed by this repo's results from 2026-12-27 to 29 where noted. Numbers: [`01`](../results/01-log-stats-linux-x64.md), [`02`](../results/02-scale-rebuild-linux-x64.md), [`03`](../results/03-graph-index-linux-x64.md), [`04`](../results/04-grpc-stream-linux-x64.md).

"Which language is faster?" is really three different questions:

1. **How fast *can* it go?** The runtime, memory model, and how much control you have.
2. **How fast is it *by default*?** The standard library and ecosystem you actually ship with.
3. **How fast can I *change* it?** The language design and compiler.

Most benchmarks measure the second question, and people read them as the first.

## 1. The ceiling: runtime and control

Go, Rust, C++, Blood, and Rattle all compile to native machine code. The difference is what the runtime insists on doing alongside your code. Without a managed runtime, you control memory layout and lifetime; in Go, you can only persuade the runtime to stay out of the way.

- **Go can match Rust when you bypass its runtime.** In [`04-grpc-stream`](../results/04-grpc-stream-linux-x64.md), our custom Go server hit 91–103% of custom Rust's speed (Go used PGO; Rust did not), but only by giving up goroutine-per-call, normal allocation, and the standard network stack.
- **Safe ownership has a cost too.** On the 100 MB pointer-heavy graph in [`03-graph-index`](../results/03-graph-index-linux-x64.md) (8 CPUs), Go's plain pointers beat safe Rust's `Arc` + `RwLock` by 13% (6.03M vs 5.34M ops/s).
- **The GC bill shows up at scale — mostly in memory.** On the 2 GB graph, Go slipped 6% behind Rust (2.95M vs 3.15M ops/s) with 1.6x the p99.9 latency (37 µs vs 23 µs) and nearly **2x the RAM** (4.25 GB vs 2.23 GB).

## 2. The default: the ecosystem

In day-to-day work, stock libraries often swing performance more than the language beneath them. In [`04-grpc-stream`](../results/04-grpc-stream-linux-x64.md), replacing stock gRPC libraries with custom code changed throughput far more than switching between Go and Rust:

| gRPC server (`04-grpc-stream`) | Small calls | Streaming | 16 KB | 256 KB |
| :--- | ---: | ---: | ---: | ---: |
| Go: custom vs `grpc-go` | 3.1x | 4.5x | 8.0x | 9.2x |
| Rust: custom vs `tonic` | 3.0x | 1.3x | 3.5x | 4.3x |

- **Libraries dominated.** Custom Go and Rust landed within 10% of each other; stock `grpc-go` and `tonic` gave up 1.3–9.2x.
- **Blood's strength is its defaults.** Its own packages beat `tonic` by 1.2–2.8x out of the box, though custom Rust still beat it across the board.
- **Fewer libraries, smaller gap.** Parsing logs on 1 CPU ([`01-log-stats`](../results/01-log-stats-linux-x64.md)), every language landed within about 25%.

Defaults and ceilings aren't fully separate: language design shapes what libraries can express cleanly.

## 3. The change: design and compiler

How fast you can edit, check, and rebuild a codebase is separate from how fast the finished binary runs. In [`02-scale-rebuild`](../results/02-scale-rebuild-linux-x64.md) (256 modules):

- **The compiler matters.** Switching Rust from LLVM to Forge cuts the clean release build from 6.0 s to 2.7 s on the exact same code.
- **Language design probably sets a floor on incremental feedback.** After a core API change, Blood's type-check took 136 ms against Rust's 1,809 ms. Full builds are mixed, so this is a working hypothesis rather than a settled result.
- **Rattle splits building from proving.** Unproved rebuilds take 1–26 ms, while proved rebuilds take 13–177 s. Until the proof finishes, the code runs without its safety guarantees.

## What agents might change

This part is a bet. Coding agents make fast, bespoke code much cheaper to write, which reduces the advantage of a mature ecosystem (#2). What stays hard to work around is a language's ceiling (#1), its safety guarantees, and how fast you — or an agent — can iterate on the code (#3). Someone still has to maintain and secure whatever gets written.
