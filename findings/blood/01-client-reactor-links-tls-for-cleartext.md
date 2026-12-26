# `pkg/http`: `Client.Reactor` unconditionally links `pkg/tls` and `std.crypto` (~1.0 MB) into cleartext `http://` binaries

> **Upstream Issue:** Filed as [anomalyco/blood#6899](https://github.com/anomalyco/blood/issues/6899).

## Summary

A minimal cleartext-only `http://` client using `http.Client.Reactor` unconditionally links the full TLS 1.3 stack (`pkg/tls`, `pkg/tls/io`) and crypto primitives (`std.crypto`), adding **~1.02 MB (+105%)** to the release binary compared to a cleartext `http.BoundServer` in the same package:

| Binary (`--release`, same `package.blood`) | Size |
|---|---:|
| Minimal cleartext `http.BoundServer` | `968,416` B (`0.97 MB`) |
| Minimal cleartext `http.Client.Reactor` | `1,985,872` B (`1.99 MB`) |

Measured on Blood `0.0.23 (#304e45c1)`, Linux x86-64.

## Cause

Unlike `http.HttpStream` (which routes TLS through the `http.Tls` service so callers can supply `http.TlsNone` to omit native TLS), `http.Client.Reactor` (`pkg/http/h1/egress_reactor.blood`) unconditionally requires `std.sys.TlsRoots`, calls `tls.TrustStore.system()`, and embeds `tls.ServerName`, `tls.TrustStore`, and TLS handshake/transport paths directly in `ClientReactorCore` / `ClientSlotPhase`. Even when a binary only ever issues `http://` requests, the entire TLS 1.3 and curve/hash/AEAD implementation remains reachable and is linked into the binary.

## Minimal Reproducer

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

`client.blood`:

```blood
namespace repro.client

pub fn main() -> u8 {
    provide { std.sys.Host, http.DnsLookup, std.tasks.PoolTasks } {
        let cfg = http.ClientReactorConfig {
            allow_http: true
            allow_private_ips: true
        }
        provide { http.Client.Reactor(cfg) } {
            let req = http.ClientRequest.get("http://127.0.0.1:8080/health")
            let _ = try http.Client.execute(req)
        }
        0
    }
}
```

```sh
blood pkg lock
blood build repro.client.main --release -o client
blood build repro.client.main --symbols -o client-sym
nm --size-sort -r client-sym | head -n 20
```

<details>
<summary>Optional baseline: cleartext <code>http.BoundServer</code> in the same package (<code>0.97 MB</code>)</summary>

`server.blood`:

```blood
namespace repro.server

layer OkExchange: http.Exchange {
    fn routes(mut b: http.RouterBuilder) fails { http.RouteConflict } {
        b.add_with_plan(http.Method.Get, "/health", 1u32, http.BodyPlan.Discard)?
    }
    fn handle(_meta: http.RequestMeta, mut _req: http.Request, _body: http.CompletedBody) -> http.Outcome {
        http.Outcome.Reply(http.Response.text(200u16, "ok"))
    }
}

pub fn main() -> u8 {
    provide { std.sys.Host, std.tasks.PoolTasks } {
        let _: Option<()> = try {
            let (srv, handle) = http.BoundServer.bind(http.ServerConfig { port: 18080u16 })?
            defer handle.release()
            provide { OkExchange, http.Ticker.None, http.SseHub.None, http.WorkerLane.None, http.PipeLane.None } {
                srv.run()?
            }
        }
        0
    }
}
```

```sh
blood build repro.server.main --release -o server
ls -la client server
```

</details>

## Observed Symbols

The largest `.text` symbols in `client-sym` are almost all unused TLS/crypto routines:

```text
00000000000051d0 t blood$std.crypto.sha512_compress_pairs$...
000000000000394d t blood$std.crypto.fe_pow2523_pub$...
00000000000038f2 t blood$std.crypto.cc_aead_stitched_slice$...
00000000000035e1 t blood$std.crypto.fe_pow2523_x2_pub$...
0000000000002f6d t blood$std.crypto.sha512_compress_one$...
000000000000264e t blood$tls_tls.p384_pt_dbl$...
000000000000245f t blood$tls_tls.p256_pt_add_z23_vt$...
0000000000002321 t blood$std.crypto.ed_quad_scale_vartime$...
000000000000227c t __blood_sha256_avx2   (appears 4x in top 20 at 0x227c B each; 12x total)
00000000000021e4 t blood$tls_tls.p384_fe_inv_into$...
000000000000213e t blood$tls_tls.p384_pt_add_z23_vt$...
```

## Suggestion

Allow `http.Client.Reactor` to route TLS through `http.Tls` (respecting `http.TlsNone`, as `HttpStream` does) or provide a cleartext-only reactor layer so `http://`-only clients do not pay ~1 MB of binary size and extra LTO link time for unused TLS/crypto.
