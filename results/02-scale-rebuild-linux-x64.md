# 02-scale-rebuild: Multi-Module DAG Incremental Rebuild (64 Modules)

- **Target:** `linux-x64` (host: `linux-x64`, 8 CPUs)
- **Timestamp (UTC):** `2026-12-26T17:09:32Z`
- **Runtime runs:** median of `3`

| Target | Safe | Binary (rel) | Clean Rel | Clean Dev | Leaf Edit | Mid-DAG Edit | Core Edit | Leaf Test Loop |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Rust (LLVM)** | yes | 0.75 MB | 2.97 s | 1.48 s | 248 ms | 487 ms | 788 ms *(check: 788 ms)* | 237 ms |
| **Rust (Forge)** | yes | 0.81 MB | 0.18 s | 0.21 s | 325 ms | 615 ms | 1,025 ms | — |
| **Blood 0.0.23** | yes | 0.58 MB | 0.27 s | 0.64 s | 787 ms | 697 ms | 681 ms *(check: 512 ms)* | 750 ms |
| **Go 1.27** | yes | 2.31 MB | 2.90 s | 3.07 s | 115 ms | 328 ms | 1,278 ms | 134 ms |
| **C++ (Fil-C)** | yes | 6.10 MB | 10.48 s | 5.94 s | 541 ms | 3,281 ms | 6,170 ms | 547 ms |
| **C++ (ftlc)** | no* | 0.50 MB | 0.16 s | 0.13 s | 64 ms | 77 ms | 117 ms | 72 ms |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*
