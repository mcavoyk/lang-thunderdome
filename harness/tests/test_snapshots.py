"""Tests for the pending / compare / accept workflow. No real toolchains are run."""

from __future__ import annotations

import argparse
import contextlib
import io
import json
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HARNESS = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(HARNESS))

import snapshots  # noqa: E402
import thunderdome  # noqa: E402

NAME = "99-fake-linux-x64"
OLD = "2026-01-01T00:00:00Z"
MANIFEST = """
[challenge]
id = "99-fake"
name = "Fake"
workload = "scale_rebuild"
reference_contender = "rust-llvm"
cpus = 1

[workload]
runs = 3
expected_checksum = 7
""" + "".join(
    f"""
[[contenders]]
id = "{cid}"
name = "{cid}"
language = "x"
dir = "."
targets = ["linux-x64"]
version_cmd = "echo {cid} 1.0"
"""
    for cid in ("go", "rust-llvm", "blood")
)


def record(cid: str, leaf: int = 100, size: int = 1000) -> dict:
    return {
        "id": cid,
        "name": cid,
        "language": "x",
        "safe": True,
        "clean_build_s": 1.0,
        "artifacts": {"app": {"path": "app", "bytes": size, "mb": 0.0}},
        "dev": None,
        "runtime": {"leaf_ms": leaf, "leaf_runs_ms": [leaf - 5, leaf, leaf + 5]},
        "notes": {},
    }


class Workflow(unittest.TestCase):
    """Drives the real `bench` command with measurement replaced by fake rows."""

    def setUp(self) -> None:
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)
        self.results = self.root / "results"
        self.results.mkdir()
        cdir = self.root / "challenges" / "99-fake"
        cdir.mkdir(parents=True)
        self.manifest = cdir / "challenge.toml"
        self.manifest.write_text(MANIFEST)
        self.leaf = 200
        self.measured: list[list[str]] = []
        self.fail = False
        self.cpus: list[int | None] = []

        def fake_cpus(cpus: int | None) -> int:
            self.cpus.append(cpus)
            return cpus or 4

        def fake_measure(args, cdir, cfg, contenders, *rest):
            if self.fail:
                raise KeyboardInterrupt
            self.measured.append([c["id"] for c in contenders])
            return [record(c["id"], self.leaf) for c in contenders]

        for attr, value in (
            ("ROOT", self.root),
            ("CHALLENGES_DIR", self.root / "challenges"),
            ("RESULTS_DIR", self.results),
            ("apply_cpu_limit", fake_cpus),
            ("measure", fake_measure),
            ("git_state", lambda: ("abc", False)),
            ("detect_host_target", lambda: "linux-x64"),
        ):
            patcher = mock.patch.object(thunderdome, attr, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def run_cli(self, *argv: str) -> str:
        out = io.StringIO()
        with mock.patch.object(sys, "argv", ["thunderdome", *argv]), contextlib.redirect_stdout(out):
            thunderdome.main()
        return out.getvalue()

    def bench(self, *extra: str) -> str:
        return self.run_cli("bench", "99-fake", *extra)

    def publish(self, ids=("go", "rust-llvm", "blood")) -> None:
        """Publish a legacy snapshot (no per-contender metadata)."""
        snap = {
            "schema_version": 1,
            "timestamp_utc": OLD,
            "challenge": {"id": "99-fake", "name": "Old name", "workload": "scale_rebuild"},
            "workload": {"runs": 3, "expected_checksum": 7},
            "target": "linux-x64",
            "cross_compiled": False,
            "runs": 3,
            "host": {
                "target": "linux-x64",
                "system": thunderdome.platform.system(),
                "machine": thunderdome.platform.machine(),
                "cpus": 1,
            },
            "contenders": [record(cid) for cid in ids],
        }
        (self.results / f"{NAME}.json").write_text(json.dumps(snap))
        (self.results / f"{NAME}.md").write_text("published md\n")

    def files(self) -> dict[str, bytes]:
        return {str(p.relative_to(self.results)): p.read_bytes() for p in self.results.rglob("*") if p.is_file()}

    def pending(self) -> dict:
        return json.loads((self.results / ".pending" / f"{NAME}.json").read_text())

    def rows(self) -> dict[str, dict]:
        return {c["id"]: c for c in self.pending()["contenders"]}

    def assert_refused(self, pattern: str, *extra: str) -> None:
        before = self.files()
        with self.assertRaisesRegex(SystemExit, pattern):
            self.bench(*(extra or ("--only", "blood")))
        self.assertEqual(self.measured, [], "must refuse before benchmarking")
        self.assertEqual(self.files(), before)

    # --- full and partial runs ---

    def test_full_run_writes_only_pending_with_metadata(self) -> None:
        self.publish()
        before = self.files()
        self.bench()
        self.assertEqual({k: v for k, v in self.files().items() if not k.startswith(".pending")}, before)
        row = self.rows()["blood"]
        self.assertEqual((row["toolchain_version"], row["git_commit"], row["git_dirty"]), ("blood 1.0", "abc", False))
        self.assertNotIn("drift", self.pending())
        self.assertEqual(self.cpus, [1], "manifest cpus is the default")

    def test_partial_merges_into_published_in_manifest_order(self) -> None:
        self.publish(ids=("blood", "rust-llvm", "go"))
        self.bench("--only", "blood")
        self.assertEqual([c["id"] for c in self.pending()["contenders"]], ["go", "rust-llvm", "blood"])
        rows = self.rows()
        legacy = {"measured_at_utc": OLD, "toolchain_version": None, "git_commit": None, "git_dirty": None, "run_count": 3}
        for cid in ("go", "rust-llvm"):
            self.assertEqual(rows[cid], {**record(cid), **legacy})
        self.assertEqual(rows["blood"]["runtime"]["leaf_ms"], 200)
        md = (self.results / ".pending" / f"{NAME}.md").read_text()
        self.assertIn("Measured (UTC)", md)
        self.assertIn("2026-01-01 00:00", md)

    def test_partial_prefers_pending_over_published(self) -> None:
        self.publish()
        self.bench("--only", "go")
        self.leaf = 300
        self.bench("--only", "blood")
        leaves = {cid: row["runtime"]["leaf_ms"] for cid, row in self.rows().items()}
        self.assertEqual(leaves, {"go": 200, "rust-llvm": 100, "blood": 300})
        self.assertEqual(len(self.pending()["drift"]), 2)

    def test_full_run_replaces_stale_pending(self) -> None:
        self.publish()
        (self.results / ".pending").mkdir()
        (self.results / ".pending" / f"{NAME}.json").write_text("garbage")
        self.assert_refused("Cannot read snapshot")
        self.bench()
        self.assertEqual(len(self.rows()), 3)

    # --- drift ---

    def test_drift_reference_is_measured_but_not_replaced(self) -> None:
        self.publish()
        out = self.bench("--only", "blood")
        self.assertEqual(self.measured, [["rust-llvm", "blood"]])
        self.assertEqual(self.rows()["rust-llvm"]["runtime"]["leaf_ms"], 100)
        self.assertEqual(self.pending()["drift"][0]["measured"]["runtime"]["leaf_ms"], 200)
        self.assertIn("Drift check: rust-llvm", out)
        self.assertIn("Carried over unchanged (not compared): go, rust-llvm", out)

    def test_changes_are_unclear_when_reference_moved(self) -> None:
        self.publish()
        out = self.bench("--only", "blood")  # both move from 100 to 200
        self.assertIn("unclear (reference moved too, re-run)", out.split("Drift check")[0])

        def steady_reference(args, cdir, cfg, contenders, *rest):
            return [record(c["id"], 100 if c["id"] == "rust-llvm" else 200) for c in contenders]

        with mock.patch.object(thunderdome, "measure", steady_reference):
            out = self.bench("--only", "blood")  # the latest run decides
        self.assertNotIn("unclear", out)
        self.assertIn("changed (worse)", out)

    def test_selecting_reference_skips_drift(self) -> None:
        self.publish()
        self.bench("--only", "rust-llvm")
        self.assertEqual(self.measured, [["rust-llvm"]])
        self.assertNotIn("drift", self.pending())

    # --- refusals ---

    def test_refuses_without_base(self) -> None:
        self.assert_refused("No pending or published snapshot")

    def test_refuses_incomplete_merge(self) -> None:
        self.publish(ids=("rust-llvm", "blood"))
        self.assert_refused("no row for go")

    def test_refuses_each_difference(self) -> None:
        cases = {
            "target": lambda s: s.update(target="linux-arm64"),
            "CPU count": lambda s: s["host"].update(cpus=24),
            "host system": lambda s: s["host"].update(system="Plan9"),
            "host machine": lambda s: s["host"].update(machine="pdp11"),
            "workload driver": lambda s: s["challenge"].update(workload="log_stats"),
            "workload.expected_checksum": lambda s: s["workload"].update(expected_checksum=8),
            "workload.modules": lambda s: s["workload"].update(modules=256),
        }
        for what, change in cases.items():
            with self.subTest(what):
                self.publish()
                path = self.results / f"{NAME}.json"
                snap = json.loads(path.read_text())
                change(snap)
                path.write_text(json.dumps(snap))
                self.assert_refused(f"not comparable(.|\n)*{what}: .* -> (.|\n)*full run")

    def test_states_the_run_count_of_each_row(self) -> None:
        self.publish()
        path = self.results / f"{NAME}.json"
        snap = json.loads(path.read_text())
        snap["runs"] = snap["workload"]["runs"] = 5
        path.write_text(json.dumps(snap))
        self.bench("--only", "blood")
        self.bench("--only", "blood")  # merges into the pending candidate this time
        text = (self.results / ".pending" / f"{NAME}.md").read_text()
        self.assertIn("median of `3`; of `5` for go, rust-llvm\n", text)
        snapshots.accept(self.results, NAME)
        counts = {c["id"]: c["run_count"] for c in snapshots.load(path)["contenders"]}
        self.assertEqual(counts, {"go": 5, "rust-llvm": 5, "blood": 3})

    def test_cpus_flag_overrides_manifest_and_is_checked(self) -> None:
        self.publish()
        self.assert_refused("CPU count: 1 -> 2", "--only", "blood", "--cpus", "2")

    def test_refuses_pending_made_against_older_published(self) -> None:
        self.publish()
        self.bench("--only", "blood")
        path = self.results / f"{NAME}.json"
        path.write_text(path.read_text().replace(OLD, "2026-02-02T00:00:00Z"))
        self.measured.clear()
        self.assert_refused("published snapshot changed")
        with self.assertRaisesRegex(SystemExit, "published snapshot changed"):
            self.run_cli("accept", "99-fake")

    def test_unpublishable_flags_need_out_dir(self) -> None:
        for flags in (["--runs", "1"], ["--no-clean"], ["--skip-dev"], ["--skip-runtime"]):
            with self.subTest(flags[0]):
                self.assert_refused(f"{flags[0]}.*--out-dir", *flags)
        self.assert_refused("cannot be results", "--out-dir", str(self.results))

    def test_out_dir_writes_only_selection(self) -> None:
        self.publish()
        before = self.files()
        out = self.root / "scratch"
        self.bench("--only", "blood", "--runs", "1", "--out-dir", str(out))
        self.assertEqual(self.files(), before)
        self.assertEqual(self.measured, [["blood"]])
        snap = json.loads((out / f"{NAME}.json").read_text())
        self.assertEqual([c["id"] for c in snap["contenders"]], ["blood"])

    # --- contenders that could not be made to work ---

    def mark_failed(self, cid: str, reason: str) -> None:
        mark = f'id = "{cid}"\n'
        self.manifest.write_text(MANIFEST.replace(mark, f'{mark}failed = "{reason}"\n'))

    def test_failed_contender_is_published_with_its_reason(self) -> None:
        self.mark_failed("rust-llvm", "no gRPC | library")
        self.bench()
        self.assertEqual(self.measured, [["go", "blood"]], "a failed contender is not measured")
        self.run_cli("accept", "99-fake")

        published = json.loads((self.results / f"{NAME}.json").read_text())
        self.assertEqual([c["id"] for c in published["contenders"]], ["go", "rust-llvm", "blood"])
        failed = published["contenders"][1]
        self.assertEqual(failed["failed"], "no gRPC | library")
        self.assertEqual([failed[k] for k in ("clean_build_s", "artifacts", "dev", "runtime")], [None, {}, None, None])

        table = [line for line in (self.results / f"{NAME}.md").read_text().splitlines() if line.startswith("| **")]
        self.assertEqual(len(table), 3)
        self.assertIn("**rust-llvm** — failed: no gRPC \\| library |", table[1])
        self.assertNotRegex(table[1], r"\d")
        for row in (table[0], table[2]):
            self.assertNotIn("failed", row)
            self.assertIn("200 ms", row)

    def test_only_a_failed_contender_replaces_its_row_without_drift_check(self) -> None:
        self.publish()
        self.mark_failed("rust-llvm", "broken")
        out = self.bench("--only", "rust-llvm")
        self.assertEqual(self.measured, [], "nothing to measure")
        self.assertEqual(self.rows()["rust-llvm"]["failed"], "broken")
        self.assertEqual(self.rows()["go"]["runtime"]["leaf_ms"], 100)
        self.assertIn("failed: broken", out)

    def test_failed_reference_is_not_measured_for_drift(self) -> None:
        self.publish()
        self.mark_failed("rust-llvm", "broken")
        self.bench("--only", "blood")
        self.assertEqual(self.measured, [["blood"]])
        self.assertNotIn("drift", self.pending())

    def test_failed_contender_is_not_built_or_tested(self) -> None:
        self.mark_failed("blood", "broken")
        for command in ("build", "test"):
            out = self.run_cli(command, "99-fake", "--only", "blood")
            self.assertIn("blood (blood) is marked as failed: broken", out)

    # --- accept and failures ---

    def test_accept_publishes_and_strips_pending_data(self) -> None:
        self.publish()
        self.bench("--only", "blood")
        expected = self.pending()
        self.run_cli("accept", "99-fake")
        self.assertEqual(sorted(self.files()), [f"{NAME}.json", f"{NAME}.md"])
        published = json.loads((self.results / f"{NAME}.json").read_text())
        self.assertNotIn("drift", published)
        self.assertNotIn("pending", published)
        self.assertEqual(published["contenders"], expected["contenders"])
        self.assertIn("**blood**", (self.results / f"{NAME}.md").read_text())

    def test_interrupted_run_leaves_files_intact(self) -> None:
        self.publish()
        self.bench("--only", "blood")
        before = self.files()
        self.fail = True
        for extra in ((), ("--only", "go")):
            with self.assertRaises(KeyboardInterrupt):
                self.bench(*extra)
        self.assertEqual(self.files(), before)

    def test_failed_write_leaves_files_intact(self) -> None:
        self.publish()
        self.bench()
        before = self.files()
        real_write = Path.write_text

        def write_json_only(path: Path, *args, **kwargs):
            if ".md." in path.name:
                raise OSError("disk full")
            return real_write(path, *args, **kwargs)

        with mock.patch.object(Path, "write_text", write_json_only):
            for command in (("bench", "99-fake"), ("accept", "99-fake")):
                with self.assertRaises(OSError):
                    self.run_cli(*command)
        self.assertEqual(self.files(), before)


class Verdicts(unittest.TestCase):
    def compare(self, old: dict, new: dict) -> dict[str, str]:
        module = snapshots.get_workload("scale_rebuild")
        before = {m.label: m for m in module.extract_metrics(old, {})}
        return {m.label: snapshots.verdict(before[m.label], m) for m in module.extract_metrics(new, {})}

    def test_overlapping_ranges_are_noise(self) -> None:
        self.assertEqual(self.compare(record("a", 100), record("a", 110))["Leaf edit"], "within noise")

    def test_separate_ranges_are_changes(self) -> None:
        self.assertEqual(self.compare(record("a", 100), record("a", 111))["Leaf edit"], "changed (worse)")
        self.assertEqual(self.compare(record("a", 100), record("a", 89))["Leaf edit"], "changed (better)")

    def test_single_samples_and_sizes(self) -> None:
        got = self.compare(record("a", size=1000), record("a", size=999))
        self.assertEqual(got["Clean release build"], "single sample (not judged)")
        self.assertEqual(got["app size"], "changed (better)")

    def test_throughput_higher_is_better(self) -> None:
        module = snapshots.get_workload("log_stats")

        def metric(speed: int):
            run = {"mb_s": speed, "user_s": 1, "sys_s": 0, "peak_rss_mb": 1}
            rec = {"runtime": {"tests": {"8": {"mb_s": speed, "cpu_s": 1, "runs": [run]}}}}
            return next(m for m in module.extract_metrics(rec, {"cpu_counts": [8]}) if m.label == "8 CPUs speed")

        self.assertEqual(snapshots.verdict(metric(100), metric(200)), "changed (better)")


class PublishedResults(unittest.TestCase):
    def test_tracked_snapshots_render_unchanged(self) -> None:
        results = HARNESS.parent / "results"
        with tempfile.TemporaryDirectory() as tmp:
            for path in results.glob("*.json"):
                with self.subTest(path.name):
                    copy = Path(tmp) / path.name
                    shutil.copy(path, copy)
                    rendered = snapshots.render_markdown(snapshots.load(copy))
                    self.assertEqual(rendered, path.with_suffix(".md").read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
