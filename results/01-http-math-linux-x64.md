# 01-http-math: HTTP/1.1 JSON Math Server & Load-Generator CLI

- **Target:** `linux-x64` (host: `linux-x64`, 24 CPUs)
- **Timestamp (UTC):** `2026-12-27T16:33:17Z`
- **Runtime runs:** median of `3`

| Target | Safe | Server (rel) | CLI (rel) | Clean build | Dev 1-line inc | Peak RSS | Conc req/s | Math req/s | CLI req/s |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27 (net/http)** | yes | 6.41 MB | 6.47 MB | 0.57 s | 384 ms | 17.62 MB | 35,563 | 16,467 | 19,060 |
| **Go 1.27 (gnet)** | yes | 5.34 MB | 3.16 MB | 0.48 s | 405 ms | 23.57 MB | 64,665 | 20,889 | 56,700 |
| **Rust (LLVM)** | yes | 0.78 MB | 0.82 MB | 3.97 s | 418 ms | 5.68 MB | 69,394 | 22,144 | 65,214 |
| **Rust (Forge)** | yes | 0.79 MB | 0.84 MB | 0.31 s | 409 ms | 5.63 MB | 65,353 | 22,135 | 63,470 |
| **Blood 0.0.25** | yes | 0.96 MB | 1.84 MB¹ | 1.09 s | 542 ms *(check: 58 ms)* | 6.73 MB | 48,587 | 22,392 | 32,922¹ |
| **C++ (Fil-C)** | yes | 5.47 MB | 5.57 MB | 1.64 s | 952 ms | 18.41 MB | 65,265 | 24,522 | 58,069 |
| **C++ (ftlc)** | no* | 0.17 MB | 0.18 MB | 0.54 s | 232 ms | 1.16 MB | 64,075 | 20,184 | 59,637 |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*

**¹ Blood CLI (`pkg/http` `Client.Reactor`):** Known upstream client bottlenecks currently tracked — [unconditional TLS linking (+1.0 MB)](../findings/blood/01-client-reactor-links-tls-for-cleartext.md) ([anomalyco/blood#6899](https://github.com/anomalyco/blood/issues/6899)), [~27 per-request heap allocations](../findings/blood/02-client-reactor-per-request-allocations.md) ([anomalyco/blood#6905](https://github.com/anomalyco/blood/issues/6905)), and [shared `Mutex<ReactorHub>` contention](../findings/blood/03-client-reactor-shared-mutex-contention.md) ([anomalyco/blood#5633](https://github.com/anomalyco/blood/issues/5633)).
