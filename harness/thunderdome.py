#!/usr/bin/env python3
"""Generic multi-challenge, multi-target benchmark harness for lang-thunderdome."""

from __future__ import annotations

import argparse
import datetime as dt
import json
import os
import platform
import subprocess
import sys
import time
import tomllib
from pathlib import Path
from typing import Any

ROOT = Path(__file__).resolve().parent.parent
CHALLENGES_DIR = ROOT / "challenges"
RESULTS_DIR = ROOT / "results"

sys.path.insert(0, str(ROOT / "harness"))
import snapshots  # noqa: E402
from code_lines import code_lines  # noqa: E402
from workloads import get_workload  # noqa: E402


def detect_host_target() -> str:
    sys_name = platform.system().lower()
    machine = platform.machine().lower()
    arch_map = {
        "x86_64": "x64",
        "amd64": "x64",
        "aarch64": "arm64",
        "arm64": "arm64",
    }
    arch = arch_map.get(machine, machine)
    return f"{sys_name}-{arch}"


def build_env() -> dict[str, str]:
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


def run_shell(cmd: str, cwd: Path, env: dict[str, str], capture: bool = False) -> subprocess.CompletedProcess[str]:
    res = subprocess.run(
        ["bash", "-c", cmd],
        cwd=str(cwd),
        env=env,
        capture_output=capture,
        text=True,
    )
    if res.returncode != 0:
        detail = ""
        if capture:
            detail = f"\nstdout:\n{res.stdout}\nstderr:\n{res.stderr}"
        raise RuntimeError(f"Command failed (exit {res.returncode}) in {cwd}: {cmd}{detail}")
    return res


def load_challenge(challenge_id: str) -> tuple[Path, dict[str, Any]]:
    cdir = CHALLENGES_DIR / challenge_id
    manifest = cdir / "challenge.toml"
    if not manifest.is_file():
        available = [p.name for p in sorted(CHALLENGES_DIR.iterdir()) if (p / "challenge.toml").is_file()]
        raise SystemExit(
            f"Challenge '{challenge_id}' not found at {manifest}. Available: {', '.join(available)}"
        )
    with manifest.open("rb") as f:
        cfg = tomllib.load(f)
    return cdir, cfg


def resolve_release_cfg(contender: dict[str, Any], target: str) -> dict[str, Any]:
    base = dict(contender.get("release", {}))
    overrides = base.pop("target_overrides", {})
    if target in overrides:
        base.update(overrides[target])
    return base


def filter_contenders(
    cfg: dict[str, Any],
    only: str | None,
    target: str | None = None,
) -> list[dict[str, Any]]:
    selected = cfg.get("contenders", [])
    if only:
        wanted = {x.strip() for x in only.split(",") if x.strip()}
        known = {c["id"] for c in selected}
        unknown = wanted - known
        if unknown:
            raise SystemExit(f"Unknown contender(s): {', '.join(sorted(unknown))}. Known: {', '.join(sorted(known))}")
        selected = [c for c in selected if c["id"] in wanted]
    if target:
        filtered = []
        for c in selected:
            supported = c.get("targets", [cfg["challenge"].get("default_target", detect_host_target())])
            if target in supported:
                filtered.append(c)
            else:
                print(f"[skip] {c['name']} ({c['id']}) does not declare support for target '{target}'")
        selected = filtered
    return selected


def without_failed(contenders: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Drop the contenders the manifest marks as `failed`, which are never built or run."""
    for c in contenders:
        if c.get("failed"):
            print(f"[skip] {c['name']} ({c['id']}) is marked as failed: {c['failed']}")
    return [c for c in contenders if not c.get("failed")]


def failed_record(contender: dict[str, Any]) -> dict[str, Any]:
    """The result row of a contender that could not be made to work: a reason, no measurements."""
    return {
        "id": contender["id"],
        "name": contender["name"],
        "language": contender["language"],
        "safe": bool(contender.get("safe", True)),
        "failed": contender["failed"],
        "clean_build_s": None,
        "artifacts": {},
        "dev": None,
        "runtime": None,
        "notes": contender.get("notes") or {},
    }


def time_incremental_edit(
    work_dir: Path,
    edit_file: Path,
    marker: str,
    replacement: str,
    cmd: str,
    env: dict[str, str],
) -> int:
    original = edit_file.read_bytes()
    text = original.decode("utf-8")
    if marker not in text:
        raise RuntimeError(f"Edit marker '{marker}' not found in {edit_file}")
    # A new number each time, so build caches keyed on content cannot replay an earlier edit.
    replacement = replacement.replace("{nonce}", str(time.time_ns() % 1_000_000_000))
    modified = text.replace(marker, replacement, 1).encode("utf-8")
    try:
        edit_file.write_bytes(modified)
        t0 = time.monotonic_ns()
        run_shell(cmd, work_dir, env, capture=True)
        t1 = time.monotonic_ns()
    finally:
        edit_file.write_bytes(original)
    return (t1 - t0) // 1_000_000


def cmd_list(_args: argparse.Namespace) -> int:
    if not CHALLENGES_DIR.is_dir():
        print("No challenges directory found.")
        return 0
    for cdir in sorted(CHALLENGES_DIR.iterdir()):
        manifest = cdir / "challenge.toml"
        if not manifest.is_file():
            continue
        with manifest.open("rb") as f:
            cfg = tomllib.load(f)
        ch = cfg["challenge"]
        contenders = ", ".join(c["id"] for c in cfg.get("contenders", []))
        targets = ", ".join(ch.get("supported_targets", []))
        print(f"{ch['id']:<20} {ch['name']}  [targets: {targets}]  [contenders: {contenders}]")
    return 0


def maybe_prepare_challenge(cdir: Path, cfg: dict[str, Any], env: dict[str, str]) -> None:
    prep = cfg.get("challenge", {}).get("prepare_cmd")
    if prep:
        run_shell(prep, cdir, env)


def apply_cpu_limit(cpus: int | None) -> int:
    available = sorted(os.sched_getaffinity(0)) if hasattr(os, "sched_getaffinity") else list(range(os.cpu_count() or 1))
    if cpus is not None:
        if cpus < 1 or cpus > len(available):
            raise SystemExit(f"--cpus must be between 1 and {len(available)} (got {cpus})")
        if hasattr(os, "sched_setaffinity"):
            os.sched_setaffinity(0, set(available[:cpus]))
            return cpus
    return len(available)


def cmd_build(args: argparse.Namespace) -> int:
    apply_cpu_limit(args.cpus)
    cdir, cfg = load_challenge(args.challenge)
    target = args.target or detect_host_target()
    contenders = without_failed(filter_contenders(cfg, args.only, target))
    env = build_env()
    maybe_prepare_challenge(cdir, cfg, env)

    for c in contenders:
        rel = resolve_release_cfg(c, target)
        work_dir = cdir / c["dir"]
        if args.clean and rel.get("clean_cmd"):
            run_shell(rel["clean_cmd"], work_dir, env)
        print(f"[build] {c['name']} ({c['id']}, target={target})...")
        t0 = time.perf_counter()
        run_shell(rel["build_cmd"], work_dir, env)
        elapsed = time.perf_counter() - t0
        sizes = []
        for art_name, art_rel in rel.get("artifacts", {}).items():
            art_path = work_dir / art_rel
            mb = art_path.stat().st_size / 1_048_576
            sizes.append(f"{art_name}={mb:.2f} MB")
        print(f"        done in {elapsed:.2f} s ({', '.join(sizes)})")
    return 0


def cmd_test(args: argparse.Namespace) -> int:
    apply_cpu_limit(args.cpus)
    cdir, cfg = load_challenge(args.challenge)
    contenders = without_failed(filter_contenders(cfg, args.only))
    env = build_env()
    maybe_prepare_challenge(cdir, cfg, env)
    # Optional: a workload can also test each contender's release binary.
    test_contender = getattr(get_workload(cfg["challenge"]["workload"]), "test_contender", None)

    ran = 0
    for c in contenders:
        test_cmd = c.get("test_cmd")
        if not test_cmd and not test_contender:
            continue
        work_dir = cdir / c["dir"]
        if test_cmd:
            print(f"[test] {c['name']} ({c['id']}): {test_cmd}", flush=True)
            run_shell(test_cmd, work_dir, env)
        if test_contender:
            rel = resolve_release_cfg(c, detect_host_target())
            run_shell(rel["build_cmd"], work_dir, env)
            test_contender(cfg, cdir, c, {name: work_dir / path for name, path in rel["artifacts"].items()})
        ran += 1
    if ran == 0:
        print("No contenders with unit tests matched.")
    return 0


def git_state() -> tuple[str | None, bool | None]:
    """Current commit, and whether anything outside results/ differs from it."""
    def git(*cmd: str) -> str:
        return subprocess.run(["git", *cmd], cwd=ROOT, capture_output=True, text=True, check=True).stdout.strip()

    try:
        commit = git("rev-parse", "HEAD")
        dirty = bool(git("status", "--porcelain", "--", ".", ":(exclude)results"))
    except (OSError, subprocess.CalledProcessError):
        return None, None
    return commit, dirty


def toolchain_version(contender: dict[str, Any], work_dir: Path, env: dict[str, str]) -> str | None:
    cmd = contender.get("version_cmd")
    if not cmd:
        return None
    try:
        lines = run_shell(cmd, work_dir, env, capture=True).stdout.strip().splitlines()
    except (OSError, RuntimeError) as exc:
        print(f"[warn] version_cmd failed for {contender['id']}: {exc}")
        return None
    return lines[0] if lines else None


def measure(
    args: argparse.Namespace,
    cdir: Path,
    cfg: dict[str, Any],
    contenders: list[dict[str, Any]],
    target: str,
    cross_compiled: bool,
    runs: int,
    env: dict[str, str],
) -> list[dict[str, Any]]:
    """Build and benchmark `contenders`, returning one result record each."""
    ch = cfg["challenge"]
    host_target = detect_host_target()

    print(f"=== 1. RELEASE BUILD & BINARY SIZES (target={target}) ===")
    contender_records: dict[str, dict[str, Any]] = {}
    contender_artifacts: dict[str, dict[str, Path]] = {}

    for c in contenders:
        cid = c["id"]
        rel = resolve_release_cfg(c, target)
        work_dir = cdir / c["dir"]
        clean_build_s: float | None = None

        if not args.no_clean:
            if rel.get("clean_cmd"):
                run_shell(rel["clean_cmd"], work_dir, env, capture=True)
            t0 = time.perf_counter()
            run_shell(rel["build_cmd"], work_dir, env, capture=True)
            clean_build_s = round(time.perf_counter() - t0, 2)
        else:
            missing = [
                work_dir / p for p in rel.get("artifacts", {}).values() if not (work_dir / p).is_file()
            ]
            if missing:
                run_shell(rel["build_cmd"], work_dir, env, capture=True)

        artifacts_info: dict[str, dict[str, Any]] = {}
        artifacts_paths: dict[str, Path] = {}
        for art_name, art_rel in rel.get("artifacts", {}).items():
            art_path = work_dir / art_rel
            size_bytes = art_path.stat().st_size
            artifacts_info[art_name] = {
                "path": str(art_path.relative_to(ROOT)),
                "bytes": size_bytes,
                "mb": round(size_bytes / 1_048_576, 2),
            }
            artifacts_paths[art_name] = art_path

        contender_artifacts[cid] = artifacts_paths
        contender_records[cid] = {
            "id": cid,
            "name": c["name"],
            "language": c["language"],
            "safe": bool(c.get("safe", True)),
            "clean_build_s": clean_build_s,
            "artifacts": artifacts_info,
            "dev": None,
            "runtime": None,
            "notes": c.get("notes") or {},
        }
        if sources := c.get("sources"):
            contender_records[cid]["code_lines"] = code_lines(cdir, sources)

        size_str = ", ".join(f"{k}={v['mb']:.2f} MB" for k, v in artifacts_info.items())
        clean_str = f"{clean_build_s:.2f} s" if clean_build_s is not None else "cached"
        print(f"  {c['name']:<16} clean={clean_str:<10} {size_str}")

    if not args.skip_dev and not cross_compiled:
        print("\n=== 2. DEV INCREMENTAL BUILD TIME (1-line edit, ms) ===")
        for c in contenders:
            dev = c.get("dev")
            if not dev:
                continue
            cid = c["id"]
            work_dir = cdir / c["dir"]
            edit_file = work_dir / dev["edit_file"]

            if dev.get("warmup_cmd"):
                run_shell(dev["warmup_cmd"], work_dir, env, capture=True)

            check_ms: int | None = None
            if dev.get("check_cmd"):
                check_ms = time_incremental_edit(
                    work_dir,
                    edit_file,
                    dev["edit_marker"],
                    dev["edit_replacement"],
                    dev["check_cmd"],
                    env,
                )

            inc_ms = time_incremental_edit(
                work_dir,
                edit_file,
                dev["edit_marker"],
                dev["edit_replacement"],
                dev["build_cmd"],
                env,
            )

            contender_records[cid]["dev"] = {
                "incremental_ms": inc_ms,
                "check_ms": check_ms,
            }
            extra = f" (check: {check_ms:,} ms)" if check_ms is not None else ""
            print(f"  {c['name']:<16} {inc_ms:>6,} ms{extra}")

    if not args.skip_runtime and not cross_compiled:
        # Ensure control contender artifacts are available even when --only excludes it.
        control_id = cfg.get("workload", {}).get("control_contender")
        if control_id and control_id not in contender_artifacts:
            control_cfg = next((x for x in cfg["contenders"] if x["id"] == control_id), None)
            if control_cfg:
                rel = resolve_release_cfg(control_cfg, target)
                work_dir = cdir / control_cfg["dir"]
                paths = {k: work_dir / v for k, v in rel.get("artifacts", {}).items()}
                if any(not p.is_file() for p in paths.values()):
                    run_shell(rel["build_cmd"], work_dir, env, capture=True)
                contender_artifacts[control_id] = paths

        workload_mod = get_workload(ch["workload"])
        runtime_map = workload_mod.run_workload(cfg, contender_artifacts, contenders, runs_override=runs)
        for cid, rdata in runtime_map.items():
            if cid in contender_records:
                contender_records[cid]["runtime"] = rdata
    elif cross_compiled:
        print(f"\n[info] Target '{target}' differs from host '{host_target}'; skipping native runtime benchmarks.")

    return [contender_records[c["id"]] for c in contenders]


def _display(path: Path) -> str:
    try:
        return str(path.relative_to(ROOT))
    except ValueError:
        return str(path)


def cmd_bench(args: argparse.Namespace) -> int:
    cdir, cfg = load_challenge(args.challenge)
    ch = cfg["challenge"]
    host_target = detect_host_target()
    target = args.target or host_target
    cross_compiled = target != host_target and target != "wasm32"

    out_dir: Path | None = None
    if args.out_dir:
        out_dir = Path(args.out_dir)
        if not out_dir.is_absolute():
            out_dir = ROOT / out_dir
        if out_dir.resolve() in (RESULTS_DIR.resolve(), (RESULTS_DIR / snapshots.PENDING_DIR).resolve()):
            raise SystemExit("--out-dir is for experiments and cannot be results/ or results/.pending/.")
    else:
        unpublishable = [
            flag
            for flag, used in (
                ("--runs", args.runs is not None),
                ("--no-clean", args.no_clean),
                ("--skip-dev", args.skip_dev),
                ("--skip-runtime", args.skip_runtime),
            )
            if used
        ]
        if unpublishable:
            raise SystemExit(f"{', '.join(unpublishable)}: results would not be publishable; also pass --out-dir <dir>.")

    active_cpus = apply_cpu_limit(args.cpus if args.cpus is not None else ch.get("cpus"))
    runs = args.runs if args.runs is not None else int(cfg.get("workload", {}).get("runs", 3))
    selected = filter_contenders(cfg, args.only, target)
    if not selected:
        raise SystemExit(f"No contenders matched for challenge '{ch['id']}' on target '{target}'.")

    name = snapshots.snapshot_name(ch["id"], target)
    run_info = {
        "schema_version": 1,
        "timestamp_utc": None,
        "challenge": ch,
        "workload": cfg.get("workload", {}),
        "target": target,
        "cross_compiled": cross_compiled,
        "runs": runs,
        "host": {
            "target": host_target,
            "system": platform.system(),
            "machine": platform.machine(),
            "cpus": active_cpus,
        },
    }

    # Read snapshots and settle what to merge into before spending time on benchmarks.
    published = snapshots.load(RESULTS_DIR / f"{name}.json") if out_dir is None else None
    base: dict[str, Any] | None = None
    reference_id: str | None = None
    supported_ids: list[str] = []
    contenders = selected
    if args.only and out_dir is None:
        supported = filter_contenders(cfg, None, target)
        supported_ids = [c["id"] for c in supported]
        selected_ids = [c["id"] for c in selected]
        base = snapshots.merge_base(RESULTS_DIR, name, run_info, supported_ids, selected_ids)
        reference = ch.get("reference_contender")
        if reference and reference not in selected_ids:
            if any(c["id"] == reference and c.get("failed") for c in supported):
                print(f"[drift] reference contender '{reference}' is marked as failed; no drift check")
            elif reference in supported_ids:
                reference_id = reference
                contenders = [c for c in supported if c["id"] in [*selected_ids, reference]]
                print(f"[drift] also measuring reference contender '{reference}'")
            else:
                print(f"[drift] reference contender '{reference}' does not support {target}; no drift check")

    env = build_env()
    maybe_prepare_challenge(cdir, cfg, env)
    # Optional: a workload can check its inputs before anything is measured.
    if check_inputs := getattr(get_workload(ch["workload"]), "check_inputs", None):
        check_inputs(cfg, cdir)
    commit, dirty = git_state()
    versions = {c["id"]: toolchain_version(c, cdir / c["dir"], env) for c in contenders}

    working = without_failed(contenders)
    measured = measure(args, cdir, cfg, working, target, cross_compiled, runs, env) if working else []
    by_id = {record["id"]: record for record in measured}
    records = [by_id.get(c["id"]) or failed_record(c) for c in contenders]

    timestamp = dt.datetime.now(dt.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    for record in records:
        record.update(
            measured_at_utc=timestamp,
            toolchain_version=versions[record["id"]],
            git_commit=commit,
            git_dirty=dirty,
        )
    snapshot = {**run_info, "timestamp_utc": timestamp, "contenders": records}

    if out_dir is None:
        if base is not None:
            snapshot = snapshots.merge(base, snapshot, supported_ids, reference_id)
        else:
            snapshot["pending"] = {"published_timestamp_utc": published["timestamp_utc"] if published else None}

    json_path, md_path = snapshots.write(out_dir or RESULTS_DIR / snapshots.PENDING_DIR, name, snapshot)

    print(f"\n=== SUMMARY ({_display(md_path)}) ===")
    print(snapshots.render_markdown(snapshot))
    print(f"Saved JSON snapshot: {_display(json_path)}")
    if out_dir is None:
        print()
        print(snapshots.compare(published, snapshot))
        flag = f" -- --target {target}" if args.target else ""
        print(f"results/ is unchanged. To publish: mise run accept {ch['id']}{flag}")
    return 0


def cmd_compare(args: argparse.Namespace) -> int:
    _, cfg = load_challenge(args.challenge)
    name = snapshots.snapshot_name(cfg["challenge"]["id"], args.target or detect_host_target())
    candidate = snapshots.load(RESULTS_DIR / snapshots.PENDING_DIR / f"{name}.json")
    if candidate is None:
        raise SystemExit(f"No pending candidate for {name}. Run `bench` first.")
    print(snapshots.compare(snapshots.load(RESULTS_DIR / f"{name}.json"), candidate))
    return 0


def cmd_accept(args: argparse.Namespace) -> int:
    _, cfg = load_challenge(args.challenge)
    name = snapshots.snapshot_name(cfg["challenge"]["id"], args.target or detect_host_target())
    json_path, md_path = snapshots.accept(RESULTS_DIR, name)
    print(f"Published {_display(json_path)} and {_display(md_path)} (not committed).")
    return 0


def cmd_render(args: argparse.Namespace) -> int:
    json_path = Path(args.json_path)
    snapshot = json.loads(json_path.read_text(encoding="utf-8"))
    print(snapshots.render_markdown(snapshots.normalize(snapshot)))
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(
        prog="thunderdome",
        description="lang-thunderdome generic multi-challenge benchmark harness",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    p_list = sub.add_parser("list", help="List available challenges")
    p_list.set_defaults(func=cmd_list)

    p_build = sub.add_parser("build", help="Build release artifacts for a challenge")
    p_build.add_argument("challenge", nargs="?", default="01-log-stats")
    p_build.add_argument("--target", help="Target architecture (e.g. linux-x64, linux-arm64, wasm32)")
    p_build.add_argument("--only", help="Comma-separated contender IDs to build")
    p_build.add_argument("--clean", action="store_true", help="Clean release outputs before building")
    p_build.add_argument("--cpus", type=int, help="Pin process + children to N CPU cores via sched_setaffinity")
    p_build.set_defaults(func=cmd_build)

    p_test = sub.add_parser("test", help="Run unit tests for a challenge")
    p_test.add_argument("challenge", nargs="?", default="01-log-stats")
    p_test.add_argument("--only", help="Comma-separated contender IDs to test")
    p_test.add_argument("--cpus", type=int, help="Pin process + children to N CPU cores via sched_setaffinity")
    p_test.set_defaults(func=cmd_test)

    p_bench = sub.add_parser("bench", help="Run full benchmark suite for a challenge")
    p_bench.add_argument("challenge", nargs="?", default="01-log-stats")
    p_bench.add_argument("--target", help="Target architecture (default: host)")
    p_bench.add_argument("--only", help="Comma-separated contender IDs to benchmark")
    p_bench.add_argument("--runs", type=int, help="Override median run count (default from challenge.toml)")
    p_bench.add_argument("--cpus", type=int, help="Pin to N CPU cores (default: [challenge] cpus, else all)")
    p_bench.add_argument("--no-clean", action="store_true", help="Skip clean release rebuild timing")
    p_bench.add_argument("--skip-dev", action="store_true", help="Skip 1-line dev incremental timing")
    p_bench.add_argument("--skip-runtime", action="store_true", help="Skip runtime benchmarks")
    p_bench.add_argument(
        "--out-dir", help="Experiment: write only the selected contenders here (default: results/.pending, merged)"
    )
    p_bench.set_defaults(func=cmd_bench)

    for command, func, text in (
        ("compare", cmd_compare, "Compare the pending candidate with the published results"),
        ("accept", cmd_accept, "Publish the pending candidate to results/"),
    ):
        p = sub.add_parser(command, help=text)
        p.add_argument("challenge")
        p.add_argument("--target", help="Target architecture (default: host)")
        p.set_defaults(func=func)

    p_render = sub.add_parser("render", help="Render Markdown summary from a JSON snapshot")
    p_render.add_argument("json_path", help="Path to results/<challenge>-<target>.json")
    p_render.set_defaults(func=cmd_render)

    args = parser.parse_args()
    return args.func(args)


if __name__ == "__main__":
    raise SystemExit(main())
