"""Tests for the 01-log-stats generator, input checks, launcher and result table."""

from __future__ import annotations

import argparse
import contextlib
import hashlib
import io
import os
import shutil
import subprocess
import sys
import tempfile
import time
import unittest
from pathlib import Path
from unittest import mock

HARNESS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HARNESS))

import launcher  # noqa: E402
import thunderdome  # noqa: E402
from workloads import log_stats  # noqa: E402

GENERATOR = HARNESS.parent / "challenges" / "01-log-stats" / "generator"
SCALE = "0.002"  # about 2 MiB


def generate(out: Path, *extra: str, seed: int = 42) -> None:
    cmd = [sys.executable, str(GENERATOR / "generate.py"), "--out", str(out), "--seed", str(seed), "--scale", SCALE, *extra]
    subprocess.run(cmd, check=True, capture_output=True)


def tree(folder: Path) -> dict[bytes, bytes]:
    root = os.fsencode(folder)
    files = {}
    for parent, _, names in os.walk(root):
        for name in names:
            path = os.path.join(parent, name)
            with open(path, "rb") as f:
                files[os.path.relpath(path, root)] = f.read()
    return files


class Generator(unittest.TestCase):
    @classmethod
    def setUpClass(cls) -> None:
        tmp = tempfile.TemporaryDirectory()
        cls.addClassCleanup(tmp.cleanup)
        cls.first = Path(tmp.name) / "first"
        generate(cls.first)

    def test_same_seed_gives_identical_bytes(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            generate(Path(tmp) / "again")
            generate(Path(tmp) / "other", seed=43)
            first, again, other = tree(self.first), tree(Path(tmp) / "again"), tree(Path(tmp) / "other")
        self.assertTrue(first == again)
        self.assertNotEqual(first[b"expected.txt"], other[b"expected.txt"])

    def test_interrupted_replacement_is_redone(self) -> None:
        with tempfile.TemporaryDirectory() as tmp:
            out = Path(tmp) / "out"
            generate(out)
            complete = tree(out)
            shutil.rmtree(out / "edge")
            (out / "stamp.json").unlink()
            generate(out, "--if-missing")
            self.assertTrue(tree(out) == complete)

    def test_reports_match_the_separate_parser(self) -> None:
        pairs = [(self.first / "dataset", self.first / "expected.txt")]
        pairs += [(case / "input", case / "expected.txt") for case in sorted((self.first / "edge").iterdir())]
        self.assertGreater(len(pairs), 10)
        for folder, expected in pairs:
            with self.subTest(folder.parent.name):
                cmd = [sys.executable, str(GENERATOR / "reference.py"), str(folder)]
                got = subprocess.run(cmd, check=True, capture_output=True).stdout
                self.assertEqual(got, expected.read_bytes())


class InputChecks(unittest.TestCase):
    """`bench` must stop before it builds or measures anything if an input changed."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.cdir = Path(tmp.name)
        generated = self.cdir / "generated"
        (generated / "dataset").mkdir(parents=True)
        self.log = generated / "dataset" / "a.log"
        self.log.write_bytes(b"one line\n")
        self.report = generated / "expected.txt"
        self.report.write_bytes(b"files\t1\n")
        self.cfg = {
            "challenge": {"id": "01-log-stats", "name": "x", "workload": "log_stats"},
            "workload": {
                "runs": 1,
                "cpu_counts": [1],
                "dataset_sha256": log_stats.dataset_sha256(generated / "dataset"),
                "report_sha256": hashlib.sha256(self.report.read_bytes()).hexdigest(),
            },
            "contenders": [{"id": "a", "name": "A", "language": "go", "dir": ".", "release": {"build_cmd": "false"}}],
        }

    def bench(self) -> tuple[BaseException, mock.Mock]:
        args = argparse.Namespace(
            challenge="01-log-stats", only=None, target=None, cpus=None, runs=None, no_clean=False,
            skip_dev=False, skip_runtime=False, out_dir=None,
        )  # fmt: skip
        with (
            mock.patch.object(thunderdome, "load_challenge", return_value=(self.cdir, self.cfg)),
            mock.patch.object(thunderdome, "measure", side_effect=RuntimeError("measured")) as measure,
            contextlib.redirect_stdout(io.StringIO()),
            self.assertRaises((SystemExit, RuntimeError)) as caught,
        ):
            thunderdome.cmd_bench(args)
        return caught.exception, measure

    def test_unchanged_inputs_are_measured(self) -> None:
        error, measure = self.bench()
        self.assertEqual(str(error), "measured")
        measure.assert_called_once()

    def test_one_changed_byte_stops_the_run(self) -> None:
        for label, path in (("dataset", self.log), ("expected report", self.report)):
            with self.subTest(label):
                original = path.read_bytes()
                path.write_bytes(b"X" + original[1:])
                error, measure = self.bench()
                path.write_bytes(original)
                self.assertIn(f"The {label} does not match its SHA-256", str(error))
                measure.assert_not_called()

    def test_renamed_file_changes_the_hash(self) -> None:
        self.log.rename(self.log.with_name("b.log"))
        error, measure = self.bench()
        self.assertIn("The dataset does not match", str(error))
        measure.assert_not_called()


@unittest.skipUnless(any(map(shutil.which, ("cc", "clang", "gcc"))), "needs a C compiler")
class LauncherTests(unittest.TestCase):
    def test_output_exit_and_signal(self) -> None:
        with launcher.Launcher() as launch:
            run = launch.run(["/bin/sh", "-c", "echo out; echo err >&2; exit 3"], 1)
            self.assertEqual((run.exit, run.signal, run.stdout, run.stderr), (3, 0, b"out\n", b"err\n"))
            self.assertEqual(launch.run(["/bin/sh", "-c", "kill -9 $$"], 1).signal, 9)

    def test_cpu_limit(self) -> None:
        code = "import os; print(len(os.sched_getaffinity(0)))"
        with launcher.Launcher() as launch:
            for cpus in {1, min(3, len(launcher.allowed_cpus()))}:
                self.assertEqual(int(launch.run([sys.executable, "-c", code], cpus).stdout), cpus)

    def test_timeout_kills_the_command(self) -> None:
        with tempfile.TemporaryDirectory() as tmp, launcher.Launcher() as launch:
            pid_file = Path(tmp) / "pid"
            with self.assertRaises(subprocess.TimeoutExpired):
                launch.run(["/bin/sh", "-c", f"echo $$ > {pid_file}; exec sleep 60"], 1, timeout_s=1)
            stat = Path(f"/proc/{pid_file.read_text().strip()}/stat")
            for _ in range(50):
                if not stat.exists() or ") Z " in stat.read_text():
                    return
                time.sleep(0.02)
            self.fail("the command outlived the launcher")

    def test_peak_memory_excludes_the_harness(self) -> None:
        ballast = bytearray(b"x" * (200 << 20))
        with launcher.Launcher() as launch:
            small = launch.run(["/bin/true"], 1).peak_rss_mb
            large = launch.run([sys.executable, "-c", "x = b'x' * (100 << 20)"], 1).peak_rss_mb
        del ballast
        self.assertLess(small, 20)
        self.assertGreater(large, 100)


class ResultTable(unittest.TestCase):
    def test_every_measurement_is_shown(self) -> None:
        def summary(cpus: int, walls: list[float]) -> dict:
            runs = [launcher.Finished(0, 0, w, 1.5, 0.25, 7.0, b"", b"") for w in walls]
            return log_stats._summary(runs, cpus, 1000.0)

        contender = {
            "name": "A", "safe": True, "clean_build_s": 2.5, "artifacts": {"app": {"mb": 1.25}},
            "dev": {"incremental_ms": 300, "check_ms": None},
            "runtime": {"tests": {"1": summary(1, [2.0, 1.0, 4.0]), "8": summary(8, [0.5])}, "speedup": 4.0},
        }  # fmt: skip
        snapshot = {"workload": {"cpu_counts": [1, 8]}, "contenders": [contender]}
        headers, aligns, rows = log_stats.render_markdown_columns(snapshot)
        self.assertEqual(len(headers), len(aligns))
        self.assertEqual(
            dict(zip(headers, rows[0], strict=True)),
            {
                "Target": "**A**", "Safe": "yes",
                "1 CPU (min–max)": "500 MB/s (250–1,000)", "8 CPUs (min–max)": "2,000 MB/s (2,000–2,000)",
                "Speedup": "4.00x", "CPU time, 1 CPU": "1.75 s", "CPU time, 8 CPUs": "1.75 s",
                "Peak RSS, 8 CPUs": "7.00 MB", "Binary (rel)": "1.25 MB", "Clean build": "2.50 s",
                "Dev 1-line inc": "300 ms",
            },
        )  # fmt: skip


if __name__ == "__main__":
    unittest.main()
