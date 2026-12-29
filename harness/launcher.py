"""Runs a program on chosen CPUs and measures it with harness/launch.c."""

from __future__ import annotations

import json
import os
import re
import shutil
import subprocess
import tempfile
from dataclasses import dataclass
from pathlib import Path

SOURCE = Path(__file__).resolve().parent / "launch.c"


@dataclass
class Finished:
    exit: int  # -1 if killed by a signal
    signal: int
    wall_s: float
    user_s: float
    sys_s: float
    peak_rss_mb: float
    stdout: bytes
    stderr: bytes


def allowed_cpus() -> list[int]:
    return sorted(os.sched_getaffinity(0))


def cpu_s(pid: int) -> float:
    """User and system time of a running process, all threads together."""
    # Fields 14 and 15; the name in field 2 may contain spaces.
    fields = Path(f"/proc/{pid}/stat").read_text().rpartition(")")[2].split()
    return (int(fields[11]) + int(fields[12])) / os.sysconf("SC_CLK_TCK")


def peak_rss_mb(pid: int) -> float:
    status = Path(f"/proc/{pid}/status").read_text()
    return int(re.search(r"^VmHWM:\s+(\d+) kB", status, re.M)[1]) / 1024


class Launcher:
    """Use as a context manager. The compiled launcher lives in a temporary folder."""

    def __enter__(self) -> Launcher:
        cc = next((found for name in ("cc", "clang", "gcc") if (found := shutil.which(name))), None)
        if cc is None:
            raise SystemExit("A C compiler (cc, clang or gcc) is needed to build harness/launch.c.")
        self._tmp = tempfile.TemporaryDirectory(prefix="thunderdome-")
        self._dir = Path(self._tmp.name)
        self._bin = self._dir / "launch"
        try:
            subprocess.run([cc, "-O2", "-o", str(self._bin), str(SOURCE)], check=True)
        except BaseException:
            self._tmp.cleanup()
            raise
        return self

    def __exit__(self, *_exc: object) -> None:
        self._tmp.cleanup()

    def run(self, command: list[str | bytes], cpus: int | list[int], timeout_s: float = 600) -> Finished:
        """Run `command` on the listed CPUs, or on the first `cpus` CPUs this process may use."""
        if isinstance(cpus, int):
            available = allowed_cpus()
            if cpus > len(available):
                raise RuntimeError(f"{cpus} CPUs requested, but only {len(available)} are allowed")
            cpus = available[:cpus]
        result = self._dir / "result.json"
        result.unlink(missing_ok=True)
        cpu_list = ",".join(map(str, cpus))
        # Files, not pipes: the program never waits for the harness to read.
        with (self._dir / "stdout").open("w+b") as out, (self._dir / "stderr").open("w+b") as err:
            proc = subprocess.run(
                [str(self._bin), str(result), cpu_list, *command],
                stdin=subprocess.DEVNULL,
                stdout=out,
                stderr=err,
                timeout=timeout_s,
            )
            out.seek(0)
            err.seek(0)
            stdout, stderr = out.read(), err.read()
        if proc.returncode != 0:
            raise RuntimeError(f"launcher failed for {command}: {stderr.decode(errors='replace')}")
        data = json.loads(result.read_text())
        return Finished(
            exit=data["exit"],
            signal=data["signal"],
            wall_s=data["wall_ns"] / 1e9,
            user_s=data["user_us"] / 1e6,
            sys_s=data["sys_us"] / 1e6,
            peak_rss_mb=data["peak_rss_kb"] / 1024,
            stdout=stdout,
            stderr=stderr,
        )
