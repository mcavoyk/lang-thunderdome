# 01-http-math: HTTP/1.1 JSON Math Server & Load-Generator CLI

- **Target:** `linux-x64` (host: `linux-x64`, 24 CPUs)
- **Timestamp (UTC):** `2026-12-26T06:42:08Z`
- **Runtime runs:** median of `3`

| Target | Safe | Server (rel) | CLI (rel) | Clean build | Dev 1-line inc | Peak RSS | Conc req/s | Math req/s | CLI req/s |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | yes | 5.34 MB | 3.16 MB | 0.53 s | 350 ms | 22.08 MB | 59,343 | 18,126 | 57,694 |
| **Rust (LLVM)** | yes | 0.78 MB | 0.82 MB | 3.67 s | 428 ms | 5.52 MB | 66,028 | 22,073 | 62,101 |
| **Rust (Forge)** | yes | 0.79 MB | 0.84 MB | 0.30 s | 400 ms | 5.80 MB | 63,960 | 21,734 | 61,131 |
| **Blood 0.0.23** | yes | 1.05 MB | 1.97 MB¹ | 1.01 s | 433 ms *(check: 56 ms)* | 7.15 MB | 57,982 | 21,013 | 31,991¹ |
| **C++ (Fil-C)** | yes | 5.47 MB | 5.57 MB | 1.47 s | 888 ms | 18.95 MB | 62,640 | 21,947 | 60,833 |
| **C++ (ftlc)** | no* | 0.17 MB | 0.18 MB | 0.53 s | 250 ms | 1.16 MB | 67,325 | 21,851 | 69,981 |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*

**¹ Blood CLI (`pkg/http` `Client.Reactor`):** Known upstream client bottlenecks currently tracked — [unconditional TLS linking (+1.0 MB)](../findings/blood/01-client-reactor-links-tls-for-cleartext.md) ([anomalyco/blood#6899](https://github.com/anomalyco/blood/issues/6899)), [~27 per-request heap allocations](../findings/blood/02-client-reactor-per-request-allocations.md) ([anomalyco/blood#6905](https://github.com/anomalyco/blood/issues/6905)), and [shared `Mutex<ReactorHub>` contention](../findings/blood/03-client-reactor-shared-mutex-contention.md) ([anomalyco/blood#5633](https://github.com/anomalyco/blood/issues/5633)).
