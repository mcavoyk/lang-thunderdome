"""Tests for the 03-graph-index reference, measurements, checks and result table."""

from __future__ import annotations

import os
import sys
import unittest
from dataclasses import replace
from pathlib import Path
from unittest import mock

HARNESS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HARNESS))

import snapshots  # noqa: E402
from workloads import graph_index  # noqa: E402

CHALLENGE = HARNESS.parent / "challenges" / "03-graph-index"
sys.path.insert(0, str(CHALLENGE / "generator"))

import reference  # noqa: E402

SIZE = {"id": "small", "label": "100 MB", "nodes": 64, "ttl": 4, "cpu_counts": [1, 8], "checksum": "00ff"}
WORKLOAD = {
    "seed": 1, "ops_per_round": 50, "warmup_rounds": 2, "rounds": 4,
    "sizes": [SIZE, {**SIZE, "id": "large", "label": "2 GB", "cpu_counts": [8]}],
}  # fmt: skip
REPORT = "checksum 00ff\nnodes 3\ncollections 4\nlatency 100 90\nlatency 2000 9\nlatency 5120 1\n"


def python(code: str) -> list[str]:
    return [sys.executable, "-c", code]


class Reference(unittest.TestCase):
    def test_spec_shows_the_worked_example(self) -> None:
        shown: list[str] = []
        reference.example(shown.append)
        self.assertIn(shown[-1], (CHALLENGE / "SPEC.md").read_text(encoding="utf-8"))

    def test_eviction_order_and_ties(self) -> None:
        graph = reference.Graph(64)
        put = lambda id: reference.Op("put", id, reference.Rng(id), ttl=9)  # noqa: E731
        graph.capacity = 3
        graph.round(0, [put(id) for id in (129, 1, 65)])
        graph.round(1, [reference.Op("walk", 1, reference.Rng(0), steps=1), put(193)])
        self.assertEqual(sorted(graph.live), [1, 129, 193])  # 65 and 129 tie, and 65 is lower

    def test_seed_changes_the_answer(self) -> None:
        self.assertEqual(reference.run(1, 64, 4, 50, 0, 5), reference.run(1, 64, 4, 50, 0, 5))
        self.assertNotEqual(reference.run(1, 64, 4, 50, 0, 5), reference.run(2, 64, 4, 50, 0, 5))


class RunOnce(unittest.TestCase):
    def test_measures_only_between_ready_and_done(self) -> None:
        code = (
            "import os, time\n"
            "def burn(s):\n"
            "    end = time.process_time() + s\n"
            "    while time.process_time() < end: pass\n"
            "burn(0.5); print('ready', flush=True); input()\n"
            "x = b'x' * (100 << 20); del x\n"
            "burn(0.2); print('done', flush=True); input()\n"
            "burn(0.5); print(len(os.sched_getaffinity(0)), sorted(set(os.environ) - {'LC_CTYPE'}))"
        )
        with mock.patch.dict(os.environ, {"GOGC": "off"}):
            measured, report = graph_index.run_once(python(code), 1, 30)
        self.assertEqual(report, "1 ['PATH']\n")
        self.assertTrue(0.15 < measured["cpu_s"] < 0.45, measured)
        self.assertGreaterEqual(measured["wall_s"], 0.2)
        self.assertGreater(measured["peak_rss_mb"], 100)

    def test_failures_are_reported(self) -> None:
        for code, message in (
            ("import sys; sys.exit('broken')", "broken"),
            ("print('ready', flush=True); input(); raise SystemExit('late')", "late"),
            ("print('ready\\ndone', flush=True); input(); input(); raise SystemExit(3)", "exit 3"),
            ("print('hello')", "'hello"),
        ):
            with self.subTest(code), self.assertRaisesRegex(RuntimeError, message):
                graph_index.run_once(python(code), 1, 30)

    def test_timeout(self) -> None:
        with self.assertRaisesRegex(RuntimeError, "exit -9"):
            graph_index.run_once(python("import time; time.sleep(60)"), 1, 0.3)


class Reports(unittest.TestCase):
    def test_percentiles_use_the_nearest_rank(self) -> None:
        own = graph_index.parse_report(REPORT, SIZE, 200, 3)
        self.assertEqual(own, {"p50_us": 0.1, "p99_us": 2.0, "p999_us": 5.12, "collections": 4})
        self.assertEqual(graph_index.percentile_us([(100, 90), (2000, 10)], 0.9), 0.1)

    def test_bad_reports_are_rejected(self) -> None:
        for report, ops, message in (
            (REPORT.replace("00ff", "00fe"), 200, "checksum"),
            (REPORT, 300, "walks were timed"),
            (REPORT.replace("collections 4", "collections 2"), 200, "at least 3"),
            (REPORT.replace("collections 4\n", ""), 200, "at least 3"),
        ):
            with self.subTest(message), self.assertRaisesRegex(graph_index.Rejected, message):
                graph_index.parse_report(report, SIZE, ops, 3)

    def test_no_collector_needs_no_collections(self) -> None:
        own = graph_index.parse_report(REPORT.replace("collections 4\n", ""), SIZE, 200, None)
        self.assertIsNone(own["collections"])

    def test_timed_warmup_rounds_are_noticed(self) -> None:
        report = "checksum 00ff\nlatency 100 {}\n"
        ops = 640 * 65536
        graph_index.parse_report(report.format(ops // 2 + 10_000), SIZE, ops, None)
        with self.assertRaises(graph_index.Rejected):
            graph_index.parse_report(report.format(656 * 65536 // 2), SIZE, ops, None)

    def test_short_latencies_keep_decimals(self) -> None:
        self.assertEqual([snapshots._format(v, "µs") for v in (2.56, 354)], ["2.56 µs", "354 µs"])

    def test_answer_leaves_out_measured_lines(self) -> None:
        self.assertEqual(graph_index.answer(REPORT), "checksum 00ff\nnodes 3\n")


class TestContender(unittest.TestCase):
    def check(self, timed: int) -> None:
        config = {"workload": {"test_cpu_counts": [1], "test_cases": ["1 64 4 50 2 4"]}}
        answers = [["walks 150\n"], ["walks 50\n"]]
        with (
            mock.patch.object(graph_index, "expected_answers", side_effect=answers) as expected,
            mock.patch.object(graph_index, "run_once", return_value=({}, f"walks 150\nlatency 100 {timed}\n")),
            mock.patch.object(graph_index, "BAD_ARGUMENTS", ()),
            mock.patch("builtins.print"),
        ):
            graph_index.test_contender(config, CHALLENGE, {}, {"app": Path("app")})
        self.assertEqual(expected.call_args.args[1], ["1 64 4 50 2 0"])

    def test_only_measured_walks_may_be_timed(self) -> None:
        self.check(100)
        for timed in (0, 150):
            with self.subTest(timed), self.assertRaisesRegex(RuntimeError, "instead of 100"):
                self.check(timed)


class Results(unittest.TestCase):
    def setUp(self) -> None:
        walls = iter([2.0, 1.0, 4.0] * 3)

        def run_once(command: list[str], cpus: int, timeout_s: float) -> tuple[dict[str, float], str]:
            self.assertEqual(command[1:], ["1", "64", "4", "50", "2", "4"])
            return {"wall_s": next(walls), "cpu_s": 2.5, "peak_rss_mb": 7.0}, REPORT

        config = {"workload": {**WORKLOAD, "runs": 3, "min_collections": 3, "timeout_s": 1}}
        contender = {"id": "a", "name": "A", "garbage_collected": True}
        with mock.patch.object(graph_index, "run_once", run_once), mock.patch("builtins.print"):
            runtime = graph_index.run_workload(config, {"a": {"app": Path("app")}}, [contender])
        self.record = {
            "name": "A", "safe": True, "clean_build_s": 2.5, "artifacts": {"app": {"mb": 1.25, "bytes": 1}},
            "dev": {"incremental_ms": 300}, "code_lines": 1234, "runtime": runtime["a"], "notes": {"links": "plain"},
        }  # fmt: skip

    def test_every_measurement_is_shown(self) -> None:
        headers, aligns, rows = graph_index.render_markdown_columns({"workload": WORKLOAD, "contenders": [self.record]})
        self.assertEqual(len(headers), len(aligns))
        want = {"Target": "**A**", "Links": "plain", "Safe": "yes"}
        for label in ("100 MB, 1 CPU", "100 MB, 8 CPUs", "2 GB, 8 CPUs"):
            want |= {
                f"{label} (min–max)": "100 ops/s (50–200)", f"{label}: p50 / p99 / p99.9": "0.10 / 2.00 / 5.12 µs",
                f"{label}: CPU time": "2.50 s", f"{label}: peak RSS": "7.00 MB",
            }  # fmt: skip
        want |= {
            "Fewest GCs per run": "4 / 4 / 4", "Binary (rel)": "1.25 MB", "Clean build": "2.50 s",
            "Dev 1-line inc": "300 ms", "Code lines": "1,234",
        }  # fmt: skip
        self.assertEqual(dict(zip(headers, rows[0], strict=True)), want)

    def test_every_measurement_is_compared(self) -> None:
        metrics = {m.label: m for m in graph_index.extract_metrics(self.record, WORKLOAD)}
        lines = metrics["Code lines"]
        self.assertEqual(lines.value, 1234)
        self.assertEqual(snapshots.verdict(lines, lines), "same")
        self.assertEqual(snapshots.verdict(replace(lines, value=1300), lines), "changed (not judged)")
        for label in ("100 MB, 1 CPU", "2 GB, 8 CPUs"):
            speed = metrics[label]
            self.assertEqual((speed.value, speed.samples, speed.higher_is_better), (100, [100, 200, 50], True))
            for suffix in (" p50", " p99", " p99.9", " CPU time", " RSS"):
                self.assertEqual(len(metrics[label + suffix].samples), 3)
                self.assertFalse(metrics[label + suffix].higher_is_better)


if __name__ == "__main__":
    unittest.main()
