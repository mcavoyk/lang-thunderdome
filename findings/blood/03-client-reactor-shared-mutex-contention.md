# `pkg/http`: Sharing one `Client.Reactor` across concurrent `PoolTasks` workers degrades throughput ~5–6× due to `Mutex<ReactorHub>` contention

> **Upstream Status:** Already tracked in **[#5633](https://github.com/anomalyco/blood/issues/5633)** (OPEN): *"[http] `Client.Reactor` shared by 64 tasks costs 5 to 10 times the CPU per request of the same requests sent from one task, and reaches about half of Go's rate"*. Kept here as a standalone Linux x86-64 reproducer comparing shared vs. per-worker reactors (in case additional Linux data is useful on #5633).

## Summary

`http.Client` is `shareable`, and `http.Client.Reactor` is intended to be provided once and shared across concurrent `fork` tasks under `std.tasks.PoolTasks`. Under 32 concurrent workers issuing keep-alive loopback requests, sharing a single `Client.Reactor` is **~5–6× slower** than giving each worker its own `Client.Reactor`.

## Measurements

Measured on Blood `0.0.23 (#304e45c1)`, 24-core Linux x86-64, 32 concurrent workers × 625 sequential keep-alive POSTs (`20,000` total requests) against a local multi-shard `SO_REUSEPORT` `http.BoundServer`:

| Topology | Elapsed (20k reqs) | Throughput |
|---|---:|---:|
| 1 shared `http.Client.Reactor` (`max_idle/conns: 36`) | `2,593–2,606 ms` | **~7,671–7,710 req/s** |
| 32 per-worker `http.Client.Reactor` (`max_idle/conns: 2`) | `421–548 ms` | **~36,429–47,393 req/s** |

## Minimal Reproducer

`package.blood`:

```blood
Package {
    name: "repro"
    version: "0.1.0"
    entry: "repro.bench.main"
    deps: [
        Dep { name: "http", source: .Blood, caps: [.Clock, .Fs, .Net, .Process, .Random, .Scheduler] }
    ]
    grants: [
        Grant { via: ["http", "schedule"], caps: [.Clock] }
        Grant { via: ["http", "tls"], caps: [.Fs] }
        Grant { via: ["http", "tls.io"], caps: [.Fs, .Net] }
    ]
}
```

`server.blood` (fast local `SO_REUSEPORT` keep-alive server):

```blood
namespace repro.server

layer EchoExchange: http.Exchange {
    fn routes(mut b: http.RouterBuilder) fails { http.RouteConflict } {
        b.add_with_plan(http.Method.Post, "/echo", 1u32, http.BodyPlan.Buffer { max_bytes: .Some(4096u64) })?
    }
    fn handle(_meta: http.RequestMeta, mut _req: http.Request, _body: http.CompletedBody) -> http.Outcome {
        http.Outcome.Reply(http.Response.text(200u16, "{\"ok\":true}"))
    }
}

fn run_shard(port: u16) needs { std.sys.Net, std.sys.Poll, std.sys.Clock } fails { std.sys.IoError, http.RouteConflict } {
    let (srv, handle) = http.BoundServer.bind(http.ServerConfig { port, reuseport: true })?
    defer handle.release()
    provide { EchoExchange, http.Ticker.None, http.SseHub.None, http.WorkerLane.None, http.PipeLane.None } {
        srv.run()?
    }
}

pub fn main() {
    provide { std.sys.Host, std.tasks.PoolTasks } {
        let shards = std.num.min<u64>(std.tasks.Tasks.width(), 16u64)
        scope {
            let tasks: Vec<std.tasks.Task<(), std.tasks.NoError>> = Vec.new_linear<std.tasks.Task<(), std.tasks.NoError>>()
            for _ in 1u64..shards {
                tasks.push_linear(fork {
                    let _: Option<()> = try { run_shard(18081u16)? }
                })
            }
            let _: Option<()> = try { run_shard(18081u16)? }
            Vec.drain_with(move tasks, { move t =>
                let _ = std.tasks.Task.join<(), std.tasks.NoError>(move t)
            })
        }
    }
}
```

`bench.blood`:

```blood
namespace repro.bench

fn send_batch(req: http.ClientRequest, count: u64) -> u64 needs { http.Client } {
    let ok: u64 = 0u64
    for _ in 0u64..count {
        let res = try {
            let opened = http.Client.open(req)?
            let (status, _, body) = http.OpenedResponse.into_parts(move opened)
            defer { let _ = try http.Client.close_body(move body) }
            let _ = http.Client.read_body(mut body, 4096u64)?
            status == 200u16
        }
        if res is .Ok(true) { ok += 1u64 }
    }
    ok
}

fn run_shared(req: http.ClientRequest, workers: u64, per_worker: u64) -> u64
    needs { std.sys.Net, std.sys.Clock, std.sys.Poll, std.sys.Random, std.sys.TlsRoots, http.HostLookup, std.tasks.Tasks } {
    let cfg = http.ClientReactorConfig {
        allow_http: true
        allow_private_ips: true
        max_idle_per_host: workers + 4u64
        max_idle_total: workers + 4u64
        max_conns_per_host: workers + 4u64
    }
    provide { http.Client.Reactor(cfg) } {
        let total: u64 = 0u64
        scope {
            let tasks: Vec<std.tasks.Task<u64, std.tasks.NoError>> = Vec.new_linear<std.tasks.Task<u64, std.tasks.NoError>>()
            for _ in 0u64..workers {
                tasks.push_linear(fork { send_batch(req, per_worker) })
            }
            Vec.drain_with(move tasks, { move t =>
                total += std.tasks.Task.join_ok<u64>(move t)
            })
        }
        total
    }
}

fn run_per_worker(req: http.ClientRequest, workers: u64, per_worker: u64) -> u64
    needs { std.sys.Net, std.sys.Clock, std.sys.Poll, std.sys.Random, std.sys.TlsRoots, http.HostLookup, std.tasks.Tasks } {
    let cfg = http.ClientReactorConfig {
        allow_http: true
        allow_private_ips: true
        max_idle_per_host: 2u64
        max_idle_total: 2u64
        max_conns_per_host: 2u64
    }
    let total: u64 = 0u64
    scope {
        let tasks: Vec<std.tasks.Task<u64, std.tasks.NoError>> = Vec.new_linear<std.tasks.Task<u64, std.tasks.NoError>>()
        for _ in 0u64..workers {
            tasks.push_linear(fork {
                provide { http.Client.Reactor(cfg) } {
                    send_batch(req, per_worker)
                }
            })
        }
        Vec.drain_with(move tasks, { move t =>
            total += std.tasks.Task.join_ok<u64>(move t)
        })
    }
    total
}

pub fn main() -> u8 {
    provide { std.sys.Host, http.DnsLookup, std.tasks.PoolTasks } {
        let req = http.ClientRequest.post("http://127.0.0.1:18081/echo")
            .with_json_body("{\"n\":1}")
        let workers = 32u64
        let per_worker = 625u64

        let t0 = std.sys.Clock.now()
        let ok_shared = run_shared(req, workers, per_worker)
        let ms_shared = (std.sys.Clock.now() - t0) / 1000000u64
        let rps_shared = ok_shared * 1000u64 / (ms_shared + 1u64)

        let t1 = std.sys.Clock.now()
        let ok_per = run_per_worker(req, workers, per_worker)
        let ms_per = (std.sys.Clock.now() - t1) / 1000000u64
        let rps_per = ok_per * 1000u64 / (ms_per + 1u64)

        std.sys.Stdio.eprintln("shared:     ok=$ok_shared  ${ms_shared} ms  (~${rps_shared} req/s)")
        std.sys.Stdio.eprintln("per-worker: ok=$ok_per  ${ms_per} ms  (~${rps_per} req/s)")
        0
    }
}
```

Commands:

```sh
blood pkg lock
blood build repro.server.main --release -o server
blood build repro.bench.main --release -o bench
./server &
SRV_PID=$!
./bench
kill $SRV_PID
```

## Cause

In `pkg/http/h1/egress_reactor.blood` (`reactor_wait_for`), every `open`, `read_body`, and `close_body` acquires the single `Mutex<ReactorHub>` and coordinates through a single leader-follower `Poller` (with leader handoffs and `WaitFlag` wakeups across contending threads). Giving each worker its own reactor avoids lock contention, at the cost of per-worker reactor setup/teardown overhead on short bursts.

## Suggestion

Consider sharding `ReactorHub` internally across multiple pollers/mutexes (or allowing followers with an idle pooled socket to drive their own request directly, as discussed in [#5633](https://github.com/anomalyco/blood/issues/5633)) so sharing one `http.Client.Reactor` scales across cores without requiring callers to manage per-task reactors.
