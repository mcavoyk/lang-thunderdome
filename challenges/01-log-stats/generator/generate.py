#!/usr/bin/env python3
"""Generate the 01-log-stats inputs and expected reports into generated/ (see SPEC.md section 6).

generated/dataset/              the main dataset, 1 GiB at scale 1
generated/expected.txt          its report
generated/edge/<case>/          input/ and expected.txt for each edge case

The seed and scale come from challenge.toml. The report is built from the values
used to write each line, so no log line is ever parsed here.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import multiprocessing
import os
import shutil
import sys
import tomllib
from collections.abc import Iterator
from pathlib import Path

HERE = Path(__file__).resolve().parent
CHALLENGE = HERE.parent
sys.path.append(str(CHALLENGE.parent.parent / "harness"))

import edge_cases  # noqa: E402
from lines import make_groups, make_lines, seeded, shuffle  # noqa: E402
from report import Report  # noqa: E402
from workloads.log_stats import dataset_sha256  # noqa: E402

MIB = 1 << 20
SEGMENT = 4 * MIB
SEGMENT_SPAN_MS = 900_000
SMALL_FILES = 180
SMALL_TOTAL = 76 * MIB
STAMP = "stamp.json"


def file_sizes(seed: int, scale: float) -> list[int]:
    """Target sizes in bytes: 1 x 384 MiB, 4 x 96 MiB, 15 x 12 MiB and 180 small files."""
    rng = seeded(seed, "sizes")
    weights = [1 + rng.getrandbits(20) for _ in range(SMALL_FILES - 3)]
    small = [SMALL_TOTAL * w // sum(weights) for w in weights] + [0, 0, 0]
    sizes = [384 * MIB] + [96 * MIB] * 4 + [12 * MIB] * 15 + small
    return [int(size * scale) for size in sizes]


def make_segment(job: tuple[int, int, int, int]) -> tuple[bytes, Report]:
    seed, file_index, segment, size = job
    if seed not in _groups:
        _groups[seed] = make_groups(seed)
    start = seeded(seed, "start", file_index).getrandbits(32) % 86_400_000
    rng = seeded(seed, "file", file_index, segment)
    return make_lines(rng, *_groups[seed], start + segment * SEGMENT_SPAN_MS, size)


_groups: dict[int, tuple] = {}


def write_dataset(folder: Path, seed: int, scale: float) -> bytes:
    """Write the dataset files and return the expected report."""
    folder.mkdir(parents=True)
    sizes = file_sizes(seed, scale)
    numbers = list(range(len(sizes)))
    shuffle(seeded(seed, "names"), numbers)

    def jobs() -> Iterator[tuple[int, int, int, int]]:
        for index, size in enumerate(sizes):
            for segment in range((size + SEGMENT - 1) // SEGMENT):
                yield seed, index, segment, min(SEGMENT, size - segment * SEGMENT)

    total = Report()
    total.files = len(sizes)
    paths = [folder / f"access-{number:03d}.log" for number in numbers]
    for path in paths:
        path.touch()
    all_jobs = list(jobs())
    workers = len(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else os.cpu_count()
    with multiprocessing.Pool(workers) as pool:
        for (_, index, _, _), (data, report) in zip(all_jobs, pool.imap(make_segment, all_jobs), strict=True):
            with paths[index].open("ab") as f:
                f.write(data)
            total.merge(report)
    return total.render()


def generator_version() -> str:
    digest = hashlib.sha256()
    for path in sorted(HERE.glob("*.py")):
        digest.update(path.name.encode() + b"\0" + path.read_bytes())
    return digest.hexdigest()


def main() -> int:
    with (CHALLENGE / "challenge.toml").open("rb") as f:
        workload = tomllib.load(f)["workload"]
    parser = argparse.ArgumentParser(description="Generate the 01-log-stats inputs")
    parser.add_argument("--out", type=Path, default=CHALLENGE / "generated")
    parser.add_argument("--seed", type=int, default=workload["seed"])
    parser.add_argument("--scale", type=float, default=workload["dataset_scale"], help="1 is 1 GiB")
    parser.add_argument("--if-missing", action="store_true", help="do nothing if the output is up to date")
    args = parser.parse_args()

    stamp = json.dumps({"seed": args.seed, "scale": args.scale, "generator": generator_version()})
    stamp_path = args.out / STAMP
    if args.if_missing and stamp_path.is_file() and stamp_path.read_text() == stamp:
        return 0

    print(f"[generate] writing the 01-log-stats inputs to {args.out} (about {args.scale:g} GiB)...", flush=True)
    if args.out.exists():
        if any(args.out.iterdir()) and not (args.out / "dataset").is_dir():
            raise SystemExit(f"{args.out} does not look like generated output; not replacing it")
        # The stamp goes first and dataset/ last, so an interrupted run is never taken for a
        # complete one and the next run still recognizes the folder.
        stamp_path.unlink(missing_ok=True)
        shutil.rmtree(args.out / "edge", ignore_errors=True)
        (args.out / "expected.txt").unlink(missing_ok=True)
        shutil.rmtree(args.out / "dataset")
    expected = write_dataset(args.out / "dataset", args.seed, args.scale)
    (args.out / "expected.txt").write_bytes(expected)
    edge_cases.write(args.out / "edge", args.seed)
    print(f'dataset_sha256 = "{dataset_sha256(args.out / "dataset")}"')
    print(f'report_sha256 = "{hashlib.sha256(expected).hexdigest()}"')
    # Written last, so an interrupted run is redone.
    stamp_path.write_text(stamp)
    return 0


if __name__ == "__main__":
    sys.exit(main())
