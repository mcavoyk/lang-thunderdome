# 01-http-math: HTTP/1.1 JSON Math Server & Load-Generator CLI

- **Target:** `linux-x64` (host: `linux-x64`, 24 CPUs)
- **Timestamp (UTC):** `2026-12-26T04:47:09Z`
- **Runtime runs:** median of `3`

| Target | Safe | Server (rel) | CLI (rel) | Clean build | Dev 1-line inc | Peak RSS | Conc req/s | Math req/s | CLI req/s |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | yes | 6.41 MB | 6.47 MB | 0.55 s | 379 ms | 17.68 MB | 34,139 | 15,102 | 18,458 |
| **Rust (LLVM)** | yes | 0.78 MB | 0.82 MB | 3.72 s | 451 ms | 5.55 MB | 63,929 | 21,530 | 62,958 |
| **Rust (Forge)** | yes | 0.79 MB | 0.84 MB | 0.34 s | 401 ms | 5.48 MB | 66,240 | 21,516 | 62,362 |
| **Blood 0.0.23** | yes | 1.05 MB | 1.97 MB | 0.99 s | 434 ms *(check: 55 ms)* | 5.82 MB | 61,465 | 18,228 | 32,313 |
| **C++ (g++)** | no* | 0.54 MB | 0.55 MB | 1.13 s | 486 ms | 7.59 MB | 40,306 | 17,398 | 39,046 |
| **C++ (ftlc)** | no* | 0.55 MB | 0.65 MB | 0.43 s | 132 ms | 4.41 MB | 41,114 | 17,988 | 40,885 |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*
