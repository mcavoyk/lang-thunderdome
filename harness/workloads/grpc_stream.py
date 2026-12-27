"""gRPC servers on 2 CPUs, driven by h2load on 6 others."""

from __future__ import annotations

import hashlib
import json
import math
import os
import re
import shutil
import socket
import statistics
import subprocess
import tempfile
import time
from bisect import bisect_right
from pathlib import Path
from typing import Any

from launcher import Launcher, allowed_cpus

from .metrics import Metric, build_metrics

ROOT = Path(__file__).resolve().parent.parent.parent
CHALLENGES_DIR = ROOT / "challenges"
HEADERS = ["-H", "content-type: application/grpc", "-H", "te: trailers"]
# (key in a run, suffix in a metric's label, unit, higher is better)
RUN_METRICS = (
    ("rate", "", None, True),
    ("p50_us", " p50", "µs", False),
    ("p99_us", " p99", "µs", False),
    ("p999_us", " p99.9", "µs", False),
)


class Rejected(RuntimeError):
    """The result can't be trusted (SPEC.md section 8)."""


def split_cpus(workload: dict[str, Any]) -> tuple[list[int], list[int]]:
    """The CPUs for the server and for h2load."""
    cpus = allowed_cpus()
    servers, clients = workload["server_cpus"], workload["client_cpus"]
    if len(cpus) < servers + clients:
        raise SystemExit(f"This benchmark needs {servers + clients} CPUs, but only {len(cpus)} are allowed.")
    return cpus[:servers], cpus[servers : servers + clients]


def _h2load() -> str:
    found = shutil.which("h2load")
    if not found:
        raise SystemExit("h2load is not on the PATH. On Ubuntu or Debian: sudo apt install nghttp2-client")
    return found


def check_inputs(challenge_cfg: dict[str, Any], cdir: Path) -> None:
    """Stop before any measurement if h2load, the CPU count or the request bodies are wrong."""
    workload = challenge_cfg["workload"]
    split_cpus(workload)
    version = subprocess.run([_h2load(), "--version"], capture_output=True, text=True, check=True).stdout.split("/")[-1].strip()
    if version != workload["h2load_version"]:
        raise SystemExit(
            f"h2load is version {version}, but challenge.toml expects {workload['h2load_version']}. Results from "
            "different versions are not comparable: change h2load_version, then do a full run."
        )
    for load in workload["loads"]:
        if load["connections"] % workload["client_threads"]:
            raise SystemExit(f"{load['id']}: connections must divide evenly between the client threads.")
        path = cdir / "generated" / f"{load['id']}.bin"
        found = hashlib.sha256(path.read_bytes()).hexdigest()
        if found != load["request_sha256"]:
            raise SystemExit(
                f"The request body does not match its SHA-256 in challenge.toml: {path}\n"
                f"  expected {load['request_sha256']}\n  found    {found}\n"
                "If the generator changed on purpose, copy the hashes it prints into challenge.toml."
            )


class Server:
    """A contender's server on its own CPUs. Use as a context manager."""

    def __init__(self, binary: Path, cpus: list[int]) -> None:
        self._command = [str(binary), "--port"]
        self._cpus = cpus

    def __enter__(self) -> Server:
        with socket.socket() as probe:
            probe.bind(("127.0.0.1", 0))
            self.port = probe.getsockname()[1]
        # Set before the program starts, because runtimes choose their thread count at startup.
        self._proc = subprocess.Popen(
            [*self._command, str(self.port)],
            stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE,
            text=True,
            preexec_fn=lambda: os.sched_setaffinity(0, self._cpus),
        )
        try:
            self._wait_until_listening()
        except BaseException:
            self.__exit__()
            raise
        return self

    def __exit__(self, *_exc: object) -> None:
        self._proc.kill()
        self._proc.communicate()

    def _wait_until_listening(self, timeout_s: float = 10) -> None:
        deadline = time.monotonic() + timeout_s
        while time.monotonic() < deadline:
            if self._proc.poll() is not None:
                raise RuntimeError(f"The server exited with code {self._proc.returncode} before it was ready")
            try:
                socket.create_connection(("127.0.0.1", self.port), timeout=1).close()
                return
            except OSError:
                time.sleep(0.02)
        raise RuntimeError(f"The server did not listen on port {self.port} within {timeout_s} s")

    def cpu_s(self) -> float:
        # Fields 14 and 15 are user and system time; the name in field 2 may contain spaces.
        fields = Path(f"/proc/{self._proc.pid}/stat").read_text().rpartition(")")[2].split()
        return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")

    def peak_rss_mb(self) -> float:
        status = Path(f"/proc/{self._proc.pid}/status").read_text()
        return int(re.search(r"^VmHWM:\s+(\d+) kB", status, re.M)[1]) / 1024

    def stop(self) -> dict[str, int]:
        """Stop the server and return the calls it counted."""
        self._proc.terminate()
        try:
            out, _ = self._proc.communicate(timeout=10)
        except subprocess.TimeoutExpired:
            raise RuntimeError("The server did not stop within 10 s of SIGTERM") from None
        if self._proc.returncode != 0:
            raise RuntimeError(f"The server exited with code {self._proc.returncode} after SIGTERM")
        counts = json.loads(out)
        return {"calls": int(counts["calls"]), "failed": int(counts["failed"])}


def check_counts(counts: dict[str, int], sent: int) -> None:
    if counts["failed"]:
        raise Rejected(f"the server failed {counts['failed']:,} of {counts['calls']:,} calls")
    if counts["calls"] != sent:
        raise Rejected(f"the server counted {counts['calls']:,} calls, but {sent:,} were sent")


def _find(pattern: str, text: str) -> re.Match[str]:
    match = re.search(pattern, text)
    if not match:
        raise RuntimeError(f"Unexpected h2load output, no match for {pattern!r}:\n{text[-2000:]}")
    return match


def full_load_end(starts: list[int], ends: list[int], slots: int) -> int | None:
    """The last time at which `slots` calls were in flight, from sorted start and end times.

    Calls are divided between connections in advance. Once one connection has made all of its
    calls, the load is lighter, and it never reaches `slots` again.
    """
    for i in range(len(starts) - 1, -1, -1):
        if i + 1 - bisect_right(ends, starts[i]) >= slots:
            return starts[i]
    return None


def percentile(ordered: list[int], fraction: float) -> int:
    """Nearest rank: the smallest value with at least `fraction` of all values at or below it."""
    return ordered[math.ceil(fraction * len(ordered)) - 1]


def run_load(
    launcher: Launcher,
    server: Server,
    workload: dict[str, Any],
    load: dict[str, Any],
    size: dict[str, int],
    body: Path,
    cpus: list[int],
    requests: int,
) -> dict[str, Any]:
    """Make `requests` calls and return the measurements, or raise `Rejected`."""
    threads = workload["client_threads"]
    shm = Path("/dev/shm")
    with tempfile.TemporaryDirectory(prefix="thunderdome-", dir=shm if shm.is_dir() else None) as tmp:
        log = Path(tmp) / "calls.tsv"
        command = [
            _h2load(), "-n", str(requests), "-c", str(load["connections"]), "-m", str(load["calls_per_connection"]),
            "-t", str(threads), "-w", str(load["window_bits"]), "-d", str(body), *HEADERS, "--log-file", str(log),
            f"http://127.0.0.1:{server.port}/arena.shop.v1.Shop/{load['rpc']}",
        ]  # fmt: skip
        server_before = server.cpu_s()
        client = launcher.run(command, cpus, timeout_s=300)
        server_cpu_s = server.cpu_s() - server_before
        if client.exit != 0:
            raise RuntimeError(f"h2load failed: {client.stderr.decode(errors='replace')[:500]}")
        calls = [tuple(map(int, line.split("\t")[:3])) for line in log.read_text().splitlines()]

    report = client.stdout.decode()
    succeeded = int(_find(r"(\d+) succeeded", report)[1])
    if succeeded != requests or len(calls) != requests or any(status != 200 for _, status, _ in calls):
        raise Rejected(f"only {succeeded:,} of {requests:,} calls finished with HTTP 200")
    received = int(_find(r"headers \(space savings [^)]*\), \S+ \((\d+)\) data", report)[1])
    if received != requests * size["reply_bytes"]:
        raise Rejected(f"{received:,} reply bytes received, but {requests * size['reply_bytes']:,} expected")
    client_load = (client.user_s + client.sys_s) / (client.wall_s * min(threads, len(cpus)))
    if client_load > workload["max_client_load"]:
        raise Rejected(
            f"h2load used {client_load:.0%} of its CPU time (the limit is {workload['max_client_load']:.0%}), "
            "so it may have held the server back"
        )

    starts = sorted(start for start, _, _ in calls)
    ends = sorted(start + took for start, _, took in calls)
    # Start times come from the system clock, which can be corrected during a run.
    elapsed_s = (ends[-1] - starts[0]) / 1e6
    number, unit = _find(r"finished in ([\d.]+)(us|ms|s),", report).groups()
    reported_s = float(number) * {"us": 1e-6, "ms": 1e-3, "s": 1}[unit]
    if abs(elapsed_s - reported_s) > 0.01 * reported_s + 0.02:
        raise Rejected(f"the calls span {elapsed_s:.3f} s, but h2load reports {reported_s:.3f} s; did the clock change?")

    slots = load["connections"] * load["calls_per_connection"]
    full_until = full_load_end(starts, ends, slots)
    if full_until is None or full_until == starts[0]:
        raise Rejected(f"{slots} calls were never in flight at once")
    full_s = (full_until - starts[0]) / 1e6
    latencies = sorted(took for start, _, took in calls if start <= full_until)
    return {
        "rate": round(bisect_right(ends, full_until) * size["messages"] / full_s, 1),
        "p50_us": percentile(latencies, 0.5),
        "p99_us": percentile(latencies, 0.99),
        "p999_us": percentile(latencies, 0.999),
        "elapsed_s": round(elapsed_s, 3),
        "full_load_s": round(full_s, 3),
        "server_cpus_used": round(server_cpu_s / client.wall_s, 2),
        "client_load": round(client_load, 3),
    }


def test_contender(challenge_cfg: dict[str, Any], cdir: Path, _contender: dict[str, Any], artifacts: dict[str, Path]) -> None:
    """Compare every RPC with the reference, then check the server's own counts."""
    with Server(artifacts["app"], allowed_cpus()[: challenge_cfg["workload"]["server_cpus"]]) as server:
        check = subprocess.run(
            ["uv", "run", "--quiet", "--frozen", "--project", "generator", "generator/check.py", "--port", str(server.port)],
            cwd=cdir,
            capture_output=True,
            text=True,
            timeout=300,
        )
        if check.returncode != 0:
            raise RuntimeError(f"Wrong replies:\n{check.stderr[-4000:]}")
        seen, counted = json.loads(check.stdout), server.stop()
    if counted != seen:
        raise RuntimeError(f"The server counted {counted}, but the client saw {seen}")
    print(f"        {seen['calls']} calls passed, including {seen['failed']} that had to fail")


def _measure(
    launcher: Launcher, binary: Path, workload: dict[str, Any], load: dict[str, Any], generated: Path, runs: int
) -> dict[str, Any]:
    server_cpus, client_cpus = split_cpus(workload)
    size = json.loads((generated / "sizes.json").read_text())[load["id"]]
    counts = [load["warmup_requests"], *[load["requests"]] * runs]
    with Server(binary, server_cpus) as server:
        _, *samples = [
            run_load(launcher, server, workload, load, size, generated / f"{load['id']}.bin", client_cpus, n)
            for n in counts
        ]
        peak_rss_mb = server.peak_rss_mb()
        check_counts(server.stop(), sum(counts))
    medians = {key: statistics.median(s[key] for s in samples) for key in samples[0]}
    return {**medians, "peak_rss_mb": round(peak_rss_mb, 2), "runs": samples}


def run_workload(
    challenge_cfg: dict[str, Any],
    contender_artifacts: dict[str, dict[str, Path]],
    all_contenders: list[dict[str, Any]],
    runs_override: int | None = None,
) -> dict[str, dict[str, Any]]:
    workload = challenge_cfg["workload"]
    runs = runs_override if runs_override is not None else int(workload["runs"])
    cdir = CHALLENGES_DIR / challenge_cfg["challenge"]["id"]
    generated = cdir / "generated"
    results: dict[str, dict[str, Any]] = {}

    print(f"\n=== 3. GRPC SERVER (median of {runs} runs) ===")
    with Launcher() as launcher:
        for c in all_contenders:
            print(f"  {c['name']}", flush=True)
            # The checks below can't see a wrong reply of the right size, so compare contents first.
            test_contender(challenge_cfg, cdir, c, contender_artifacts[c["id"]])
            loads = {}
            for load in workload["loads"]:
                try:
                    result = _measure(launcher, contender_artifacts[c["id"]]["app"], workload, load, generated, runs)
                except Rejected as reason:
                    raise RuntimeError(f"Result rejected: {c['name']}, {load['label']}: {reason}.") from reason
                loads[load["id"]] = result
                print(
                    f"    {load['label']:<14} {result['rate']:>11,.0f} {load['unit']}  p50 {result['p50_us']:,.0f}  "
                    f"p99 {result['p99_us']:,.0f}  p99.9 {result['p999_us']:,.0f} µs  {result['peak_rss_mb']:.2f} MB  "
                    f"(server {result['server_cpus_used']:.2f} CPUs, h2load at {result['client_load']:.0%})",
                    flush=True,
                )
            results[c["id"]] = {"loads": loads}
    return results


def extract_metrics(record: dict[str, Any], workload: dict[str, Any]) -> list[Metric]:
    """Return the metrics `compare` reports for one contender."""
    metrics = build_metrics(record)
    loads = (record.get("runtime") or {}).get("loads") or {}
    for load in workload["loads"]:
        result = loads.get(load["id"]) or {}
        runs = result.get("runs") or []
        for key, suffix, unit, higher in RUN_METRICS:
            samples = [r[key] for r in runs] or None
            label = f"{load['label']}{suffix}"
            metrics.append(Metric(label, result.get(key), unit or load["unit"], "sampled", samples, higher))
        metrics.append(Metric(f"{load['label']} RSS", result.get("peak_rss_mb"), "MB", "single"))
    return metrics


def render_markdown_columns(snapshot: dict[str, Any]) -> tuple[list[str], list[str], list[list[str]]]:
    """Return (headers, alignments, rows): a few columns for each load."""
    has_runtime = any(c.get("runtime") for c in snapshot["contenders"])
    loads = snapshot["workload"]["loads"] if has_runtime else []

    headers = ["Target", "Library", "Safe"]
    for load in loads:
        label = load["label"]
        headers += [f"{label} (min–max)", f"{label} p50 / p99 / p99.9", f"{label} peak RSS"]
    headers += ["Binary (rel)", "Clean build", "Dev 1-line inc"]
    aligns = [":---", ":---", ":---:"] + ["---:"] * (len(headers) - 3)

    rows: list[list[str]] = []
    for c in snapshot["contenders"]:
        row = [f"**{c['name']}**", (c.get("notes") or {}).get("library", "—"), "yes" if c.get("safe", True) else "no*"]
        for load in loads:
            result = ((c.get("runtime") or {}).get("loads") or {}).get(load["id"])
            if not result:
                row += ["—"] * 3
                continue
            rates = [r["rate"] for r in result["runs"]]
            row.append(f"{result['rate']:,.0f} {load['unit']} ({min(rates):,.0f}–{max(rates):,.0f})")
            row.append(" / ".join(f"{result[k]:,.0f}" for k in ("p50_us", "p99_us", "p999_us")) + " µs")
            row.append(f"{result['peak_rss_mb']:.2f} MB")
        app = c.get("artifacts", {}).get("app")
        row.append(f"{app['mb']:.2f} MB" if app else "—")
        row.append(f"{c['clean_build_s']:.2f} s" if c.get("clean_build_s") is not None else "—")
        dev = c.get("dev") or {}
        row.append(f"{dev['incremental_ms']:,} ms" if dev.get("incremental_ms") is not None else "—")
        rows.append(row)
    return headers, aligns, rows
