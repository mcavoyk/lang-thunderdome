# 01-http-math: HTTP/1.1 JSON Math Server & Load-Generator CLI

- **Target:** `linux-x64` (host: `linux-x64`, 24 CPUs)
- **Timestamp (UTC):** `2026-12-26T02:19:51Z`
- **Runtime runs:** median of `3`

| Target | Safe | Server (rel) | CLI (rel) | Clean build | Dev 1-line inc | Peak RSS | Conc req/s | Math req/s | CLI req/s |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | yes | 6.41 MB | 6.47 MB | 0.59 s | 347 ms | 18.17 MB | 35,284 | 15,900 | 16,854 |
| **Rust (LLVM)** | yes | 0.78 MB | 0.82 MB | 10.22 s | 419 ms | 5.57 MB | 63,062 | 21,629 | 52,615 |
| **Rust (Forge)** | yes | 0.79 MB | 0.84 MB | 0.39 s | 426 ms | 5.70 MB | 63,851 | 21,219 | 52,770 |
| **Blood 0.0.23** | yes | 1.35 MB | 2.23 MB | 6.12 s | 890 ms *(check: 60 ms)* | 5.67 MB | 23,308 | 13,378 | 27,818 |
| **C++ (g++)** | no* | 0.02 MB | 0.03 MB | 1.74 s | 460 ms | 4.32 MB | 48,386 | 17,888 | 49,936 |
| **C++ (ftlc)** | no* | 0.06 MB | 0.09 MB | 0.08 s | 27 ms | 0.81 MB | 53,338 | 19,599 | 46,906 |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*
