# 02-scale-rebuild: Multi-Module DAG Incremental Rebuild (256 Modules)

- **Target:** `linux-x64` (host: `linux-x64`, 8 CPUs)
- **Timestamp (UTC):** `2026-12-27T16:49:50Z`
- **Runtime runs:** median of `3`

| Target | Safe | Binary (rel) | Clean Rel | Clean Dev | Leaf Edit | Mid Body | Core Body | Core API | Leaf Test |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | yes | 4.84 MB | 5.13 s | 5.52 s | 155 ms | 164 ms | 148 ms | 4,472 ms | 171 ms |
| **Rust (LLVM)** | yes | 2.26 MB | 5.95 s | 4.59 s | 362 ms | 1,057 ms | 1,857 ms | 2,091 ms *(check: 1,809 ms)* | 319 ms |
| **Rust (Forge)** | yes | 2.50 MB | 2.71 s | 3.09 s | 406 ms | 1,180 ms | 2,143 ms | 2,211 ms | 380 ms |
| **Blood 0.0.25** | yes | 1.83 MB | 7.05 s | 3.67 s | 687 ms | 587 ms | 1,224 ms | 1,813 ms *(check: 245 ms)* | 305 ms |
| **C++ (Fil-C)** | yes | 26.18 MB | 38.52 s | 14.83 s | 1,059 ms | 1,019 ms | 730 ms | 14,858 ms | 1,068 ms |
| **C++ (ftlc)** | no* | 2.20 MB | 0.69 s | 0.53 s | 316 ms | 322 ms | 301 ms | 476 ms | 300 ms |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*
