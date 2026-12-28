# 02-scale-rebuild: Multi-Module DAG Incremental Rebuild (256 Modules)

- **Target:** `linux-x64` (host: `linux-x64`, 8 CPUs)
- **Timestamp (UTC):** `2026-12-28T01:39:59Z` *(latest run; rows were measured at different times, see the last column)*
- **Runtime runs:** median of `3`

| Target | Safe | Binary (rel) | Clean Rel | Clean Dev | Leaf Edit | Mid Body | Core Body | Core API | Leaf Test | Measured (UTC) |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | yes | 4.84 MB | 5.13 s | 5.52 s | 155 ms | 164 ms | 148 ms | 4,472 ms | 171 ms | 2026-12-27 16:49 |
| **Rust (LLVM)** | yes | 2.26 MB | 5.95 s | 4.59 s | 362 ms | 1,057 ms | 1,857 ms | 2,091 ms *(check: 1,809 ms)* | 319 ms | 2026-12-27 16:49 |
| **Rust (Forge)** | yes | 2.50 MB | 2.71 s | 3.09 s | 406 ms | 1,180 ms | 2,143 ms | 2,211 ms | 380 ms | 2026-12-27 16:49 |
| **Blood 0.0.25** | yes | 1.75 MB | 7.60 s | 3.37 s | 613 ms | 505 ms | 1,196 ms | 1,739 ms *(check: 136 ms)* | 368 ms | 2026-12-28 01:39 |
| **C++ (Fil-C)** | yes | 26.18 MB | 38.52 s | 14.83 s | 1,059 ms | 1,019 ms | 730 ms | 14,858 ms | 1,068 ms | 2026-12-27 16:49 |
| **C++ (ftlc)** | no* | 2.20 MB | 0.69 s | 0.53 s | 316 ms | 322 ms | 301 ms | 476 ms | 300 ms | 2026-12-27 16:49 |
| **Rattle (unproved, session)** | no* | 1.81 MB | 0.72 s | 0.51 s | 1.6 ms | 1.6 ms | 0.8 ms | 26 ms | 128 ms | 2026-12-28 01:39 |
| **Rattle (proved)** | yes | 1.81 MB | 180.46 s | 185.79 s | 22,604 ms | 21,066 ms | 12,847 ms | 177,057 ms | 28,130 ms | 2026-12-28 01:19 |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*
