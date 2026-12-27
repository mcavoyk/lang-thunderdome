"""HTTP/1.1 JSON math server + load-generator CLI workload driver."""

from __future__ import annotations

import json
import os
import statistics
import subprocess
import time
import urllib.error
import urllib.request
from pathlib import Path
from typing import Any

from .metrics import Metric, build_metrics


def _wait_for_health(port: int, proc: subprocess.Popen[bytes], timeout_s: float = 5.0) -> None:
    deadline = time.monotonic() + timeout_s
    url = f"http://127.0.0.1:{port}/health"
    while time.monotonic() < deadline:
        if proc.poll() is not None:
            raise RuntimeError(f"Server exited prematurely with code {proc.returncode}")
        try:
            with urllib.request.urlopen(url, timeout=0.5) as resp:
                if resp.status == 200:
                    return
        except (urllib.error.URLError, OSError):
            pass
        time.sleep(0.05)
    raise RuntimeError(f"Server on port {port} did not become healthy within {timeout_s}s")


def _read_peak_rss_mb(pid: int) -> float:
    status_path = Path(f"/proc/{pid}/status")
    try:
        for line in status_path.read_text().splitlines():
            if line.startswith("VmHWM:"):
                kb = int(line.split()[1])
                return round(kb / 1024.0, 2)
    except OSError:
        pass
    return 0.0


def _stop_process(proc: subprocess.Popen[bytes]) -> None:
    if proc.poll() is not None:
        return
    proc.terminate()
    try:
        proc.wait(timeout=3.0)
    except subprocess.TimeoutExpired:
        proc.kill()
        proc.wait(timeout=3.0)


def _run_cli_once(
    cli_bin: Path,
    url: str,
    concurrency: int,
    requests: int,
    seed: int,
    iterations: int,
    expected_result: int | None,
) -> dict[str, Any]:
    cmd = [
        str(cli_bin),
        "--url",
        url,
        "--concurrency",
        str(concurrency),
        "--requests",
        str(requests),
        "--seed",
        str(seed),
        "--iterations",
        str(iterations),
    ]
    res = subprocess.run(cmd, capture_output=True, text=True, check=False)
    if res.returncode != 0:
        raise RuntimeError(
            f"CLI failed ({cli_bin.name}, exit {res.returncode}): {res.stderr.strip() or res.stdout.strip()}"
        )
    line = res.stdout.strip().splitlines()[-1]
    data = json.loads(line)
    if expected_result is not None and int(data["result"]) != int(expected_result):
        raise RuntimeError(
            f"Deterministic verification failed: expected {expected_result}, got {data['result']}"
        )
    return {
        "rps": round(float(data["rps"]), 2),
        "p50_us": int(data["p50_us"]),
        "p99_us": int(data["p99_us"]),
        "elapsed_ms": round(float(data["elapsed_ms"]), 2),
        "result": int(data["result"]),
    }


def _median_runs(samples: list[dict[str, Any]]) -> dict[str, Any]:
    return {
        "rps": round(float(statistics.median(s["rps"] for s in samples)), 2),
        "p50_us": int(round(statistics.median(s["p50_us"] for s in samples))),
        "p99_us": int(round(statistics.median(s["p99_us"] for s in samples))),
        "elapsed_ms": round(float(statistics.median(s["elapsed_ms"] for s in samples)), 2),
        "result": samples[0]["result"],
        "runs": samples,
    }


def run_workload(
    challenge_cfg: dict[str, Any],
    contender_artifacts: dict[str, dict[str, Path]],
    all_contenders: list[dict[str, Any]],
    runs_override: int | None = None,
) -> dict[str, dict[str, Any]]:
    workload = challenge_cfg["workload"]
    runs = runs_override if runs_override is not None else int(workload.get("runs", 3))
    control_id = workload["control_contender"]
    base_port = int(workload.get("base_port", 18090))
    seed = int(workload.get("seed", 42))
    warmup_reqs = int(workload.get("warmup_requests", 200))
    warmup_conc = int(workload.get("warmup_concurrency", 16))
    regimes = workload.get("regimes", [])
    cli_bench = workload.get("cli_bench")

    if control_id not in contender_artifacts:
        raise RuntimeError(
            f"Control contender '{control_id}' is required for http_math runtime benchmarks. "
            f"Build it first or include it in --only."
        )

    control_cli = contender_artifacts[control_id]["cli"]
    control_server = contender_artifacts[control_id]["server"]

    runtime_results: dict[str, dict[str, Any]] = {}

    print(f"\n=== 3. SERVER THROUGHPUT, LATENCY & PEAK RSS (Median of {runs} runs, Control CLI: {control_id}) ===")
    for idx, c in enumerate(all_contenders):
        cid = c["id"]
        if cid not in contender_artifacts or "server" not in contender_artifacts[cid]:
            continue
        server_bin = contender_artifacts[cid]["server"]
        port = base_port + idx + 1
        url = f"http://127.0.0.1:{port}/compute"

        proc = subprocess.Popen(
            [str(server_bin), "--port", str(port)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            _wait_for_health(port, proc)
            _run_cli_once(control_cli, url, warmup_conc, warmup_reqs, seed, 100, None)

            regime_summary: dict[str, Any] = {}
            for regime in regimes:
                rid = regime["id"]
                samples = [
                    _run_cli_once(
                        control_cli,
                        url,
                        int(regime["concurrency"]),
                        int(regime["requests"]),
                        seed,
                        int(regime["iterations"]),
                        regime.get("expected_result"),
                    )
                    for _ in range(runs)
                ]
                regime_summary[rid] = _median_runs(samples)

            peak_rss_mb = _read_peak_rss_mb(proc.pid)
        finally:
            _stop_process(proc)

        runtime_results[cid] = {
            "peak_rss_mb": peak_rss_mb,
            "regimes": regime_summary,
        }

        parts = [f"{c['name']} (Peak RSS: {peak_rss_mb:.2f} MB)"]
        for regime in regimes:
            rid = regime["id"]
            m = regime_summary[rid]
            parts.append(
                f"  {regime['label']}: {m['rps']:,.0f} req/s (p50={m['p50_us']}us, p99={m['p99_us']}us)"
            )
        print("\n".join(parts))

    if cli_bench:
        print(f"\n=== 4. CLIENT CLI COMPARISON (Median of {runs} runs, against {control_id} server) ===")
        cli_port = base_port + len(all_contenders) + 10
        cli_url = f"http://127.0.0.1:{cli_port}/compute"
        proc = subprocess.Popen(
            [str(control_server), "--port", str(cli_port)],
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
        )
        try:
            _wait_for_health(cli_port, proc)
            _run_cli_once(control_cli, cli_url, warmup_conc, warmup_reqs, seed, 100, None)

            for c in all_contenders:
                cid = c["id"]
                if cid not in contender_artifacts or "cli" not in contender_artifacts[cid]:
                    continue
                cli_bin = contender_artifacts[cid]["cli"]
                samples = [
                    _run_cli_once(
                        cli_bin,
                        cli_url,
                        int(cli_bench["concurrency"]),
                        int(cli_bench["requests"]),
                        seed,
                        int(cli_bench["iterations"]),
                        cli_bench.get("expected_result"),
                    )
                    for _ in range(runs)
                ]
                med = _median_runs(samples)
                runtime_results.setdefault(cid, {})["cli"] = med
                print(
                    f"  {c['name']:<16} {med['rps']:>10,.0f} req/s "
                    f"(p50={med['p50_us']}us, p99={med['p99_us']}us)"
                )
        finally:
            _stop_process(proc)

    return runtime_results


def extract_metrics(record: dict[str, Any], workload: dict[str, Any]) -> list[Metric]:
    """Return the metrics `compare` reports for one contender."""
    metrics = build_metrics(record)
    rt = record.get("runtime") or {}
    metrics.append(Metric("Peak RSS", rt.get("peak_rss_mb"), "MB", "single"))

    loads = [(r["label"], (rt.get("regimes") or {}).get(r["id"])) for r in workload.get("regimes", [])]
    if workload.get("cli_bench"):
        loads.append((workload["cli_bench"].get("label", "CLI req/s"), rt.get("cli")))
    for label, data in loads:
        data = data or {}
        runs = data.get("runs") or []
        for key, name, unit, higher in (
            ("rps", label, "req/s", True),
            ("p50_us", f"{label} p50", "µs", False),
            ("p99_us", f"{label} p99", "µs", False),
        ):
            samples = [run[key] for run in runs] or None
            metrics.append(Metric(name, data.get(key), unit, "sampled", samples, higher))
    return metrics


def render_markdown_columns(snapshot: dict[str, Any]) -> tuple[list[str], list[str], list[list[str]]]:
    """Return (headers, alignments, rows) for the Markdown summary table."""
    workload_meta = snapshot.get("workload", {})
    regimes = workload_meta.get("regimes", [])
    has_cli = bool(workload_meta.get("cli_bench"))
    has_runtime = any(c.get("runtime") for c in snapshot["contenders"])

    headers = ["Target", "Safe", "Server (rel)", "CLI (rel)", "Clean build", "Dev 1-line inc"]
    aligns = [":---", ":---:", "---:", "---:", "---:", "---:"]

    if has_runtime:
        headers.append("Peak RSS")
        aligns.append("---:")
        for r in regimes:
            headers.append(r["label"])
            aligns.append("---:")
        if has_cli:
            headers.append(workload_meta["cli_bench"].get("label", "CLI req/s"))
            aligns.append("---:")

    rows: list[list[str]] = []
    for c in snapshot["contenders"]:
        notes = c.get("notes") or {}
        arts = c.get("artifacts", {})
        srv_mb = f"{arts['server']['mb']:.2f} MB{notes.get('server_size', '')}" if "server" in arts else "—"
        cli_mb = f"{arts['cli']['mb']:.2f} MB{notes.get('cli_size', '')}" if "cli" in arts else "—"
        clean_s = f"{c['clean_build_s']:.2f} s" if c.get("clean_build_s") is not None else "—"

        dev = c.get("dev") or {}
        if dev.get("incremental_ms") is not None:
            dev_str = f"{dev['incremental_ms']:,} ms"
            if dev.get("check_ms") is not None:
                dev_str += f" *(check: {dev['check_ms']:,} ms)*"
        else:
            dev_str = "—"

        safe_badge = "yes" if c.get("safe", True) else "no*"
        row = [f"**{c['name']}**", safe_badge, srv_mb, cli_mb, clean_s, dev_str]

        if has_runtime:
            rt = c.get("runtime") or {}
            rss = f"{rt['peak_rss_mb']:.2f} MB" if rt.get("peak_rss_mb") is not None else "—"
            row.append(rss)
            for r in regimes:
                rm = (rt.get("regimes") or {}).get(r["id"])
                row.append(f"{int(round(rm['rps'])):,}{notes.get(r['id'], '')}" if rm else "—")
            if has_cli:
                cm = rt.get("cli")
                row.append(f"{int(round(cm['rps'])):,}{notes.get('cli_rps', '')}" if cm else "—")

        rows.append(row)

    return headers, aligns, rows
