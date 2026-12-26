# 01-http-math: HTTP/1.1 JSON Math Server & Load-Generator CLI

- **Target:** `linux-x64` (host: `linux-x64`, 24 CPUs)
- **Timestamp (UTC):** `2026-12-26T06:45:56Z`
- **Runtime runs:** median of `3`

| Target | Safe | Server (rel) | CLI (rel) | Clean build | Dev 1-line inc | Peak RSS | Conc req/s | Math req/s | CLI req/s |
| :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27 (net/http)** | yes | 6.41 MB | 6.47 MB | 0.63 s | 374 ms | 17.39 MB | 33,541 | 15,631 | 18,420 |
| **Go 1.27 (gnet)** | yes | 5.34 MB | 3.16 MB | 0.54 s | 395 ms | 27.33 MB | 55,020 | 19,924 | 57,976 |
| **Rust (LLVM)** | yes | 0.78 MB | 0.82 MB | 3.80 s | 441 ms | 5.59 MB | 66,161 | 20,285 | 62,147 |
| **Rust (Forge)** | yes | 0.79 MB | 0.84 MB | 0.29 s | 409 ms | 5.75 MB | 66,702 | 21,223 | 63,074 |
| **Blood 0.0.23** | yes | 1.05 MB | 1.97 MB¹ | 1.00 s | 529 ms *(check: 58 ms)* | 7.10 MB | 59,603 | 20,926 | 30,650¹ |
| **C++ (Fil-C)** | yes | 5.47 MB | 5.57 MB | 1.53 s | 937 ms | 18.55 MB | 61,426 | 20,829 | 66,338 |
| **C++ (ftlc)** | no* | 0.17 MB | 0.18 MB | 0.54 s | 253 ms | 1.16 MB | 63,191 | 22,116 | 71,293 |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*

**¹ Blood CLI (`pkg/http` `Client.Reactor`):** Known upstream client bottlenecks currently tracked — [unconditional TLS linking (+1.0 MB)](../findings/blood/01-client-reactor-links-tls-for-cleartext.md) ([anomalyco/blood#6899](https://github.com/anomalyco/blood/issues/6899)), [~27 per-request heap allocations](../findings/blood/02-client-reactor-per-request-allocations.md) ([anomalyco/blood#6905](https://github.com/anomalyco/blood/issues/6905)), and [shared `Mutex<ReactorHub>` contention](../findings/blood/03-client-reactor-shared-mutex-contention.md) ([anomalyco/blood#5633](https://github.com/anomalyco/blood/issues/5633)).
