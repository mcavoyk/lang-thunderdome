# Challenge `03-graph-index`: In-memory Graph with Eviction

## Question

**How well does each language handle millions of small objects that point at each other, are shared between threads, and are created and freed all the time?**

Each contender is one command-line program that keeps a graph in memory and runs seeded operations on it: walks along edges, inserts and deletes of nodes and edges, and eviction. Memory safety models, allocators and garbage collectors all show up here, in speed, tail latency, CPU time and memory. The same work runs on a graph of about 100 MB and one of about 2 GB, because the cost of tracing a heap grows with the heap.

Not measured here: parsing (`01-log-stats`), networking (`04-grpc-stream`), and queries that run at the same time as updates.

---

## 1. Command

```sh
graph-index <seed> <nodes> <ttl> <ops-per-round> <warmup-rounds> <rounds>
```

| Argument | Allowed values |
| :--- | :--- |
| `seed` | 0 to 2^64 − 1 |
| `nodes` | The capacity of the graph: a multiple of 64, from 64 to 2^30 |
| `ttl` | The longest time to live, in rounds: 1 to 65,536 |
| `ops-per-round` | 0 to 2^32 − 1 |
| `warmup-rounds`, `rounds` | 0 or more, at most 2^30 together |

All are decimal numbers, written with digits only (no sign). Wrong arguments give a non-zero exit, a message on stderr and nothing on stdout.

The program:

1. runs round 0, which loads the graph, and the warm-up rounds;
2. prints `ready` and waits for a line on stdin (end of input counts as one);
3. runs `rounds` more rounds, which is the **measured part**;
4. prints `done` and waits for another line;
5. prints the report (section 8) and exits `0`.

There is no thread setting. The program finds out how many CPUs it may use. The answer is the same for any number.

---

## 2. Graph

A **node** has:

- an `id`, which never changes;
- a `version`, which identifies the last put (section 5);
- a **payload** of 64 to 512 bytes, in its own allocation;
- `used`, the last round that used it;
- up to 16 outgoing **edges**, in order from oldest to newest. An edge has a target node and a weight. There is at most one edge from one node to another, and none from a node to itself.

IDs run from 0 up to `ids = nodes + nodes / 4`. An ID with a node is **live**.

Nodes are split into **64 partitions** by `id mod 64`. Each has a capacity of `nodes / 64` nodes, its own hash map from ID to node, and its own **LRU list**. Partitions belong to the contract, not to the number of threads.

---

## 3. Ownership and links

- **Each node is its own heap allocation.** Everything that leads to a node is a pointer or reference to it. Not allowed: arrays of nodes linked by index, edges that hold an ID to look up, and arenas or pools that hold many nodes.
- **The partition owns its nodes.** A node is live from the put that creates it until it is deleted, expires or is evicted.
- These links are required, and no others may exist between nodes:

  | Link | Purpose |
  | :--- | :--- |
  | Partition map → node | Find a node by ID |
  | Node → node, outgoing edge | Walks |
  | Node → node, incoming edge | Find the edges to remove along with a node. Their order is free. |
  | Node ↔ node, LRU list | A doubly linked list per partition, least recently used first |

  Edge lists may be growable arrays of links. The work lists of a round may also point at nodes, until the round ends.
- **Links may own or not.** Counted, weak, borrowed, raw and traced pointers are all fine.
- **A removed node must be freed by the end of the round.** That means its memory is returned to the allocator, together with its payload and edge lists. With a tracing garbage collector, it must be unreachable by then. So removing a node must also remove every edge to it.
- Expiry times may be kept as `(id, version)` pairs, since those are not links.

Each contender's `notes.link_cost` in `challenge.toml` says what its links cost: reference counts, locks, runtime checks or tracing.

---

## 4. Random numbers

All arithmetic is on unsigned 64-bit numbers and wraps around. `>>` shifts in zeros.

```text
mix(x):      x = (x xor (x >> 30)) * 0xBF58476D1CE4E5B9
             x = (x xor (x >> 27)) * 0x94D049BB133111EB
             return x xor (x >> 31)

next():      state = state + 0x9E3779B97F4A7C15;  return mix(state)
below(n):    return ((next() >> 32) * n) >> 32
skewed(n):   x = next() >> 32
             y = (((x * x) >> 32) * x) >> 32
             return (y * n) >> 32
```

`skewed` favors low numbers: half of its results are in the lowest eighth. Each operation has its own stream, so any thread can work out any operation.

In round 0, operation `i` (from 0 to `nodes − 1`) starts with `state = mix(seed xor mix(i))`. It is a put of ID `i`, with `ttl = 1 + below(ttl)`.

In every later round `r`, operation `i` starts with `state = mix(seed xor mix(r * 2^32 + i))`. It takes `below(100)` to choose its kind, then its fields in this order:

| `below(100)` | Operation | Fields |
| ---: | :--- | :--- |
| 0–49 | **Walk** | `id = skewed(ids)`, `steps = 8 + below(9)` |
| 50–69 | **Put** | `id = below(ids)`, `ttl = 1 + below(ttl)` |
| 70 | **Delete** | `id = below(ids)` |
| 71–94 | **Link** | `id = skewed(ids)`, `to = below(ids)`, `weight = below(1000)` |
| 95–99 | **Unlink** | `id = skewed(ids)` |

The rest of the stream is used while the operation runs.

---

## 5. Rounds

A round has four steps. Each step sees everything the earlier steps did. Within a step, threads may share the work in any way that gives the results below.

**Step 1: walks.** The graph does not change, apart from `used`. For each walk whose `id` is live:

1. Set the start node's `used` to this round. The other nodes on the path are not marked as used.
2. Add the current node's `id` and `version` to the path. Stop if the path has `steps` entries, or if the node has no outgoing edges.
3. Follow the edge at position `below(number of edges)`, set `state = state xor weight`, and repeat from 2.

The result is the path and a copy of the last node's payload. See section 6 for how long it must live. A walk whose `id` is not live is **missed**.

**Step 2: nodes.** For each ID, apply its puts and deletes in the order of `i`:

- **Put** takes the payload from its stream: `size = 64 + below(449)`, then one `next()` for every 8 bytes or part of them, stored little-endian and cut to `size`. If the ID is not live, it creates a node without edges. It then sets the payload, `used = r`, `version = r * 2^32 + i`, and the round in which the node expires, `r + ttl`. An existing node keeps its edges.
- **Delete** removes the node if the ID is live.

**Removing** a node, here and in step 4, also removes all edges from and to it. The other edges of its neighbors keep their order.

**Step 3: edges.** `id` and `to` mean the nodes that are live after step 2.

1. Each node created in this round that is still live gets its first edges, from the rest of the stream of the put that created it. There are `4 + below(9)` of them, each with `to = below(ids)`, then `weight = below(1000)`.
2. Then, for each source ID, its links and unlinks are applied in the order of `i`:
   - **Link** does nothing if `id` or `to` is not live, or if they are the same. If the edge exists, it only changes the weight. Otherwise it adds the edge as the newest, after removing the oldest if there are already 16. The first edges above follow the same rules.
   - **Unlink** does nothing if `id` is not live or has no edges. Otherwise it removes the edge at position `below(number of edges)`.

**Step 4: eviction.** For each partition:

1. The nodes used in this round move to the end of the LRU list, in order of ID. The list is therefore always in order of `(used, id)`. It is not allowed to scan all nodes to find these.
2. **TTL:** every node whose expiry round is this round is removed.
3. **LRU:** while the partition holds more nodes than its capacity, the first node of the list is removed.

Eviction uses only round numbers, never the clock.

---

## 6. Implementation rules

- **Standard library only**, apart from the hash map. No `unsafe`, SIMD intrinsics or inline assembly in contenders marked `safe`.
- **Hash map:** the one a performance-minded developer in that language would normally choose, as in `01-log-stats`. Record it in the manifest.
- **The allocator is the default** of the toolchain, with its default settings. The same goes for the garbage collector: no code, build option or variable may change its settings, start a collection, or turn it off. The harness passes on only `PATH`.
- **x86-64-v3** for release builds.
- **Walk results are owned by the caller.** Each path and each payload copy is its own new heap allocation, as if the results were waiting to be sent. A thread keeps all its results until it has no more walks to run in that round. It then adds them to the checksum and frees them. Reusing result buffers is not allowed.
- **Work lists** may be reused between rounds, except that anything sized for round 0 must be released before the first later round.
- **Concurrency is up to each contender**, with the same limits as in `01-log-stats`: decide from the CPUs the process may use, no tuning settings, and a short comment that explains the approach.
- **Pure core:** the arithmetic of sections 4, 7 and 8 lives in its own module with no I/O and no allocation. It contains `// GRAPH_EDIT_MARKER` in the function that works out an operation, for the rebuild timing.

---

## 7. Latency

Latency is the time of one walk, from before the ID is looked up until its result is complete, measured with a monotonic clock. Missed walks count too. Working out the operation and adding the result to the checksum are not included.

Updates have no latency of their own, because their parts run in different steps. Their cost shows in `ops/s` and CPU time.

Times are counted in buckets, so that recording them is cheap and the harness can work out the percentiles the same way for everyone. For `n` nanoseconds:

```text
shift  = max(0, number of bits in n − 7)
bucket starts at (n >> shift) << shift
```

A bucket is at most 1.6% wide. Only walks in the measured part are counted.

---

## 8. Report

One `name value` pair per line, separated by one space, in this order:

1. `checksum`: 16 lowercase hexadecimal digits (below).
2. `nodes`, `edges`: live nodes and edges at the end.
3. `walks`, `missed`, `visited`: walks, walks that missed, and path entries.
4. `created`, `updated`, `deleted`: puts that created a node, puts that did not, and deletes that removed one.
5. `linked`, `unlinked`: links that added or changed an edge, not counting the first edges of a node, and unlinks that removed one.
6. `expired`, `evicted`: nodes removed by TTL and by LRU.

The counts from 3 on cover all rounds. All contenders must agree on everything up to here. Then come lines that depend on the run:

7. `collections <n>`: only if the language has a tracing garbage collector. The number of full collections that it started by itself and that ran completely within the measured part. If the program can't tell when a collection started, it leaves out the first one that finished.
8. `latency <start> <count>`: one line per bucket with walks in it, with the start of the bucket in nanoseconds.

### Checksum

```text
fold(h, w)        = mix(h xor w)
fold_bytes(h, b)  = fold in the length of b, then b as little-endian 64-bit words, the last padded with zeros
```

The checksum is the sum of:

- **one value per walk:** start with `h = mix(r * 2^32 + i)`. For a missed walk that is the value. Otherwise fold in `id` and `version` of each path entry, then `fold_bytes` the payload.
- **one value per partition**, after the last round: start with `h = mix(partition number)`. For each node in the order of the LRU list, fold in `id`, `version`, `used` and the number of incoming edges, then `fold_bytes` the payload, then for each outgoing edge fold in the target's `id` and the weight.

---

## 9. Worked example

Every contender must include this as a unit test. `nodes` is 64, so each partition holds one node and `ids` is 80. The operations are given directly. Puts start with `state = 1900 + id`, walks with `state = 7`, and walks have 8 steps. A node is written as `id(used)->[target:weight, ...]`.

| Round | Operations, in order | Graph afterwards |
| ---: | :--- | :--- |
| 0 | put 1 (ttl 9), put 2 (ttl 9), put 3 (ttl 2), put 4 (ttl 9) | `1(0)->[3:893]`, `2(0)->[4:684]`, `3(0)->[]`, `4(0)->[1:74]` |
| 1 | link 1→2 (10), link 1→3 (20), link 4→1 (5), link 1→2 (11), walk 1 | `1(1)->[3:20, 2:11]`, `2(0)->[4:684]`, `3(0)->[]`, `4(0)->[1:5]` |
| 2 | delete 2, walk 1, put 65 (ttl 9), link 65→4 (1), link 3→65 (2) | `4(0)->[]`, `65(2)->[4:1]` |
| 3 | put 66 (ttl 9), walk 4, link 66→4 (3), delete 4, put 4 (ttl 9) | `4(3)->[]`, `65(2)->[]`, `66(3)->[4:3]` |

- Round 0: most of the random first edges have no live target.
- Round 1: 1→3 and 4→1 already exist, and 1→2 does by the time it is linked again, so those links only change the weight. The walk sees the graph from before the round, so its path is 1, 3.
- Round 2: node 3 expires, although it was just linked. Nodes 1 and 65 share a partition with room for one. Both were used in this round, so the lower ID is evicted. The edges to all removed nodes go too.
- Round 3: node 4 is deleted and created again, so 65 loses its edge to it. The link from 66 comes after that step and reaches the new node.

```text
checksum 2d1549f8243dd015
nodes 3
edges 1
walks 3
missed 0
visited 5
created 7
updated 0
deleted 2
linked 7
unlinked 0
expired 1
evicted 1
```

`generator/reference.py --example` prints the same. The reference is a slow, sequential program written separately from the contenders. `mise run test 03-graph-index` compares every contender with it on small graphs, on 1, 2, 3 and 8 CPUs.

---

## 10. Measurements

| | Small | Large |
| :--- | ---: | ---: |
| Live data in Rust (LLVM) | about 100 MB | about 2 GB |
| `nodes` | 131,072 | 2,621,440 |
| `ttl` | 256 | 5,120 |
| Operations per round | 65,536 | 65,536 |
| Warm-up rounds | 16 | 16 |
| Measured rounds | 640 | 640 |
| Logical CPUs | 1 and 8 | 8 |

`ttl` grows with `nodes`, so nodes expire at the same rate in both. The live data includes what the allocator adds to each block.

Every run is a new process, with its CPUs set by affinity. The large graph is not measured on 1 CPU, because that would take more time than all the other runs together. The CPU time on 8 CPUs still includes the work a collector does on idle CPUs. The harness reports the **median of 3 runs**:

- `ops/s`: operations in the measured part, divided by the time between the harness's answer to `ready` and the program's `done`.
- `p50_us`, `p99_us`, `p999_us`: from the latency lines, by nearest rank. The value is the start of the bucket.
- **CPU time** (user + system, `s`) of the whole process in the measured part, from `/proc/<pid>/stat`. A concurrent garbage collector can use CPUs that would otherwise be idle, which `ops/s` alone would hide.
- **Peak RSS** (`VmHWM`, `MB`) at `done`, so it includes loading. `RUBRIC.md` uses `ru_maxrss` for programs that run and exit. This challenge reads the live process instead, as for servers, to leave out the report.
- **Garbage collections**, where there is a collector.
- Binary size, clean build and one-line rebuild, as defined in `RUBRIC.md`.
- **Code lines**: the lines of the program's source in this repository that are not blank and not only a comment. Code it uses from elsewhere in the repository counts; tests, build files, the standard library and external packages do not. `sources` in the manifest lists the files. It describes a contender, and is not a score.

A run is rejected if its checksum differs from the manifest, if the number of timed walks is implausible, or if a garbage-collected contender finishes fewer than 3 collections. Without that last rule, a short run could end before the collector's cost appears.

**Read it like this:** the small graph shows the cost of the pointers, locks and allocator. How much slower a contender gets from the small graph to the large one, both on 8 CPUs, shows cache misses, which everyone has, plus the cost of a larger heap. Reference counts and locks are not garbage collection, so compare `notes.link_cost` before drawing conclusions about it.
