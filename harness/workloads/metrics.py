"""Comparable metrics shared by all workloads (see `extract_metrics` in each driver)."""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any


@dataclass
class Metric:
    label: str
    value: float | None
    unit: str
    kind: str  # "exact" (sizes), "count" (not judged), "single" (one sample) or "sampled" (median of runs)
    samples: list[float] | None = None
    higher_is_better: bool = False


def build_metrics(record: dict[str, Any]) -> list[Metric]:
    """Binary sizes and build timings recorded by the harness for every workload."""
    metrics = [
        Metric(f"{name} size", art.get("bytes"), "bytes", "exact")
        for name, art in record.get("artifacts", {}).items()
    ]
    dev = record.get("dev") or {}
    metrics.append(Metric("Clean release build", record.get("clean_build_s"), "s", "single"))
    metrics.append(Metric("Dev 1-line build", dev.get("incremental_ms"), "ms", "single"))
    metrics.append(Metric("Dev 1-line check", dev.get("check_ms"), "ms", "single"))
    if "code_lines" in record:
        metrics.append(Metric("Code lines", record["code_lines"], "lines", "count"))
    return metrics
