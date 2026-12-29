# AGENTS.md

## Purpose

`lang-thunderdome` is a reproducible benchmark arena comparing languages and compilers (Go, Rust via LLVM and Forge, Blood, C++ via Fil-C and ftlc) on build speed, incremental rebuilds, binary size, memory, runtime performance and safety. The product is **trustworthy numbers**: fairness and reproducibility matter more than making any contender look good.

- [`README.md`](README.md): overview, quick start, repo layout
- [`RUBRIC.md`](RUBRIC.md): frozen v1.0 scoring rules, and how to add challenges, contenders and targets
- `challenges/<id>/SPEC.md`: the contract each implementation must meet
- `challenges/<id>/challenge.toml`: contender names, build/test commands and workload settings

## Commands

```sh
mise run list
mise run test  <challenge> -- --only blood
mise run build <challenge> -- --only blood
mise run bench 01-log-stats                  # 8 CPUs, set in challenge.toml
mise run bench 02-scale-rebuild              # 8 CPUs, set in challenge.toml
mise run bench 03-graph-index                # 8 CPUs, set in challenge.toml
mise run bench 04-grpc-stream                # 8 CPUs: 2 for the server, 6 for h2load
mise run compare <challenge>                 # published vs pending
mise run accept <challenge>                  # publish pending to results/
mise run test-harness                        # harness unit tests
```

## Benchmarking rules

- **Run benchmarks alone.** Never run two at once, or alongside builds or tests. Tests and builds of different challenges may overlap.
- **Warm caches first.** In a fresh clone or worktree, run `test` and `build` before `bench`; otherwise "clean build" times include one-off dependency and stdlib compilation.
- **`bench` writes to `results/.pending/`**, never `results/`; `accept` publishes. `--only` re-measures those contenders and keeps the other rows. Use `--out-dir <tmp>` for experiments.
- **Keep the CPU count the same** as the published snapshot (see its header). `--only` runs refuse a mismatch; full runs only warn.
- **Never hand-edit `results/`.** Change the manifest or harness, re-run and `accept`.
- `02-scale-rebuild` runs `go clean -cache`, which clears the user's global Go build cache.
- `01-log-stats`, `02-scale-rebuild` and `03-graph-index` need `rattle` on `PATH` and its source checkout, for the standard library and test runner. Set `RATTLE_HOME` to the checkout's `rattle/` folder if it is not `~/dev/github.com/anthropics/rattle/rattle`. The `rattle-proved` row in `02` also needs `bazel`, about 15 GB in `~/.cache/bazel`, and, the first time, several minutes to prove the standard library.
- `01-log-stats` keeps 4 GiB of generated logs in `generated/`. After a generator or `[workload]` change, copy the hashes `generate.py` prints into `challenge.toml`; `bench` refuses to start if they differ.
- `03-graph-index` checks results against `checksum` in `challenge.toml`. After changing the spec, sizes or `[workload]`, update `generator/reference.py` too, and set the checksum only once every contender agrees on it.
- `04-grpc-stream` needs `uv` for `build`, `test` and `bench`, and the `h2load` version named in `challenge.toml` for `bench`. After changing `proto/shop.proto`, run `generator/codegen.sh` and commit the generated Go, Rust, Blood and C++ code.
- Benchmarks temporarily edit source at `*_EDIT_MARKER` comments. Keep the markers, and check `git status` if a run is interrupted.

## Code rules

- Don't change the algorithm, test vectors or expected checksums to help a contender. Every implementation must do the same work.
- No `unsafe` in contenders marked `safe = true`. Core math stays free of I/O and heap allocation.
- `challenges/*/generated/` is gitignored output. Edit the challenge's `generator/` instead.

## Upgrading a toolchain

1. Install it, and read its release notes for migrations.
2. Update the version in `name`, `hash_map` and `notes.library` in each `challenge.toml`, and in any `SPEC.md` that mentions it.
3. Refresh lockfiles.
4. Run tests, then full benchmarks for every challenge, `accept` them, and commit the regenerated `results/`.
5. Re-check any affected `findings/`. Each records the version it was measured on, so don't bump that version without re-measuring.
