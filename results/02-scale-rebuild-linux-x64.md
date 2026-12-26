# 02-scale-rebuild: Multi-Module DAG Incremental Rebuild (256 Modules)

- **Target:** `linux-x64` (host: `linux-x64`, 8 CPUs)
- **Timestamp (UTC):** `2026-12-26T18:31:52Z`
- **Runtime runs:** median of `3`

| Target | Safe | Binary (rel) | Clean Rel | Clean Dev | Leaf Edit | Mid Body | Core Body | Core API | Leaf Test |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | yes | 4.84 MB | 5.76 s | 5.72 s | 154 ms | 156 ms | 144 ms | 4,721 ms | 187 ms |
| **Rust (LLVM)** | yes | 2.26 MB | 6.36 s | 4.64 s | 365 ms | 1,023 ms | 1,837 ms | 1,835 ms *(check: 1,749 ms)* | 332 ms |
| **Rust (Forge)** | yes | 2.50 MB | 2.82 s | 3.24 s | 434 ms | 1,125 ms | 2,052 ms | 2,043 ms | 381 ms |
| **Blood 0.0.23** | yes | 1.81 MB | 7.46 s | 3.85 s | 653 ms | 546 ms | 1,168 ms | 691 ms *(check: 598 ms)* | 270 ms |
| **C++ (Fil-C)** | yes | 26.18 MB | 41.60 s | 15.54 s | 1,127 ms | 1,101 ms | 741 ms | 14,378 ms | 1,075 ms |
| **C++ (ftlc)** | no* | 2.20 MB | 0.74 s | 0.52 s | 315 ms | 295 ms | 300 ms | 474 ms | 326 ms |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*
