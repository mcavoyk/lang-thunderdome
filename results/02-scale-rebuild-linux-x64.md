# 02-scale-rebuild: Multi-Module DAG Incremental Rebuild (64 Modules)

- **Target:** `linux-x64` (host: `linux-x64`, 8 CPUs)
- **Timestamp (UTC):** `2026-12-26T17:42:40Z`
- **Runtime runs:** median of `3`

| Target | Safe | Binary (rel) | Clean Rel | Clean Dev | Leaf Edit | Mid-DAG Edit | Core Edit | Leaf Test Loop |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | yes | 2.30 MB | 3.26 s | 3.35 s | 111 ms | 336 ms | 1,280 ms | 146 ms |
| **Rust (LLVM)** | yes | 0.75 MB | 3.20 s | 1.53 s | 256 ms | 512 ms | 852 ms *(check: 760 ms)* | 232 ms |
| **Rust (Forge)** | yes | 0.81 MB | 1.51 s | 1.82 s | 332 ms | 604 ms | 943 ms | — |
| **Blood 0.0.23** | yes | 0.58 MB | 3.01 s | 1.95 s | 331 ms | 576 ms | 507 ms *(check: 474 ms)* | 253 ms |
| **C++ (Fil-C)** | yes | 6.10 MB | 11.80 s | 5.80 s | 522 ms | 3,135 ms | 6,110 ms | 549 ms |
| **C++ (ftlc)** | no* | 0.50 MB | 0.17 s | 0.13 s | 71 ms | 78 ms | 114 ms | 81 ms |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*
