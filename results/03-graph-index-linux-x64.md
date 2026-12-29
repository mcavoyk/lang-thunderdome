# 03-graph-index: In-memory Graph with Eviction

- **Target:** `linux-x64` (host: `linux-x64`, 8 CPUs)
- **Timestamp (UTC):** `2026-12-29T05:53:06Z`
- **Runtime runs:** median of `3`

| Target | Links | Safe | 100 MB, 1 CPU (min–max) | 100 MB, 1 CPU: p50 / p99 / p99.9 | 100 MB, 1 CPU: CPU time | 100 MB, 1 CPU: peak RSS | 100 MB, 8 CPUs (min–max) | 100 MB, 8 CPUs: p50 / p99 / p99.9 | 100 MB, 8 CPUs: CPU time | 100 MB, 8 CPUs: peak RSS | 2 GB, 8 CPUs (min–max) | 2 GB, 8 CPUs: p50 / p99 / p99.9 | 2 GB, 8 CPUs: CPU time | 2 GB, 8 CPUs: peak RSS | Fewest GCs per run | Binary (rel) | Clean build | Dev 1-line inc | Code lines |
| :--- | :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | plain pointers | yes | 755,242 ops/s (748,371–763,522) | 1.57 / 3.84 / 17.92 µs | 55.46 s | 336.72 MB | 6,034,250 ops/s (5,987,891–6,060,525) | 1.12 / 2.91 / 15.23 µs | 51.64 s | 304.55 MB | 2,948,896 ops/s (2,763,809–3,023,493) | 3.14 / 6.53 / 37.38 µs | 109.14 s | 4,253.17 MB | 89 / 108 / 6 | 1.58 MB | 0.18 s | 196 ms | 647 |
| **Rust (LLVM)** | `Arc` + `RwLock` per node | yes | 823,354 ops/s (794,829–826,572) | 1.63 / 3.74 / 14.72 µs | 50.90 s | 154.75 MB | 5,337,099 ops/s (5,295,211–5,380,992) | 1.33 / 3.23 / 15.23 µs | 52.97 s | 160.32 MB | 3,148,756 ops/s (3,114,052–3,152,056) | 3.04 / 6.21 / 23.04 µs | 94.54 s | 2,231.63 MB | — | 0.43 MB | 2.47 s | 232 ms | 859 |
| **Blood 0.0.25** | `Shared` + two `Mutex`es per node | yes | 610,335 ops/s (607,461–611,237) | 1.86 / 4.00 / 15.49 µs | 68.59 s | 173.34 MB | 4,423,302 ops/s (4,390,582–4,432,942) | 1.60 / 3.84 / 17.66 µs | 68.52 s | 218.56 MB | 2,650,634 ops/s (2,644,714–2,663,625) | 3.33 / 6.27 / 28.93 µs | 116.40 s | 2,701.59 MB | — | 0.48 MB | 1.23 s | 1,296 ms | 766 |
| **Rattle (unproved)** | `Arc` + `RwLock` per node | no* | 1,047,694 ops/s (1,036,321–1,060,274) | 1.15 / 2.75 / 12.54 µs | 39.82 s | 166.62 MB | 7,589,586 ops/s (7,570,886–7,597,147) | 1.06 / 2.69 / 14.59 µs | 41.12 s | 196.71 MB | 4,042,796 ops/s (4,038,785–4,052,369) | 2.66 / 4.48 / 23.04 µs | 78.83 s | 2,276.25 MB | — | 0.44 MB | 0.21 s | 43 ms | 859 |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*

The two graphs hold about 100 MB and 2 GB of live data, as measured in Rust (LLVM). Both run the same mix and number of operations. Latency is the time of one walk.

CPU time is user plus system time of the whole process during the measured part, so it includes garbage collection on other CPUs.

Fewest GCs per run: the lowest number of full garbage collections the language started by itself within the measured part of a run, for each column group from left to right.

Code lines: the program's own source in this repository, without blank lines, comments, tests, build files, the standard library or external packages. Formatting styles differ between languages, so small differences mean little.
