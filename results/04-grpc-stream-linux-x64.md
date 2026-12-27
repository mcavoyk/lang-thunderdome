# 04-grpc-stream: gRPC Server over HTTP/2

- **Target:** `linux-x64` (host: `linux-x64`, 8 CPUs)
- **Timestamp (UTC):** `2026-12-27T20:06:13Z`
- **Runtime runs:** median of `5`

| Target | Library | Safe | Simple (min–max) | Simple p50 / p99 / p99.9 | Simple peak RSS | Streaming (min–max) | Streaming p50 / p99 / p99.9 | Streaming peak RSS | Large 16 KB (min–max) | Large 16 KB p50 / p99 / p99.9 | Large 16 KB peak RSS | Large 256 KB (min–max) | Large 256 KB p50 / p99 / p99.9 | Large 256 KB peak RSS | Binary (rel) | Clean build | Dev 1-line inc |
| :--- | :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | grpc-go 1.86.0, protobuf-go 1.36.12 | yes | 129,937 req/s (127,365–131,848) | 1,824 / 4,291 / 6,796 µs | 20.54 MB | 974,029 msg/s (934,410–1,008,529) | 162,826 / 194,360 / 243,903 µs | 67.93 MB | 4,002 req/s (3,976–4,128) | 6,968 / 23,214 / 31,398 µs | 21.36 MB | 430 req/s (423–435) | 71,561 / 160,728 / 202,062 µs | 92.36 MB | 10.68 MB | 0.59 s | 567 ms |
| **Rust (LLVM)** | tonic 0.14.11, prost 0.14.6 | yes | 137,711 req/s (120,532–145,943) | 1,730 / 3,874 / 4,662 µs | 7.44 MB | 3,725,698 msg/s (3,679,121–3,924,683) | 42,109 / 48,981 / 55,077 µs | 15.11 MB | 9,519 req/s (9,396–10,292) | 3,345 / 6,732 / 7,758 µs | 6.40 MB | 899 req/s (869–914) | 31,570 / 120,927 / 217,999 µs | 22.31 MB | 1.70 MB | 6.93 s | 458 ms |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*

Latency is measured at full load: `h2load` starts a new call as soon as one finishes. For streaming it is the time for a whole stream of 2,500 messages.
