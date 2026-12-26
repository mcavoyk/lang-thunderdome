# 01-http-math: HTTP/1.1 JSON Math Server & Load-Generator CLI

- **Target:** `linux-x64` (host: `linux-x64`, 24 CPUs)
- **Timestamp (UTC):** `2026-12-26T04:39:33Z`
- **Runtime runs:** median of `3`

| Target | Safe | Server (rel) | CLI (rel) | Clean build | Dev 1-line inc | Peak RSS | Conc req/s | Math req/s | CLI req/s |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | yes | 6.41 MB | 6.47 MB | 0.55 s | 379 ms | 17.68 MB | 34,139 | 15,102 | 18,458 |
| **Rust (LLVM)** | yes | 0.78 MB | 0.82 MB | 3.72 s | 451 ms | 5.55 MB | 63,929 | 21,530 | 62,958 |
| **Rust (Forge)** | yes | 0.79 MB | 0.84 MB | 0.34 s | 401 ms | 5.48 MB | 66,240 | 21,516 | 62,362 |
| **Blood 0.0.23** | yes | 1.05 MB | 1.97 MB | 0.99 s | 434 ms *(check: 55 ms)* | 5.82 MB | 61,465 | 18,228 | 32,313 |
| **C++ (g++)** | no* | 0.44 MB | 0.52 MB | 21.74 s | 4,925 ms | 7.50 MB | 43,129 | 17,968 | 41,022 |
| **C++ (ftlc)** | no* | 0.55 MB | 0.63 MB | 0.40 s | 127 ms | 4.41 MB | 42,345 | 17,876 | 39,647 |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*
