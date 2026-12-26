# `std`: Expose available CPU / worker count without requiring `std.os.Libc` (`.Ffi` capability)

## Summary

Writing a portable multi-reactor `SO_REUSEPORT` `http.BoundServer` (or sizing any worker/shard pool to the host machine's core count) currently has no way to query the host CPU count without opting into FFI:

- `std.os.cpu_count()` (`std/os.blood:650`) requires `needs { std.os.Libc }`, which is rejected unless the package declares `ffi` in `package.blood`:
  ```text
  [check] rejected service_wiring: cannot provide `std.os.Libc`: package does not declare capability `.Ffi`
  ```
- `std.tasks.Tasks.carrier_limit()` (and `http.WorkerPool.max_workers()`) returns the runtime's max carrier slot ceiling (e.g. `382` on a 24-core Linux machine), not the physical/available CPU count—so using it to size `SO_REUSEPORT` shards spawns hundreds of threads and `io_uring` rings.

As a result, pure-Blood packages without `ffi` must hardcode a fixed shard/worker count (e.g. `16`), which either under-utilizes high-core machines or over-provisions small ones.

## Minimal Reproducer

```blood
namespace repro

pub fn main() {
    provide { std.sys.Host, std.tasks.PoolTasks } {
        // Fails check: requires std.os.Libc (.Ffi capability)
        let cpus = provide { std.os.Libc } { std.os.cpu_count() }
        std.sys.Stdio.eprintln("cpus=$cpus")
    }
}
```

And with `carrier_limit()`:

```blood
let limit = std.tasks.Tasks.carrier_limit() // returns 382 on a 24-core host
```

## Suggestion

Expose a capability-safe CPU count API (e.g. `std.tasks.Tasks.available_parallelism()` / `std.tasks.Tasks.cpu_count()`, or under `std.sys.Host` / `std.sys.Env`) that returns the host's available logical CPU count (respecting cgroup/affinity limits where applicable) without requiring `std.os.Libc` / `.Ffi`.

- Tested in: [lang-thunderdome](https://github.com/mcavoyk/lang-thunderdome) (`challenges/01-http-math/blood/server.blood`)
