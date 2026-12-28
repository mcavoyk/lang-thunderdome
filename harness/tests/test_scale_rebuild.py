"""Tests for the 02-scale-rebuild driver's compiler sessions."""

from __future__ import annotations

import contextlib
import io
import os
import sys
import tempfile
import unittest
from pathlib import Path

HARNESS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HARNESS))

from workloads import scale_rebuild  # noqa: E402

CHECKSUM = 1000

# Builds a program that prints the checksum in source.txt, once at the start and once per line of input.
COMPILER = """
import pathlib, sys
def build():
    text = pathlib.Path("source.txt").read_text()
    if "broken" in text:
        print("no such name", file=sys.stderr, flush=True)
        return print("failed", flush=True)
    if not (STALE and pathlib.Path("app").exists()):
        checksum = 1000 + int(text.split("rev=")[1].split()[0]) - 1
        app = pathlib.Path("app")
        app.write_text(f'#!/bin/sh\\necho \\'{{"modules": 2, "checksum": {checksum}}}\\'\\n')
        app.chmod(0o755)
    pathlib.Path("builds").open("a").write("x")
    print("ok", flush=True)
build()
for _ in sys.stdin:
    build()
"""


class SessionTest(unittest.TestCase):
    def setUp(self) -> None:
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.dir = Path(folder.name)
        (self.dir / "source.txt").write_text("rev=1 // LEAF\n")
        self.env = os.environ.copy()

    def command(self, stale: bool = False) -> str:
        (self.dir / "compiler.py").write_text(COMPILER.replace("STALE", str(stale)))
        return f"exec {sys.executable} compiler.py"

    def measure(self, stale: bool = False) -> dict:
        edits = {}
        for edit in ("leaf", "mid", "core_body"):
            edits |= {f"{edit}_file": "source.txt", f"{edit}_marker": "// LEAF", f"{edit}_replacement": "{nonce} // LEAF"}
        edits |= {"core_file": "source.txt", "core_marker": "rev=1", "core_replacement": "rev={nonce}"}
        session = scale_rebuild.CompilerSession(self.command(stale), self.dir, self.env)
        try:
            with contextlib.redirect_stdout(io.StringIO()):
                return scale_rebuild._measure_edits(
                    {"name": "Fake", "scale_dev": {**edits, "dev_app": "app"}},
                    self.dir, self.env, 3, session.rebuild, 0.5, CHECKSUM, 2,
                )
        finally:
            session.close()

    def test_measures_every_edit_in_one_session(self) -> None:
        result = self.measure()
        for edit in ("leaf", "mid", "core_body", "core"):
            self.assertEqual(len(result[f"{edit}_runs_ms"]), 3)
        self.assertIsNone(result["leaf_test_ms"])
        # One first build, then three edits and a restoring build for each of the four kinds.
        self.assertEqual(len((self.dir / "builds").read_text()), 1 + 4 * (3 + 1))
        self.assertEqual((self.dir / "source.txt").read_text(), "rev=1 // LEAF\n")

    def test_rejects_a_session_that_does_not_rebuild(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "was not rebuilt after a core edit"):
            self.measure(stale=True)
        self.assertEqual((self.dir / "source.txt").read_text(), "rev=1 // LEAF\n")

    def test_short_times_keep_one_decimal(self) -> None:
        self.assertEqual([scale_rebuild._to_ms(ns) for ns in (440_000, 1_960_000, 105_900_000)], [0.4, 2.0, 105])

    def test_reports_a_failed_build_with_its_errors(self) -> None:
        session = scale_rebuild.CompilerSession(self.command(), self.dir, self.env)
        self.addCleanup(session.close)
        (self.dir / "source.txt").write_text("broken")
        with self.assertRaisesRegex(RuntimeError, "(?s)'failed'.*no such name"):
            session.rebuild()

    def test_reports_a_compiler_that_exits(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "(?s)answered ''.*gone"):
            scale_rebuild.CompilerSession("echo gone >&2", self.dir, self.env)


if __name__ == "__main__":
    unittest.main()
