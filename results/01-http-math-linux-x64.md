# 01-http-math: HTTP/1.1 JSON Math Server & Load-Generator CLI

- **Target:** `linux-x64` (host: `linux-x64`, 24 CPUs)
- **Timestamp (UTC):** `2026-12-26T02:38:12Z`
- **Runtime runs:** median of `3`

| Target | Safe | Server (rel) | CLI (rel) | Clean build | Dev 1-line inc | Peak RSS | Conc req/s | Math req/s | CLI req/s |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | yes | 6.41 MB | 6.47 MB | 0.58 s | 365 ms | 18.69 MB | 33,902 | 16,280 | 18,348 |
| **Rust (LLVM)** | yes | 0.78 MB | 0.82 MB | 9.65 s | 427 ms | 5.43 MB | 63,438 | 20,199 | 64,883 |
| **Rust (Forge)** | yes | 0.79 MB | 0.84 MB | 0.34 s | 496 ms | 5.59 MB | 63,557 | 20,486 | 64,937 |
| **Blood 0.0.23** | yes | 1.25 MB | 2.23 MB | 8.33 s | 880 ms *(check: 106 ms)* | 5.92 MB | 60,956 | 18,837 | 31,864 |
| **C++ (g++)** | no* | 0.02 MB | 0.03 MB | 1.71 s | 458 ms | 4.35 MB | 64,697 | 22,044 | 54,497 |
| **C++ (ftlc)** | no* | 0.06 MB | 0.09 MB | 0.07 s | 17 ms | 0.82 MB | 64,780 | 22,384 | 56,363 |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*
