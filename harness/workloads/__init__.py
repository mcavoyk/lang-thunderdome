"""Workload driver registry for lang-thunderdome challenges."""

from . import log_stats, scale_rebuild

WORKLOADS = {
    "log_stats": log_stats,
    "scale_rebuild": scale_rebuild,
}


def get_workload(name: str):
    if name not in WORKLOADS:
        available = ", ".join(sorted(WORKLOADS))
        raise ValueError(f"Unknown workload '{name}'. Available: {available}")
    return WORKLOADS[name]
