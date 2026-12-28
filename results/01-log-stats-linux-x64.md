# 01-log-stats: Parallel Log Statistics

- **Target:** `linux-x64` (host: `linux-x64`, 8 CPUs)
- **Timestamp (UTC):** `2026-12-28T02:21:37Z` *(latest run; rows were measured at different times, see the last column)*
- **Runtime runs:** median of `5`

| Target | Safe | 1 CPU (min–max) | 8 CPUs (min–max) | Speedup | CPU time, 1 CPU | CPU time, 8 CPUs | Peak RSS, 8 CPUs | Binary (rel) | Clean build | Dev 1-line inc | Measured (UTC) |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | yes | 686 MB/s (681–695) | 3,998 MB/s (3,792–4,073) | 5.82x | 5.96 s | 8.02 s | 14.37 MB | 1.64 MB | 0.19 s | 193 ms | 2026-12-28 02:21 |
| **Rust (LLVM)** | yes | 626 MB/s (618–636) | 4,224 MB/s (4,066–4,266) | 6.75x | 6.54 s | 7.63 s | 11.05 MB | 0.38 MB | 2.63 s | 304 ms | 2026-12-28 02:16 |
| **Rust (Forge)** | yes | 686 MB/s (672–691) | 4,702 MB/s (4,651–4,720) | 6.86x | 5.97 s | 6.87 s | 10.95 MB | 0.42 MB | 0.42 s | 364 ms | 2026-12-28 02:16 |
| **Blood 0.0.25** | yes | 614 MB/s (594–620) | 4,149 MB/s (4,038–4,181) | 6.76x | 6.65 s | 7.83 s | 12.90 MB | 0.49 MB | 2.01 s | 371 ms *(check: 47 ms)* | 2026-12-28 02:21 |
| **C++ (Fil-C)** | yes | 177 MB/s (173–177) | 950 MB/s (945–960) | 5.37x | 23.13 s | 32.68 s | 208.42 MB | 0.37 MB | 3.98 s | 907 ms | 2026-12-28 02:21 |
| **C++ (ftlc)** | no* | 766 MB/s (671–768) | 4,839 MB/s (4,423–5,074) | 6.31x | 5.34 s | 6.70 s | 9.38 MB | 0.10 MB | 0.09 s | 56 ms | 2026-12-27 18:49 |
| **Rattle (unproved)** | no* | 715 MB/s (714–717) | 4,590 MB/s (4,447–4,876) | 6.42x | 5.73 s | 7.08 s | 9.98 MB | 0.26 MB | 0.21 s | 39 ms | 2026-12-28 02:16 |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*
