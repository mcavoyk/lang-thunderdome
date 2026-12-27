"""Small folders that cover the edge cases in SPEC.md section 6."""

from __future__ import annotations

import os
from pathlib import Path

from lines import BREAKS, break_line, make_groups, make_lines, second_text, seeded

WORKED_A = b"""\
2026-12-27T16:33:17.482Z INFO api-gateway GET /v1/users/48213 200 1834us 5120b
2026-12-27T16:33:17.483Z ERROR billing POST /v1/invoices 503 90412us 312b
2026-12-27T16:33:17.485Z INFO api-gateway GET /v1/users/7 200 950us 4096b
2026-12-27T16:33:17.480Z WARN api-gateway GET /v1/users/99/orders 404 15us 0b
2026-12-27T16:33:17.490Z INFO billing POST /v1/invoices 201 2100us 88b
"""
WORKED_B = b"""\
2026-12-27T16:33:17.491Z INFO api-gateway GET /v1/users/48213 200 us 5120b
2026-12-27T16:33:17.492Z TRACE billing GET /v1/invoices 200 10us 10b
2026-12-27T16:33:17.493Z INFO billing  GET /v1/invoices 200 10us 10b

2026-12-27T16:33:17.494Z DEBUG search GET /v2/query 599 0us 999999999b
2026-12-27T16:33:17.495Z INFO search GET /v2/query 200 007us 1b
2026-12-27T24:00:00.000Z INFO search GET /v2/query 200 7us 1b
"""
# Copied from SPEC.md, not produced by the reference.
WORKED_EXPECTED = b"""\
files\t2
lines\t12
valid\t6
malformed\t6
first\t2026-12-27T16:33:17.480Z
last\t2026-12-27T16:33:17.494Z
DEBUG\t1
INFO\t3
WARN\t1
ERROR\t1
service\tmethod\troute\tcount\terrors\tbytes\tavg_us\tp99_us\tmax_us
api-gateway\tGET\t/v1/users/:id\t2\t0\t9216\t1392\t1792\t1834
billing\tPOST\t/v1/invoices\t2\t1\t400\t46256\t90112\t90412
api-gateway\tGET\t/v1/users/:id/orders\t1\t0\t0\t15\t15\t15
search\tGET\t/v2/query\t1\t1\t999999999\t0\t0\t0
"""

VALID = b"2026-12-27T16:33:17.482Z INFO api GET /v1/users/48213 200 1834us 5120b"
EIGHT = "/1/22/333/4444/55555/666666/7777777/88888888"
LIMITS = (
    "0000-01-01T00:00:00.000Z DEBUG a GET /a 100 0us 0b",
    "9999-12-31T23:59:59.999Z ERROR a GET /a 599 999999999us 999999999b",
    "2026-02-31T00:00:00.000Z INFO a GET /a 499 15us 1b",
    "2026-12-27T00:00:00.000Z INFO a GET /a 500 16us 9b",
    f"2026-12-27T00:00:00.000Z INFO {'a' * 32} DELETE {EIGHT} 200 31us 10b",
    f"2026-12-27T00:00:00.000Z INFO a-9- PATCH /{'9' * 127} 200 32us 10b",
    f"2026-12-27T00:00:00.000Z INFO a PATCH /{'9' * 126}x 200 33us 10b",
    "2026-12-27T00:00:00.000Z WARN a PUT /./../-/_/A.Z/0x1/1a/a1 200 1000us 10b",
    "2026-12-27T00:00:00.000Z WARN a-b GET /0/00/:id 200 1000us 10b",  # ':' is not allowed
    # Sorting: '-' sorts before digits and letters, and a prefix sorts first.
    "2026-12-27T00:00:00.000Z WARN a-b GET /z 200 1us 1b",
    "2026-12-27T00:00:00.000Z WARN ab GET /a 200 1us 1b",
    "2026-12-27T00:00:00.000Z WARN a GET /z-a 200 1us 1b",
    "2026-12-27T00:00:00.000Z WARN a GET /z/a 200 1us 1b",
    "2026-12-27T00:00:00.000Z WARN a GET /z 200 1us 1b",
    "2026-12-27T00:00:00.000Z WARN a GET /z/1 200 1us 1b",
    "2026-12-27T00:00:00.000Z WARN a GET /Z 200 1us 1b",
)


def small_lines(seed: int, name: str, target_bytes: int, groups: int = 40) -> bytes:
    table, picks = make_groups(f"{seed}:edge", groups)
    return make_lines(seeded(seed, "edge", name), table, picks, 3_600_000, target_bytes)[0]


def aligned(seed: int, delta: int, size: int = 6 << 20, step: int = 4096) -> bytes:
    """A line ends `delta` bytes away from every multiple of `step`, by padding each group of lines."""
    source = small_lines(seed, f"aligned{delta}", size).split(b"\n")
    out = bytearray()
    next_line = 0
    for edge in range(step, size + 1, step):
        end = edge + delta
        while len(out) + len(source[next_line]) + 1 + len(VALID) + 160 < end:
            out += source[next_line] + b"\n"
            next_line += 1
        # One valid line, padded through its path, then one short malformed line to hit `end` exactly.
        out += VALID + b"\n"
        out += b"~" * (end - len(out) - 1) + b"\n"
        assert len(out) == end
    return bytes(out)


def cases(seed: int) -> dict[str, dict[bytes, bytes]]:
    """Return case name -> {file name: contents}."""
    mixed = small_lines(seed, "mixed", 200_000)
    rng = seeded(seed, "edge", "tiny")

    tiny = {}
    pool = small_lines(seed, "tiny", 600_000).split(b"\n")[:-1]
    for i in range(4000):
        n = rng.getrandbits(8) % 4
        tiny[b"%05d.log" % i] = b"".join(line + b"\n" for line in (pool.pop() for _ in range(n)))

    long_valid_start = VALID[:-1]
    long_lines = b"".join(
        VALID + b"\n" + filler + b"\n"
        for filler in (
            b"x" * 70_000,
            VALID[: VALID.index(b"/v1")] + b"/" + b"a" * 300_000 + b" 200 1us 1b",
            long_valid_start + b"9" * (1 << 20) + b"b",
            b" " * ((4 << 20) + 1),
            (VALID + b" ") * 200_000,
        )
    )

    malformed = [text.encode() for text in LIMITS]
    fields = VALID.decode().split(" ")
    for kind in range(BREAKS):
        malformed.append(break_line(fields, kind).encode("utf-8", "surrogateescape"))

    many = []
    for i in range(6000):
        stamp = second_text(i)
        for repeat in range(1 + i % 3):
            many.append(f"{stamp}.{repeat:03d}Z INFO svc-{i % 7} GET /g{i}/{repeat} 200 {i}us {i}b".encode())

    return {
        "worked-example": {b"a.log": WORKED_A, b"b.log": WORKED_B},
        "empty-folder": {},
        "empty-file": {b"empty": b""},
        "one-file": {b"only.log": mixed},
        "only-malformed": {b"a": b"\n", b"b": b"\n\n\nx", b"c": b"\r\n"},
        "limits-and-malformed": {b"all.log": b"\n".join(malformed) + b"\n"},
        "tiny-files": tiny,
        "no-final-newline": {
            b"valid": mixed + VALID,
            b"malformed": mixed + b"oops",
            b"single": VALID,
            b"large": small_lines(seed, "large", 5 << 20) + VALID,
        },
        "long-lines": {
            b"inside.log": long_lines + VALID + b"\n",
            b"unfinished.log": VALID + b"\n" + b"z" * (3 << 20),
            b"one-line.log": VALID[:30] * 100_000,
        },
        "many-groups": {b"%d.log" % i: b"\n".join(many[i::5]) + b"\n" for i in range(5)},
        "boundaries": {b"%+d.log" % delta: aligned(seed, delta) for delta in (-1, 0, 1)},
        "odd-names": {
            name: VALID + b"\n" for name in (b".hidden", b"-n", b"two words", b"new\nline", b"\xff\xfe.log", b"$x")
        },
    }


def write(folder: Path, seed: int) -> None:
    from reference import summarize

    for name, files in cases(seed).items():
        input_dir = folder / name / "input"
        input_dir.mkdir(parents=True)
        for file_name, contents in files.items():
            (input_dir / os.fsdecode(file_name)).write_bytes(contents)
        expected = WORKED_EXPECTED if name == "worked-example" else summarize(input_dir).render()
        (folder / name / "expected.txt").write_bytes(expected)
