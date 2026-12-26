# `pkg/http`: Sharing one `Client.Reactor` across concurrent `PoolTasks` workers degrades throughput ~5.7× due to `Mutex<ReactorHub>` contention

## Summary

`http.Client` is `shareable`, and `http.Client.Reactor` is designed to be provided once and shared across concurrent `fork` tasks under `std.tasks.PoolTasks`. However, under 32 concurrent workers issuing keep-alive loopback requests, sharing a single `Client.Reactor` is **~5.7× slower** than giving each worker its own `Client.Reactor`.

## Measurements

Measured on Blood `0.0.23 (#304e45c1)`, 24-core Linux x86-64, 32 concurrent workers running 20,000 total loopback keep-alive POSTs against a ~65k req/s localhost HTTP/1.1 server:

| Topology | Throughput | p50 latency | p99 latency |
|---|---:|---:|---:|
| 1 shared `http.Client.Reactor` (`max_idle/conns: 36`) | **8,179 req/s** | 3,476 µs | 10,383 µs |
| 32 per-worker `http.Client.Reactor` (`max_idle/conns: 2`) | **46,052–47,484 req/s** | 562–582 µs | 1,198–1,344 µs |

## Minimal Reproducer

Compare providing `http.Client.Reactor` **outside** `scope { for _ in 0..32 { fork { ... } } }` vs **inside** each forked worker, running 20,000 total keep-alive requests against any fast local HTTP/1.1 server:

```blood
// Shared (slow: ~8.2k req/s)
provide { http.Client.Reactor(shared_cfg) } {
    scope {
        for _ in 0..32 {
            // fork worker sending 625 sequential keep-alive requests
        }
    }
}

// Per-worker (fast: ~46-47k req/s steady-state, but pays 32x reactor setup/teardown)
scope {
    for _ in 0..32 {
        // fork worker with its own `provide { http.Client.Reactor(worker_cfg) } { ... }`
    }
}
```

## Cause

In `pkg/http/h1/egress_reactor.blood`, every `open`, `read_body`, and `close_body` acquires the single `Mutex<ReactorHub>` and coordinates through a single leader-follower `Poller` (3 mutex/park round-trips per request × 32 contending threads). Giving each worker its own reactor avoids lock contention, but adds ~20 ms of setup/teardown overhead on short workloads (e.g. a 2,000-request burst drops from ~47k steady-state to ~32–35k req/s).

## Suggestion

Consider sharding `ReactorHub` internally across multiple pollers/mutexes (or providing a lightweight single-connection / thread-local keep-alive fast path for sequential callers) so sharing one `http.Client.Reactor` scales cleanly across cores without forcing callers to manually instantiate one reactor per task.

- Tested in: [lang-thunderdome](https://github.com/mcavoyk/lang-thunderdome) (`challenges/01-http-math/blood/cli.blood`)
