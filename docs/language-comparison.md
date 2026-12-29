# What are we comparing when we compare languages?

> **Draft.** Opinions, backed by this repo's results from 2026-12-27 and 28 where noted. Numbers: [`01`](../results/01-log-stats-linux-x64.md), [`02`](../results/02-scale-rebuild-linux-x64.md), [`04`](../results/04-grpc-stream-linux-x64.md).

"Which language is faster?" is three questions:

1. **How fast *can* it go?** The runtime, and how much control you have.
2. **How fast is it *by default*?** The standard library and the ecosystem.
3. **How fast can I *change* it?** The language design and the compiler.

Most benchmarks answer the second, and people read them as the first.

## 1. The ceiling: runtime and control

Go, Rust, C++, Blood and Rattle all compile to machine code. The difference is what comes with it. Without a managed runtime, you decide what the machine does. In Go, you can only persuade the runtime to stay out of the way.

- **Go can get close.** Our hand-written Go gRPC server reached 91–103% of the speed of the Rust one with the same design. Go used profile-guided optimization and Rust did not.
- **It stops looking like Go.** That server gave up goroutine-per-call, normal allocation and the standard network stack.
- **Allocation is where Go should fall behind.** Its GC has to scan live memory and adds work to pointer writes. A large heap full of pointers should be the worst case. *Not measured yet; [`03-graph-index`](../challenges/03-graph-index/SPEC.md) tests it, and its results are still to come.*

## 2. The default: the ecosystem

Same task, stock libraries against hand-written code:

| gRPC server | Small calls | Streaming | 16 KB | 256 KB |
| :--- | ---: | ---: | ---: | ---: |
| Go: custom vs grpc-go | 3.1x | 4.5x | 8.0x | 9.2x |
| Rust: custom vs tonic | 3.0x | 1.3x | 3.5x | 4.3x |

- **Libraries mattered more than Go or Rust did.** The custom servers are within 10% of each other.
- **Blood's strength is its defaults.** Its own packages beat tonic by 1.2–2.8x, but custom Rust beat Blood on all four loads. The Blood server was not tuned as hard.
- **With fewer libraries involved, the gap shrinks.** Parsing logs on 1 CPU, everything but Fil-C was within about 25%.

The two are not fully separate: a language's design also shapes how its libraries get written.

## 3. The change: design and compiler

This is separate from how fast the finished program runs.

- **The compiler matters.** ftlc builds the same C++ project in 0.7 s, and Fil-C in 38.5 s.
- **Design probably sets a limit.** After a change to a core API, Blood's check took 136 ms and Rust's 1,809 ms. Full builds are mixed, so this is a suspicion, not a result.
- **Rattle splits building from proving.** Rebuilds take 1–26 ms without proofs and 13–177 s with them. Until the proof finishes, the code runs without its guarantees.

## What agents might change

This part is a bet. Agents make fast custom code cheaper to write, so a mature ecosystem may matter less. That leaves a language's ceiling, its guarantees, and how fast you can change the code. Someone still has to maintain and secure what the agents write.
