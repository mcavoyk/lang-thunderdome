"""Workload driver registry for lang-thunderdome challenges."""

from . import http_math, scale_rebuild

WORKLOADS = {
    "http_math": http_math,
    "scale_rebuild": scale_rebuild,
}


def get_workload(name: str):
    if name not in WORKLOADS:
        available = ", ".join(sorted(WORKLOADS))
        raise ValueError(f"Unknown workload '{name}'. Available: {available}")
    return WORKLOADS[name]
