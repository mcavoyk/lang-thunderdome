# Challenge `01-http-math`: HTTP/1.1 JSON Math Server & Load-Generator CLI

## Overview

Every contender implements two standalone release binaries sharing a pure, deterministic math core:

1. **`math-server`** — An HTTP/1.1 JSON server supporting keep-alive connections and concurrent requests.
2. **`math-cli`** — A concurrent HTTP/1.1 load-generator CLI that drives `POST /compute` requests, verifies every response bit-for-bit against the local math core, and prints a JSON summary.

---

## 1. Pure Math Core (`compute(seed: u64, iterations: u64) -> u64`)

The core algorithm is a deterministic, allocation-free, wrapping 64-bit SplitMix64 mixing loop with **zero I/O and zero heap allocations**:

```text
GAMMA = 0x9e37_79b9_7f4a_7c15
MUL1  = 0xbf58_476d_1ce4_e5b9
MUL2  = 0x94d0_49bb_1331_11eb

state = seed ^ GAMMA
for i in 0 .. iterations:
    state = wrapping_add(state, GAMMA)
    z = state
    z = wrapping_mul(z ^ (z >> 30), MUL1)
    z = wrapping_mul(z ^ (z >> 27), MUL2)
    state = z ^ (z >> 31) ^ i
return state
```

### Canonical Test Vectors (Bit-for-Bit Exact)

| `seed` | `iterations` | Expected `u64` Result |
| ---: | ---: | ---: |
| `42` | `0` | `11400714819323198479` (`42 ^ 0x9e3779b97f4a7c15`) |
| `42` | `100` | `7122793472974641328` |
| `42` | `100000` | `9935159468188454269` |

---

## 2. `math-server` Contract

- **CLI Flag:** `--port <u16>` (default `8080`), binds to `127.0.0.1:<port>`.
- **Endpoints:**
  - `GET /health` → `200 OK`, body `ok` (`text/plain`).
  - `POST /compute` → accepts JSON `{"seed": <u64>, "iterations": <u64>}`, returns `200 OK` with `application/json` body `{"result": <u64>}`.
  - Any other route → `404 Not Found`.
- **HTTP/1.1 Keep-Alive:** Must support persistent HTTP/1.1 connections (`Connection: keep-alive`) and `TCP_NODELAY`.
- **Incremental Edit Marker:** Must include `// SERVER_EDIT_MARKER` inside the `/compute` request handler for 1-line incremental dev rebuild timing.

---

## 3. `math-cli` Contract

- **CLI Flags:**
  - `--url <string>` (default `http://127.0.0.1:8080/compute`)
  - `--concurrency <usize>` (default `32`)
  - `--requests <usize>` (default `2000`)
  - `--seed <u64>` (default `42`)
  - `--iterations <u64>` (default `1000`)
- **Verification:** Computes `expected = compute(seed, iterations)` locally and verifies every single HTTP response has status `200` and `result == expected`. Exits non-zero if any request fails or mismatches.
- **Stdout Output:** Single-line JSON object:
  ```json
  {"requests":4000,"concurrency":32,"iterations":100,"elapsed_ms":65.42,"rps":61143.38,"p50_us":490,"p99_us":1210,"result":7122793472974641328}
  ```

---

## 4. Benchmark Regimes (Median of 3 Runs)

1. **Server Concurrency-Bound:** 4,000 requests, 32 concurrent workers, `seed=42`, `iterations=100` (driven by control CLI).
2. **Server Math-Bound:** 1,600 requests, 16 concurrent workers, `seed=42`, `iterations=100000` (driven by control CLI).
3. **Client CLI Comparison:** 2,000 requests, 32 concurrent workers, `seed=42`, `iterations=100` (each contender's CLI against control server).
