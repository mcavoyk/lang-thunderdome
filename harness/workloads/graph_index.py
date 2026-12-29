"""In-memory graph workload: one command-line program, at two graph sizes, on 1 CPU and on 8."""

from __future__ import annotations

import math
import os
import statistics
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path
from typing import Any

from launcher import Launcher, allowed_cpus, cpu_s, peak_rss_mb

from .metrics import Metric, build_metrics

# The lines of a report that depend on the program or the run, not only on the arguments.
MEASURED_LINES = ("latency", "collections")
# (key in a run, suffix in a metric's label, unit, higher is better)
RUN_METRICS = (
    ("ops_s", "", "ops/s", True),
    ("p50_us", " p50", "µs", False),
    ("p99_us", " p99", "µs", False),
    ("p999_us", " p99.9", "µs", False),
    ("cpu_s", " CPU time", "s", False),
    ("peak_rss_mb", " RSS", "MB", False),
)
# Arguments every contender must reject (SPEC.md section 1).
BAD_ARGUMENTS = (
    "", "1 64 1 1 1", "1 64 1 1 1 1 1", "x 64 1 1 1 1", "+1 64 1 1 1 1", "1 +64 1 1 1 1",
    "1 -64 1 1 1 1", "1 0 1 1 1 1", "1 65 1 1 1 1",
    "1 64 0 1 1 1", "1 64 65537 1 1 1", "1 64 1 4294967296 1 1", "1 1073741888 1 1 1 1", "1 64 1 1 1073741824 1",
)  # fmt: skip


class Rejected(RuntimeError):
    """The result can't be trusted (SPEC.md section 10)."""


def combinations(workload: dict[str, Any]) -> list[tuple[str, str, dict[str, Any], int]]:
    """(key, label, size, CPUs) of every measurement, in the order they are run and shown."""
    return [
        (f"{size['id']}-{cpus}", f"{size['label']}, {cpus} CPU{'s' if cpus > 1 else ''}", size, cpus)
        for size in workload["sizes"]
        for cpus in size["cpu_counts"]
    ]


def arguments(workload: dict[str, Any], size: dict[str, Any]) -> list[str]:
    values = (workload["seed"], size["nodes"], size["ttl"], workload["ops_per_round"])
    return [str(v) for v in (*values, workload["warmup_rounds"], workload["rounds"])]


def check_inputs(challenge_cfg: dict[str, Any], _cdir: Path) -> None:
    needed = max(cpus for *_, cpus in combinations(challenge_cfg["workload"]))
    if len(allowed_cpus()) < needed:
        raise SystemExit(f"This benchmark needs {needed} CPUs, but only {len(allowed_cpus())} are allowed.")


def answer(report: str) -> str:
    """The part of a report that every contender must agree on."""
    return "".join(line for line in report.splitlines(keepends=True) if line.split()[0] not in MEASURED_LINES)


def timed_walks(report: str) -> int:
    return sum(int(line.split()[2]) for line in report.splitlines() if line.startswith("latency "))


def walks(report: str) -> int:
    return next(int(line.split()[1]) for line in report.splitlines() if line.startswith("walks "))


def percentile_us(buckets: list[tuple[int, int]], quantile: float) -> float:
    """Nearest rank: the start of the bucket that holds it, from (start in ns, count) pairs."""
    rank = math.ceil(quantile * sum(count for _, count in buckets))
    for start, count in sorted(buckets):
        rank -= count
        if rank <= 0:
            return round(start / 1000, 2)
    raise ValueError("no samples")


def parse_report(report: str, size: dict[str, Any], ops: int, min_collections: int | None) -> dict[str, Any]:
    """Check a report and return the measurements the program took itself."""
    lines = [line.split() for line in report.splitlines()]
    values = {line[0]: line[1] for line in lines if line[0] != "latency"}
    if values.get("checksum") != size["checksum"]:
        raise Rejected(f"checksum {values.get('checksum')}, but {size['checksum']} expected")
    buckets = [(int(start), int(count)) for word, start, count in (x for x in lines if x[0] == "latency")]
    timed = timed_walks(report)
    # Half of all operations are walks, picked at random. Close enough to notice timed warm-up rounds.
    if abs(timed - ops / 2) > 0.001 * ops:
        raise Rejected(f"{timed:,} walks were timed, but about {ops // 2:,} are expected")
    collections = int(values["collections"]) if "collections" in values else None
    if min_collections is not None and (collections is None or collections < min_collections):
        raise Rejected(f"{collections} garbage collections, but at least {min_collections} are needed")
    return {
        "p50_us": percentile_us(buckets, 0.5),
        "p99_us": percentile_us(buckets, 0.99),
        "p999_us": percentile_us(buckets, 0.999),
        "collections": collections,
    }


def run_once(command: list[str], cpus: int, timeout_s: float) -> tuple[dict[str, float], str]:
    """Run a contender, measuring from its `ready` to its `done`. Returns that and its report."""
    chosen = allowed_cpus()[:cpus]
    with tempfile.TemporaryFile("w+") as errors:
        proc = subprocess.Popen(
            command,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=errors,
            text=True,
            # Only PATH, so that no variable can tune a runtime or an allocator.
            env={"PATH": os.environ.get("PATH", "")},
            # Set before the program starts, because runtimes choose their thread count at startup.
            preexec_fn=lambda: os.sched_setaffinity(0, chosen),
        )
        killer = threading.Timer(timeout_s, proc.kill)
        killer.start()
        try:

            def expect(word: str) -> None:
                line = proc.stdout.readline()
                if line != word + "\n":
                    code = proc.wait() if not line else None
                    errors.seek(0)
                    raise RuntimeError(f"expected {word!r}, got {line!r} (exit {code}): {errors.read().strip()}")

            def proceed() -> None:
                proc.stdin.write("\n")
                proc.stdin.flush()

            expect("ready")
            cpu_before, start = cpu_s(proc.pid), time.monotonic()
            proceed()
            expect("done")
            wall, cpu_after = time.monotonic() - start, cpu_s(proc.pid)
            measured = {"wall_s": wall, "cpu_s": cpu_after - cpu_before, "peak_rss_mb": peak_rss_mb(proc.pid)}
            proceed()
            report = proc.stdout.read()
            if proc.wait() != 0:
                errors.seek(0)
                raise RuntimeError(f"exit {proc.returncode}: {errors.read().strip()}")
            return measured, report
        finally:
            killer.cancel()
            proc.kill()
            proc.communicate()


def expected_answers(cdir: Path, cases: list[str]) -> list[str]:
    def reference(case: str) -> str:
        command = [sys.executable, str(cdir / "generator" / "reference.py"), *case.split()]
        return subprocess.run(command, capture_output=True, text=True, check=True).stdout

    with ThreadPoolExecutor(min(len(cases), len(allowed_cpus()))) as pool:
        return list(pool.map(reference, cases))


def test_contender(challenge_cfg: dict[str, Any], cdir: Path, _contender: dict[str, Any], artifacts: dict[str, Path]) -> None:
    """Compare the release binary with the reference on small graphs, on each CPU count."""
    app = str(artifacts["app"])
    workload = challenge_cfg["workload"]
    counts = [n for n in workload["test_cpu_counts"] if n <= len(allowed_cpus())]
    if skipped := [n for n in workload["test_cpu_counts"] if n not in counts]:
        print(f"        [skip] not enough CPUs for: {skipped}")
    cases = workload["test_cases"]
    expected = expected_answers(cdir, cases)
    # The same runs without the measured rounds, to know how many walks must not be timed.
    warmups = expected_answers(cdir, [case.rsplit(" ", 1)[0] + " 0" for case in cases])
    for cpus in counts:
        for case, want, warmup in zip(cases, expected, warmups, strict=True):
            _, report = run_once([app, *case.split()], cpus, timeout_s=120)
            if answer(report) != want:
                raise RuntimeError(f"{case} on {cpus} CPUs: expected\n{want}\ngot\n{answer(report)}")
            if (timed := timed_walks(report)) != (due := walks(want) - walks(warmup)):
                raise RuntimeError(f"{case} on {cpus} CPUs: {timed} walks were timed instead of {due}")
    with Launcher() as launcher:
        for bad in BAD_ARGUMENTS:
            run = launcher.run([app, *bad.split()], counts[0])
            if run.exit <= 0 or run.stdout or not run.stderr.strip():
                raise RuntimeError(f"arguments {bad!r}: expected a clean failure, got exit {run.exit}, {run.stdout!r}")
    print(f"        {len(cases)} graphs matched the reference on {counts} CPUs; {len(BAD_ARGUMENTS)} bad inputs rejected")


def _summary(samples: list[dict[str, Any]]) -> dict[str, Any]:
    keys = [key for key, *_ in RUN_METRICS] + ["wall_s"]
    summary = {key: round(statistics.median(s[key] for s in samples), 2) for key in keys}
    collections = [s["collections"] for s in samples if s["collections"] is not None]
    summary["collections"] = min(collections) if collections else None
    return summary | {"runs": samples}


def run_workload(
    challenge_cfg: dict[str, Any],
    contender_artifacts: dict[str, dict[str, Path]],
    all_contenders: list[dict[str, Any]],
    runs_override: int | None = None,
) -> dict[str, dict[str, Any]]:
    workload = challenge_cfg["workload"]
    runs = runs_override if runs_override is not None else int(workload["runs"])
    ops = workload["rounds"] * workload["ops_per_round"]
    results: dict[str, dict[str, Any]] = {}

    print(f"\n=== 3. GRAPH ({ops:,} operations, median of {runs} runs) ===")
    for c in all_contenders:
        app = str(contender_artifacts[c["id"]]["app"])
        min_collections = workload["min_collections"] if c.get("garbage_collected") else None
        tests = {}
        for key, label, size, cpus in combinations(workload):
            samples = []
            for i in range(runs):
                try:
                    measured, report = run_once([app, *arguments(workload, size)], cpus, workload["timeout_s"])
                    own = parse_report(report, size, ops, min_collections)
                except RuntimeError as error:
                    raise type(error)(f"{c['name']}, {label}, run {i + 1}: {error}") from error
                rounded = {name: round(value, 2) for name, value in measured.items()}
                samples.append({"ops_s": round(ops / measured["wall_s"]), **rounded, **own})
            tests[key] = t = _summary(samples)
            collections = "" if t["collections"] is None else f"  {t['collections']} GCs"
            print(
                f"  {c['name']:<16} {label:<15} {t['ops_s']:>12,.0f} ops/s  "
                f"{t['p50_us']:.2f} / {t['p99_us']:.2f} / {t['p999_us']:.2f} µs  "
                f"CPU {t['cpu_s']:.2f} s  {t['peak_rss_mb']:,.2f} MB{collections}",
                flush=True,
            )
        results[c["id"]] = {"tests": tests}
    return results


def extract_metrics(record: dict[str, Any], workload: dict[str, Any]) -> list[Metric]:
    """Return the metrics `compare` reports for one contender."""
    metrics = build_metrics(record)
    tests = (record.get("runtime") or {}).get("tests") or {}
    for key, label, _, _ in combinations(workload):
        test = tests.get(key) or {}
        for name, suffix, unit, higher in RUN_METRICS:
            samples = [r[name] for r in test.get("runs") or []] or None
            metrics.append(Metric(label + suffix, test.get(name), unit, "sampled", samples, higher))
    return metrics


def render_markdown_columns(snapshot: dict[str, Any]) -> tuple[list[str], list[str], list[list[str]]]:
    """Return (headers, alignments, rows) for the Markdown summary table."""
    has_runtime = any(c.get("runtime") for c in snapshot["contenders"])
    shown = combinations(snapshot["workload"]) if has_runtime else []

    headers, aligns = ["Target", "Links", "Safe"], [":---", ":---", ":---:"]
    for _, label, _, _ in shown:
        headers += [f"{label} (min–max)", f"{label}: p50 / p99 / p99.9", f"{label}: CPU time", f"{label}: peak RSS"]
    if has_runtime:
        headers.append("Fewest GCs per run")
    headers += ["Binary (rel)", "Clean build", "Dev 1-line inc", "Code lines"]
    aligns += ["---:"] * (len(headers) - len(aligns))

    rows: list[list[str]] = []
    for c in snapshot["contenders"]:
        notes = c.get("notes") or {}
        row = [f"**{c['name']}**", notes.get("links", "—"), "yes" if c.get("safe", True) else "no*"]
        tests = (c.get("runtime") or {}).get("tests") or {}
        for key, *_ in shown:
            if t := tests.get(key):
                speeds = [r["ops_s"] for r in t["runs"]]
                row += [
                    f"{t['ops_s']:,.0f} ops/s ({min(speeds):,.0f}–{max(speeds):,.0f})",
                    f"{t['p50_us']:,.2f} / {t['p99_us']:,.2f} / {t['p999_us']:,.2f} µs",
                    f"{t['cpu_s']:.2f} s",
                    f"{t['peak_rss_mb']:,.2f} MB",
                ]
            else:
                row += ["—"] * 4
        if has_runtime:
            counts = [tests[key]["collections"] for key, *_ in shown if key in tests]
            row.append(" / ".join(map(str, counts)) if counts and None not in counts else "—")
        app = (c.get("artifacts") or {}).get("app")
        row.append(f"{app['mb']:.2f} MB" if app else "—")
        row.append(f"{c['clean_build_s']:.2f} s" if c.get("clean_build_s") is not None else "—")
        dev = c.get("dev") or {}
        row.append(f"{dev['incremental_ms']:,} ms" if dev.get("incremental_ms") is not None else "—")
        row.append(f"{c['code_lines']:,}" if c.get("code_lines") is not None else "—")
        rows.append(row)
    return headers, aligns, rows
