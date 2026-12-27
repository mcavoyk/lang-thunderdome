# 01-log-stats: Parallel Log Statistics

- **Target:** `linux-x64` (host: `linux-x64`, 8 CPUs)
- **Timestamp (UTC):** `2026-12-27T18:49:55Z`
- **Runtime runs:** median of `5`

| Target | Safe | 1 CPU (min–max) | 8 CPUs (min–max) | Speedup | CPU time, 1 CPU | CPU time, 8 CPUs | Peak RSS, 8 CPUs | Binary (rel) | Clean build | Dev 1-line inc |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | yes | 714 MB/s (690–719) | 4,158 MB/s (4,058–4,325) | 5.83x | 5.73 s | 7.48 s | 14.57 MB | 1.64 MB | 0.19 s | 198 ms |
| **Rust (LLVM)** | yes | 627 MB/s (625–640) | 4,337 MB/s (4,260–4,378) | 6.92x | 6.45 s | 7.45 s | 10.93 MB | 0.38 MB | 2.55 s | 278 ms |
| **Rust (Forge)** | yes | 694 MB/s (684–724) | 4,988 MB/s (4,958–5,022) | 7.18x | 5.78 s | 6.46 s | 11.11 MB | 0.41 MB | 0.39 s | 342 ms |
| **Blood 0.0.25** | yes | 636 MB/s (629–639) | 4,248 MB/s (4,171–4,291) | 6.68x | 6.44 s | 7.65 s | 13.10 MB | 0.51 MB | 2.44 s | 349 ms *(check: 50 ms)* |
| **C++ (Fil-C)** | yes | 181 MB/s (179–182) | 969 MB/s (955–981) | 5.36x | 22.64 s | 31.99 s | 214.20 MB | 0.37 MB | 3.71 s | 792 ms |
| **C++ (ftlc)** | no* | 766 MB/s (671–768) | 4,839 MB/s (4,423–5,074) | 6.31x | 5.34 s | 6.70 s | 9.38 MB | 0.10 MB | 0.09 s | 56 ms |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*
