#!/usr/bin/env python3
"""Slow, sequential reference for SPEC.md. It shares no code or design with the contenders.

    reference.py <seed> <nodes> <ttl> <ops-per-round> <warmup-rounds> <rounds>

Prints the part of a contender's report that must match. `--example` prints the worked
example of SPEC.md section 9 instead.
"""

from __future__ import annotations

import sys
from collections.abc import Callable
from dataclasses import dataclass, field

M64 = (1 << 64) - 1
PARTITIONS = 64
MAX_EDGES = 16
COUNTERS = (
    "walks", "missed", "visited", "created", "updated", "deleted",
    "linked", "unlinked", "expired", "evicted",
)  # fmt: skip


def mix(x: int) -> int:
    x = ((x ^ (x >> 30)) * 0xBF58476D1CE4E5B9) & M64
    x = ((x ^ (x >> 27)) * 0x94D049BB133111EB) & M64
    return x ^ (x >> 31)


class Rng:
    def __init__(self, state: int) -> None:
        self.state = state

    def next(self) -> int:
        self.state = (self.state + 0x9E3779B97F4A7C15) & M64
        return mix(self.state)

    def below(self, n: int) -> int:
        return ((self.next() >> 32) * n) >> 32

    def skewed(self, n: int) -> int:
        x = self.next() >> 32
        x2 = (x * x) >> 32
        return (((x2 * x) >> 32) * n) >> 32


@dataclass
class Op:
    kind: str
    id: int
    rng: Rng
    to: int = 0
    weight: int = 0
    ttl: int = 0
    steps: int = 0


@dataclass(eq=False)
class Node:
    id: int
    version: int = 0
    used: int = 0
    expires: int = 0
    payload: bytes = b""
    out: list[list] = field(default_factory=list)  # [target node, weight], oldest first


def load_op(seed: int, ttl: int, index: int) -> Op:
    rng = Rng(mix(seed ^ mix(index)))
    return Op("put", index, rng, ttl=1 + rng.below(ttl))


def round_op(seed: int, ids: int, ttl: int, number: int, index: int) -> Op:
    rng = Rng(mix(seed ^ mix(number << 32 | index)))
    kind = rng.below(100)
    if kind < 50:
        return Op("walk", rng.skewed(ids), rng, steps=8 + rng.below(9))
    if kind < 70:
        return Op("put", rng.below(ids), rng, ttl=1 + rng.below(ttl))
    if kind < 71:
        return Op("delete", rng.below(ids), rng)
    if kind < 95:
        return Op("link", rng.skewed(ids), rng, to=rng.below(ids), weight=rng.below(1000))
    return Op("unlink", rng.skewed(ids), rng)


def fold_bytes(h: int, data: bytes) -> int:
    h = mix(h ^ len(data))
    for i in range(0, len(data), 8):
        h = mix(h ^ int.from_bytes(data[i : i + 8], "little"))
    return h


class Graph:
    def __init__(self, nodes: int) -> None:
        self.ids = nodes + nodes // 4
        self.capacity = nodes // PARTITIONS
        self.live: dict[int, Node] = {}
        self.sum = 0
        self.count = dict.fromkeys(COUNTERS, 0)

    def remove(self, node: Node) -> None:
        del self.live[node.id]
        for other in self.incoming(node):
            other.out = [e for e in other.out if e[0] is not node]

    def incoming(self, node: Node) -> list[Node]:
        return [n for n in self.live.values() if any(e[0] is node for e in n.out)]

    def link(self, node: Node, to: Node | None, weight: int) -> bool:
        if to is None or to is node:
            return False
        for edge in node.out:
            if edge[0] is to:
                edge[1] = weight
                return True
        if len(node.out) == MAX_EDGES:
            node.out.pop(0)
        node.out.append([to, weight])
        return True

    def walk(self, number: int, index: int, op: Op) -> None:
        self.count["walks"] += 1
        h = mix(number << 32 | index)
        node = self.live.get(op.id)
        if node is None:
            self.count["missed"] += 1
            self.sum = (self.sum + h) & M64
            return
        node.used = number
        for step in range(op.steps):
            h = mix(mix(h ^ node.id) ^ node.version)
            self.count["visited"] += 1
            if step == op.steps - 1 or not node.out:
                break
            to, weight = node.out[op.rng.below(len(node.out))]
            op.rng.state ^= weight
            node = to
        self.sum = (self.sum + fold_bytes(h, node.payload)) & M64

    def put(self, number: int, index: int, op: Op, created: list[tuple[Node, Rng]]) -> None:
        size = 64 + op.rng.below(449)
        words = b"".join(op.rng.next().to_bytes(8, "little") for _ in range((size + 7) // 8))
        node = self.live.get(op.id)
        if node is None:
            node = self.live[op.id] = Node(op.id)
            created.append((node, op.rng))
            self.count["created"] += 1
        else:
            self.count["updated"] += 1
        node.version = number << 32 | index
        node.used = number
        node.expires = number + op.ttl
        node.payload = words[:size]

    def round(self, number: int, ops: list[Op]) -> None:
        # 1. Walks see the graph as the previous round left it.
        for i, op in enumerate(ops):
            if op.kind == "walk":
                self.walk(number, i, op)
        # 2. Nodes.
        created: list[tuple[Node, Rng]] = []
        for i, op in enumerate(ops):
            if op.kind == "put":
                self.put(number, i, op, created)
            elif op.kind == "delete" and op.id in self.live:
                self.remove(self.live[op.id])
                self.count["deleted"] += 1
        # 3. Edges.
        for node, rng in created:
            if self.live.get(node.id) is node:
                for _ in range(4 + rng.below(9)):
                    to, weight = rng.below(self.ids), rng.below(1000)
                    self.link(node, self.live.get(to), weight)
        for op in ops:
            node = self.live.get(op.id)
            if node is None:
                continue
            if op.kind == "link":
                self.count["linked"] += self.link(node, self.live.get(op.to), op.weight)
            elif op.kind == "unlink" and node.out:
                node.out.pop(op.rng.below(len(node.out)))
                self.count["unlinked"] += 1
        # 4. Eviction.
        for node in [n for n in self.live.values() if n.expires == number]:
            self.remove(node)
            self.count["expired"] += 1
        for part in self.partitions():
            for node in part[: max(0, len(part) - self.capacity)]:
                self.remove(node)
                self.count["evicted"] += 1

    def partitions(self) -> list[list[Node]]:
        """The live nodes of each partition, least recently used first."""
        parts: list[list[Node]] = [[] for _ in range(PARTITIONS)]
        for node in self.live.values():
            parts[node.id % PARTITIONS].append(node)
        return [sorted(part, key=lambda n: (n.used, n.id)) for part in parts]

    def report(self) -> str:
        incoming = dict.fromkeys(self.live, 0)
        for node in self.live.values():
            for to, _ in node.out:
                incoming[to.id] += 1
        total = self.sum
        for number, part in enumerate(self.partitions()):
            h = mix(number)
            for node in part:
                for word in (node.id, node.version, node.used, incoming[node.id]):
                    h = mix(h ^ word)
                h = fold_bytes(h, node.payload)
                for to, weight in node.out:
                    h = mix(mix(h ^ to.id) ^ weight)
            total = (total + h) & M64
        lines = [f"checksum {total:016x}", f"nodes {len(self.live)}", f"edges {sum(incoming.values())}"]
        return "".join(line + "\n" for line in [*lines, *(f"{k} {v}" for k, v in self.count.items())])


def run(seed: int, nodes: int, ttl: int, ops: int, warmup: int, rounds: int) -> str:
    graph = Graph(nodes)
    graph.round(0, [load_op(seed, ttl, i) for i in range(nodes)])
    for r in range(1, warmup + rounds + 1):
        graph.round(r, [round_op(seed, graph.ids, ttl, r, i) for i in range(ops)])
    return graph.report()


def example(show: Callable[[str], None] = print) -> None:
    """SPEC.md section 9: explicit operations on 64 nodes' worth of capacity (1 per partition)."""
    graph = Graph(64)

    def put(id: int, ttl: int) -> Op:
        return Op("put", id, Rng(1900 + id), ttl=ttl)

    def link(a: int, b: int, weight: int) -> Op:
        return Op("link", a, Rng(0), to=b, weight=weight)

    def state(number: int) -> None:
        nodes = "; ".join(
            f"{n.id}(used {n.used})->[{', '.join(f'{to.id}:{w}' for to, w in n.out)}]"
            for n in sorted(graph.live.values(), key=lambda n: n.id)
        )
        show(f"round {number}: {nodes}")

    rounds = [
        [put(1, 9), put(2, 9), put(3, 2), put(4, 9)],
        [link(1, 2, 10), link(1, 3, 20), link(4, 1, 5), link(1, 2, 11), Op("walk", 1, Rng(7), steps=8)],
        [Op("delete", 2, Rng(0)), Op("walk", 1, Rng(7), steps=8), put(65, 9), link(65, 4, 1), link(3, 65, 2)],
        [put(66, 9), Op("walk", 4, Rng(7), steps=8), link(66, 4, 3), Op("delete", 4, Rng(0)), put(4, 9)],
    ]
    for number, ops in enumerate(rounds):
        graph.round(number, ops)
        state(number)
    show(graph.report())


def main() -> int:
    if sys.argv[1:] == ["--example"]:
        example()
        return 0
    if len(sys.argv) != 7:
        print(__doc__, file=sys.stderr)
        return 2
    print(run(*map(int, sys.argv[1:])), end="")
    return 0


if __name__ == "__main__":
    sys.exit(main())
