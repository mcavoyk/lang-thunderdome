"""Collects per-line values and prints the report defined in SPEC.md sections 3 and 4."""

from __future__ import annotations

LEVELS = ("DEBUG", "INFO", "WARN", "ERROR")


def bucket_of(v: int) -> int:
    if v < 16:
        return v
    e = v.bit_length() - 1
    return 16 + (e - 4) * 16 + ((v >> (e - 4)) & 15)


def bucket_floor(bucket: int) -> int:
    if bucket < 16:
        return bucket
    return (16 + (bucket - 16) % 16) << ((bucket - 16) // 16)


class Report:
    """Partial results that can be merged. Holds plain dicts so it can be pickled."""

    def __init__(self) -> None:
        self.files = 0
        self.malformed = 0
        self.first: str | None = None
        self.last: str | None = None
        self.levels = dict.fromkeys(LEVELS, 0)
        # (service, method, route) -> [errors, bytes, latency sum, max latency, {bucket: count}]
        self.groups: dict[tuple[str, str, str], list] = {}

    def add(self, ts: str, level: str, key: tuple[str, str, str], status: int, latency: int, size: int) -> None:
        if self.first is None or ts < self.first:
            self.first = ts
        if self.last is None or ts > self.last:
            self.last = ts
        self.levels[level] += 1
        group = self.groups.get(key)
        if group is None:
            group = self.groups[key] = [0, 0, 0, 0, {}]
        if status >= 500:
            group[0] += 1
        group[1] += size
        group[2] += latency
        if latency > group[3]:
            group[3] = latency
        bucket = bucket_of(latency)
        group[4][bucket] = group[4].get(bucket, 0) + 1

    def merge(self, other: Report) -> None:
        self.files += other.files
        self.malformed += other.malformed
        if other.first is not None and (self.first is None or other.first < self.first):
            self.first = other.first
        if other.last is not None and (self.last is None or other.last > self.last):
            self.last = other.last
        for level, count in other.levels.items():
            self.levels[level] += count
        for key, theirs in other.groups.items():
            ours = self.groups.setdefault(key, [0, 0, 0, 0, {}])
            for i in range(3):
                ours[i] += theirs[i]
            ours[3] = max(ours[3], theirs[3])
            for bucket, count in theirs[4].items():
                ours[4][bucket] = ours[4].get(bucket, 0) + count

    def render(self) -> bytes:
        valid = sum(self.levels.values())
        out = [
            ("files", self.files),
            ("lines", valid + self.malformed),
            ("valid", valid),
            ("malformed", self.malformed),
            ("first", self.first or "-"),
            ("last", self.last or "-"),
            *self.levels.items(),
            ("service", "method", "route", "count", "errors", "bytes", "avg_us", "p99_us", "max_us"),
        ]
        rows = []
        for (service, method, route), (errors, size, latency, highest, hist) in self.groups.items():
            count = sum(hist.values())
            rank = (count * 99 + 99) // 100
            seen = 0
            for bucket in sorted(hist):
                seen += hist[bucket]
                if seen >= rank:
                    break
            p99 = bucket_floor(bucket)
            rows.append((service, method, route, count, errors, size, latency // count, p99, highest))
        # Every byte in a key is ASCII, so str order is byte order.
        rows.sort(key=lambda r: (-r[3], r[0], r[1], r[2]))
        return "".join("\t".join(map(str, row)) + "\n" for row in [*out, *rows]).encode("ascii")
