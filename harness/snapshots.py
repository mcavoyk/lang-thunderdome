"""Result snapshots: load, merge, compare, render and write them.

`bench` writes a complete candidate to `results/.pending/`; only `accept`
changes the tracked files in `results/`.
"""

from __future__ import annotations

import copy
import json
import os
from pathlib import Path
from typing import Any

from workloads import get_workload
from workloads.metrics import Metric

PENDING_DIR = ".pending"
METADATA_KEYS = ("measured_at_utc", "toolchain_version", "git_commit", "git_dirty")
# Keys that only exist in pending candidates.
PENDING_ONLY_KEYS = ("pending", "drift")


def snapshot_name(challenge_id: str, target: str) -> str:
    return f"{challenge_id}-{target}"


def normalize(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Fill in per-contender metadata missing from older snapshots."""
    for record in snapshot["contenders"]:
        record.setdefault("measured_at_utc", snapshot["timestamp_utc"])
        for key in METADATA_KEYS:
            record.setdefault(key, None)
    return add_run_counts(snapshot)


def add_run_counts(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Note in each row how many runs it is the median of, as a merge can combine different counts."""
    for record in snapshot["contenders"]:
        record.setdefault("run_count", snapshot["runs"])
    return snapshot


def _run_counts(snapshot: dict[str, Any]) -> str:
    text = f"median of `{snapshot['runs']}`"
    others: dict[int, list[str]] = {}
    for record in snapshot["contenders"]:
        count = record.get("run_count", snapshot["runs"])
        if count != snapshot["runs"] and not record.get("failed"):
            others.setdefault(count, []).append(record["name"])
    return "; ".join([text, *(f"of `{count}` for {', '.join(names)}" for count, names in others.items())])


def load(path: Path) -> dict[str, Any] | None:
    if not path.is_file():
        return None
    try:
        return normalize(json.loads(path.read_text(encoding="utf-8")))
    except (ValueError, KeyError, TypeError) as exc:
        raise SystemExit(
            f"Cannot read snapshot {path}: {exc!r}. Do a full run (no --only) to replace a pending candidate."
        ) from exc


def render_markdown(snapshot: dict[str, Any]) -> str:
    ch = snapshot["challenge"]
    workload_mod = get_workload(ch["workload"])
    headers, aligns, rows = workload_mod.render_markdown_columns(snapshot)
    for row, record in zip(rows, snapshot["contenders"]):
        if reason := record.get("failed"):
            row[0] += " — failed: " + " ".join(reason.split()).replace("|", "\\|")

    dates = [c.get("measured_at_utc") or snapshot["timestamp_utc"] for c in snapshot["contenders"]]
    mixed = len(set(dates)) > 1
    if mixed:
        headers.append("Measured (UTC)")
        aligns.append("---:")
        for row, date in zip(rows, dates):
            row.append(date[:16].replace("T", " "))

    lines = [
        f"# {ch['id']}: {ch['name']}",
        "",
        f"- **Target:** `{snapshot['target']}` (host: `{snapshot['host']['target']}`, {snapshot['host']['cpus']} CPUs)",
        f"- **Timestamp (UTC):** `{snapshot['timestamp_utc']}`"
        + (" *(latest run; rows were measured at different times, see the last column)*" if mixed else ""),
        f"- **Runtime runs:** {_run_counts(snapshot)}"
        + (" *(cross-compile mode: runtime skipped)*" if snapshot.get("cross_compiled") else ""),
        "",
        "| " + " | ".join(headers) + " |",
        "| " + " | ".join(aligns) + " |",
    ]
    for row in rows:
        lines.append("| " + " | ".join(row) + " |")

    lines.append("")
    lines.append("*`*` `Safe: no*` marks unsafe reference ceilings (e.g. C++20) excluded from the memory-safety rubric.*")
    for note in ch.get("footnotes", []):
        lines.append("")
        lines.append(note)
    return "\n".join(lines) + "\n"


def write(directory: Path, name: str, snapshot: dict[str, Any]) -> tuple[Path, Path]:
    """Write `<name>.json` and `<name>.md`, each through a temp file and rename.

    Both temp files are complete before either target is replaced.
    """
    texts = {
        directory / f"{name}.json": json.dumps(snapshot, indent=2) + "\n",
        directory / f"{name}.md": render_markdown(snapshot),
    }
    directory.mkdir(parents=True, exist_ok=True)
    temps = {path: path.with_name(f".{path.name}.{os.getpid()}.tmp") for path in texts}
    try:
        for path, text in texts.items():
            temps[path].write_text(text, encoding="utf-8")
        for path, temp in temps.items():
            os.replace(temp, path)
    finally:
        for temp in temps.values():
            temp.unlink(missing_ok=True)
    json_path, md_path = texts
    return json_path, md_path


# --- Merging ---


def _flatten(value: Any, prefix: str) -> dict[str, Any]:
    """Flatten settings to dotted keys, ignoring display-only `label`s."""
    if isinstance(value, dict):
        items = [(f"{prefix}.{k}", v) for k, v in value.items() if k != "label"]
    elif isinstance(value, list) and all(isinstance(v, dict) and "id" in v for v in value):
        items = [(f"{prefix}[{v['id']}]", v) for v in value]
    else:
        return {prefix: value}
    flat: dict[str, Any] = {}
    for key, item in items:
        flat.update(_flatten(item, key))
    return flat


def _comparable_settings(snapshot: dict[str, Any]) -> dict[str, Any]:
    """Not the run count: medians of 3 and of 5 runs are comparable, and each row records its own."""
    workload = {k: v for k, v in snapshot.get("workload", {}).items() if k != "runs"}
    host = snapshot["host"]
    return {
        "target": snapshot["target"],
        "CPU count": host.get("cpus"),
        "host system": host.get("system"),
        "host machine": host.get("machine"),
        "workload driver": snapshot["challenge"].get("workload"),
        **_flatten(workload, "workload"),
    }


def differences(base: dict[str, Any], new: dict[str, Any]) -> list[str]:
    """Settings that make results from `new` not comparable with `base`."""
    old_s, new_s = _comparable_settings(base), _comparable_settings(new)
    return [
        f"{key}: {old_s.get(key, '(unset)')} -> {new_s.get(key, '(unset)')}"
        for key in dict.fromkeys([*old_s, *new_s])
        if old_s.get(key) != new_s.get(key)
    ]


def merge_base(
    results_dir: Path,
    name: str,
    run_info: dict[str, Any],
    supported_ids: list[str],
    selected_ids: list[str],
) -> dict[str, Any]:
    """Pick and validate the snapshot a partial run merges into.

    Returns the pending candidate if there is one, else the published snapshot,
    with `pending.published_timestamp_utc` set. Exits if merging is not safe.
    """
    published = load(results_dir / f"{name}.json")
    published_at = published["timestamp_utc"] if published else None
    base = load(results_dir / PENDING_DIR / f"{name}.json")
    source = "pending candidate"
    full_run = "Do a full run (without --only); it replaces any pending candidate."
    if base is None:
        base, source = published, "published snapshot"
        if base is None:
            raise SystemExit(f"No pending or published snapshot for {name} to merge into. {full_run}")
        base["pending"] = {"published_timestamp_utc": published_at}
    elif base.get("pending", {}).get("published_timestamp_utc") != published_at:
        raise SystemExit(f"The published snapshot changed since the pending candidate for {name} was made. {full_run}")

    diffs = differences(base, run_info)
    if diffs:
        listing = "\n".join(f"  {d}" for d in diffs)
        raise SystemExit(f"Cannot merge: this run is not comparable with the {source}.\n{listing}\n{full_run}")

    have = {c["id"] for c in base["contenders"]} | set(selected_ids)
    missing = [cid for cid in supported_ids if cid not in have]
    if missing:
        raise SystemExit(
            f"Cannot merge: the {source} has no row for {', '.join(missing)}, so the result would be incomplete. {full_run}"
        )
    return base


def merge(
    base: dict[str, Any],
    fresh: dict[str, Any],
    supported_ids: list[str],
    reference_id: str | None = None,
) -> dict[str, Any]:
    """Overlay the rows of a partial run on `base`, in manifest order.

    `reference_id` names a row in `fresh` that was measured only to check drift:
    it is recorded under `drift` and the base row is kept.
    """
    base_rows = {c["id"]: c for c in add_run_counts(base)["contenders"]}
    new_rows = {c["id"]: c for c in add_run_counts(fresh)["contenders"]}
    drift = list(base.get("drift", []))
    if reference_id in new_rows:
        measured = new_rows.pop(reference_id)
        drift.append({"with": list(new_rows), "base": base_rows[reference_id], "measured": measured})

    rows = {**base_rows, **new_rows}
    merged = {**fresh, "contenders": [copy.deepcopy(rows[cid]) for cid in supported_ids]}
    merged["pending"] = base["pending"]
    if drift:
        merged["drift"] = drift
    return merged


def accept(results_dir: Path, name: str) -> tuple[Path, Path]:
    """Promote the pending candidate to `results_dir` and remove it."""
    pending_json = results_dir / PENDING_DIR / f"{name}.json"
    candidate = load(pending_json)
    if candidate is None:
        raise SystemExit(f"No pending candidate at {pending_json}. Run `bench` first.")
    published = load(results_dir / f"{name}.json")
    published_at = published["timestamp_utc"] if published else None
    if candidate.get("pending", {}).get("published_timestamp_utc") != published_at:
        raise SystemExit(
            f"The published snapshot changed since this candidate was made, so accepting it could lose "
            f"newer results. Do a full run to replace {pending_json}."
        )
    for key in PENDING_ONLY_KEYS:
        candidate.pop(key, None)
    paths = write(results_dir, name, candidate)
    pending_json.unlink()
    pending_json.with_suffix(".md").unlink(missing_ok=True)
    return paths


# --- Comparison ---


def _format(value: float | None, unit: str) -> str:
    if value is None:
        return "—"
    if unit == "bytes":
        return f"{value / 1_048_576:.2f} MB"
    if unit in ("s", "MB"):
        return f"{value:.2f} {unit}"
    if unit == "x":
        return f"{value:.2f}x"
    if unit == "µs" and value < 100:
        return f"{value:.2f} µs"
    return f"{value:,.0f} {unit}"


def verdict(old: Metric, new: Metric) -> str:
    if old.value is None or new.value is None:
        return "not measured on both sides"
    if new.kind == "count":
        return "same" if new.value == old.value else "changed (not judged)"
    better = "better" if (new.value > old.value) == old.higher_is_better else "worse"
    if new.kind == "exact":
        return "same" if new.value == old.value else f"changed ({better})"
    if new.kind == "single":
        return "single sample (not judged)"
    if not old.samples or not new.samples:
        return "no samples (not judged)"
    if max(old.samples) < min(new.samples) or max(new.samples) < min(old.samples):
        return f"changed ({better})"
    return "within noise"


def _drifted_ids(candidate: dict[str, Any], workload: dict[str, Any], module: Any) -> set[str]:
    """Contenders whose latest partial run saw the reference contender move too."""
    drifted: set[str] = set()
    for entry in candidate.get("drift", []):
        old = {m.label: m for m in module.extract_metrics(entry["base"], workload)}
        moved = any(
            m.kind == "sampled" and m.label in old and verdict(old[m.label], m).startswith("changed")
            for m in module.extract_metrics(entry["measured"], workload)
        )
        (drifted.update if moved else drifted.difference_update)(entry["with"])
    return drifted


def _metric_table(
    old: dict[str, Any] | None,
    new: dict[str, Any],
    workload: dict[str, Any],
    module: Any,
    drifted: bool = False,
) -> list[str]:
    new_metrics = module.extract_metrics(new, workload)
    old_metrics = {m.label: m for m in module.extract_metrics(old, workload)} if old else {}
    lines = []
    for metric in new_metrics:
        before = old_metrics.get(metric.label) or Metric(metric.label, None, metric.unit, metric.kind)
        if before.value is None and metric.value is None:
            continue
        old_s, new_s = _format(before.value, metric.unit), _format(metric.value, metric.unit)
        if old_s == new_s and before.value != metric.value and metric.unit == "bytes":
            old_s, new_s = f"{before.value:,} B", f"{metric.value:,} B"
        change = "—"
        if before.value and metric.value is not None:
            change = f"{(metric.value - before.value) / before.value * 100:+.1f}%"
        result = verdict(before, metric)
        if drifted and metric.kind == "sampled" and result.startswith("changed"):
            result = "unclear (reference moved too, re-run)"
        lines.append(f"  {metric.label:<22} {old_s:>15} {new_s:>15} {change:>9}  {result}")
    return lines


def compare(published: dict[str, Any] | None, candidate: dict[str, Any]) -> str:
    """Plain-text report of the pending candidate against the published snapshot."""
    module = get_workload(candidate["challenge"]["workload"])
    workload = candidate.get("workload", {})
    header = f"  {'metric':<22} {'old':>15} {'new':>15} {'change':>9}  verdict"
    lines = [f"=== PUBLISHED vs PENDING: {candidate['challenge']['id']} ({candidate['target']}) ==="]
    if published is None:
        lines.append("No published snapshot; every row is new.")
    elif diffs := differences(published, candidate):
        lines.append("WARNING: the two are not directly comparable:")
        lines.extend(f"  {d}" for d in diffs)

    old_rows = {c["id"]: c for c in (published or {}).get("contenders", [])}
    drifted = _drifted_ids(candidate, workload, module)
    unchanged = []
    for record in candidate["contenders"]:
        old = old_rows.pop(record["id"], None)
        if old == record:
            unchanged.append(record["id"])
            continue
        lines += ["", f"{record['name']} ({record['id']})" + ("" if old else " [new row]")]
        if record.get("failed"):
            lines.append(f"  failed: {record['failed']}")
        lines.append(header)
        lines += _metric_table(old, record, workload, module, record["id"] in drifted)
    if unchanged:
        lines += ["", f"Carried over unchanged (not compared): {', '.join(unchanged)}"]
    if old_rows:
        lines += ["", f"Only in published (would be removed): {', '.join(old_rows)}"]

    for entry in candidate.get("drift", []):
        measured = entry["measured"]
        lines += [
            "",
            f"Drift check: {measured['name']} ({measured['id']}), measured {measured['measured_at_utc']} "
            f"with {', '.join(entry['with'])}. Not published; the row it is compared with is kept.",
            header,
        ]
        lines += _metric_table(entry["base"], measured, workload, module)
    return "\n".join(lines) + "\n"
