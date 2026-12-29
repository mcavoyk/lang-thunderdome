"""Count the lines of code a contender needs from this repository."""

from __future__ import annotations

import subprocess
from pathlib import Path

INLINE_TESTS = "#[cfg(test)]"


def is_program_source(path: Path) -> bool:
    """Whether a file is part of the program, not a test or a Blood package manifest."""
    test = "tests" in path.parts or path.stem.endswith(("_test", "_tests"))
    return not test and path.name != "package.blood"


def count(source: str) -> int:
    """Lines that are not blank, a comment, or part of a Rust `#[cfg(test)] mod` block."""
    total = 0
    lines = iter(source.splitlines())
    for line in lines:
        code = line.strip()
        if code == INLINE_TESTS:
            header = next(lines, "")
            if line != code or not (header.startswith("mod ") and header.endswith("{")):
                raise ValueError(f"cannot leave out this test code: {line!r}, {header!r}")
            # rustfmt puts the brace that closes a top-level module at the start of a line.
            if "}" not in lines:
                raise ValueError(f"no end found for {header!r}")
        elif code.startswith("/*"):
            while "*/" not in code:
                code = next(lines)
        elif code and not code.startswith("//"):
            total += 1
    return total


def code_lines(challenge_dir: Path, sources: list[str]) -> int:
    """Count the files that match `sources`: Git path patterns, relative to the challenge folder."""
    files: set[Path] = set()
    for pattern in sources:
        # New files count before they are committed; build output is ignored by Git.
        command = ["git", "ls-files", "-z", "--cached", "--others", "--exclude-standard", "--", pattern]
        listed = subprocess.run(command, cwd=challenge_dir, capture_output=True, text=True, check=True).stdout
        names = [Path(name) for name in listed.split("\0") if name]
        found = {(challenge_dir / p).resolve() for p in names if is_program_source(p) and (challenge_dir / p).is_file()}
        if not found:
            raise RuntimeError(f"no source files match {pattern!r} in {challenge_dir}")
        files |= found
    return sum(count(path.read_text(encoding="utf-8")) for path in files)
