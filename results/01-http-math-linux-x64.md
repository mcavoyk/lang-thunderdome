# 01-http-math: HTTP/1.1 JSON Math Server & Load-Generator CLI

- **Target:** `linux-x64` (host: `linux-x64`, 24 CPUs)
- **Timestamp (UTC):** `2026-12-26T06:32:30Z`
- **Runtime runs:** median of `3`

| Target | Safe | Server (rel) | CLI (rel) | Clean build | Dev 1-line inc | Peak RSS | Conc req/s | Math req/s | CLI req/s |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | yes | 5.77 MB | 6.40 MB | 0.60 s | 373 ms | 12.88 MB | 42,691 | 19,400 | 40,660 |
| **Rust (LLVM)** | yes | 0.78 MB | 0.82 MB | 3.81 s | 475 ms | 5.63 MB | 60,836 | 20,840 | 65,158 |
| **Rust (Forge)** | yes | 0.79 MB | 0.84 MB | 0.31 s | 420 ms | 5.66 MB | 63,078 | 20,552 | 61,990 |
| **Blood 0.0.23** | yes | 1.05 MB | 1.97 MB¹ | 1.05 s | 441 ms *(check: 59 ms)* | 7.07 MB | 59,150 | 21,027 | 31,023¹ |
| **C++ (Fil-C)** | yes | 5.47 MB | 5.57 MB | 1.53 s | 925 ms | 18.58 MB | 63,721 | 22,464 | 61,590 |
| **C++ (ftlc)** | no* | 0.17 MB | 0.18 MB | 0.54 s | 247 ms | 1.16 MB | 63,741 | 21,899 | 65,742 |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*

**¹ Blood CLI (`pkg/http` `Client.Reactor`):** Known upstream client bottlenecks currently tracked — [unconditional TLS linking (+1.0 MB)](../findings/blood/01-client-reactor-links-tls-for-cleartext.md) ([anomalyco/blood#6899](https://github.com/anomalyco/blood/issues/6899)), [~27 per-request heap allocations](../findings/blood/02-client-reactor-per-request-allocations.md) ([anomalyco/blood#6905](https://github.com/anomalyco/blood/issues/6905)), and [shared `Mutex<ReactorHub>` contention](../findings/blood/03-client-reactor-shared-mutex-contention.md) ([anomalyco/blood#5633](https://github.com/anomalyco/blood/issues/5633)).
