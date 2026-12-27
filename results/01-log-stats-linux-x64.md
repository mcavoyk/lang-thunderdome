# 01-log-stats: Parallel Log Statistics

- **Target:** `linux-x64` (host: `linux-x64`, 8 CPUs)
- **Timestamp (UTC):** `2026-12-27T19:06:36Z` *(latest run; rows were measured at different times, see the last column)*
- **Runtime runs:** median of `5`

| Target | Safe | 1 CPU (min–max) | 8 CPUs (min–max) | Speedup | CPU time, 1 CPU | CPU time, 8 CPUs | Peak RSS, 8 CPUs | Binary (rel) | Clean build | Dev 1-line inc | Measured (UTC) |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | yes | 714 MB/s (690–719) | 4,158 MB/s (4,058–4,325) | 5.83x | 5.73 s | 7.48 s | 14.57 MB | 1.64 MB | 0.19 s | 198 ms | 2026-12-27 18:49 |
| **Rust (LLVM)** | yes | 627 MB/s (625–640) | 4,337 MB/s (4,260–4,378) | 6.92x | 6.45 s | 7.45 s | 10.93 MB | 0.38 MB | 2.55 s | 278 ms | 2026-12-27 18:49 |
| **Rust (Forge)** | yes | 694 MB/s (684–724) | 4,988 MB/s (4,958–5,022) | 7.18x | 5.78 s | 6.46 s | 11.11 MB | 0.41 MB | 0.39 s | 342 ms | 2026-12-27 18:49 |
| **Blood 0.0.25** | yes | 643 MB/s (641–648) | 4,391 MB/s (4,380–4,489) | 6.83x | 6.37 s | 7.39 s | 13.12 MB | 0.51 MB | 1.82 s | 344 ms *(check: 48 ms)* | 2026-12-27 19:06 |
| **C++ (Fil-C)** | yes | 181 MB/s (179–182) | 969 MB/s (955–981) | 5.36x | 22.64 s | 31.99 s | 214.20 MB | 0.37 MB | 3.71 s | 792 ms | 2026-12-27 18:49 |
| **C++ (ftlc)** | no* | 766 MB/s (671–768) | 4,839 MB/s (4,423–5,074) | 6.31x | 5.34 s | 6.70 s | 9.38 MB | 0.10 MB | 0.09 s | 56 ms | 2026-12-27 18:49 |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*
