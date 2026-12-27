"""Slow reference for SPEC.md, written with regular expressions.

Produces the expected reports for the edge cases, and cross-checks the main
generator, which never parses the lines it writes.

Usage: python3 reference.py <folder>
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

from report import Report

NUMBER = rb"(0|[1-9][0-9]{0,8})"
LINE = re.compile(
    rb"([0-9]{4}-(?:0[1-9]|1[0-2])-(?:0[1-9]|[12][0-9]|3[01])"
    rb"T(?:[01][0-9]|2[0-3]):[0-5][0-9]:[0-5][0-9]\.[0-9]{3}Z)"
    rb" (DEBUG|INFO|WARN|ERROR)"
    rb" ([a-z][a-z0-9-]{0,31})"
    rb" (GET|POST|PUT|PATCH|DELETE)"
    rb" (?=[^ ]{1,128} )((?:/[A-Za-z0-9._-]+){1,8})"
    rb" ([1-5][0-9][0-9])"
    rb" " + NUMBER + rb"us"
    rb" " + NUMBER + rb"b"
)
ID_SEGMENT = re.compile(r"/[0-9]+(?=/|\Z)")


def summarize(folder: Path) -> Report:
    report = Report()
    for path in folder.iterdir():
        report.files += 1
        lines = path.read_bytes().split(b"\n")
        if lines[-1] == b"":
            lines.pop()
        for line in lines:
            m = LINE.fullmatch(line)
            if m is None:
                report.malformed += 1
                continue
            ts, level, service, method, route = (g.decode("ascii") for g in m.groups()[:5])
            route = ID_SEGMENT.sub("/:id", route)
            report.add(ts, level, (service, method, route), int(m[6]), int(m[7]), int(m[8]))
    return report


if __name__ == "__main__":
    sys.stdout.buffer.write(summarize(Path(sys.argv[1])).render())
