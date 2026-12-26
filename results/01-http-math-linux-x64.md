# 01-http-math: HTTP/1.1 JSON Math Server & Load-Generator CLI

- **Target:** `linux-x64` (host: `linux-x64`, 24 CPUs)
- **Timestamp (UTC):** `2026-12-26T06:03:18Z`
- **Runtime runs:** median of `3`

| Target | Safe | Server (rel) | CLI (rel) | Clean build | Dev 1-line inc | Peak RSS | Conc req/s | Math req/s | CLI req/s |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | yes | 6.41 MB | 6.47 MB | 0.92 s | 381 ms | 17.64 MB | 34,151 | 15,508 | 18,436 |
| **Rust (LLVM)** | yes | 0.78 MB | 0.82 MB | 3.83 s | 444 ms | 5.63 MB | 65,197 | 21,034 | 64,791 |
| **Rust (Forge)** | yes | 0.79 MB | 0.84 MB | 0.39 s | 496 ms | 5.39 MB | 68,408 | 21,667 | 61,093 |
| **Blood 0.0.23** | yes | 1.05 MB | 1.97 MB¹ | 4.30 s | 437 ms *(check: 109 ms)* | 7.13 MB | 62,482 | 19,306 | 35,314¹ |
| **C++ (g++)** | no* | 0.57 MB | 0.57 MB | 5.09 s | 314 ms | 4.95 MB | 64,478 | 19,963 | 64,581 |
| **C++ (ftlc)** | no* | 0.17 MB | 0.18 MB | 0.64 s | 228 ms | 1.16 MB | 66,663 | 21,724 | 64,014 |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*

**¹ Blood CLI (`pkg/http` `Client.Reactor`):** Known upstream client bottlenecks currently tracked — [unconditional TLS linking (+1.0 MB)](../findings/blood/01-client-reactor-links-tls-for-cleartext.md) ([anomalyco/blood#6899](https://github.com/anomalyco/blood/issues/6899)), [~27 per-request heap allocations](../findings/blood/02-client-reactor-per-request-allocations.md) ([anomalyco/blood#6905](https://github.com/anomalyco/blood/issues/6905)), and [shared `Mutex<ReactorHub>` contention](../findings/blood/03-client-reactor-shared-mutex-contention.md) ([anomalyco/blood#5633](https://github.com/anomalyco/blood/issues/5633)).

