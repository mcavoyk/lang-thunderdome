# 04-grpc-stream: gRPC server over HTTP/2

## Question

How well does a normal, idiomatic gRPC server written in each language handle many small calls, two-way streams with a slow reader, and large nested messages, when it has only 2 CPUs?

Each contender is one server. A single load generator that shares no code with any contender, `h2load`, drives all of them.

---

## 1. Program

```text
shop-server --port <port>
```

- Listen on `127.0.0.1:<port>` with cleartext HTTP/2 (`h2c`, prior knowledge). No TLS.
- Serve `arena.shop.v1.Shop` from [`proto/shop.proto`](proto/shop.proto): 24 message types and 8 RPCs.
- Count every well-formed gRPC call received, and every one the server did not end with status `OK`. This includes calls refused before any handler runs, such as unknown methods and requests that can't be decoded. Whether the reply then reached the client is for the client to check.
- On `SIGTERM`, stop, print one line of JSON to stdout and exit with code 0. Print nothing else to stdout.

```json
{"calls": 1200, "failed": 0}
```

---

## 2. Shared rules

All integer arithmetic below is exact, and `/` rounds down. "Wrapping" means modulo 2^64. No reply depends on time, randomness or earlier calls.

**`mix(x)`**, wrapping unsigned 64-bit:

```text
x = x + 0x9E3779B97F4A7C15
x = (x ^ (x >> 30)) * 0xBF58476D1CE4E5B9
x = (x ^ (x >> 27)) * 0x94D049BB133111EB
x = x ^ (x >> 31)
```

**`fnv(h, bytes)`** is 64-bit FNV-1a: for each byte, `h = (h ^ byte) * 0x100000001B3`, wrapping. `FNV0` is `0xCBF29CE484222325`.

**Valid price:** a `Money` that is present, has currency `USD`, and has `cents` from 0 to 100,000,000. Every `Money` in a reply uses `USD` and is always present, even when it is zero.

**Status codes:**

| Case | Status |
| :--- | :--- |
| A request breaks a rule marked *invalid* below | `INVALID_ARGUMENT` |
| A request is not valid protobuf (including text that is not UTF-8) | `INTERNAL` |
| An unknown method | `UNIMPLEMENTED` |
| Other cases | As stated for the RPC |

The status message can be anything, but not empty (except for an unknown method, which the library answers). Unary and client-streaming calls that fail return no reply. The other streaming calls first deliver the replies produced before the failure.

---

## 3. RPCs

### GetUser

*Invalid:* `user_id` is 0. A `user_id` above 1,000,000,000 gives `NOT_FOUND`.

With `h = mix(user_id)`:

| Field | Value |
| :--- | :--- |
| `user_id` | from the request |
| `name` | `FIRST[h % 8]`, a space, `LAST[(h >> 8) % 8]` |
| `email` | first name, `.`, last name (both lower case), `.`, `user_id`, `@example.com` |
| `tier` | `1 + (h >> 16) % 3` |
| `roles` | `buyer`; then `reviewer` if bit 24 of `h` is set; then `seller` if bit 25 is set |
| `created_ms` | `1600000000000 + h % 100000000000` |
| `address` | only if `include_address` |

The address has `line1` = `1 + (h >> 32) % 999` then ` Main St`, `city` = `CITY[(h >> 40) % 8]`, `region` = `REGION[(h >> 40) % 8]`, `postal_code` = `(h >> 44) % 100000` as 5 digits with leading zeros, and `country` = `US`.

### SearchProducts

*Invalid:* `query` is empty or longer than 100 bytes; `page_size` is not from 1 to 100.

With `q = fnv(FNV0, query)`, there are `total = 20 + q % 180` products, numbered from 0. The page covers numbers from `page * page_size` up to, but not including, `(page + 1) * page_size` or `total`, whichever is lower. A page past the end is empty. `next_page` is `page + 1` if any products come after this page, otherwise 0. If `max_cents` is present, products that cost more are left out of the page, without changing `total` or `next_page`.

Product `i`, with `p = mix(q + i)` (wrapping):

| Field | Value |
| :--- | :--- |
| `sku` | `SKU-` then the low 32 bits of `p` as 8 upper-case hex digits |
| `title` | `ADJECTIVE[(p >> 32) % 8]`, a space, `NOUN[(p >> 40) % 8]` |
| `price` | `100 + (p >> 8) % 100000` cents |
| `dimensions` | `width_mm` = `10 + (p >> 4) % 990`, `height_mm` = `10 + (p >> 14) % 990`, `depth_mm` = `10 + (p >> 24) % 990`, `weight_kg` = `((p >> 34) % 10000) / 8`, not rounded |
| `attributes` | `color` = `COLOR[(p >> 48) % 8]`; also `category` if the request's `category` is not empty |

### QuoteCart

*Invalid:* not 1 to 1,000 lines; a `quantity` that is not 1 to 1,000; a `unit_price` that is not a valid price; more than 10 discounts; a discount with nothing set, `percent_bps` above 10,000, or an `amount_off` that is not a valid price.

1. `subtotal` is the sum of `quantity * unit_price`. Start with `left = subtotal`.
2. Apply each discount in order. A percentage takes off `left * percent_bps / 10000`. An amount takes off `amount_off` or `left`, whichever is lower.
3. `discount = subtotal - left`.
4. `tax = left * rate / 10000`. The rate depends on `ship_to.region`: `CA` 725, `NY` 400, `TX` 625, anything else or no address 0.
5. `total = left + tax`.

### PlaceOrder

*Invalid:* `user_id` is 0; `cart` is missing or invalid for `QuoteCart`; `payment` is missing or has nothing set; `card_last4` is not exactly 4 ASCII digits; `wallet_token` is empty; `idempotency_key` is not exactly 16 bytes.

If the request is valid, a `user_id` above 1,000,000,000 gives `NOT_FOUND`. After that, a total above 100,000,000 cents gives `FAILED_PRECONDITION`.

The reply has `user_id`, `status` = `ORDER_STATUS_PLACED`, the `quote`, and `payment_label` = `card ****` then the 4 digits, or `wallet`. `order_id` is `mix(user_id ^ total ^ a ^ b)`, where `a` and `b` are the two halves of the key read as little-endian 64-bit integers.

### RepriceCatalog

*Invalid:* `change_bps` is not from -10,000 to 10,000; `catalog` is missing; any product's `price` is not a valid price; categories nested more than 8 deep (a top-level category has depth 1).

Return the same catalog with every price replaced by `cents * (10000 + change_bps) / 10000`, `revision` increased by 1 (wrapping), `product_count` set to the number of products at every depth, and `total` set to the sum of the new prices. Everything else is returned unchanged, except that fields missing from the schema may be dropped. A library that refuses to decode very deep nesting may give `INTERNAL` instead.

### WatchPrices (server streaming)

*Invalid:* `sku` is empty; `start_cents` is not from 1 to 100,000,000; `count` is not from 1 to 100,000.

Send `count` ticks. Start with `price = start_cents`. For tick `i`, from 0:

```text
step  = mix(seed + i) % 201 - 100        (seed + i is wrapping; step is from -100 to 100)
next  = price + step, limited to the range 1 to 100000000
tick  = { sequence: i, price: next, change_cents: next - price }
price = next
```

### RecordEvents (client streaming)

*Invalid:* the `sequence` of event `n` (from 0) is not `n`; `kind` is not `VIEW`, `CLICK` or `PURCHASE`.

After the last event, reply with `count`; `payload_bytes`, the total payload length; `checksum`, which starts at `FNV0` and is updated with `fnv` for each payload in turn; `value_sum`, the values added in order starting from 0; and `kind_counts`, always three numbers: views, clicks and purchases. No events is allowed.

### SyncStock (two-way streaming)

*Invalid:* the `sequence` of update `n` (from 0) is not `n`; `sku` is empty; `warehouse` is above 15.

Keep an `on_hand` count for each of the 16 warehouses and one `checksum`, all starting at 0 for each call. For each update, add `delta` to its warehouse's count. If that count is now negative, end the call with `FAILED_PRECONDITION`. Otherwise set `checksum = mix(checksum ^ on_hand ^ sequence)` and send the `sequence`, `sku`, new `on_hand`, `low` (true if `on_hand` is below 10) and `checksum`.

Send each reply without waiting for later updates.

### Word lists

| List | Values, from 0 |
| :--- | :--- |
| `FIRST` | Ada, Bo, Chidi, Dana, Elif, Femi, Grace, Hiro |
| `LAST` | Ito, Jones, Khan, Lopez, Moreau, Novak, Okafor, Park |
| `CITY` | Austin, Boston, Chicago, Denver, Fresno, New York, Portland, Seattle |
| `REGION` | TX, MA, IL, CO, CA, NY, OR, WA |
| `ADJECTIVE` | Bright, Compact, Durable, Folding, Heavy, Light, Quiet, Smart |
| `NOUN` | Backpack, Camera, Desk, Fan, Kettle, Lamp, Mixer, Speaker |
| `COLOR` | amber, black, blue, green, grey, red, teal, white |

---

## 4. Implementation rules

- **Library:** the gRPC and protobuf libraries most developers in that language would choose, at a recent stable version. Generated code is committed and counts as a library, so the rule against `unsafe` covers hand-written code only. Building a contender does not run a code generator.
  - **Rust, tuned:** a second Rust row that shows how fast Rust gets when the libraries are chosen for speed instead. The Rust (LLVM) row uses tonic, the usual choice; this one uses `connectrpc` and `buffa`, which are newer and less widely used, on `hyper`'s HTTP/2 server. Handlers read requests without copying their strings. It runs one single-threaded runtime per CPU and keeps each connection on one of them, where tonic's usual setup lets threads share all the work, and it uses the `mimalloc` allocator, which is written in C. Both rows share [`rust/shop-core`](rust/shop-core/). `buffa` refuses a message with more than 1,000,000 fields missing from the schema, which tonic accepts; no load or check sends one. All other rules apply to it unchanged.
  - **Rust, custom:** a third Rust row that shows how far safe Rust goes when nothing is off the shelf. It does not show what a normal Rust service gets. [`rust-custom/grpc`](rust-custom/grpc/) is its own HTTP/2, header compression, gRPC and protobuf code, on `rustix` for `epoll`, and the handlers read and write each message by hand instead of using generated types. `RepriceCatalog` copies the unchanged parts of the request into the reply as bytes. It has no `unsafe` of its own; `rustix`, `signal-hook` and the standard library do. It runs one event loop per CPU, keeps each connection on one of them, and pins each to its CPU. The library covers what this server needs: it has no TLS or compression, and it checks a call's `grpc-timeout` but does not enforce it, so only the client ends a call that takes too long.
  - **Go, custom:** a second Go row that shows how far safe Go goes when nothing is off the shelf. It does not show what a normal Go service gets. It has the same design as the custom Rust row, so the two mostly compare what the language and its runtime cost: [`go-custom/rpc`](go-custom/rpc/) is its own HTTP/2, header compression and gRPC code, on `golang.org/x/sys` for `epoll`, one event loop runs on each CPU, on a thread pinned to it, and messages are read and written by hand. The limits listed for the custom Rust row apply here too. It has no `unsafe`, assembly or cgo of its own; `x/sys` and the standard library do.
    - **Garbage collector:** it runs with Go's default settings. The server reuses its memory and allocates nothing per call once warm, so there is little to collect: from none to about 10 collections in one run of a load. A real service with more data of its own would collect more.
    - **Threads:** the program sets `GOMAXPROCS` to two more than its number of loops, so the runtime does not take the right to run Go code away from a loop that waits in a system call. The process still has only the 2 CPUs.
    - **Profile:** it is built with profile-guided optimization, a standard part of the Go toolchain, from [`default.pgo`](go-custom/cmd/server/default.pgo). That profile was recorded on the four loads below. No other row uses a profile.
  - **C++:** both compilers build the same server from the same patched libraries, so the two rows compare compilers only. ftlc cannot compile gRPC C++ (`grpc++`) or newer protobuf releases, so the server uses nghttp2 for HTTP/2, protobuf 3.21.12, and its own code for the gRPC framing and status. [`cpp/protobuf.patch`](cpp/protobuf.patch) lists the protobuf changes, none of which changes what the code does. These rows do not show how fast `grpc++` is.
  - **Blood:** the `http`, `grpc` and `proto` packages that come with the toolchain. The `grpc` package's own server loops do not let a program set the receive windows below or make a handler wait for a slow reader, so this server runs its own loop over the `http` package's connection type.
- **HTTP/2 settings:** receive windows of 1 MiB for each stream and 4 MiB for each connection. Leave every other transport setting at the library's default. No compression.
- **CPUs:** decide the number of threads from the CPUs the process is *allowed* to use, as the language's runtime normally does. No flags, environment variables or config files for tuning.
- **No caching** of replies or encoded bytes between calls, and no special handling of the benchmark's requests.
- **Backpressure:** stop reading a two-way stream when its replies can't be sent. Don't collect a stream's messages or replies in an unbounded queue.
- **Pure core:** the rules in section 3 that work on numbers live in their own module, with no I/O and no allocation. It contains `// CORE_EDIT_MARKER` for the rebuild timing.

---

## 5. Correctness tests

`mise run test 04-grpc-stream` runs each contender's unit tests. It then starts the release server and calls it with a small gRPC client in [`generator/`](generator/), written in Python. The client's expected replies come from its own implementation of section 3, not from a contender. It checks:

- the full contents of every reply, for every RPC
- the gRPC status of calls that break each rule, of malformed protobuf, and of an unknown method
- that a two-way stream replies before the client has finished sending, and stops reading when the client stops reading
- that the server's final `calls` and `failed` match what the client saw

Every contender must pass before it is benchmarked, so `bench` runs the same checks on each server first.

---

## 6. Load

The server runs on 2 CPUs and `h2load` on 6 others. Every load uses 8 connections. `h2load` sends the same request again and again, and starts a new call as soon as one finishes.

| Load | RPC | Calls in flight | Request | Reply |
| :--- | :--- | :--- | :--- | :--- |
| Simple calls | `GetUser` | 256 (32 per connection) | about 10 bytes | about 100 bytes |
| Streaming | `SyncStock` | 64 streams (8 per connection) | 2,500 small messages, 64 KB | 2,500 small messages, 85 KB |
| Large, 16 KB | `RepriceCatalog` | 32 (4 per connection) | 16 KB nested catalog | the same size |
| Large, 256 KB | `RepriceCatalog` | 32 (4 per connection) | 256 KB nested catalog | the same size |

**Slow reader:** `h2load` can't pause while reading. For the streaming load it advertises a receive window of only `window_bits` (see `challenge.toml`) for each stream instead, which is much smaller than one stream's replies. The server has to wait for the client many times in each stream. One stream's replies are also too large for the libraries' send buffers, so the handler itself has to stop and wait.

The request bodies are generated into `generated/` and never committed. `challenge.toml` records their SHA-256 hashes, and `bench` refuses to start if they differ.

---

## 7. Measurements

Each load gets a fresh server process: one warm-up run, then 3 measured runs with a fixed number of calls. The median is reported.

- **Speed:** `req/s`, or `msg/s` for streaming (replies received).
- **Latency:** `p50_us`, `p99_us` and `p999_us`, from the time `h2load` records for each call. For streaming, that is the time for a whole stream of 2,500 messages. These are latencies at full load, because a new call starts as soon as one finishes.
- **Full load only:** the calls are divided evenly between the connections, and some run out before others. The rate is measured up to the last moment when every call slot was in use, and latency covers the calls started by then. All calls still count for the checks in section 8.
- **Peak memory:** `VmHWM` of the server process at the end of that load.
- **CPU use** of the server and of `h2load`, which shows which side was the limit. If neither used all of its CPU time, the wait for each other's next message was the limit, and a faster server would gain less than its CPU use suggests.
- Binary size, clean build and one-line rebuild, as defined in `RUBRIC.md`. A clean build compiles the contender's own code, including generated code, with its libraries already built.

---

## 8. Checks during a benchmark

`h2load` does not decode replies, and it counts a failed gRPC call as a success because errors also arrive as HTTP 200. Decoding every reply would make the client the limit. So the harness rejects a result, and stops, if any of these is true:

| Check | Catches |
| :--- | :--- |
| `h2load` reports a failed, timed-out or non-200 call, or finishes fewer calls than asked | Transport failures |
| The reply bytes received are not exactly calls × the size of the known correct reply | Missing or extra data |
| The server's `failed` count is not 0, or its `calls` count is not the number sent | gRPC errors |
| Not every call slot was in use at any point | A load that was lighter than intended |
| The run time from the call log differs from the one `h2load` reports | A system clock change during the run |
| `h2load` used more than `max_client_load` of the CPU time its threads could get | A result limited by the client |

A reply with wrong contents but the right size would not be caught here. Section 5 covers that case.
