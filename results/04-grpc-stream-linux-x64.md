# 04-grpc-stream: gRPC Server over HTTP/2

- **Target:** `linux-x64` (host: `linux-x64`, 8 CPUs)
- **Timestamp (UTC):** `2026-12-27T23:59:38Z` *(latest run; rows were measured at different times, see the last column)*
- **Runtime runs:** median of `5`

| Target | Library | Safe | Simple (min–max) | Simple p50 / p99 / p99.9 | Simple peak RSS | Streaming (min–max) | Streaming p50 / p99 / p99.9 | Streaming peak RSS | Large 16 KB (min–max) | Large 16 KB p50 / p99 / p99.9 | Large 16 KB peak RSS | Large 256 KB (min–max) | Large 256 KB p50 / p99 / p99.9 | Large 256 KB peak RSS | Binary (rel) | Clean build | Dev 1-line inc | Measured (UTC) |
| :--- | :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | grpc-go 1.86.0, protobuf-go 1.36.12 | yes | 123,789 req/s (117,290–128,251) | 1,907 / 4,650 / 7,866 µs | 20.74 MB | 970,545 msg/s (947,193–974,912) | 163,237 / 198,061 / 230,556 µs | 72.60 MB | 3,814 req/s (3,742–3,949) | 7,449 / 24,437 / 33,369 µs | 22.11 MB | 416 req/s (400–420) | 73,458 / 168,365 / 217,745 µs | 92.25 MB | 10.68 MB | 0.58 s | 572 ms | 2026-12-27 22:49 |
| **Rust (LLVM)** | tonic 0.14.11, prost 0.14.6 | yes | 121,529 req/s (114,834–150,782) | 1,973 / 4,445 / 5,418 µs | 7.54 MB | 3,354,634 msg/s (3,158,528–3,529,314) | 46,845 / 59,922 / 69,958 µs | 15.48 MB | 8,378 req/s (7,700–9,965) | 3,747 / 7,987 / 9,894 µs | 6.34 MB | 812 req/s (758–829) | 37,752 / 107,282 / 194,947 µs | 22.11 MB | 1.70 MB | 7.73 s | 465 ms | 2026-12-27 22:49 |
| **Rust, tuned (LLVM)** | connectrpc 0.10.0, buffa 0.9.2, hyper 1.13.1, mimalloc 0.1.52 | yes | 282,085 req/s (218,014–298,654) | 785 / 1,852 / 3,008 µs | 17.68 MB | 2,950,529 msg/s (2,526,352–3,026,664) | 52,278 / 87,598 / 97,142 µs | 27.68 MB | 22,072 req/s (20,629–22,472) | 1,374 / 3,024 / 3,979 µs | 13.67 MB | 1,925 req/s (1,854–2,006) | 14,466 / 47,159 / 62,324 µs | 57.77 MB | 1.73 MB | 8.81 s | 477 ms | 2026-12-27 23:59 |
| **Blood 0.0.25** | http, grpc and proto packages 0.0.25 | yes | 405,732 req/s (398,795–454,355) | 505 / 1,019 / 1,342 µs | 3.52 MB | 4,342,391 msg/s (4,097,856–4,387,362) | 36,452 / 44,848 / 49,484 µs | 15.27 MB | 19,165 req/s (18,808–19,432) | 1,452 / 4,026 / 5,117 µs | 4.89 MB | 1,323 req/s (1,230–1,351) | 23,968 / 28,828 / 32,310 µs | 13.76 MB | 1.02 MB | 4.41 s | 630 ms | 2026-12-27 22:49 |
| **C++ (Fil-C)** | nghttp2 1.72.0, protobuf 3.21.12 | yes | 167,822 req/s (161,056–171,878) | 1,285 / 3,915 / 5,818 µs | 64.22 MB | 2,191,528 msg/s (1,856,279–2,358,682) | 72,385 / 89,528 / 94,443 µs | 79.58 MB | 4,407 req/s (3,754–4,683) | 6,225 / 17,344 / 20,185 µs | 82.84 MB | 248 req/s (245–253) | 128,670 / 146,580 / 153,123 µs | 102.31 MB | 13.89 MB | 14.51 s | 1,011 ms | 2026-12-27 22:49 |
| **C++ (ftlc)** | nghttp2 1.72.0, protobuf 3.21.12 | no* | 446,976 req/s (443,738–467,063) | 464 / 836 / 1,104 µs | 1.91 MB | 4,118,842 msg/s (3,954,852–4,317,252) | 38,454 / 44,320 / 48,012 µs | 18.32 MB | 16,692 req/s (15,754–17,453) | 1,656 / 5,012 / 6,573 µs | 3.84 MB | 1,249 req/s (1,146–1,274) | 25,401 / 31,174 / 33,914 µs | 29.41 MB | 1.52 MB | 1.14 s | 948 ms | 2026-12-27 22:49 |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*

Latency is measured at full load: `h2load` starts a new call as soon as one finishes. For streaming it is the time for a whole stream of 2,500 messages.
