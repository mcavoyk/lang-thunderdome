# `pkg/http`: `Client.Reactor` unconditionally links `pkg/tls` and `std.crypto` (~0.9 MB) into cleartext `http://` binaries

## Summary

A minimal cleartext-only `http://` binary using `http.Client.Reactor` links the full TLS 1.3 stack (`pkg/tls`) and asymmetric/symmetric crypto primitives (`std.crypto`), adding **~0.9 MB** to the stripped release binary (`1.97 MB` vs `1.05 MB` for an `io_uring` `http.BoundServer` in the same package) and **~3.9 s** of extra ThinLTO link time (`4.50 s` vs `0.61 s` with `clang-21` + `ld.lld-21`).

## Minimal Reproducer

```blood
namespace repro

pub fn main() -> u8 fails { std.sys.IoError } {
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

Build with `--symbols` and inspect the largest symbols:

```sh
blood build repro.main --symbols -o repro-sym
nm --size-sort -r repro-sym | head -n 25
```

## Observed Symbols

Measured on Blood `0.0.23 (#304e45c1)`, Linux x86-64, `clang-21` + `ld.lld-21`. The largest `.text` symbols are almost all unused TLS/crypto routines:

- `std.crypto.sha512_compress_pairs` / `std.crypto.sha512_compress_one`
- `std.crypto.cc_aead_stitched_slice`
- `std.crypto.fe_pow2523_x2_pub`, `std.crypto.ed_quad_scale_vartime`, `std.crypto.ed_add_cached_p3_in`, `std.crypto.ed_sub_cached_p3_in`, `std.crypto.x25519`
- `tls.p384_pt_dbl`, `tls.p384_fe_inv_into`, `tls.p384_pt_add_z23_vt`, `tls.p384_pt_madd_*`, `tls.p256_pt_add_z23_vt`, `tls.hs_push_extensions`
- Side note: `__blood_sha256_avx2` also appears 4 times in `nm` output (`0x227c` bytes each).

## Suggestion

Allow `http.Client.Reactor` to respect `http.TlsNone` (as `HttpStream` and `BoundServer` do) or provide a cleartext-only reactor layer so `http://`-only clients do not pay ~0.9 MB of binary size and ~4 s of ThinLTO link time for unused TLS/crypto.

- Tested in: [lang-thunderdome](https://github.com/mcavoyk/lang-thunderdome) (`challenges/01-http-math/blood/cli.blood`)
