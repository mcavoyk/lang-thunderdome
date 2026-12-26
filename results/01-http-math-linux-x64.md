# 01-http-math: HTTP/1.1 JSON Math Server & Load-Generator CLI

- **Target:** `linux-x64` (host: `linux-x64`, 24 CPUs)
- **Timestamp (UTC):** `2026-12-26T06:26:56Z`
- **Runtime runs:** median of `3`

| Target | Safe | Server (rel) | CLI (rel) | Clean build | Dev 1-line inc | Peak RSS | Conc req/s | Math req/s | CLI req/s |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | yes | 6.41 MB | 6.47 MB | 0.60 s | 346 ms | 17.93 MB | 34,509 | 16,975 | 18,609 |
| **Rust (LLVM)** | yes | 0.78 MB | 0.82 MB | 3.78 s | 472 ms | 5.41 MB | 64,032 | 20,816 | 62,115 |
| **Rust (Forge)** | yes | 0.79 MB | 0.84 MB | 0.31 s | 415 ms | 5.60 MB | 63,165 | 21,884 | 61,131 |
| **Blood 0.0.23** | yes | 1.05 MB | 1.97 MB¹ | 1.05 s | 599 ms *(check: 204 ms)* | 7.12 MB | 62,372 | 20,001 | 33,665¹ |
| **C++ (Fil-C)** | yes | 5.47 MB | 5.57 MB | 1.53 s | 905 ms | 18.98 MB | 65,421 | 21,977 | 63,272 |
| **C++ (ftlc)** | no* | 0.17 MB | 0.18 MB | 0.53 s | 250 ms | 1.16 MB | 64,327 | 22,735 | 65,412 |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*

**¹ Blood CLI (`pkg/http` `Client.Reactor`):** Known upstream client bottlenecks currently tracked — [unconditional TLS linking (+1.0 MB)](../findings/blood/01-client-reactor-links-tls-for-cleartext.md) ([anomalyco/blood#6899](https://github.com/anomalyco/blood/issues/6899)), [~27 per-request heap allocations](../findings/blood/02-client-reactor-per-request-allocations.md) ([anomalyco/blood#6905](https://github.com/anomalyco/blood/issues/6905)), and [shared `Mutex<ReactorHub>` contention](../findings/blood/03-client-reactor-shared-mutex-contention.md) ([anomalyco/blood#5633](https://github.com/anomalyco/blood/issues/5633)).
