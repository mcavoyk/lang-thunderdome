# Challenge `01-log-stats`: Parse and Summarize a Folder of Logs

## Question

**How well does each language process a lot of real data, including how well it uses the CPUs it's given?**

Each contender is one command-line program that reads a folder of about 200 access logs of very uneven sizes (1 GiB in total), parses and checks every line, groups the lines by route, and prints a sorted summary. There is no networking.

Not measured here: allocation-heavy data structures (the memory challenge), servers (the gRPC challenge), and edit loops (`02-scale-rebuild`).

---

## 1. Command

```sh
log-stats <folder>
```

- Prints the report to stdout and exits `0`.
- Exits non-zero with a message on stderr if the arguments are wrong or the folder or any file in it can't be read. It never prints a partial report.
- There is no thread setting. The program finds out how many CPUs it may use and decides how to use them (see section 5). The output is identical for any number of CPUs.

---

## 2. Input

The folder contains only regular files, with no subfolders. Read every file, whatever its name. File names carry no meaning, and the output doesn't depend on the order files are read in. An empty folder is valid and has zero files.

Lines never continue from one file into the next. Within a file, lines end with `\n`. A last line without `\n` still counts. If the file ends with `\n`, there is no extra empty line after it. An empty file has zero lines.

A valid line has exactly 8 fields, separated by exactly one space:

```text
2026-12-27T16:33:17.482Z INFO api-gateway GET /v1/users/48213 200 1834us 5120b
```

| # | Field | Valid when |
| ---: | :--- | :--- |
| 1 | Timestamp | Exactly `YYYY-MM-DDTHH:MM:SS.mmmZ`: month `01`–`12`, day `01`–`31`, hour `00`–`23`, minute and second `00`–`59`. Days per month are not checked. |
| 2 | Level | `DEBUG`, `INFO`, `WARN` or `ERROR` |
| 3 | Service | 1–32 characters: a lowercase letter, then lowercase letters, digits or `-` |
| 4 | Method | `GET`, `POST`, `PUT`, `PATCH` or `DELETE` |
| 5 | Path | 1–128 bytes, made of 1–8 segments. Each segment is `/` followed by one or more of `A-Z a-z 0-9 . _ -` |
| 6 | Status | 3 digits, `100`–`599` |
| 7 | Latency | A number followed by `us` |
| 8 | Size | A number followed by `b` |

A number is 1–9 digits with no sign and no leading zero, except `0` itself.

Any other line is **malformed**, including empty lines and lines with `\r` or non-ASCII bytes. Malformed lines are counted and otherwise ignored; they never stop the program.

---

## 3. Processing

**Route:** replace every path segment made only of digits with `:id`. `/v1/users/48213/orders` becomes `/v1/users/:id/orders`; `v1` is unchanged.

**Group** valid lines by (service, method, route). For each group, compute:

| Column | Meaning |
| :--- | :--- |
| `count` | Number of lines |
| `errors` | Lines with status `500` or higher |
| `bytes` | Sum of sizes |
| `avg_us` | Sum of latencies divided by `count`, rounded down |
| `p99_us` | 99th percentile latency, from the histogram below |
| `max_us` | Highest latency |

Sums use unsigned 64-bit integers.

**Histogram:** 432 buckets of `u64` per group. For latency `v`, using integer math:

```text
if v < 16:  bucket = v
else:       e = floor(log2(v))
            bucket = 16 + (e - 4) * 16 + ((v >> (e - 4)) & 15)
```

`p99_us` is the smallest latency that belongs to the first bucket where the running total reaches `(count * 99 + 99) / 100`:

```text
if bucket < 16:  bucket
else:            (16 + (bucket - 16) % 16) << ((bucket - 16) / 16)
```

| `v` | Bucket | Reported as |
| ---: | ---: | ---: |
| `15` | `15` | `15` |
| `16` | `16` | `16` |
| `1000` | `111` | `992` |
| `90412` | `214` | `90112` |
| `999999999` | `429` | `973078528` |

---

## 4. Output

Tab-separated, every line ending in `\n`:

1. `files`: number of files read, including empty ones. Then `lines`, `valid`, `malformed`: line counts across all files.
2. `first`, `last`: the earliest and latest valid timestamps. Lines are not guaranteed to be in time order. Print `-` for both if there are no valid lines.
3. `DEBUG`, `INFO`, `WARN`, `ERROR`: valid lines per level.
4. The column header, then one row per group, sorted by `count` (highest first), then service, method and route (byte order).

### Worked example

Every contender must include this as a unit test. The folder holds two files, and one line in `b.log` is empty.

`a.log`:

```text
2026-12-27T16:33:17.482Z INFO api-gateway GET /v1/users/48213 200 1834us 5120b
2026-12-27T16:33:17.483Z ERROR billing POST /v1/invoices 503 90412us 312b
2026-12-27T16:33:17.485Z INFO api-gateway GET /v1/users/7 200 950us 4096b
2026-12-27T16:33:17.480Z WARN api-gateway GET /v1/users/99/orders 404 15us 0b
2026-12-27T16:33:17.490Z INFO billing POST /v1/invoices 201 2100us 88b
```

`b.log`:

```text
2026-12-27T16:33:17.491Z INFO api-gateway GET /v1/users/48213 200 us 5120b
2026-12-27T16:33:17.492Z TRACE billing GET /v1/invoices 200 10us 10b
2026-12-27T16:33:17.493Z INFO billing  GET /v1/invoices 200 10us 10b

2026-12-27T16:33:17.494Z DEBUG search GET /v2/query 599 0us 999999999b
2026-12-27T16:33:17.495Z INFO search GET /v2/query 200 007us 1b
2026-12-27T24:00:00.000Z INFO search GET /v2/query 200 7us 1b
```

Expected output (columns are separated by tabs):

```text
files	2
lines	12
valid	6
malformed	6
first	2026-12-27T16:33:17.480Z
last	2026-12-27T16:33:17.494Z
DEBUG	1
INFO	3
WARN	1
ERROR	1
service	method	route	count	errors	bytes	avg_us	p99_us	max_us
api-gateway	GET	/v1/users/:id	2	0	9216	1392	1792	1834
billing	POST	/v1/invoices	2	1	400	46256	90112	90412
api-gateway	GET	/v1/users/:id/orders	1	0	0	15	15	15
search	GET	/v2/query	1	1	999999999	0	0	0
```

---

## 5. Implementation rules

These keep the comparison about the languages instead of tricks.

- **Standard library only**, apart from the hash map below. No SIMD intrinsics, inline assembly or `unsafe`; `cpp-ftlc` remains the unsafe reference. Standard library search functions such as `memchr` are allowed even if they use SIMD internally.
- **x86-64-v3 (AVX2, BMI2)** for every release build, because Rattle's code always needs it. The `rattle` row is built without proofs, so it is marked unsafe although its source has no `unsafe`.
- **No regular expressions** or general-purpose date parsers. Write the parser by hand.
- **Concurrency is up to each contender.** Use whatever is considered good practice in that language: goroutines, scoped threads, tasks, a pipeline, a work queue. The number of workers and how the work is split are free choices, with three limits:
  - Work it out at run time from the CPUs the process is *allowed* to use, not the machine's total. Don't hard-code a worker count tuned to the benchmark machine.
  - No flags, environment variables or config files for tuning.
  - Explain the approach in a short comment at the top of the module that starts the workers.
- **Hash map:** the one a performance-minded developer in that language would normally choose. That is the built-in map, or one widely used map or hash package if that is the usual advice. Record the choice and version in the manifest. No custom tables written for this dataset.
- **Reading:** ordinary file reads with any buffer size. No memory mapping (Rust, for one, can't do it without `unsafe`), and never hold more than 64 MiB of input in memory at once, across all workers.
- **No allocation per line.** Allocate only for buffers, new groups, map growth, passing work between workers, and output.
- **No knowledge of the dataset.** Don't hard-code its services, routes, line lengths, group count, file names or file sizes. Choosing a strategy from sizes seen at run time is fine.
- **Pure core:** the line parser lives in its own module with no I/O and no allocation. It contains `// PARSER_EDIT_MARKER` for the rebuild timing.

---

## 6. Dataset

The input files are **generated locally and never committed**. A seeded generator writes them to `challenges/01-log-stats/generated/`, which `.gitignore` already covers, the first time the challenge is built, tested or benchmarked. The same seed always produces identical bytes. Only the generator and the expected SHA-256 hashes are tracked in git.

| Files | Size of each | Total |
| ---: | :--- | ---: |
| 1 | 384 MiB | 384 MiB |
| 4 | 96 MiB | 384 MiB |
| 15 | 12 MiB | 180 MiB |
| 180 | 0 bytes to about 1 MiB, at least 3 of them empty | 76 MiB |
| **200** | | **1 GiB** |

The biggest file holds 37.5% of the data. A program that gives each file to one worker can't get more than about 2.7 times faster, however many CPUs it has. Going further means splitting large files without tripping over the many small ones. File names are shuffled so that name order says nothing about size.

- About 13 million lines. Sizes are approximate, because every file ends with a complete line.
- About 250 groups with uneven popularity, so a few routes are very common.
- Latencies follow a long-tailed distribution. About 2% of requests have status `500` or higher.
- Timestamps are slightly out of order within a file, and files overlap in time.
- About 1% malformed lines, covering every rule in section 2.

The generator is written separately from the contenders and also produces the expected report. The manifest records one SHA-256 for the whole dataset (names and contents) and one for the report. The harness checks both before a run.

A second set of small folders, also generated, covers edge cases: an empty folder, an empty file, one file only, thousands of tiny files, no final `\n`, lines longer than the read buffer, thousands of groups, and lines crossing buffer and worker boundaries. These run on 1, 2, 3 and 8 CPUs as part of `test`, not `bench`.

---

## 7. Measurements

The same program and command run twice; only the CPUs it is allowed to use change:

| Test | CPUs allowed |
| :--- | :--- |
| **One CPU** | 1 logical CPU |
| **Eight CPUs** | 8 logical CPUs |

The harness sets this with CPU affinity. Eight leaves a third of the 12-core reference machine free. Under WSL2 the host decides which physical cores run the work, so the reported core layout is not meaningful and the harness does not select cores by it. On one CPU, background work such as Go's garbage collector counts against the program, and so does any overhead from its concurrency design.

For each test, read all the files once so they're cached in memory by the operating system, then take the **median of 5 runs**. The time covers the whole process, from start to exit. Stdout must match the expected report byte for byte in every run, or the contender fails.

**Headline:**
- Speed on one CPU (`MB/s`)
- Speed on eight CPUs (`MB/s`)

**Supporting:**
- Speedup from one to eight CPUs
- CPU time (user + system, `s`), which shows what the speedup cost, and the spread between the fastest and slowest run
- Peak memory (`MB`) on eight CPUs, not counting the harness's own memory
- Binary size, clean build and one-line rebuild, as defined in `RUBRIC.md`

---

## 8. Dataset size check

If the fastest program finishes the eight-CPU test in under 0.25 s, startup time and noise matter too much. In that case, scale every file up to reach 4 GiB in total.
