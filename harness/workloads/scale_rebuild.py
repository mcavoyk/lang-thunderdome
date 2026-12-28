"""Multi-module scale incremental rebuild workload driver."""

from __future__ import annotations

import json
import os
import signal
import statistics
import subprocess
import tempfile
import threading
import time
from collections.abc import Callable
from pathlib import Path
from typing import Any

from .metrics import Metric, build_metrics

ROOT = Path(__file__).resolve().parent.parent.parent
CHALLENGES_DIR = ROOT / "challenges"


def _build_env() -> dict[str, str]:
    env = os.environ.copy()
    home = Path.home()
    extra_paths = [
        str(home / ".blood" / "bin"),
        str(home / ".cargo" / "bin"),
        str(home / ".forge" / "bin"),
        str(home / ".ftlc" / "bin"),
        str(home / ".filc" / "bin"),
    ]
    current = env.get("PATH", "")
    env["PATH"] = ":".join(extra_paths + ([current] if current else []))
    env.setdefault("BLOOD_CC", "/usr/bin/clang")
    return env


def _run_shell(cmd: str, cwd: Path, env: dict[str, str]) -> subprocess.CompletedProcess[str]:
    res = subprocess.run(
        ["bash", "-c", cmd],
        cwd=str(cwd),
        env=env,
        capture_output=True,
        text=True,
    )
    if res.returncode != 0:
        raise RuntimeError(
            f"Command failed (exit {res.returncode}) in {cwd}: {cmd}\nstdout:\n{res.stdout}\nstderr:\n{res.stderr}"
        )
    return res


class CompilerSession:
    """A compiler that stays running (`session_cmd`) and rebuilds for each line on its standard input.

    It prints `ok` or `failed` after each build, including the first one, which it does on its own.
    """

    TIMEOUT_S = 300

    def __init__(self, cmd: str, work_dir: Path, env: dict[str, str]) -> None:
        self.cmd = cmd
        self._stderr = tempfile.TemporaryFile()
        self._process = subprocess.Popen(
            ["bash", "-c", cmd],
            cwd=str(work_dir),
            env=env,
            stdin=subprocess.PIPE,
            stdout=subprocess.PIPE,
            stderr=self._stderr,
            start_new_session=True,
        )
        try:
            self._wait_for_build()
        except BaseException:
            self.close()
            raise

    def rebuild(self) -> None:
        assert self._process.stdin is not None
        try:
            self._process.stdin.write(b"\n")
            self._process.stdin.flush()
        except BrokenPipeError:
            pass  # It has exited, which `_wait_for_build` reports with its output.
        self._wait_for_build()

    def close(self) -> None:
        assert self._process.stdin is not None and self._process.stdout is not None
        try:
            self._process.stdin.close()
        except BrokenPipeError:
            pass
        try:
            self._process.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self._kill()
            self._process.wait()
        self._process.stdout.close()
        self._stderr.close()

    def _kill(self) -> None:
        try:
            os.killpg(self._process.pid, signal.SIGKILL)
        except ProcessLookupError:
            pass

    def _wait_for_build(self) -> None:
        assert self._process.stdout is not None
        timer = threading.Timer(self.TIMEOUT_S, self._kill)
        timer.start()
        try:
            answer = self._process.stdout.readline().decode("utf-8", "replace").strip()
        finally:
            timer.cancel()
        if answer != "ok":
            self._stderr.seek(0)
            stderr = self._stderr.read().decode("utf-8", "replace")
            raise RuntimeError(f"Compiler session answered {answer!r}, not 'ok': {self.cmd}\nstderr:\n{stderr[-4000:]}")


def _to_ms(ns: float) -> float:
    """Whole milliseconds, or one decimal below 10 ms, where a whole number would say too little."""
    return round(ns / 1_000_000, 1) if ns < 10_000_000 else int(ns // 1_000_000)


def _time_unique_edit_ms(
    work_dir: Path,
    edit_file: Path,
    marker: str,
    replacement_template: str,
    cmd: str | Callable[[], None],
    env: dict[str, str],
    runs: int,
    warmup_cmd: str | Callable[[], None] | None = None,
    after_edit: Callable[[], None] | None = None,
) -> tuple[float, list[float]]:
    """Measure median incremental rebuild time across `runs` unique edits.

    Uses a distinct `{nonce}` per run so content-addressed build caches (e.g. Go,
    Rust Forge) genuinely recompile on every run rather than replaying a cached edit.
    A command is a shell command, or a function that rebuilds in a running session.
    `after_edit` runs after each build, outside the timing.
    """
    def run(command: str | Callable[[], None]) -> None:
        if callable(command):
            command()
        else:
            _run_shell(command, work_dir, env)

    original = edit_file.read_bytes()
    text = original.decode("utf-8")
    if marker not in text:
        raise RuntimeError(f"Edit marker '{marker}' not found in {edit_file}")

    samples: list[float] = []
    base_nonce = int(time.time()) % 1_000_000 + 1000
    try:
        for i in range(runs):
            nonce = base_nonce + i
            rep = replacement_template.replace("{nonce}", str(nonce))
            modified = text.replace(marker, rep, 1).encode("utf-8")
            edit_file.write_bytes(modified)
            t0 = time.monotonic_ns()
            run(cmd)
            t1 = time.monotonic_ns()
            samples.append(_to_ms(t1 - t0))
            if after_edit:
                after_edit()
    finally:
        edit_file.write_bytes(original)
        if warmup_cmd:
            run(warmup_cmd)

    return _to_ms(statistics.median(samples) * 1_000_000), samples


def _verify_binary(app_bin: Path, expected_checksum: int, expected_modules: int) -> dict[str, Any]:
    res = subprocess.run([str(app_bin)], capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(
            f"Verification binary failed ({app_bin}, exit {res.returncode}): {res.stderr.strip() or res.stdout.strip()}"
        )
    line = res.stdout.strip().splitlines()[-1]
    data = json.loads(line)
    if int(data["checksum"]) != int(expected_checksum):
        raise RuntimeError(
            f"Checksum mismatch for {app_bin}: expected {expected_checksum}, got {data['checksum']}"
        )
    if int(data["modules"]) != int(expected_modules):
        raise RuntimeError(
            f"Module count mismatch for {app_bin}: expected {expected_modules}, got {data['modules']}"
        )
    return data


def _verify_core_edit(app_bin: Path, expected_checksum: int) -> None:
    """Fail if the program still prints the original checksum after an edit that changes it."""
    line = subprocess.run([str(app_bin)], capture_output=True, text=True, check=True).stdout.strip().splitlines()[-1]
    if int(json.loads(line)["checksum"]) == expected_checksum:
        raise RuntimeError(f"{app_bin} was not rebuilt after a core edit: its checksum is still {expected_checksum}")


def run_workload(
    challenge_cfg: dict[str, Any],
    contender_artifacts: dict[str, dict[str, Path]],
    all_contenders: list[dict[str, Any]],
    runs_override: int | None = None,
) -> dict[str, dict[str, Any]]:
    ch = challenge_cfg["challenge"]
    workload = challenge_cfg["workload"]
    runs = runs_override if runs_override is not None else int(workload.get("runs", 3))
    expected_checksum = int(workload["expected_checksum"])
    expected_modules = int(workload["modules"])
    cdir = CHALLENGES_DIR / ch["id"]
    env = _build_env()

    results: dict[str, dict[str, Any]] = {}

    print(f"\n=== 3. DETERMINISTIC VERIFICATION & INCREMENTAL REBUILD MATRIX (Median of {runs} unique edits) ===")
    for c in all_contenders:
        cid = c["id"]
        work_dir = cdir / c["dir"]

        # 1. Verify release binary checksum bit-for-bit
        arts = contender_artifacts.get(cid, {})
        if "app" in arts:
            _verify_binary(arts["app"], expected_checksum, expected_modules)

        scale_cfg = c.get("scale_dev")
        if not scale_cfg:
            continue

        # 2. Clean dev build. With `session_cmd`, the time from starting the compiler to its first build.
        session: CompilerSession | None = None
        build_cmd: str | Callable[[], None]
        clean_dev_s: float | None = None
        if scale_cfg.get("clean_cmd"):
            _run_shell(scale_cfg["clean_cmd"], work_dir, env)
        t0 = time.perf_counter()
        if scale_cfg.get("session_cmd"):
            session = CompilerSession(scale_cfg["session_cmd"], work_dir, env)
            build_cmd = session.rebuild
        else:
            build_cmd = scale_cfg["build_cmd"]
            _run_shell(build_cmd, work_dir, env)
        if scale_cfg.get("clean_cmd"):
            clean_dev_s = round(time.perf_counter() - t0, 2)

        try:
            results[cid] = _measure_edits(
                c, work_dir, env, runs, build_cmd, clean_dev_s, expected_checksum, expected_modules
            )
        finally:
            if session:
                session.close()

    return results


def _measure_edits(
    c: dict[str, Any],
    work_dir: Path,
    env: dict[str, str],
    runs: int,
    build_cmd: str | Callable[[], None],
    clean_dev_s: float | None,
    expected_checksum: int,
    expected_modules: int,
) -> dict[str, Any]:
    scale_cfg = c["scale_dev"]
    # The dev binary, for contenders that name it. It is checked outside the timing.
    dev_app = work_dir / scale_cfg["dev_app"] if scale_cfg.get("dev_app") else None
    if dev_app:
        _verify_binary(dev_app, expected_checksum, expected_modules)

    # 3. Leaf body edit (0 dependents)
    leaf_med, leaf_samples = _time_unique_edit_ms(
        work_dir,
        work_dir / scale_cfg["leaf_file"],
        scale_cfg["leaf_marker"],
        scale_cfg["leaf_replacement"],
        build_cmd,
        env,
        runs,
        warmup_cmd=build_cmd,
    )

    # 4. Mid-DAG body edit (implementation change in shared mid-graph module)
    mid_med, mid_samples = _time_unique_edit_ms(
        work_dir,
        work_dir / scale_cfg["mid_file"],
        scale_cfg["mid_marker"],
        scale_cfg["mid_replacement"],
        build_cmd,
        env,
        runs,
        warmup_cmd=build_cmd,
    )

    # 5. Core body edit (implementation change in shared root module)
    core_body_med: int | None = None
    core_body_samples: list[int] = []
    if scale_cfg.get("core_body_file"):
        core_body_med, core_body_samples = _time_unique_edit_ms(
            work_dir,
            work_dir / scale_cfg["core_body_file"],
            scale_cfg["core_body_marker"],
            scale_cfg["core_body_replacement"],
            build_cmd,
            env,
            runs,
            warmup_cmd=build_cmd,
        )

    # 6. Core API/const edit (interface change in shared root module)
    core_med, core_samples = _time_unique_edit_ms(
        work_dir,
        work_dir / scale_cfg["core_file"],
        scale_cfg["core_marker"],
        scale_cfg["core_replacement"],
        build_cmd,
        env,
        runs,
        warmup_cmd=build_cmd,
        after_edit=(lambda: _verify_core_edit(dev_app, expected_checksum)) if dev_app else None,
    )
    if dev_app:
        _verify_binary(dev_app, expected_checksum, expected_modules)

    # 6. Targeted leaf test loop (AI edit -> test inner loop)
    test_loop_med: int | None = None
    test_loop_samples: list[int] = []
    if scale_cfg.get("leaf_test_cmd"):
        # Warm test binary once before timing edits
        _run_shell(scale_cfg["leaf_test_cmd"], work_dir, env)
        test_loop_med, test_loop_samples = _time_unique_edit_ms(
            work_dir,
            work_dir / scale_cfg["leaf_file"],
            scale_cfg["leaf_marker"],
            scale_cfg["leaf_replacement"],
            scale_cfg["leaf_test_cmd"],
            env,
            runs,
        )

    # 7. Dedicated check command on core edit (if supported)
    core_check_med: int | None = None
    core_check_samples: list[int] = []
    if scale_cfg.get("check_cmd"):
        core_check_med, core_check_samples = _time_unique_edit_ms(
            work_dir,
            work_dir / scale_cfg["core_file"],
            scale_cfg["core_marker"],
            scale_cfg["core_replacement"],
            scale_cfg["check_cmd"],
            env,
            runs,
            warmup_cmd=scale_cfg["check_cmd"],
        )

    result = {
        "verified_checksum": expected_checksum,
        "clean_dev_s": clean_dev_s,
        "leaf_ms": leaf_med,
        "leaf_runs_ms": leaf_samples,
        "mid_ms": mid_med,
        "mid_runs_ms": mid_samples,
        "core_body_ms": core_body_med,
        "core_body_runs_ms": core_body_samples,
        "core_ms": core_med,
        "core_runs_ms": core_samples,
        "leaf_test_ms": test_loop_med,
        "leaf_test_runs_ms": test_loop_samples,
        "core_check_ms": core_check_med,
        "core_check_runs_ms": core_check_samples,
    }

    clean_str = f"{clean_dev_s:.2f} s" if clean_dev_s is not None else "—"
    body_str = f"  core_body={core_body_med:>5,} ms" if core_body_med is not None else ""
    test_str = f"{test_loop_med:,} ms" if test_loop_med is not None else "—"
    chk_str = f" (core check: {core_check_med:,} ms)" if core_check_med is not None else ""
    print(
        f"  {c['name']:<16} clean_dev={clean_str:<8} "
        f"leaf={leaf_med:>5,} ms  mid={mid_med:>5,} ms{body_str}  core_api={core_med:>5,} ms  "
        f"leaf_test={test_str}{chk_str}"
    )

    return result


def extract_metrics(record: dict[str, Any], workload: dict[str, Any]) -> list[Metric]:
    """Return the metrics `compare` reports for one contender."""
    metrics = build_metrics(record)
    rt = record.get("runtime") or {}
    metrics.append(Metric("Clean dev build", rt.get("clean_dev_s"), "s", "single"))
    for key, label in (
        ("leaf", "Leaf edit"),
        ("mid", "Mid body"),
        ("core_body", "Core body"),
        ("core", "Core API"),
        ("leaf_test", "Leaf test"),
        ("core_check", "Core check"),
    ):
        samples = rt.get(f"{key}_runs_ms") or None
        metrics.append(Metric(label, rt.get(f"{key}_ms"), "ms", "sampled", samples))
    return metrics


def render_markdown_columns(snapshot: dict[str, Any]) -> tuple[list[str], list[str], list[list[str]]]:
    """Return (headers, alignments, rows) for the Markdown summary table."""
    has_runtime = any(c.get("runtime") for c in snapshot["contenders"])
    has_core_body = any((c.get("runtime") or {}).get("core_body_ms") is not None for c in snapshot["contenders"])

    headers = ["Target", "Safe", "Binary (rel)", "Clean Rel"]
    aligns = [":---", ":---:", "---:", "---:"]

    if has_runtime:
        if has_core_body:
            headers.extend(["Clean Dev", "Leaf Edit", "Mid Body", "Core Body", "Core API", "Leaf Test"])
            aligns.extend(["---:", "---:", "---:", "---:", "---:", "---:"])
        else:
            headers.extend(["Clean Dev", "Leaf Edit", "Mid-DAG Edit", "Core Edit", "Leaf Test Loop"])
            aligns.extend(["---:", "---:", "---:", "---:", "---:"])
    else:
        headers.append("Dev 1-line inc")
        aligns.append("---:")

    rows: list[list[str]] = []
    for c in snapshot["contenders"]:
        notes = c.get("notes") or {}
        arts = c.get("artifacts", {})
        app_mb = f"{arts['app']['mb']:.2f} MB{notes.get('app_size', '')}" if "app" in arts else "—"
        clean_rel_s = f"{c['clean_build_s']:.2f} s" if c.get("clean_build_s") is not None else "—"
        safe_badge = "yes" if c.get("safe", True) else "no*"

        row = [f"**{c['name']}**", safe_badge, app_mb, clean_rel_s]

        if has_runtime:
            rt = c.get("runtime") or {}
            clean_dev = f"{rt['clean_dev_s']:.2f} s" if rt.get("clean_dev_s") is not None else "—"
            leaf_s = f"{rt['leaf_ms']:,} ms" if rt.get("leaf_ms") is not None else "—"
            mid_s = f"{rt['mid_ms']:,} ms" if rt.get("mid_ms") is not None else "—"
            core_s = f"{rt['core_ms']:,} ms" if rt.get("core_ms") is not None else "—"
            if rt.get("core_check_ms") is not None:
                core_s += f" *(check: {rt['core_check_ms']:,} ms)*"
            test_s = f"{rt['leaf_test_ms']:,} ms" if rt.get("leaf_test_ms") is not None else "—"
            if has_core_body:
                core_body_s = f"{rt['core_body_ms']:,} ms" if rt.get("core_body_ms") is not None else "—"
                row.extend([clean_dev, leaf_s, mid_s, core_body_s, core_s, test_s])
            else:
                row.extend([clean_dev, leaf_s, mid_s, core_s, test_s])
        else:
            dev = c.get("dev") or {}
            dev_s = f"{dev['incremental_ms']:,} ms" if dev.get("incremental_ms") is not None else "—"
            row.append(dev_s)

        rows.append(row)

    return headers, aligns, rows
