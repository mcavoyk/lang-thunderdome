"""Log parsing workload: one command-line program, timed on 1 CPU and on 8."""

from __future__ import annotations

import hashlib
import os
import statistics
import tempfile
from pathlib import Path
from typing import Any

from launcher import Finished, Launcher, allowed_cpus

from .metrics import Metric, build_metrics

ROOT = Path(__file__).resolve().parent.parent.parent
CHALLENGES_DIR = ROOT / "challenges"
MB = 1_048_576
# Below this, startup time and noise matter too much (SPEC.md section 8).
MIN_WALL_S = 0.25


def dataset_sha256(folder: Path) -> str:
    """One hash over every file, in name order: name, NUL, size, newline, contents."""
    digest = hashlib.sha256()
    root = os.fsencode(folder)
    for name in sorted(os.listdir(root)):
        path = os.path.join(root, name)
        digest.update(name + b"\0%d\n" % os.path.getsize(path))
        with open(path, "rb") as f:
            while chunk := f.read(MB):
                digest.update(chunk)
    return digest.hexdigest()


def check_inputs(challenge_cfg: dict[str, Any], cdir: Path) -> None:
    """Stop before any measurement if the inputs or the CPU count are wrong."""
    workload = challenge_cfg["workload"]
    needed = max(workload["cpu_counts"])
    if len(allowed_cpus()) < needed:
        raise SystemExit(f"This benchmark needs {needed} CPUs, but only {len(allowed_cpus())} are allowed.")
    generated = cdir / "generated"
    report = generated / "expected.txt"
    for label, path, expected, actual in (
        ("dataset", generated / "dataset", workload["dataset_sha256"], dataset_sha256),
        ("expected report", report, workload["report_sha256"], lambda p: hashlib.sha256(p.read_bytes()).hexdigest()),
    ):
        if not path.exists():
            raise SystemExit(f"The {label} is missing: {path}")
        found = actual(path)
        if found != expected:
            raise SystemExit(
                f"The {label} does not match its SHA-256 in challenge.toml: {path}\n"
                f"  expected {expected}\n  found    {found}\n"
                f"If the generator or [workload] changed on purpose, copy the new hashes into challenge.toml. "
                f"Otherwise delete {generated} and run `build` to generate it again."
            )


def _describe(run: Finished) -> str:
    how = f"killed by signal {run.signal}" if run.signal else f"exit {run.exit}"
    return f"{how}, stderr: {run.stderr.decode(errors='replace').strip()[:500] or '(empty)'}"


def _check_report(run: Finished, expected: bytes, what: str) -> None:
    if run.exit != 0:
        raise RuntimeError(f"{what}: {_describe(run)}")
    if run.stdout != expected:
        got, want = run.stdout.splitlines(), expected.splitlines()
        at = next((i for i, (g, w) in enumerate(zip(got, want)) if g != w), min(len(got), len(want)))
        show = lambda lines: repr(lines[at]) if at < len(lines) else "(end of output)"  # noqa: E731
        raise RuntimeError(
            f"{what}: output differs from the expected report at line {at + 1}\n"
            f"  expected {show(want)}\n  got      {show(got)}"
        )


def _check_failure(run: Finished, what: str) -> None:
    """Bad input must give a non-zero exit, a message on stderr and nothing on stdout."""
    if run.exit <= 0 or run.stdout or not run.stderr.strip():
        raise RuntimeError(f"{what}: expected a clean failure, got {_describe(run)}, {len(run.stdout)} stdout bytes")


def test_contender(challenge_cfg: dict[str, Any], cdir: Path, contender: dict[str, Any], artifacts: dict[str, Path]) -> None:
    """Run the release binary on every edge case and bad input, on each CPU count."""
    app = str(artifacts["app"])
    counts = [n for n in challenge_cfg["workload"]["test_cpu_counts"] if n <= len(allowed_cpus())]
    skipped = [n for n in challenge_cfg["workload"]["test_cpu_counts"] if n not in counts]
    if skipped:
        print(f"        [skip] not enough CPUs for: {skipped}")
    cases = sorted((cdir / "generated" / "edge").iterdir())
    if not cases:
        raise RuntimeError("No edge cases found in generated/edge.")

    with Launcher() as launcher, tempfile.TemporaryDirectory() as tmp:
        folder = Path(tmp)
        bad: list[tuple[str, list[str]]] = [
            ("no argument", []),
            ("two arguments", [str(cases[0] / "input"), str(cases[0] / "input")]),
            ("missing folder", [str(folder / "missing")]),
            ("file instead of a folder", [str(cases[0] / "expected.txt")]),
        ]
        if os.geteuid() != 0:  # root can read everything
            for name, contents in (("unreadable file", b"x\n"), ("unreadable empty file", b"")):
                case = folder / name.replace(" ", "-")
                case.mkdir()
                (case / "good.log").write_bytes(b"x\n")
                (case / "locked.log").write_bytes(contents)
                (case / "locked.log").chmod(0)
                bad.append((name, [str(case)]))

        for cpus in counts:
            for case in cases:
                run = launcher.run([app, str(case / "input")], cpus)
                _check_report(run, (case / "expected.txt").read_bytes(), f"{case.name} on {cpus} CPUs")
            for name, args in bad:
                _check_failure(launcher.run([app, *args], cpus), f"{name} on {cpus} CPUs")
    print(f"        {len(cases)} edge cases and {len(bad)} bad inputs passed on {counts} CPUs")


def _summary(runs: list[Finished], cpus: int, dataset_mb: float) -> dict[str, Any]:
    wall = statistics.median(r.wall_s for r in runs)
    return {
        "cpus": cpus,
        "mb_s": round(dataset_mb / wall, 1),
        "wall_s": round(wall, 4),
        "wall_min_s": round(min(r.wall_s for r in runs), 4),
        "wall_max_s": round(max(r.wall_s for r in runs), 4),
        "cpu_s": round(statistics.median(r.user_s + r.sys_s for r in runs), 3),
        "peak_rss_mb": round(statistics.median(r.peak_rss_mb for r in runs), 2),
        "runs": [
            {
                "mb_s": round(dataset_mb / r.wall_s, 1),
                "wall_s": round(r.wall_s, 4),
                "user_s": round(r.user_s, 3),
                "sys_s": round(r.sys_s, 3),
                "peak_rss_mb": round(r.peak_rss_mb, 2),
            }
            for r in runs
        ],
    }


def run_workload(
    challenge_cfg: dict[str, Any],
    contender_artifacts: dict[str, dict[str, Path]],
    all_contenders: list[dict[str, Any]],
    runs_override: int | None = None,
) -> dict[str, dict[str, Any]]:
    workload = challenge_cfg["workload"]
    runs = runs_override if runs_override is not None else int(workload["runs"])
    generated = CHALLENGES_DIR / challenge_cfg["challenge"]["id"] / "generated"
    dataset = generated / "dataset"
    expected = (generated / "expected.txt").read_bytes()
    dataset_mb = sum(p.stat().st_size for p in dataset.iterdir()) / MB
    results: dict[str, dict[str, Any]] = {}

    print(f"\n=== 3. LOG PARSING ({dataset_mb:,.0f} MB, median of {runs} runs) ===")
    with Launcher() as launcher:
        for c in all_contenders:
            app = str(contender_artifacts[c["id"]]["app"])
            tests = {}
            for cpus in workload["cpu_counts"]:
                for path in dataset.iterdir():  # keep the files in the OS cache
                    with path.open("rb") as f:
                        while f.read(MB):
                            pass
                samples = []
                for i in range(runs):
                    run = launcher.run([app, str(dataset)], cpus)
                    _check_report(run, expected, f"{c['name']} on {cpus} CPUs, run {i + 1}")
                    samples.append(run)
                tests[str(cpus)] = _summary(samples, cpus, dataset_mb)
            one, many = (tests[str(n)] for n in (min(workload["cpu_counts"]), max(workload["cpu_counts"])))
            results[c["id"]] = {
                "dataset_mb": round(dataset_mb, 2),
                "tests": tests,
                "speedup": round(one["wall_s"] / many["wall_s"], 2),
                "peak_rss_mb": many["peak_rss_mb"],
            }
            line = "  ".join(
                f"{t['cpus']} CPU: {t['mb_s']:>7,.0f} MB/s ({t['wall_min_s']:.2f}-{t['wall_max_s']:.2f} s, "
                f"CPU {t['cpu_s']:.2f} s)"
                for t in tests.values()
            )
            print(f"  {c['name']:<16} {line}  {results[c['id']]['speedup']:.2f}x  {many['peak_rss_mb']:.2f} MB")

    most = str(max(workload["cpu_counts"]))
    fastest = min(r["tests"][most]["wall_s"] for r in results.values())
    if fastest < MIN_WALL_S:
        print(
            f"\n[warn] The fastest {most}-CPU run took {fastest:.3f} s, under {MIN_WALL_S} s. Set dataset_scale = 4 "
            "in challenge.toml and update its hashes before publishing (SPEC.md section 8)."
        )
    return results


def extract_metrics(record: dict[str, Any], workload: dict[str, Any]) -> list[Metric]:
    """Return the metrics `compare` reports for one contender."""
    metrics = build_metrics(record)
    rt = record.get("runtime") or {}
    tests = rt.get("tests") or {}
    for cpus in workload["cpu_counts"]:
        test = tests.get(str(cpus)) or {}
        runs = test.get("runs") or []
        label = f"{cpus} CPU" if cpus == 1 else f"{cpus} CPUs"
        metrics.append(
            Metric(f"{label} speed", test.get("mb_s"), "MB/s", "sampled", [r["mb_s"] for r in runs] or None, True)
        )
        cpu_samples = [round(r["user_s"] + r["sys_s"], 3) for r in runs] or None
        metrics.append(Metric(f"{label} CPU time", test.get("cpu_s"), "s", "sampled", cpu_samples))
    metrics.append(Metric("Speedup", rt.get("speedup"), "x", "single", higher_is_better=True))
    most = tests.get(str(max(workload["cpu_counts"]))) or {}
    rss = [r["peak_rss_mb"] for r in most.get("runs") or []] or None
    metrics.append(Metric("Peak RSS", rt.get("peak_rss_mb"), "MB", "sampled", rss))
    return metrics


def render_markdown_columns(snapshot: dict[str, Any]) -> tuple[list[str], list[str], list[list[str]]]:
    """Return (headers, alignments, rows) for the Markdown summary table."""
    has_runtime = any(c.get("runtime") for c in snapshot["contenders"])
    counts = snapshot["workload"]["cpu_counts"]
    names = [f"{n} CPU" if n == 1 else f"{n} CPUs" for n in counts]
    most = str(max(counts))

    headers = ["Target", "Safe"]
    if has_runtime:
        headers += [f"{name} (min–max)" for name in names]
        headers += ["Speedup", *(f"CPU time, {name}" for name in names), f"Peak RSS, {names[-1]}"]
    headers += ["Binary (rel)", "Clean build", "Dev 1-line inc"]
    aligns = [":---", ":---:"] + ["---:"] * (len(headers) - 2)

    rows: list[list[str]] = []
    for c in snapshot["contenders"]:
        row = [f"**{c['name']}**", "yes" if c.get("safe", True) else "no*"]
        if has_runtime:
            rt = c.get("runtime") or {}
            tests = rt.get("tests") or {}
            for n in counts:
                test = tests.get(str(n))
                if test:
                    speeds = [r["mb_s"] for r in test["runs"]]
                    row.append(f"{test['mb_s']:,.0f} MB/s ({min(speeds):,.0f}–{max(speeds):,.0f})")
                else:
                    row.append("—")
            row.append(f"{rt['speedup']:.2f}x" if rt.get("speedup") is not None else "—")
            row += [f"{tests[str(n)]['cpu_s']:.2f} s" if str(n) in tests else "—" for n in counts]
            row.append(f"{tests[most]['peak_rss_mb']:.2f} MB" if most in tests else "—")
        app = c.get("artifacts", {}).get("app")
        row.append(f"{app['mb']:.2f} MB" if app else "—")
        row.append(f"{c['clean_build_s']:.2f} s" if c.get("clean_build_s") is not None else "—")
        dev = c.get("dev") or {}
        dev_text = f"{dev['incremental_ms']:,} ms" if dev.get("incremental_ms") is not None else "—"
        if dev.get("check_ms") is not None:
            dev_text += f" *(check: {dev['check_ms']:,} ms)*"
        rows.append([*row, dev_text])
    return headers, aligns, rows
