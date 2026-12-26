# 01-http-math: HTTP/1.1 JSON Math Server & Load-Generator CLI

- **Target:** `linux-x64` (host: `linux-x64`, 24 CPUs)
- **Timestamp (UTC):** `2026-12-26T02:52:00Z`
- **Runtime runs:** median of `3`

| Target | Safe | Server (rel) | CLI (rel) | Clean build | Dev 1-line inc | Peak RSS | Conc req/s | Math req/s | CLI req/s |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | yes | 6.41 MB | 6.47 MB | 0.57 s | 344 ms | 17.74 MB | 34,958 | 16,836 | 18,260 |
| **Rust (LLVM)** | yes | 0.78 MB | 0.82 MB | 9.23 s | 469 ms | 5.46 MB | 67,088 | 22,039 | 62,418 |
| **Rust (Forge)** | yes | 0.79 MB | 0.84 MB | 0.34 s | 441 ms | 5.39 MB | 65,904 | 21,956 | 62,399 |
| **Blood 0.0.23** | yes | 1.25 MB | 2.23 MB | 5.57 s | 948 ms *(check: 204 ms)* | 5.88 MB | 64,970 | 20,099 | 36,538 |
| **C++ (g++)** | no* | 0.44 MB | 0.52 MB | 20.73 s | 4,834 ms | 7.47 MB | 43,002 | 18,705 | 38,268 |
| **C++ (ftlc)** | no* | 0.55 MB | 0.63 MB | 0.37 s | 129 ms | 4.41 MB | 42,950 | 19,232 | 41,462 |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*
