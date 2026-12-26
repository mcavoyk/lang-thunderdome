# `pkg/http`: `Client.Reactor` performs ~29 heap allocations (~6.8 KiB) per keep-alive HTTP/1.1 request

## Summary

Sending small keep-alive HTTP/1.1 POST requests over loopback (`127.0.0.1`) with `http.Client.Reactor`—even with a hoisted `ClientRequest` and streaming `Client.open` + `Client.read_body` + `Client.close_body`—performs **~28.8 heap allocations (~6.8 KiB) per request** inside `pkg/http`.

## Minimal Reproducer

Start any local HTTP/1.1 keep-alive server returning `200 OK` with a small JSON body (e.g. `{"result":1}`), then profile 2,000 requests:

```blood
namespace repro

pub fn main() -> u8 {
    provide { std.sys.Host, http.DnsLookup, std.tasks.PoolTasks } {
        let cfg = http.ClientReactorConfig {
            allow_http: true
            allow_private_ips: true
            max_idle_per_host: 2
            max_idle_total: 2
            max_conns_per_host: 2
        }
        let req = http.ClientRequest.post("http://127.0.0.1:8080/compute")
            .with_json_body("{\"seed\":42,\"iterations\":100}")
        provide { http.Client.Reactor(cfg) } {
            for _ in 0..2000 {
                let _ = try {
                    let opened = http.Client.open(req)?
                    let (_, _, body) = http.OpenedResponse.into_parts(move opened)
                    defer { let _ = try http.Client.close_body(move body) }
                    let _ = http.Client.read_body(mut body, 4096)?
                }
            }
        }
        0
    }
}
```

```sh
blood build repro.main --symbols -o repro-sym
blood profile --bin repro-sym --no-checksum --alloc --limit 20
```

## Profiler Output

Measured on Blood `0.0.23 (#304e45c1)`, Linux x86-64 (2,000 requests across 32 per-worker reactors):

```text
ALLOC: allocs 57.5K  bytes 13.6MiB (248.6 B/alloc)  buf-copies 10.5K

2.9 MiB  2000x  elem=312B  Vec.push                  via http.reactor_open_once
4.5 MiB  6000x  elem=152B  Vec.push                  via http.on_final_head / push_event / submit_close
765 KiB  2000x  elem=48B   client_headers_with_cap   via http.client_fetch_parse_headers
391 KiB  2000x  elem=48B   clone<Buf_ClientHeader>   h1/egress_reactor.blood:1630 (reactor_wait_for)
375 KiB  8000x  elem=1B    clone<Buf_u8>             h1/egress_reactor.blood:1630 (reactor_wait_for)
406 KiB  4000x  elem=24B   DnsLookup + reactor_extract_addrs (h1/fetch.blood:185, h1/outbound_reactor.blood:408)
203 KiB  2000x  elem=1B    clone<Str>                h1/outbound_reactor.blood:1362
203 KiB  2000x  elem=1B    std.bytes.to_str          via http.take_final_head (from_utf8_lossy)
```

## Concrete Hotspots

1. **Waiter / `ReactorEvent` queue reuse:** `reactor_open_once`, `on_final_head`, `push_event`, and `submit_close` allocate fresh `Vec` backing buffers on every request instead of reusing cleared buffers.
2. **Unintended clones in `h1/egress_reactor.blood:1630`:** `match move step` on `WaitStep.Done { outcome, drop_core }` triggers `clone<Buf_ClientHeader>` (1×/req) and `clone<Buf_u8>` (4×/req).
3. **Literal IP fast-path:** `DnsLookup` + `reactor_extract_addrs` allocate `Vec<str>` on every request even when the host is already a literal IPv4 address (`127.0.0.1`) and a pooled keep-alive connection is immediately available.

- Tested in: [lang-thunderdome](https://github.com/mcavoyk/lang-thunderdome) (`challenges/01-http-math/blood/cli.blood`)
