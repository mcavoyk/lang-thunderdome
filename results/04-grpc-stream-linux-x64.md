# 04-grpc-stream: gRPC Server over HTTP/2

- **Target:** `linux-x64` (host: `linux-x64`, 8 CPUs)
- **Timestamp (UTC):** `2026-12-28T07:38:04Z`
- **Runtime runs:** median of `3`

| Target | Library | Safe | Simple (min–max) | Simple p50 / p99 / p99.9 | Simple peak RSS | Streaming (min–max) | Streaming p50 / p99 / p99.9 | Streaming peak RSS | Large 16 KB (min–max) | Large 16 KB p50 / p99 / p99.9 | Large 16 KB peak RSS | Large 256 KB (min–max) | Large 256 KB p50 / p99 / p99.9 | Large 256 KB peak RSS | Binary (rel) | Clean build | Dev 1-line inc |
| :--- | :--- | :---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: | ---: |
| **Go 1.27** | grpc-go 1.86.0, protobuf-go 1.36.12 | yes | 175,135 req/s (168,756–176,770) | 1,334 / 3,363 / 5,224 µs | 20.81 MB | 1,242,173 msg/s (1,232,607–1,278,496) | 128,407 / 151,855 / 184,286 µs | 69.69 MB | 5,075 req/s (5,051–5,085) | 5,501 / 19,668 / 25,879 µs | 21.36 MB | 567 req/s (564–567) | 54,271 / 119,829 / 149,144 µs | 89.47 MB | 10.68 MB | 0.45 s | 433 ms |
| **Rust (LLVM)** | tonic 0.14.11, prost 0.14.6 | yes | 185,593 req/s (184,835–187,596) | 1,261 / 2,884 / 3,494 µs | 7.22 MB | 4,315,033 msg/s (4,028,244–4,346,285) | 36,823 / 42,681 / 47,185 µs | 14.89 MB | 12,707 req/s (12,432–13,746) | 2,491 / 4,947 / 5,836 µs | 6.41 MB | 1,237 req/s (1,236–1,253) | 22,097 / 88,582 / 140,600 µs | 20.43 MB | 1.70 MB | 5.32 s | 363 ms |
| **Rust, tuned (LLVM)** | connectrpc 0.10.0, buffa 0.9.2, hyper 1.13.1, mimalloc 0.1.52 | yes | 377,777 req/s (355,828–380,778) | 612 / 1,047 / 1,247 µs | 17.54 MB | 3,509,736 msg/s (3,456,014–3,679,650) | 44,196 / 53,708 / 58,153 µs | 27.71 MB | 27,235 req/s (26,633–28,478) | 1,146 / 1,785 / 2,027 µs | 13.56 MB | 2,759 req/s (2,698–2,786) | 10,724 / 22,408 / 33,025 µs | 63.68 MB | 1.73 MB | 6.35 s | 367 ms |
| **Rust, custom (LLVM)** | its own, on rustix 1.1.7 and signal-hook 0.4.7 | yes | 565,316 req/s (558,144–578,073) | 359 / 555 / 650 µs | 2.64 MB | 5,464,049 msg/s (5,432,098–5,677,550) | 28,783 / 32,243 / 33,795 µs | 8.26 MB | 44,872 req/s (43,283–46,693) | 654 / 1,251 / 1,660 µs | 3.67 MB | 5,368 req/s (5,322–5,654) | 5,664 / 8,581 / 12,464 µs | 9.64 MB | 0.45 MB | 2.35 s | 232 ms |
| **Blood 0.0.25** | http, grpc and proto packages 0.0.25 | yes | 526,758 req/s (523,398–533,805) | 397 / 608 / 720 µs | 3.43 MB | 5,095,229 msg/s (4,981,146–5,127,598) | 31,143 / 35,435 / 37,191 µs | 15.23 MB | 23,812 req/s (23,450–24,329) | 1,166 / 3,104 / 4,070 µs | 5.02 MB | 1,859 req/s (1,815–1,862) | 16,941 / 23,211 / 23,711 µs | 13.32 MB | 1.02 MB | 3.25 s | 481 ms |
| **C++ (Fil-C)** | nghttp2 1.72.0, protobuf 3.21.12 | yes | 241,439 req/s (231,154–252,744) | 879 / 3,015 / 5,187 µs | 86.95 MB | 2,866,102 msg/s (2,856,963–3,021,883) | 54,736 / 63,967 / 67,105 µs | 87.16 MB | 6,819 req/s (6,500–7,030) | 4,012 / 11,255 / 13,400 µs | 101.57 MB | 431 req/s (427–438) | 73,329 / 89,097 / 96,751 µs | 132.30 MB | 13.89 MB | 9.41 s | 749 ms |
| **C++ (ftlc)** | nghttp2 1.72.0, protobuf 3.21.12 | no* | 535,160 req/s (519,592–535,579) | 404 / 631 / 767 µs | 1.91 MB | 5,242,505 msg/s (5,241,253–5,294,654) | 30,206 / 33,006 / 33,683 µs | 15.11 MB | 25,198 req/s (24,300–25,309) | 1,120 / 2,794 / 3,553 µs | 3.82 MB | 1,768 req/s (1,734–1,890) | 17,723 / 24,698 / 25,858 µs | 31.40 MB | 1.52 MB | 0.80 s | 703 ms |

*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*

Latency is measured at full load: `h2load` starts a new call as soon as one finishes. For streaming it is the time for a whole stream of 2,500 messages.
