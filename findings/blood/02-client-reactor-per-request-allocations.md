# `pkg/http`: `Client.Reactor` performs ~27 heap allocations (~6.0 KiB) per keep-alive HTTP/1.1 request

> **Upstream Issue:** Filed as [anomalyco/blood#6905](https://github.com/anomalyco/blood/issues/6905).

## Summary

Sending small sequential keep-alive HTTP/1.1 POST requests over loopback (`127.0.0.1`) with a single `http.Client.Reactor`—even with a hoisted `ClientRequest` and streaming `Client.open` + `Client.read_body` + `Client.close_body`—performs **~27.0 heap allocations (~6.0 KiB) per request** inside `pkg/http`.

Measured on Blood `0.0.23 (#304e45c1)`, Linux x86-64 (2,000 sequential requests on one reactor): `54.0K` allocs, `11.8 MiB` total (`228.6 B/alloc`), `10.0K` buffer copies.

## Minimal Reproducer

Run against any local HTTP/1.1 keep-alive server returning `200 OK` on `POST /echo` (minimal Blood server included in the collapsible block below).

`client.blood`:

```blood
namespace repro.client

pub fn main() -> u8 {
    provide { std.sys.Host, http.DnsLookup, std.tasks.PoolTasks } {
        let cfg = http.ClientReactorConfig {
            allow_http: true
            allow_private_ips: true
            max_idle_per_host: 2
            max_idle_total: 2
            max_conns_per_host: 2
        }
        let req = http.ClientRequest.post("http://127.0.0.1:18081/echo")
            .with_json_body("{\"n\":1}")
        provide { http.Client.Reactor(cfg) } {
            for _ in 0u64..2000u64 {
                let _ = try {
                    let opened = http.Client.open(req)?
                    let (_, _, body) = http.OpenedResponse.into_parts(move opened)
                    defer { let _ = try http.Client.close_body(move body) }
                    let _ = http.Client.read_body(mut body, 4096u64)?
                }
            }
        }
        0
    }
}
```

```sh
blood pkg lock
blood build repro.server.main --release -o server
blood build repro.client.main --symbols -o client-sym
./server &
SRV_PID=$!
sleep 0.3
blood profile --bin ./client-sym --no-checksum --alloc --limit 20
kill $SRV_PID
```

<details>
<summary><code>package.blood</code> and minimal keep-alive <code>server.blood</code></summary>

`package.blood`:

```blood
Package {
    name: "repro"
    version: "0.1.0"
    entry: "repro.client.main"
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

`server.blood`:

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

pub fn main() {
    provide { std.sys.Host, std.tasks.PoolTasks } {
        let _: Option<()> = try {
            let (srv, handle) = http.BoundServer.bind(http.ServerConfig { port: 18081u16 })?
            defer handle.release()
            provide { EchoExchange, http.Ticker.None, http.SseHub.None, http.WorkerLane.None, http.PipeLane.None } {
                srv.run()?
            }
        }
    }
}
```

</details>

## Profiler Output

```text
ALLOC: allocs 54.0K  bytes 11.8MiB (228.6 B/alloc)  buf-copies 10.0K  runtime-sites=20

  3.0MiB   4000x  elem=152B  std.Vec.push             [via http.push_event]
  2.9MiB   2000x  elem=312B  std.Vec.push             [via http.reactor_open_once]
  1.5MiB   2000x  elem=152B  std.Vec.push             [via http.client_state_submit_close_with_poll]
765.6KiB   2000x  elem=48B   http.client_headers_with_cap (client/headers.blood:117)
390.6KiB   2000x  elem=1B    http.request_wire_head   (client/client.blood:342)
390.6KiB   2000x  elem=48B   clone<Buf_ClientHeader>  (h1/egress_reactor.blood:1630, reactor_wait_for)
390.6KiB   2000x  elem=1B    std.bytes.Bytes.with_capacity
312.5KiB   8000x  elem=1B    clone<Buf_u8>            (h1/egress_reactor.blood:1630, reactor_wait_for)
312.5KiB   8000x  elem=1B    std.Vec.with_capacity
281.3KiB   4000x  elem=1B    http.client_fetch_headers_str (client/live.blood:72)
265.6KiB   2000x  elem=32B   std.Vec.push             [via http.reactor_read_body]
203.1KiB   2000x  elem=1B    clone<Str>               (h1/outbound_reactor.blood:1362, client_state_submit_read_with_poll)
203.1KiB   2000x  elem=24B   http.DnsLookup.resolve   (h1/fetch.blood:185)
203.1KiB   2000x  elem=24B   http.reactor_extract_addrs (h1/outbound_reactor.blood:408)
203.1KiB   2000x  elem=24B   std.Vec.push             [via http.reactor_submit_close_inner]
203.1KiB   2000x  elem=1B    std.bytes.to_str         [via http.reply_head_at]
156.6KiB   2000x  elem=1B    std.bytes.Bytes.grow
125.0KiB   2000x  elem=1B    http.origin              (h1/fetch.blood:507)
 62.5KiB   2001x  elem=4B    http.idle_list_push      (h1/outbound_reactor_pool.blood:92)
```

## Concrete Hotspots

1. **Event and command queue reallocation (`~7.9 MiB`, 10,000 allocs = ~67% of all bytes):**
   - `take_events` (`pkg/http/h1/outbound_reactor.blood:609`) drains `c.events` via `std.mem.replace<Vec<ReactorEvent>>(mut c.events, Vec.new_linear<ReactorEvent>())`, discarding the backing buffer on every drain. Every `push_event` (`open`, `read`, `close`) then allocates a fresh `Vec<ReactorEvent>` (6,000×, `4.5 MiB`).
   - Similarly, command queues in `reactor_open_once` (2,000×, `2.9 MiB`), `reactor_read_body` (2,000×, `265.6 KiB`), and `reactor_submit_close_inner` (2,000×, `203.1 KiB`) reallocate fresh `Vec` buffers per operation instead of swapping with a retained cleared buffer.
2. **Hidden clones in `reactor_wait_for` (`~703 KiB`, 10,000 allocs — related to [#2424](https://github.com/anomalyco/blood/issues/2424)):**
   - `match move step { WaitStep.Done { outcome, drop_core } => ... }` (`pkg/http/h1/egress_reactor.blood:1628–1630`) triggers `clone<Buf_ClientHeader>` (1×/req) and `clone<Buf_u8>` (4×/req) because `drop_core` is a linear field (`Option<ClientReactorCore>`), hitting the compiler issue in [#2424](https://github.com/anomalyco/blood/issues/2424).
3. **Per-request address resolution on literal IPs (`~406 KiB`, 4,000 allocs):**
   - `http.DnsLookup.resolve` (`h1/fetch.blood:185`) and `http.reactor_extract_addrs` (`h1/outbound_reactor.blood:408`) allocate `Vec<str>` and `Vec<IpAddr>` on every request, even when the host is already a literal IPv4 address (`127.0.0.1`) and an idle keep-alive connection is immediately reusable.
4. **Misc per-request scratch allocations:**
   - `http.idle_list_push` (`h1/outbound_reactor_pool.blood:92`) allocates 2,001× over 2,000 requests even with `max_idle_per_host: 2`, and `http.origin` (`h1/fetch.blood:507`) allocates a fresh origin string on every request.
