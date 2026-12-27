"""Seeded log lines for the main dataset and the edge cases.

Only integer arithmetic and `getrandbits` are used, so the same seed gives the
same bytes on every machine and Python version.
"""

from __future__ import annotations

import datetime as dt
import hashlib
import random

from report import Report

EPOCH = dt.datetime(2026, 12, 26)
GROUPS = 250
PICKS = 1 << 16

SERVICES = (
    "api-gateway", "auth", "billing", "cart", "catalog", "checkout", "email", "fraud", "geo", "identity",
    "inventory", "ledger", "media2", "notifications", "orders", "payments", "pricing", "profile",
    "recommendations", "reviews", "search", "sessions", "shipping", "webhooks",
)
NOUNS = (
    "users", "orders", "items", "invoices", "carts", "products", "sessions", "tokens", "payments", "refunds",
    "addresses", "reviews", "ratings", "coupons", "shipments", "events", "messages", "images", "regions",
    "price-lists", "audit_logs", "feature.flags", "Reports", "webhooks",
)
SHAPES = (
    "/v{v}/{a}", "/v{v}/{a}/:id", "/v{v}/{a}/:id/{b}", "/v{v}/{a}/:id/{b}/:id", "/{a}/{b}/search",
    "/internal/{a}/v{v}/status", "/assets/{a}/{b}.min.js", "/v{v}/{a}/:id/{b}/:id/history/latest",
)
METHODS = ("GET",) * 5 + ("POST",) * 3 + ("PUT", "PATCH", "DELETE")
# 1024 entries, 22 of them (2.1%) at 500 or higher.
STATUSES = (
    (200,) * 780 + (201,) * 90 + (204,) * 40 + (301,) * 12 + (304,) * 30 + (400,) * 14 + (401,) * 10
    + (404,) * 20 + (409,) * 3 + (429,) * 3 + (500,) * 9 + (502,) * 4 + (503,) * 7 + (504,) * 2
)
# Latency multiplier: most requests stay near the route's base time, few take far longer.
TAIL = (1,) * 180 + (2,) * 40 + (4,) * 18 + (8,) * 9 + (20,) * 5 + (60,) * 2 + (250,) + (1500,)


def seeded(*parts: object) -> random.Random:
    digest = hashlib.sha256(":".join(map(str, parts)).encode()).digest()
    return random.Random(int.from_bytes(digest[:16], "big"))


def shuffle(rng: random.Random, items: list) -> None:
    for i in range(len(items) - 1, 0, -1):
        j = rng.getrandbits(32) % (i + 1)
        items[i], items[j] = items[j], items[i]


def make_groups(seed: object, count: int = GROUPS) -> tuple[list[tuple], list[int]]:
    """Return the groups as (key, route pieces, base latency), and a table of weighted picks."""
    rng = seeded(seed, "groups")

    def one(options: tuple) -> object:
        return options[rng.getrandbits(32) % len(options)]

    keys: dict[tuple[str, str, str], None] = {}
    while len(keys) < count:
        route = str(one(SHAPES)).format(v=1 + rng.getrandbits(8) % 3, a=one(NOUNS), b=one(NOUNS))
        keys[(str(one(SERVICES)), str(one(METHODS)), route)] = None
    groups = [(key, key[2].split(":id"), 150 << (rng.getrandbits(16) % 8)) for key in keys]

    weights = [10**9 // (i + 2) for i in range(count)]
    total = sum(weights)
    picks: list[int] = []
    for i, weight in enumerate(weights):
        picks += [i] * max(1, weight * PICKS // total)
    while len(picks) < PICKS:
        picks.append(len(picks) % count)
    return groups, picks[:PICKS]


def second_text(second: int) -> str:
    return (EPOCH + dt.timedelta(seconds=second)).strftime("%Y-%m-%dT%H:%M:%S")


def _long(prefix: str, length: int, fill: str) -> str:
    return prefix + fill * (length - len(prefix))


# Each entry breaks exactly one rule. `f` is a valid line's 8 fields.
FIELD_BREAKS: tuple[tuple[int, object], ...] = (
    # 1: timestamp
    (0, lambda f: f[:5] + "00" + f[7:]),
    (0, lambda f: f[:5] + "13" + f[7:]),
    (0, lambda f: f[:8] + "00" + f[10:]),
    (0, lambda f: f[:8] + "32" + f[10:]),
    (0, lambda f: f[:11] + "24" + f[13:]),
    (0, lambda f: f[:14] + "60" + f[16:]),
    (0, lambda f: f[:17] + "60" + f[19:]),
    (0, lambda f: f[:-1]),
    (0, lambda f: f[:-2] + "Z"),
    (0, lambda f: f[:-1] + "0Z"),
    (0, lambda f: f[:-1] + "z"),
    (0, lambda f: f[:10] + "t" + f[11:]),
    (0, lambda f: f[:19] + "," + f[20:]),
    (0, lambda f: f[:4] + "/" + f[5:7] + "/" + f[8:]),
    (0, lambda f: "2O" + f[2:]),
    (0, lambda f: f[:22] + "x" + f[23:]),
    # 2: level
    (1, lambda f: "TRACE"),
    (1, lambda f: f.lower()),
    (1, lambda f: f + "S"),
    (1, lambda f: f[:-1]),
    # 3: service
    (2, lambda f: f.upper()),
    (2, lambda f: "2" + f[1:]),
    (2, lambda f: "-" + f[1:]),
    (2, lambda f: f + "_a"),
    (2, lambda f: _long(f, 33, "x")),
    # 4: method
    (3, lambda f: "HEAD"),
    (3, lambda f: f.lower()),
    (3, lambda f: f + "S"),
    # 5: path
    (4, lambda f: f[1:]),
    (4, lambda f: "/"),
    (4, lambda f: f + "/"),
    (4, lambda f: "/" + f),
    (4, lambda f: f + "?page=2"),
    (4, lambda f: f + "/%20"),
    (4, lambda f: f + "/caf\u00e9"),
    (4, lambda f: f + "/\udcff"),
    (4, lambda f: "/a/b/c/d/e/f/g/h/i"),
    (4, lambda f: _long(f, 129, "y")),
    # 6: status
    (5, lambda f: "099"),
    (5, lambda f: "600"),
    (5, lambda f: "20"),
    (5, lambda f: "2000"),
    (5, lambda f: "2x0"),
    # 7: latency
    (6, lambda f: "us"),
    (6, lambda f: "0" + f),
    (6, lambda f: "-" + f),
    (6, lambda f: "+" + f),
    (6, lambda f: "1000000000us"),
    (6, lambda f: f[:-2]),
    (6, lambda f: f[:-2] + "ms"),
    (6, lambda f: f + "s"),
    # 8: size
    (7, lambda f: "b"),
    (7, lambda f: "00b"),
    (7, lambda f: "-1b"),
    (7, lambda f: "4294967296b"),
    (7, lambda f: f[:-1]),
    (7, lambda f: f[:-1] + "B"),
    (7, lambda f: f + "b"),
)
LINE_BREAKS = (
    lambda f: "",
    lambda f: " ".join(f) + " ",
    lambda f: " " + " ".join(f),
    lambda f: " ".join(f) + "\r",
    lambda f: " ".join(f) + " extra",
    lambda f: " ".join(f[:7]),
    lambda f: " ".join(f[:2] + f[3:]),
    lambda f: " ".join(f[:3]) + "  " + " ".join(f[3:]),
    lambda f: "\t".join(f),
    lambda f: "panic: runtime error: index out of range",
    lambda f: "\x00" * 16,
)
BREAKS = len(FIELD_BREAKS) + len(LINE_BREAKS)


def break_line(fields: list[str], kind: int) -> str:
    """Return a malformed version of a valid line."""
    if kind < len(FIELD_BREAKS):
        index, change = FIELD_BREAKS[kind]
        fields = list(fields)
        fields[index] = change(fields[index])
        return " ".join(fields)
    return LINE_BREAKS[kind - len(FIELD_BREAKS)](fields)


def encode(lines: list[str]) -> bytes:
    lines.append("")
    return "\n".join(lines).encode("utf-8", "surrogateescape")


def make_lines(
    rng: random.Random, groups: list[tuple], picks: list[int], start_ms: int, target_bytes: int
) -> tuple[bytes, Report]:
    """Write about `target_bytes` of lines, recording the report from the values used to build them."""
    report = Report()
    lines: list[str] = []
    seconds: dict[int, str] = {}
    written = 0
    now = start_ms
    bits = rng.getrandbits
    while written < target_bytes:
        r = bits(96)
        now += r & 31
        ms = now + ((r >> 5) & 1023)  # up to a second out of order
        r >>= 15
        second = ms // 1000
        prefix = seconds.get(second)
        if prefix is None:
            prefix = seconds[second] = second_text(second)
        ts = f"{prefix}.{ms % 1000:03d}Z"

        key, pieces, base = groups[picks[r & 65535]]
        r >>= 16
        status = STATUSES[r & 1023]
        r >>= 10
        if status >= 500:
            level = "ERROR"
        elif status >= 400:
            level = "WARN"
        else:
            level = "DEBUG" if r & 15 == 0 else "INFO"
        r >>= 4
        latency = (base + (r & 4095) * base // 4096) * TAIL[(r >> 12) & 255]
        r >>= 20
        size = r & ((1 << (6 + 2 * (r >> 28))) - 1) if r & 63 else 0

        path = pieces[0]
        for piece in pieces[1:]:
            path += str(bits(27) >> (bits(8) % 24)) + piece
        if bits(10) < 10:  # about 1%
            fields = [ts, level, key[0], key[1], path, str(status), f"{latency}us", f"{size}b"]
            line = break_line(fields, bits(16) % BREAKS)
            report.malformed += 1
        else:
            line = f"{ts} {level} {key[0]} {key[1]} {path} {status} {latency}us {size}b"
            report.add(ts, level, key, status, latency, size)
        lines.append(line)
        written += len(line) + 1
    return encode(lines), report
