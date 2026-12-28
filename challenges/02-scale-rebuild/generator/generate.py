#!/usr/bin/env python3
"""Deterministic multi-module codebase generator for 02-scale-rebuild.

Generates semantically identical, multi-module DAG codebases across Rust
(multi-crate workspace), Blood, Go, and C++ (Fil-C & ftlc) from a single
configuration, plus computes the canonical expected u64 checksum.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import shutil
from pathlib import Path

GAMMA = 0x9E37_79B9_7F4A_7C15
MUL1 = 0xBF58_476D_1CE4_E5B9
MUL2 = 0x94D0_49BB_1331_11EB
MASK64 = 0xFFFF_FFFF_FFFF_FFFF
CORE_REV = 1  # Must match the CORE_REV / CoreRev value emitted at CORE_EDIT_MARKER.

DEFAULT_MODULES = 256
DEFAULT_FUNCS = 12
DEFAULT_CRATES = 16
DEFAULT_SEED = 42
DEFAULT_ROUNDS = 16


def u64(x: int) -> int:
    return x & MASK64


def mod_deps(k: int) -> list[int]:
    """Return sorted, deduplicated upstream DAG dependencies for module k."""
    cands = [k - 1, k - 3, k // 2]
    return sorted({d for d in cands if 0 <= d < k})


def step_const(k: int, j: int) -> int:
    """Deterministic per-(module, step) non-zero u64 constant."""
    x = u64((k + 1) * 0x9E37_79B9 + (j + 1) * 0x85EB_CA6B)
    x = u64((x ^ (x >> 30)) * MUL1)
    x = u64((x ^ (x >> 27)) * MUL2)
    return u64(x ^ (x >> 31)) | 1


# ---------------------------------------------------------------------------
# Canonical Python reference evaluator (ground-truth u64 checksum)
# ---------------------------------------------------------------------------


def ref_mix64(x: int) -> int:
    z = u64(x)
    z = u64((z ^ (z >> 30)) * MUL1)
    z = u64((z ^ (z >> 27)) * MUL2)
    return u64(z ^ (z >> 31))


def ref_kind_weight(kind: int) -> int:
    return (11, 23, 37, 53, 71, 97)[kind % 6]


def ref_combine_record(a: tuple[int, int, int, int], b: tuple[int, int, int, int]) -> tuple[int, int, int, int]:
    id_v = u64(a[0] ^ ref_mix64(b[0] + GAMMA))
    w_v = u64(a[1] + b[1])
    tag_v = u64((a[2] ^ b[2]) + (a[2] & b[2]))
    chk_v = ref_mix64(u64(a[3] + ref_mix64(u64(b[3] ^ w_v))))
    return (id_v, w_v, tag_v, chk_v)


def ref_score_local(k: int, num_funcs: int, seed: int, epoch: int, kind: int, flags: int) -> tuple[int, int, int, int]:
    action = u64(seed + epoch + k) % 4
    base = ref_mix64(u64(seed ^ (k * GAMMA)))
    delta = u64(ref_kind_weight(kind) + (flags & 0xFF) + k)
    a = base
    b = u64(delta ^ GAMMA)
    c = u64(epoch + ref_kind_weight(kind))
    steps = 0

    for j in range(num_funcs):
        kc = step_const(k, j)
        act_w = (3, 7, 13, 19)[(action + j) % 4]
        if j % 3 == 0:
            a = ref_mix64(u64(a + kc + delta))
            b = u64((b ^ a) + act_w)
            c = u64(c + (a >> (j % 13)))
        elif j % 3 == 1:
            for r in range(4):
                a = u64(a + ref_mix64(u64(b ^ kc ^ r)))
                b = u64(b + act_w + r)
            c = u64(c ^ a ^ b)
        else:
            if (a ^ b) & 1 == 0:
                a = u64(a + u64(b * act_w) + kc)
            else:
                b = u64(b + u64(a * act_w) + kc)
            c = ref_mix64(u64(c + a + b + kc))
        steps += 1

    checksum = ref_mix64(u64(a ^ ref_mix64(u64(b + c + steps + CORE_REV))))
    return (u64(k), u64(a & 0xFFFF), u64(b & 0xFFFF), checksum)


def ref_stage_a_salt(k: int) -> int:
    return step_const(k, 101)


def ref_stage_b_salt(k: int) -> int:
    return step_const(k, 202)


def ref_stage_c_salt(k: int) -> int:
    return step_const(k, 303)


def ref_stage_apply(which: int, k: int, x: int, seed: int, epoch: int, kind: int, flags: int) -> int:
    if which == 0:
        return ref_mix64(u64(x + ref_stage_a_salt(k) + ref_kind_weight(kind)))
    if which == 1:
        return ref_mix64(u64((x ^ ref_stage_b_salt(k)) + (flags & 0xFF) + epoch))
    return ref_mix64(u64(u64(x * (ref_stage_c_salt(k) | 1)) + seed))


def ref_stage_tag(which: int, k: int) -> int:
    return u64(k * 3 + which + 1)


def ref_run_pipeline(
    s1: tuple[int, int],
    s2: tuple[int, int],
    s3: tuple[int, int],
    seed: int,
    epoch: int,
    kind: int,
    flags: int,
    init_seed: int,
) -> tuple[int, int, int, int]:
    t1 = ref_stage_tag(s1[0], s1[1])
    t2 = ref_stage_tag(s2[0], s2[1])
    t3 = ref_stage_tag(s3[0], s3[1])
    v0 = ref_mix64(u64(init_seed ^ t1))
    v1 = ref_stage_apply(s1[0], s1[1], v0, seed, epoch, kind, flags)
    v2 = ref_stage_apply(s2[0], s2[1], u64(v1 ^ t2), seed, epoch, kind, flags)
    v3 = ref_stage_apply(s3[0], s3[1], u64(v2 ^ t3), seed, epoch, kind, flags)
    v4 = ref_stage_apply(s1[0], s1[1], ref_mix64(u64(v3 ^ v1)), seed, epoch, kind, flags)
    v5 = ref_stage_apply(s2[0], s2[1], ref_mix64(u64(v4 ^ v2)), seed, epoch, kind, flags)
    v6 = ref_stage_apply(s3[0], s3[1], ref_mix64(u64(v5 ^ v0)), seed, epoch, kind, flags)
    chk = ref_mix64(u64(v6 ^ ref_mix64(u64(v4 + v5 + t1 + t2 + t3))))
    return (u64(t1 ^ t2 ^ t3), u64(v4 & 0xFFFF), u64(v5 & 0xFFFF), chk)


def ref_evaluate(k: int, num_funcs: int, seed: int, epoch: int, kind: int, flags: int) -> tuple[tuple[int, int, int, int], int]:
    rec = ref_score_local(k, num_funcs, seed, epoch, kind, flags)
    p1 = ref_run_pipeline((0, k), (1, k), (2, k), seed, epoch, kind, flags, rec[3])
    p2 = ref_run_pipeline((1, k), (2, k), (0, k), seed, epoch, kind, flags, u64(rec[3] ^ GAMMA))
    p3 = ref_run_pipeline((2, k), (0, k), (1, k), seed, epoch, kind, flags, u64(rec[3] + 1))
    rec = ref_combine_record(rec, p1)
    rec = ref_combine_record(rec, p2)
    rec = ref_combine_record(rec, p3)
    for d in mod_deps(k):
        dep_seed = ref_mix64(u64(seed + d + 1))
        dep_epoch = u64(epoch + 1)
        dep_kind = (kind + d) % 6
        dep_flags = u64(flags ^ d)
        dep_rec = ref_score_local(d, num_funcs, dep_seed, dep_epoch, dep_kind, dep_flags)
        rec = ref_combine_record(rec, dep_rec)
        dp = ref_run_pipeline((0, k), (0, d), (2, k), dep_seed, dep_epoch, dep_kind, dep_flags, dep_rec[3])
        rec = ref_combine_record(rec, dp)
    score = ref_mix64(u64(rec[3] + rec[1] + rec[2] + k))
    return rec, score


def compute_canonical_checksum(num_modules: int, num_funcs: int, seed: int, rounds: int) -> int:
    acc = ref_mix64(u64(seed ^ GAMMA))
    count = 0
    max_val = 0
    min_val = MASK64
    for r in range(rounds):
        for k in range(num_modules):
            ctx_seed = ref_mix64(u64(seed + r * 1009 + k * 37))
            ctx_kind = (r + k) % 6
            ctx_flags = u64((r << 8) | (k & 0xFF))
            rec, score = ref_evaluate(k, num_funcs, ctx_seed, r, ctx_kind, ctx_flags)
            acc = ref_mix64(u64(acc ^ rec[3] ^ score))
            count += 1
            if rec[3] > max_val:
                max_val = rec[3]
            if rec[3] < min_val:
                min_val = rec[3]
    return ref_mix64(u64(acc ^ count ^ max_val ^ min_val))


# ---------------------------------------------------------------------------
# Rust emitter (multi-crate Cargo workspace)
# ---------------------------------------------------------------------------


def emit_rust(out_dir: Path, num_modules: int, num_funcs: int, num_crates: int) -> None:
    if out_dir.exists():
        # Preserve target-* caches if present; only regenerate source directories.
        for child in out_dir.iterdir():
            if child.name.startswith("target"):
                continue
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
    out_dir.mkdir(parents=True, exist_ok=True)

    # Partition modules evenly across num_crates domain crates (sorted order -> acyclic crate DAG).
    num_crates = max(1, min(num_crates, num_modules))
    crate_of: list[int] = [(k * num_crates) // num_modules for k in range(num_modules)]
    crate_mods: list[list[int]] = [[] for _ in range(num_crates)]
    for k, cid in enumerate(crate_of):
        crate_mods[cid].append(k)

    members = ["core-types"] + [f"domain-{cid:02d}" for cid in range(num_crates)] + ["app"]
    members_toml = ", ".join(f'"{m}"' for m in members)

    (out_dir / "Cargo.toml").write_text(
        f"""[workspace]
members = [{members_toml}]
resolver = "2"

[workspace.package]
edition = "2024"

[workspace.lints.rust]
unsafe_code = "forbid"

[workspace.lints.clippy]
unwrap_used = "deny"
expect_used = "deny"
panic = "deny"

[profile.dev]
opt-level = 0
debug = 2
incremental = true

[profile.release]
opt-level = 3
lto = "thin"
codegen-units = 1
strip = true
panic = "abort"
""",
        encoding="utf-8",
    )

    # 1. core-types crate
    core_src = out_dir / "core-types" / "src"
    core_src.mkdir(parents=True, exist_ok=True)
    (out_dir / "core-types" / "Cargo.toml").write_text(
        """[package]
name = "core-types"
version = "0.1.0"
edition.workspace = true

[lints]
workspace = true
""",
        encoding="utf-8",
    )
    (core_src / "lib.rs").write_text(
        """#![no_std]
#![forbid(unsafe_code)]

pub const GAMMA: u64 = 0x9e37_79b9_7f4a_7c15;
pub const MUL1: u64 = 0xbf58_476d_1ce4_e5b9;
pub const MUL2: u64 = 0x94d0_49bb_1331_11eb;
pub const CORE_REV: u64 = 1; // CORE_EDIT_MARKER

#[derive(Copy, Clone, Debug, Eq, PartialEq)]
pub enum EventKind {
    Create = 0,
    Update = 1,
    Delete = 2,
    Audit = 3,
    Sync = 4,
    Flush = 5,
}

#[derive(Copy, Clone, Debug, Eq, PartialEq)]
pub struct Context {
    pub seed: u64,
    pub epoch: u64,
    pub kind: EventKind,
    pub flags: u64,
    // CORE_TYPE_EDIT_MARKER
}

#[derive(Copy, Clone, Debug, Eq, PartialEq)]
pub struct Record {
    pub id: u64,
    pub weight: u64,
    pub tag: u64,
    pub checksum: u64,
}

#[derive(Copy, Clone, Debug, Eq, PartialEq)]
pub struct Summary {
    pub acc: u64,
    pub count: u64,
    pub max_val: u64,
    pub min_val: u64,
}

#[inline(never)]
pub fn mix64(x: u64) -> u64 {
    // CORE_BODY_EDIT_MARKER
    let mut z = x;
    z = (z ^ (z >> 30)).wrapping_mul(MUL1);
    z = (z ^ (z >> 27)).wrapping_mul(MUL2);
    z ^ (z >> 31)
}

pub fn kind_weight(k: EventKind) -> u64 {
    match k {
        EventKind::Create => 11,
        EventKind::Update => 23,
        EventKind::Delete => 37,
        EventKind::Audit => 53,
        EventKind::Sync => 71,
        EventKind::Flush => 97,
    }
}

pub fn kind_from_u64(v: u64) -> EventKind {
    match v % 6 {
        0 => EventKind::Create,
        1 => EventKind::Update,
        2 => EventKind::Delete,
        3 => EventKind::Audit,
        4 => EventKind::Sync,
        _ => EventKind::Flush,
    }
}

pub fn combine_record(a: Record, b: Record) -> Record {
    let id = a.id ^ mix64(b.id.wrapping_add(GAMMA));
    let weight = a.weight.wrapping_add(b.weight);
    let tag = (a.tag ^ b.tag).wrapping_add(a.tag & b.tag);
    let checksum = mix64(a.checksum.wrapping_add(mix64(b.checksum ^ weight)));
    Record { id, weight, tag, checksum }
}

pub fn fold_summary(s: Summary, r: Record, score: u64) -> Summary {
    let acc = mix64(s.acc ^ r.checksum ^ score);
    let count = s.count.wrapping_add(1);
    let max_val = if r.checksum > s.max_val { r.checksum } else { s.max_val };
    let min_val = if r.checksum < s.min_val { r.checksum } else { s.min_val };
    Summary { acc, count, max_val, min_val }
}

pub trait Stage {
    fn apply(&self, x: u64, ctx: Context) -> u64;
    fn tag(&self) -> u64;
}

#[derive(Copy, Clone, Debug, Eq, PartialEq)]
pub struct Pipeline<A, B, C> {
    pub s1: A,
    pub s2: B,
    pub s3: C,
}

#[inline(never)]
pub fn run_pipeline<A: Stage, B: Stage, C: Stage>(
    p: Pipeline<A, B, C>,
    ctx: Context,
    init_seed: u64,
) -> Record {
    let t1 = p.s1.tag();
    let t2 = p.s2.tag();
    let t3 = p.s3.tag();
    let v0 = mix64(init_seed ^ t1);
    let v1 = p.s1.apply(v0, ctx);
    let v2 = p.s2.apply(v1 ^ t2, ctx);
    let v3 = p.s3.apply(v2 ^ t3, ctx);
    let v4 = p.s1.apply(mix64(v3 ^ v1), ctx);
    let v5 = p.s2.apply(mix64(v4 ^ v2), ctx);
    let v6 = p.s3.apply(mix64(v5 ^ v0), ctx);
    let checksum = mix64(v6 ^ mix64(v4.wrapping_add(v5).wrapping_add(t1).wrapping_add(t2).wrapping_add(t3)));
    Record {
        id: t1 ^ t2 ^ t3,
        weight: v4 & 0xffff,
        tag: v5 & 0xffff,
        checksum,
    }
}
""",
        encoding="utf-8",
    )

    mid_mod = num_modules // 2
    leaf_mod = num_modules - 1

    # 2. domain-XX crates
    for cid, mods in enumerate(crate_mods):
        crate_name = f"domain-{cid:02d}"
        cdir = out_dir / crate_name
        csrc = cdir / "src"
        csrc.mkdir(parents=True, exist_ok=True)

        # Collect upstream crates needed by modules in this crate
        dep_crates: set[int] = set()
        for k in mods:
            for d in mod_deps(k):
                if crate_of[d] != cid:
                    dep_crates.add(crate_of[d])

        dep_lines = ['core-types = { path = "../core-types" }']
        for dcid in sorted(dep_crates):
            dep_lines.append(f'domain-{dcid:02d} = {{ path = "../domain-{dcid:02d}" }}')

        (cdir / "Cargo.toml").write_text(
            f"""[package]
name = "{crate_name}"
version = "0.1.0"
edition.workspace = true

[dependencies]
{chr(10).join(dep_lines)}

[lints]
workspace = true
""",
            encoding="utf-8",
        )

        lib_lines = ["#![no_std]", "#![forbid(unsafe_code)]", ""]
        for k in mods:
            lib_lines.append(f"pub mod mod_{k:03d};")
        (csrc / "lib.rs").write_text("\n".join(lib_lines) + "\n", encoding="utf-8")

        for k in mods:
            deps = mod_deps(k)
            core_imports = ["CORE_REV", "Context", "GAMMA", "Pipeline", "Record", "Stage", "combine_record", "kind_weight", "mix64", "run_pipeline"]
            if deps:
                core_imports.append("kind_from_u64")
            lines: list[str] = [
                f"use core_types::{{{', '.join(core_imports)}}};",
                "",
                "#[derive(Copy, Clone, Debug, Eq, PartialEq)]",
                f"pub struct Mod{k:03d}StageA {{ pub salt: u64 }}",
                "",
                "#[derive(Copy, Clone, Debug, Eq, PartialEq)]",
                f"pub struct Mod{k:03d}StageB {{ pub salt: u64 }}",
                "",
                "#[derive(Copy, Clone, Debug, Eq, PartialEq)]",
                f"pub struct Mod{k:03d}StageC {{ pub salt: u64 }}",
                "",
                f"impl Stage for Mod{k:03d}StageA {{",
                "    #[inline(never)]",
                "    fn apply(&self, x: u64, ctx: Context) -> u64 {",
                "        mix64(x.wrapping_add(self.salt).wrapping_add(kind_weight(ctx.kind)))",
                "    }",
                f"    fn tag(&self) -> u64 {{ {k * 3 + 1} }}",
                "}",
                "",
                f"impl Stage for Mod{k:03d}StageB {{",
                "    #[inline(never)]",
                "    fn apply(&self, x: u64, ctx: Context) -> u64 {",
                "        mix64((x ^ self.salt).wrapping_add(ctx.flags & 0xff).wrapping_add(ctx.epoch))",
                "    }",
                f"    fn tag(&self) -> u64 {{ {k * 3 + 2} }}",
                "}",
                "",
                f"impl Stage for Mod{k:03d}StageC {{",
                "    #[inline(never)]",
                "    fn apply(&self, x: u64, ctx: Context) -> u64 {",
                "        mix64(x.wrapping_mul(self.salt | 1).wrapping_add(ctx.seed))",
                "    }",
                f"    fn tag(&self) -> u64 {{ {k * 3 + 3} }}",
                "}",
                "",
                f"pub fn stage_a() -> Mod{k:03d}StageA {{ Mod{k:03d}StageA {{ salt: 0x{ref_stage_a_salt(k):016x} }} }}",
                f"pub fn stage_b() -> Mod{k:03d}StageB {{ Mod{k:03d}StageB {{ salt: 0x{ref_stage_b_salt(k):016x} }} }}",
                f"pub fn stage_c() -> Mod{k:03d}StageC {{ Mod{k:03d}StageC {{ salt: 0x{ref_stage_c_salt(k):016x} }} }}",
                "",
                "#[derive(Copy, Clone, Debug, Eq, PartialEq)]",
                f"pub enum Mod{k:03d}Action {{",
                "    Alpha = 0,",
                "    Beta = 1,",
                "    Gamma = 2,",
                "    Delta = 3,",
                "}",
                "",
                "#[derive(Copy, Clone, Debug, Eq, PartialEq)]",
                f"pub struct Mod{k:03d}Input {{",
                "    pub base: u64,",
                "    pub delta: u64,",
                f"    pub action: Mod{k:03d}Action,",
                "}",
                "",
                "#[derive(Copy, Clone, Debug, Eq, PartialEq)]",
                f"pub struct Mod{k:03d}State {{",
                "    pub a: u64,",
                "    pub b: u64,",
                "    pub c: u64,",
                "    pub steps: u64,",
                "}",
                "",
                "#[derive(Copy, Clone, Debug, Eq, PartialEq)]",
                f"pub struct Mod{k:03d}Output {{",
                "    pub record: Record,",
                "    pub score: u64,",
                "}",
                "",
                f"fn action_from_u64(v: u64) -> Mod{k:03d}Action {{",
                "    match v % 4 {",
                f"        0 => Mod{k:03d}Action::Alpha,",
                f"        1 => Mod{k:03d}Action::Beta,",
                f"        2 => Mod{k:03d}Action::Gamma,",
                f"        _ => Mod{k:03d}Action::Delta,",
                "    }",
                "}",
                "",
                f"fn action_weight(a: Mod{k:03d}Action, shift: u64) -> u64 {{",
                "    let idx = ((a as u64).wrapping_add(shift)) % 4;",
                "    match idx {",
                "        0 => 3,",
                "        1 => 7,",
                "        2 => 13,",
                "        _ => 19,",
                "    }",
                "}",
                "",
            ]

            for j in range(num_funcs):
                kc = step_const(k, j)
                lines.append("#[inline(never)]")
                lines.append(f"fn step_{j:02d}(mut s: Mod{k:03d}State, inp: Mod{k:03d}Input) -> Mod{k:03d}State {{")
                lines.append(f"    let kc: u64 = 0x{kc:016x};")
                lines.append(f"    let act_w = action_weight(inp.action, {j});")
                if j % 3 == 0:
                    lines.append("    s.a = mix64(s.a.wrapping_add(kc).wrapping_add(inp.delta));")
                    lines.append("    s.b = (s.b ^ s.a).wrapping_add(act_w);")
                    lines.append(f"    s.c = s.c.wrapping_add(s.a >> {j % 13});")
                elif j % 3 == 1:
                    lines.append("    for r in 0u64..4u64 {")
                    lines.append("        s.a = s.a.wrapping_add(mix64(s.b ^ kc ^ r));")
                    lines.append("        s.b = s.b.wrapping_add(act_w).wrapping_add(r);")
                    lines.append("    }")
                    lines.append("    s.c = s.c ^ s.a ^ s.b;")
                else:
                    lines.append("    if ((s.a ^ s.b) & 1) == 0 {")
                    lines.append("        s.a = s.a.wrapping_add(s.b.wrapping_mul(act_w)).wrapping_add(kc);")
                    lines.append("    } else {")
                    lines.append("        s.b = s.b.wrapping_add(s.a.wrapping_mul(act_w)).wrapping_add(kc);")
                    lines.append("    }")
                    lines.append("    s.c = mix64(s.c.wrapping_add(s.a).wrapping_add(s.b).wrapping_add(kc));")
                lines.append("    s.steps = s.steps.wrapping_add(1);")
                lines.append("    s")
                lines.append("}")
                lines.append("")

            lines.extend([
                "#[inline(never)]",
                "pub fn score_local(ctx: Context) -> Record {",
            ])
            if k == mid_mod:
                lines.append("    // MID_BODY_EDIT_MARKER")
            lines.extend([
                f"    let action = action_from_u64(ctx.seed.wrapping_add(ctx.epoch).wrapping_add({k}));",
                f"    let base = mix64(ctx.seed ^ ({k}u64.wrapping_mul(GAMMA)));",
                f"    let delta = kind_weight(ctx.kind).wrapping_add(ctx.flags & 0xff).wrapping_add({k});",
                f"    let inp = Mod{k:03d}Input {{ base, delta, action }};",
                f"    let mut s = Mod{k:03d}State {{",
                "        a: base,",
                "        b: delta ^ GAMMA,",
                "        c: ctx.epoch.wrapping_add(kind_weight(ctx.kind)),",
                "        steps: 0,",
                "    };",
            ])
            for j in range(num_funcs):
                lines.append(f"    s = step_{j:02d}(s, inp);")
            lines.extend([
                "    let checksum = mix64(s.a ^ mix64(s.b.wrapping_add(s.c).wrapping_add(s.steps).wrapping_add(CORE_REV)));",
                f"    Record {{ id: {k}, weight: s.a & 0xffff, tag: s.b & 0xffff, checksum }}",
                "}",
                "",
                "#[inline(never)]",
                f"pub fn evaluate(ctx: Context) -> Mod{k:03d}Output {{",
            ])
            if k == leaf_mod:
                lines.append("    // LEAF_EDIT_MARKER")
            lines.extend([
                "    let mut rec = score_local(ctx);",
                "    let sa = stage_a();",
                "    let sb = stage_b();",
                "    let sc = stage_c();",
                "    let p1 = run_pipeline(Pipeline { s1: sa, s2: sb, s3: sc }, ctx, rec.checksum);",
                "    let p2 = run_pipeline(Pipeline { s1: sb, s2: sc, s3: sa }, ctx, rec.checksum ^ GAMMA);",
                "    let p3 = run_pipeline(Pipeline { s1: sc, s2: sa, s3: sb }, ctx, rec.checksum.wrapping_add(1));",
                "    rec = combine_record(rec, p1);",
                "    rec = combine_record(rec, p2);",
                "    rec = combine_record(rec, p3);",
            ])
            for d in deps:
                dcid = crate_of[d]
                dep_path = f"crate::mod_{d:03d}" if dcid == cid else f"domain_{dcid:02d}::mod_{d:03d}"
                lines.extend([
                    "    {",
                    "        let dep_ctx = Context {",
                    f"            seed: mix64(ctx.seed.wrapping_add({d + 1})),",
                    "            epoch: ctx.epoch.wrapping_add(1),",
                    f"            kind: kind_from_u64((ctx.kind as u64).wrapping_add({d})),",
                    f"            flags: ctx.flags ^ {d},",
                    "        };",
                    f"        let dep_rec = {dep_path}::score_local(dep_ctx);",
                    "        rec = combine_record(rec, dep_rec);",
                    f"        let dp = run_pipeline(Pipeline {{ s1: sa, s2: {dep_path}::stage_a(), s3: sc }}, dep_ctx, dep_rec.checksum);",
                    "        rec = combine_record(rec, dp);",
                    "    }",
                ])
            lines.extend([
                f"    let score = mix64(rec.checksum.wrapping_add(rec.weight).wrapping_add(rec.tag).wrapping_add({k}));",
                f"    Mod{k:03d}Output {{ record: rec, score }}",
                "}",
                "",
                "#[cfg(test)]",
                "mod tests {",
                "    use super::*;",
                "    use core_types::EventKind;",
                "",
                "    #[test]",
                f"    fn mod_{k:03d}_deterministic() {{",
                f"        let ctx = Context {{ seed: 42 + {k}, epoch: 1, kind: EventKind::Create, flags: {k} }};",
                "        let a = evaluate(ctx);",
                "        let b = evaluate(ctx);",
                "        assert_eq!(a, b);",
                "        assert_ne!(a.record.checksum, 0);",
                "    }",
                "}",
            ])
            (csrc / f"mod_{k:03d}.rs").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # 3. app binary crate
    app_dir = out_dir / "app"
    app_src = app_dir / "src"
    app_src.mkdir(parents=True, exist_ok=True)
    app_deps = ['core-types = { path = "../core-types" }'] + [
        f'domain-{cid:02d} = {{ path = "../domain-{cid:02d}" }}' for cid in range(num_crates)
    ]
    (app_dir / "Cargo.toml").write_text(
        f"""[package]
name = "scale-app"
version = "0.1.0"
edition.workspace = true

[[bin]]
name = "scale-app"
path = "src/main.rs"

[dependencies]
{chr(10).join(app_deps)}

[lints]
workspace = true
""",
        encoding="utf-8",
    )

    main_lines = [
        "#![forbid(unsafe_code)]",
        "",
        "use core_types::{Context, GAMMA, Summary, fold_summary, kind_from_u64, mix64};",
        "",
        "fn parse_args() -> (u64, u64) {",
        f"    let mut seed: u64 = {DEFAULT_SEED};",
        f"    let mut rounds: u64 = {DEFAULT_ROUNDS};",
        "    let args: Vec<String> = std::env::args().collect();",
        "    let mut i = 1;",
        "    while i + 1 < args.len() {",
        '        if args[i] == "--seed" {',
        "            if let Ok(v) = args[i + 1].parse::<u64>() { seed = v; }",
        "            i += 2;",
        '        } else if args[i] == "--rounds" {',
        "            if let Ok(v) = args[i + 1].parse::<u64>() { rounds = v; }",
        "            i += 2;",
        "        } else {",
        "            i += 1;",
        "        }",
        "    }",
        "    (seed, rounds)",
        "}",
        "",
    ]
    chunk_size = 16
    num_chunks = (num_modules + chunk_size - 1) // chunk_size
    for ci in range(num_chunks):
        start = ci * chunk_size
        end = min(start + chunk_size, num_modules)
        main_lines.append("#[inline(never)]")
        main_lines.append(f"fn run_chunk_{ci:02d}(mut summary: Summary, seed: u64, r: u64) -> Summary {{")
        for k in range(start, end):
            cid = crate_of[k]
            main_lines.extend([
                "    {",
                "        let ctx = Context {",
                f"            seed: mix64(seed.wrapping_add(r.wrapping_mul(1009)).wrapping_add({k * 37})),",
                "            epoch: r,",
                f"            kind: kind_from_u64(r.wrapping_add({k})),",
                f"            flags: (r << 8) | ({k} & 0xff),",
                "        };",
                f"        let out = domain_{cid:02d}::mod_{k:03d}::evaluate(ctx);",
                "        summary = fold_summary(summary, out.record, out.score);",
                "    }",
            ])
        main_lines.append("    summary")
        main_lines.append("}")
        main_lines.append("")

    main_lines.extend([
        "fn main() {",
        "    let (seed, rounds) = parse_args();",
        "    let mut summary = Summary {",
        "        acc: mix64(seed ^ GAMMA),",
        "        count: 0,",
        "        max_val: 0,",
        "        min_val: u64::MAX,",
        "    };",
        "    for r in 0..rounds {",
    ])
    for ci in range(num_chunks):
        main_lines.append(f"        summary = run_chunk_{ci:02d}(summary, seed, r);")
    main_lines.extend([
        "    }",
        "    let final_checksum = mix64(summary.acc ^ summary.count ^ summary.max_val ^ summary.min_val);",
        f'    println!("{{{{\\"modules\\":{num_modules},\\"rounds\\":{{rounds}},\\"checksum\\":{{final_checksum}}}}}}");',
        "}",
    ])
    (app_src / "main.rs").write_text("\n".join(main_lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Rattle emitter
# ---------------------------------------------------------------------------

# The standard library's crates, each with the ones it uses.
RATTLE_LIBRARY = {
    "core": [],
    "os": ["core"],
    "access": ["core", "os"],
    "heap": ["core", "access", "os"],
    "global": ["core"],
    "alloc": ["core", "global"],
    "std": ["core", "access", "alloc", "global", "heap", "os"],
}

RATTLE_MAKE_HEADER = """# Generated. Drives Rattle's per-crate steps, as its Bazel rules do, without proofs.
# An interface or export is only replaced when its bytes change, so an edit stops where it stops mattering.
MAKEFLAGS += -r
RATTLE_HOME ?= $(HOME)/dev/github.com/anthropics/rattle/rattle
RATTLE := rattle
LC := --library-crates @LIBRARY_NAMES@
LIB := target-lib
OBJ := target-dev
keep = if cmp -s $(@D)/new/$(1) $(@D)/$(1); then rm $(@D)/new/$(1); else mv $(@D)/new/$(1) $(@D)/$(1); fi

.DELETE_ON_ERROR:
.PHONY: all lib tests leaf-test

all: $(OBJ)/scale-app
"""

RATTLE_BAZEL_VERSION = "9.3.1"

RATTLE_PROVE_SCRIPT = """#!/bin/bash
# Generated. Builds the program with its proofs, using Rattle's Bazel rules.
#   clean      restart Bazel, prove the standard library, and delete what was built of the program
#   dev        build target-proved/bin/app/scale_app
#   release    build target-proved/bin/app/scale_app_release, at -O3
#   leaf-test  prove and run the last crate's unit tests
set -euo pipefail
cd "$(dirname "$0")"
home=${RATTLE_HOME:-$HOME/dev/github.com/anthropics/rattle/rattle}

# A folder that the generator keeps holds the links to Bazel's outputs.
mkdir -p target-proved
run() {
  bazel "$1" --override_module=rattle="$home" --symlink_prefix=target-proved/ --noshow_progress \\
    --incompatible_strict_action_env --sandbox_default_allow_network=false "${@:2}"
}

case $1 in
  clean)
    # A running server would keep the CPU limit that it was started with.
    bazel shutdown
    run build @rattle//library/std @rattle//bazel:checked_logic @rattle//bazel:checked_linux_logic
    for package in @PACKAGES@; do
      built=target-proved/bin/$package
      if [ -e "$built" ]; then chmod -R u+w "$built"; rm -rf "$built"; fi
    done
    ;;
  dev) run build //app:scale_app ;;
  release) run build //app:scale_app_release ;;
  leaf-test) run test --test_output=errors @LEAF_TEST@ ;;
  *) echo "usage: $0 clean|dev|release|leaf-test" >&2; exit 2 ;;
esac
"""


def emit_rattle(out_dir: Path, num_modules: int, num_funcs: int, num_crates: int) -> None:
    """The Rust sources, which Rattle reads as they are, with its own build files."""
    emit_rust(out_dir, num_modules, num_funcs, num_crates)
    # Rattle's `core` has no `Debug`, which the derives need, so every crate uses `std`.
    for lib in out_dir.glob("*/src/lib.rs"):
        lib.write_text(lib.read_text(encoding="utf-8").replace("#![no_std]\n", ""), encoding="utf-8")

    roots = {"core_types": "core-types/src/lib.rs"}
    deps = {**RATTLE_LIBRARY, "core_types": ["core", "std"]}
    domains = sorted(out_dir.glob("domain-*"))
    for domain in domains:
        manifest = (domain / "Cargo.toml").read_text(encoding="utf-8")
        used = [line.split(" ")[0].replace("-", "_") for line in manifest.splitlines() if line.startswith("domain-")]
        name = domain.name.replace("-", "_")
        roots[name] = f"{domain.name}/src/lib.rs"
        deps[name] = ["core_types", *used, "core", "std"]
    deps["scale_app"] = [*roots, "core", "std"]
    roots["scale_app"] = "app/src/main.rs"
    for manifest_file in out_dir.glob("**/Cargo.toml"):
        manifest_file.unlink()

    def below(crate: str) -> list[str]:
        found: list[str] = []

        def visit(name: str) -> None:
            for dep in deps[name]:
                if dep not in found:
                    visit(dep)
                    found.append(dep)

        visit(crate)
        return found

    def built(crate: str, extension: str) -> str:
        return f"$({'LIB' if crate in RATTLE_LIBRARY else 'OBJ'})/{crate}.{extension}"

    lines = [RATTLE_MAKE_HEADER.replace("@LIBRARY_NAMES@", ",".join(RATTLE_LIBRARY))]

    def crate_rules(crate: str, root: str, sources: str, folder: str, flags: str = "") -> None:
        base = f"{folder}/{crate}"
        inputs = " ".join(built(d, e) for d in deps[crate] for e in ("rti", "rtc"))
        uses = " ".join(f"--interface {built(d, 'rti')} --codegen-interface {built(d, 'rtc')}" for d in deps[crate])
        for step, first, second, option in (
            ("interface", "rti", "rtc", "--codegen-output"),
            ("bodies", "rtb", "rtg", "--export-output"),
        ):
            lines.append(
                f"{base}.{step}: {sources} {inputs}\n"
                "\t@mkdir -p $(@D)/new\n"
                f"\t$(RATTLE) {step} --crate-name {crate} $(LC){flags} --output $(@D)/new/{crate}.{first} "
                f"{option} $(@D)/new/{crate}.{second} {uses} {root}\n"
                f"\t@$(call keep,{crate}.{first}); $(call keep,{crate}.{second}); touch $@\n"
                f"{base}.{first} {base}.{second}: {base}.{step} ;\n"
            )
        # The library is built for release, as Rattle's own rules do, and other crates for a dev build.
        in_library = crate in RATTLE_LIBRARY
        others = " ".join(built(d, "rtb" if in_library else "rtg") for d in below(crate))
        level = " -O3" if in_library else ""
        lines.append(
            f"{base}.rts: {base}.rtb {others}\n"
            f"\t$(RATTLE) object --crate-name {crate} $(LC){level} --output $@ $< {others}\n"
        )

    for crate in RATTLE_LIBRARY:
        crate_rules(crate, f"$(RATTLE_HOME)/library/{crate}/src/lib.rt", "", "$(LIB)")
    library = " ".join(built(c, e) for c in RATTLE_LIBRARY for e in ("rti", "rtc", "rtb", "rtg", "rts"))
    lines.append(f"lib: {library}\n")

    for crate, root in roots.items():
        crate_rules(crate, root, f"$(wildcard {root.rsplit('/', 1)[0]}/*.rs)", "$(OBJ)")
    objects = " ".join(built(c, "rts") for c in [*below("scale_app"), "scale_app"])
    lines.append(
        f"$(OBJ)/scale-app: {objects}\n\t$(RATTLE) link --unproved --crate-name scale_app --output $@ {objects}\n"
    )

    # Unit tests. A crate built with --tests goes in a folder of its own, with Rattle's own harness and runner.
    harness = "$(RATTLE_HOME)/bazel/harness/plain.rt"
    for crate in [c for c in roots if c.startswith("domain_")]:
        folder = f"$(OBJ)/tests/{crate}"
        crate_rules(crate, roots[crate], f"$(wildcard {roots[crate].rsplit('/', 1)[0]}/*.rs)", folder, " --tests")
        inputs = " ".join(built(d, e) for d in deps[crate] for e in ("rti", "rtc"))
        uses = " ".join(f"--interface {built(d, 'rti')} --codegen-interface {built(d, 'rtc')}" for d in deps[crate])
        std_uses = " ".join(
            f"--interface {b}.rti --codegen-interface {b}.rtc" for b in (f"{folder}/{crate}", "$(LIB)/core", "$(LIB)/std")
        )
        exports = " ".join([*(built(d, "rtg") for d in below(crate)), f"{folder}/{crate}.rtg"])
        test_objects = " ".join([*(built(d, "rts") for d in below(crate)), f"{folder}/{crate}.rts", f"{folder}/harness.rts"])
        lines.append(
            f"{folder}/{crate}.test-list: $(wildcard {roots[crate].rsplit('/', 1)[0]}/*.rs) {inputs}\n"
            "\t@mkdir -p $(@D)\n"
            f"\t$(RATTLE) test-list --crate-name {crate} $(LC) --tests --output $@ {uses} {roots[crate]}\n"
            f"{folder}/harness.rtb: {folder}/{crate}.rti {folder}/{crate}.rtc $(LIB)/std.rti\n"
            f"\t$(RATTLE) bodies --crate-name harness $(LC) --output $@ --export-output {folder}/harness.rtg {std_uses} {harness}\n"
            f"{folder}/harness.rts: {folder}/harness.rtb {exports}\n"
            f"\t$(RATTLE) object --crate-name harness $(LC) --output $@ $< {exports}\n"
            f"{folder}/harness: {test_objects}\n"
            f"\t$(RATTLE) link --unproved --crate-name harness --output $@ {test_objects}\n"
            f"tests: test-{crate}\n"
            f".PHONY: test-{crate}\n"
            f"test-{crate}: {folder}/harness {folder}/{crate}.test-list\n"
            f"\tbash $(RATTLE_HOME)/bazel/run_tests.sh {folder}/harness {folder}/harness {folder}/{crate}.test-list\n"
        )
    leaf_crate, leaf_test = f"domain_{num_crates - 1:02d}", f"mod_{num_modules - 1:03d}"
    folder = f"$(OBJ)/tests/{leaf_crate}"
    lines.append(
        f"leaf-test: {folder}/harness {folder}/{leaf_crate}.test-list\n"
        f"\tgrep {leaf_test} {folder}/{leaf_crate}.test-list > {folder}/leaf.test-list\n"
        f"\tbash $(RATTLE_HOME)/bazel/run_tests.sh {folder}/harness {folder}/harness {folder}/leaf.test-list\n"
    )
    (out_dir / "Makefile").write_text("\n".join(lines), encoding="utf-8")

    def crate_word(crate: str, root: str) -> str:
        return f'"{crate}={",".join([root, *deps[crate]])}"'

    words = [crate_word(c, f"target-lib/{c}.rti") for c in RATTLE_LIBRARY]
    words += [crate_word(c, root) for c, root in roots.items()]
    script = out_dir / "rattle-build.sh"
    script.write_text(
        "#!/bin/sh\n"
        "# Generated. Builds the whole program in one command: ./rattle-build.sh --output FILE [OPTION]...\n"
        "# `make lib` has to have built the standard library.\n"
        f'exec rattle build --unproved --crate-name scale_app --library-crates {",".join(RATTLE_LIBRARY)} "$@" \\\n    '
        + " \\\n    ".join(words)
        + "\n",
        encoding="utf-8",
    )
    script.chmod(0o755)
    emit_rattle_proofs(out_dir, roots, deps, leaf_crate)


def emit_rattle_proofs(out_dir: Path, roots: dict[str, str], deps: dict[str, list[str]], leaf_crate: str) -> None:
    """Bazel files that build the same sources with Rattle's own rules, which prove them."""
    packages = {crate: root.split("/")[0] for crate, root in roots.items()}

    def labels(crate: str) -> str:
        own = [f"//{packages[d]}:{d}" for d in deps[crate] if d in packages]
        return "[" + ", ".join(f'"{label}"' for label in [*own, "@rattle//library/std"]) + "]"

    for crate, package in packages.items():
        if crate == "scale_app":
            text = (
                'load("@rattle//bazel:rules.bzl", "rattle_binary")\n\n'
                f"DEPS = {labels(crate)}\n\n"
                'rattle_binary(name = "scale_app", deps = DEPS)\n\n'
                'rattle_binary(name = "scale_app_release", o3 = True, deps = DEPS)\n'
            )
        else:
            text = (
                'load("@rattle//bazel:rules.bzl", "rattle_library", "rattle_test")\n\n'
                f'rattle_library(name = "{crate}", deps = {labels(crate)})\n'
            )
            if crate == leaf_crate:
                text += f'\nrattle_test(name = "test", crate = ":{crate}")\n'
        (out_dir / package / "BUILD.bazel").write_text(text, encoding="utf-8")

    (out_dir / "MODULE.bazel").write_text('bazel_dep(name = "rattle")\n', encoding="utf-8")
    (out_dir / ".bazelversion").write_text(RATTLE_BAZEL_VERSION + "\n", encoding="utf-8")
    script = out_dir / "rattle-prove.sh"
    script.write_text(
        RATTLE_PROVE_SCRIPT.replace("@PACKAGES@", " ".join(packages.values())).replace(
            "@LEAF_TEST@", f"//{packages[leaf_crate]}:test"
        ),
        encoding="utf-8",
    )
    script.chmod(0o755)


# ---------------------------------------------------------------------------
# Blood emitter
# ---------------------------------------------------------------------------


def emit_blood(out_dir: Path, num_modules: int, num_funcs: int) -> None:
    if out_dir.exists():
        for child in out_dir.iterdir():
            if child.name in (".blood", "bin"):
                continue
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
    out_dir.mkdir(parents=True, exist_ok=True)

    (out_dir / "package.blood").write_text(
        """Package {
    name: "app"
    version: "0.1.0"
    entry: "app.main.main"
}
""",
        encoding="utf-8",
    )

    # 1. core.blood
    (out_dir / "core.blood").write_text(
        """namespace app.core

pub const GAMMA: u64 = 0x9e37_79b9_7f4a_7c15
pub const MUL1: u64 = 0xbf58_476d_1ce4_e5b9
pub const MUL2: u64 = 0x94d0_49bb_1331_11eb
pub const CORE_REV: u64 = 1 // CORE_EDIT_MARKER

@derive(Copy, Eq)
pub enum EventKind {
    Create
    Update
    Delete
    Audit
    Sync
    Flush
}

@derive(Copy, Eq)
pub struct Context {
    pub seed: u64
    pub epoch: u64
    pub kind: EventKind
    pub flags: u64
    // CORE_TYPE_EDIT_MARKER
}

@derive(Copy, Eq)
pub struct Record {
    pub id: u64
    pub weight: u64
    pub tag: u64
    pub checksum: u64
}

@derive(Copy, Eq)
pub struct Summary {
    pub acc: u64
    pub count: u64
    pub max_val: u64
    pub min_val: u64
}

@overflow(wrap)
pub fn mix64(x: u64) -> u64 {
    // CORE_BODY_EDIT_MARKER
    let z: u64 = x
    z = (z ^ (z >> 30)) * MUL1
    z = (z ^ (z >> 27)) * MUL2
    z ^ (z >> 31)
}

pub fn kind_to_u64(k: EventKind) -> u64 {
    match k {
        EventKind.Create => 0
        EventKind.Update => 1
        EventKind.Delete => 2
        EventKind.Audit => 3
        EventKind.Sync => 4
        EventKind.Flush => 5
    }
}

pub fn kind_weight(k: EventKind) -> u64 {
    match k {
        EventKind.Create => 11
        EventKind.Update => 23
        EventKind.Delete => 37
        EventKind.Audit => 53
        EventKind.Sync => 71
        EventKind.Flush => 97
    }
}

pub fn kind_from_u64(v: u64) -> EventKind {
    let rem = v % 6
    if rem == 0 { return EventKind.Create }
    if rem == 1 { return EventKind.Update }
    if rem == 2 { return EventKind.Delete }
    if rem == 3 { return EventKind.Audit }
    if rem == 4 { return EventKind.Sync }
    EventKind.Flush
}

@overflow(wrap)
pub fn combine_record(a: Record, b: Record) -> Record {
    let id = a.id ^ mix64(b.id + GAMMA)
    let weight = a.weight + b.weight
    let tag = (a.tag ^ b.tag) + (a.tag & b.tag)
    let checksum = mix64(a.checksum + mix64(b.checksum ^ weight))
    Record { id, weight, tag, checksum }
}

@overflow(wrap)
pub fn fold_summary(s: Summary, r: Record, score: u64) -> Summary {
    let acc = mix64(s.acc ^ r.checksum ^ score)
    let count = s.count + 1
    let max_val = if r.checksum > s.max_val { r.checksum } else { s.max_val }
    let min_val = if r.checksum < s.min_val { r.checksum } else { s.min_val }
    Summary { acc, count, max_val, min_val }
}

pub trait Stage {
    fn apply(s: Self, x: u64, ctx: Context) -> u64
    fn tag(s: Self) -> u64
}

@derive(Copy, Eq)
pub struct Pipeline<A, B, C> {
    pub s1: A
    pub s2: B
    pub s3: C
}

@overflow(wrap)
pub fn run_pipeline<A: Stage, B: Stage, C: Stage>(
    p: Pipeline<A, B, C>,
    ctx: Context,
    init_seed: u64,
) -> Record {
    let t1 = p.s1.tag()
    let t2 = p.s2.tag()
    let t3 = p.s3.tag()
    let v0 = mix64(init_seed ^ t1)
    let v1 = p.s1.apply(v0, ctx)
    let v2 = p.s2.apply(v1 ^ t2, ctx)
    let v3 = p.s3.apply(v2 ^ t3, ctx)
    let v4 = p.s1.apply(mix64(v3 ^ v1), ctx)
    let v5 = p.s2.apply(mix64(v4 ^ v2), ctx)
    let v6 = p.s3.apply(mix64(v5 ^ v0), ctx)
    let checksum = mix64(v6 ^ mix64(v4 + v5 + t1 + t2 + t3))
    Record { id: t1 ^ t2 ^ t3, weight: v4 & 0xffff, tag: v5 & 0xffff, checksum }
}
""",
        encoding="utf-8",
    )

    mid_mod = num_modules // 2
    leaf_mod = num_modules - 1

    # 2. mod_000.blood .. mod_{N-1}.blood
    for k in range(num_modules):
        deps = mod_deps(k)
        lines: list[str] = [
            f"namespace app.mod_{k:03d}",
            "",
            "@derive(Copy, Eq)",
            f"pub struct Mod{k:03d}StageA {{ pub salt: u64 }}",
            "",
            "@derive(Copy, Eq)",
            f"pub struct Mod{k:03d}StageB {{ pub salt: u64 }}",
            "",
            "@derive(Copy, Eq)",
            f"pub struct Mod{k:03d}StageC {{ pub salt: u64 }}",
            "",
            f"impl app.core.Stage for Mod{k:03d}StageA {{",
            "    @overflow(wrap)",
            f"    fn apply(s: Mod{k:03d}StageA, x: u64, ctx: app.core.Context) -> u64 {{",
            "        app.core.mix64(x + s.salt + app.core.kind_weight(ctx.kind))",
            "    }",
            f"    fn tag(_s: Mod{k:03d}StageA) -> u64 {{ {k * 3 + 1} }}",
            "}",
            "",
            f"impl app.core.Stage for Mod{k:03d}StageB {{",
            "    @overflow(wrap)",
            f"    fn apply(s: Mod{k:03d}StageB, x: u64, ctx: app.core.Context) -> u64 {{",
            "        app.core.mix64((x ^ s.salt) + (ctx.flags & 0xff) + ctx.epoch)",
            "    }",
            f"    fn tag(_s: Mod{k:03d}StageB) -> u64 {{ {k * 3 + 2} }}",
            "}",
            "",
            f"impl app.core.Stage for Mod{k:03d}StageC {{",
            "    @overflow(wrap)",
            f"    fn apply(s: Mod{k:03d}StageC, x: u64, ctx: app.core.Context) -> u64 {{",
            "        app.core.mix64(x * (s.salt | 1) + ctx.seed)",
            "    }",
            f"    fn tag(_s: Mod{k:03d}StageC) -> u64 {{ {k * 3 + 3} }}",
            "}",
            "",
            f"pub fn stage_a() -> Mod{k:03d}StageA {{ Mod{k:03d}StageA {{ salt: 0x{ref_stage_a_salt(k):016x} }} }}",
            f"pub fn stage_b() -> Mod{k:03d}StageB {{ Mod{k:03d}StageB {{ salt: 0x{ref_stage_b_salt(k):016x} }} }}",
            f"pub fn stage_c() -> Mod{k:03d}StageC {{ Mod{k:03d}StageC {{ salt: 0x{ref_stage_c_salt(k):016x} }} }}",
            "",
            "@derive(Copy, Eq)",
            f"pub enum Mod{k:03d}Action {{",
            "    Alpha",
            "    Beta",
            "    Gamma",
            "    Delta",
            "}",
            "",
            "@derive(Copy, Eq)",
            f"pub struct Mod{k:03d}Input {{",
            "    pub base: u64",
            "    pub delta: u64",
            f"    pub action: Mod{k:03d}Action",
            "}",
            "",
            "@derive(Copy, Eq)",
            f"pub struct Mod{k:03d}State {{",
            "    pub a: u64",
            "    pub b: u64",
            "    pub c: u64",
            "    pub steps: u64",
            "}",
            "",
            "@derive(Copy, Eq)",
            f"pub struct Mod{k:03d}Output {{",
            "    pub record: app.core.Record",
            "    pub score: u64",
            "}",
            "",
            f"fn action_from_u64(v: u64) -> Mod{k:03d}Action {{",
            "    let rem = v % 4",
            f"    if rem == 0 {{ return Mod{k:03d}Action.Alpha }}",
            f"    if rem == 1 {{ return Mod{k:03d}Action.Beta }}",
            f"    if rem == 2 {{ return Mod{k:03d}Action.Gamma }}",
            f"    Mod{k:03d}Action.Delta",
            "}",
            "",
            "@overflow(wrap)",
            f"fn action_weight(a: Mod{k:03d}Action, shift: u64) -> u64 {{",
            "    let av: u64 = match a {",
            f"        Mod{k:03d}Action.Alpha => 0",
            f"        Mod{k:03d}Action.Beta => 1",
            f"        Mod{k:03d}Action.Gamma => 2",
            f"        Mod{k:03d}Action.Delta => 3",
            "    }",
            "    let idx = (av + shift) % 4",
            "    if idx == 0 { return 3 }",
            "    if idx == 1 { return 7 }",
            "    if idx == 2 { return 13 }",
            "    19",
            "}",
            "",
        ]

        for j in range(num_funcs):
            kc = step_const(k, j)
            lines.append("@overflow(wrap)")
            lines.append(f"fn step_{j:02d}(s: Mod{k:03d}State, inp: Mod{k:03d}Input) -> Mod{k:03d}State {{")
            lines.append(f"    let kc: u64 = 0x{kc:016x}")
            lines.append(f"    let act_w = action_weight(inp.action, {j})")
            lines.append("    let a = s.a")
            lines.append("    let b = s.b")
            lines.append("    let c = s.c")
            if j % 3 == 0:
                lines.append("    a = app.core.mix64(a + kc + inp.delta)")
                lines.append("    b = (b ^ a) + act_w")
                lines.append(f"    c = c + (a >> {j % 13})")
            elif j % 3 == 1:
                lines.append("    for r in 0u64..4u64 {")
                lines.append("        a = a + app.core.mix64(b ^ kc ^ r)")
                lines.append("        b = b + act_w + r")
                lines.append("    }")
                lines.append("    c = c ^ a ^ b")
            else:
                lines.append("    if ((a ^ b) & 1) == 0 {")
                lines.append("        a = a + (b * act_w) + kc")
                lines.append("    } else {")
                lines.append("        b = b + (a * act_w) + kc")
                lines.append("    }")
                lines.append("    c = app.core.mix64(c + a + b + kc)")
            lines.append(f"    Mod{k:03d}State {{ a, b, c, steps: s.steps + 1 }}")
            lines.append("}")
            lines.append("")

        lines.extend([
            "@overflow(wrap)",
            "pub fn score_local(ctx: app.core.Context) -> app.core.Record {",
        ])
        if k == mid_mod:
            lines.append("    // MID_BODY_EDIT_MARKER")
        lines.extend([
            f"    let action = action_from_u64(ctx.seed + ctx.epoch + {k})",
            f"    let base = app.core.mix64(ctx.seed ^ ({k}u64 * app.core.GAMMA))",
            f"    let delta = app.core.kind_weight(ctx.kind) + (ctx.flags & 0xff) + {k}",
            f"    let inp = Mod{k:03d}Input {{ base, delta, action }}",
            f"    let s = Mod{k:03d}State {{",
            "        a: base",
            "        b: delta ^ app.core.GAMMA",
            "        c: ctx.epoch + app.core.kind_weight(ctx.kind)",
            "        steps: 0",
            "    }",
        ])
        for j in range(num_funcs):
            lines.append(f"    s = step_{j:02d}(s, inp)")
        lines.extend([
            "    let checksum = app.core.mix64(s.a ^ app.core.mix64(s.b + s.c + s.steps + app.core.CORE_REV))",
            f"    app.core.Record {{ id: {k}, weight: s.a & 0xffff, tag: s.b & 0xffff, checksum }}",
            "}",
            "",
        ])
        lines.extend([
            "@overflow(wrap)",
            f"pub fn evaluate(ctx: app.core.Context) -> Mod{k:03d}Output {{",
        ])
        if k == leaf_mod:
            lines.append("    // LEAF_EDIT_MARKER")
        lines.extend([
            "    let rec = score_local(ctx)",
            "    let sa = stage_a()",
            "    let sb = stage_b()",
            "    let sc = stage_c()",
            "    let p1 = app.core.run_pipeline(app.core.Pipeline { s1: sa, s2: sb, s3: sc }, ctx, rec.checksum)",
            "    let p2 = app.core.run_pipeline(app.core.Pipeline { s1: sb, s2: sc, s3: sa }, ctx, rec.checksum ^ app.core.GAMMA)",
            "    let p3 = app.core.run_pipeline(app.core.Pipeline { s1: sc, s2: sa, s3: sb }, ctx, rec.checksum + 1)",
            "    rec = app.core.combine_record(rec, p1)",
            "    rec = app.core.combine_record(rec, p2)",
            "    rec = app.core.combine_record(rec, p3)",
        ])
        for d in deps:
            lines.extend([
                f"    let dep_ctx_{d} = app.core.Context {{",
                f"        seed: app.core.mix64(ctx.seed + {d + 1})",
                "        epoch: ctx.epoch + 1",
                f"        kind: app.core.kind_from_u64(app.core.kind_to_u64(ctx.kind) + {d})",
                f"        flags: ctx.flags ^ {d}",
                "    }",
                f"    let dep_rec_{d} = app.mod_{d:03d}.score_local(dep_ctx_{d})",
                f"    rec = app.core.combine_record(rec, dep_rec_{d})",
                f"    let dp_{d} = app.core.run_pipeline(app.core.Pipeline {{ s1: sa, s2: app.mod_{d:03d}.stage_a(), s3: sc }}, dep_ctx_{d}, dep_rec_{d}.checksum)",
                f"    rec = app.core.combine_record(rec, dp_{d})",
            ])
        lines.extend([
            f"    let score = app.core.mix64(rec.checksum + rec.weight + rec.tag + {k})",
            f"    Mod{k:03d}Output {{ record: rec, score }}",
            "}",
            "",
            f'test "mod_{k:03d}_deterministic" {{',
            f"    let ctx = app.core.Context {{ seed: 42 + {k}, epoch: 1, kind: app.core.EventKind.Create, flags: {k} }}",
            "    let a = evaluate(ctx)",
            "    let b = evaluate(ctx)",
            "    assert a == b",
            "    assert a.record.checksum != 0",
            "}",
        ])
        (out_dir / f"mod_{k:03d}.blood").write_text("\n".join(lines) + "\n", encoding="utf-8")

    # 3. main.blood
    main_lines = [
        "namespace app.main",
        "",
        "fn parse_seed() -> u64 needs { std.sys.Env } {",
        "    let args = std.os.args()",
        "    let i: u64 = 0",
        "    while i + 1 < args.len() {",
        '        if args[i] == "--seed" {',
        f"            return std.num.parse_u64(args[i + 1]) catch {{ _ => {DEFAULT_SEED} }}",
        "        }",
        "        i += 1",
        "    }",
        f"    {DEFAULT_SEED}",
        "}",
        "",
        "fn parse_rounds() -> u64 needs { std.sys.Env } {",
        "    let args = std.os.args()",
        "    let i: u64 = 0",
        "    while i + 1 < args.len() {",
        '        if args[i] == "--rounds" {',
        f"            return std.num.parse_u64(args[i + 1]) catch {{ _ => {DEFAULT_ROUNDS} }}",
        "        }",
        "        i += 1",
        "    }",
        f"    {DEFAULT_ROUNDS}",
        "}",
        "",
    ]
    chunk_size = 16
    num_chunks = (num_modules + chunk_size - 1) // chunk_size
    for ci in range(num_chunks):
        start = ci * chunk_size
        end = min(start + chunk_size, num_modules)
        main_lines.extend([
            "@overflow(wrap)",
            f"fn run_chunk_{ci:02d}(summary_in: app.core.Summary, seed: u64, r: u64) -> app.core.Summary {{",
            "    let summary = summary_in",
        ])
        for k in range(start, end):
            main_lines.extend([
                f"    let ctx_{k} = app.core.Context {{",
                f"        seed: app.core.mix64(seed + (r * 1009) + {k * 37})",
                "        epoch: r",
                f"        kind: app.core.kind_from_u64(r + {k})",
                f"        flags: (r << 8) | ({k} & 0xff)",
                "    }",
                f"    let out_{k} = app.mod_{k:03d}.evaluate(ctx_{k})",
                f"    summary = app.core.fold_summary(summary, out_{k}.record, out_{k}.score)",
            ])
        main_lines.extend([
            "    summary",
            "}",
            "",
        ])
    main_lines.extend([
        "@overflow(wrap)",
        "fn run_all(seed: u64, rounds: u64) -> u64 {",
        "    let summary = app.core.Summary {",
        "        acc: app.core.mix64(seed ^ app.core.GAMMA)",
        "        count: 0",
        "        max_val: 0",
        "        min_val: std.u64.MAX",
        "    }",
        "    for r in 0u64..rounds {",
    ])
    for ci in range(num_chunks):
        main_lines.append(f"        summary = run_chunk_{ci:02d}(summary, seed, r)")
    main_lines.extend([
        "    }",
        "    app.core.mix64(summary.acc ^ summary.count ^ summary.max_val ^ summary.min_val)",
        "}",
        "",
        "pub fn main() {",
        "    provide { std.sys.Host } {",
        "        let seed = parse_seed()",
        "        let rounds = parse_rounds()",
        "        let final_checksum = run_all(seed, rounds)",
        f'        let _ = std.sys.Stdio.write_out("{{\\"modules\\":{num_modules},\\"rounds\\":$rounds,\\"checksum\\":$final_checksum}}\\n") catch {{ _ => () }}',
        "    }",
        "}",
    ])
    (out_dir / "main.blood").write_text("\n".join(main_lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# Go emitter
# ---------------------------------------------------------------------------


def emit_go(out_dir: Path, num_modules: int, num_funcs: int) -> None:
    if out_dir.exists():
        for child in out_dir.iterdir():
            if child.name.startswith("bin"):
                continue
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
    out_dir.mkdir(parents=True, exist_ok=True)

    (out_dir / "go.mod").write_text("module scaleapp\n\ngo 1.24\n", encoding="utf-8")

    # 1. internal/core/core.go
    core_dir = out_dir / "internal" / "core"
    core_dir.mkdir(parents=True, exist_ok=True)
    (core_dir / "core.go").write_text(
        """package core

const (
	Gamma   uint64 = 0x9e3779b97f4a7c15
	Mul1    uint64 = 0xbf58476d1ce4e5b9
	Mul2    uint64 = 0x94d049bb133111eb
	CoreRev uint64 = 1 // CORE_EDIT_MARKER
)

type EventKind uint8

const (
	EventCreate EventKind = 0
	EventUpdate EventKind = 1
	EventDelete EventKind = 2
	EventAudit  EventKind = 3
	EventSync   EventKind = 4
	EventFlush  EventKind = 5
)

type Context struct {
	Seed  uint64
	Epoch uint64
	Kind  EventKind
	Flags uint64
	// CORE_TYPE_EDIT_MARKER
}

type Record struct {
	ID       uint64
	Weight   uint64
	Tag      uint64
	Checksum uint64
}

type Summary struct {
	Acc    uint64
	Count  uint64
	MaxVal uint64
	MinVal uint64
}

//go:noinline
func Mix64(x uint64) uint64 {
	// CORE_BODY_EDIT_MARKER
	z := x
	z = (z ^ (z >> 30)) * Mul1
	z = (z ^ (z >> 27)) * Mul2
	return z ^ (z >> 31)
}

func KindWeight(k EventKind) uint64 {
	switch k {
	case EventCreate:
		return 11
	case EventUpdate:
		return 23
	case EventDelete:
		return 37
	case EventAudit:
		return 53
	case EventSync:
		return 71
	default:
		return 97
	}
}

func KindFromU64(v uint64) EventKind {
	switch v % 6 {
	case 0:
		return EventCreate
	case 1:
		return EventUpdate
	case 2:
		return EventDelete
	case 3:
		return EventAudit
	case 4:
		return EventSync
	default:
		return EventFlush
	}
}

func CombineRecord(a, b Record) Record {
	id := a.ID ^ Mix64(b.ID+Gamma)
	weight := a.Weight + b.Weight
	tag := (a.Tag ^ b.Tag) + (a.Tag & b.Tag)
	checksum := Mix64(a.Checksum + Mix64(b.Checksum^weight))
	return Record{ID: id, Weight: weight, Tag: tag, Checksum: checksum}
}

func FoldSummary(s Summary, r Record, score uint64) Summary {
	acc := Mix64(s.Acc ^ r.Checksum ^ score)
	count := s.Count + 1
	maxVal := s.MaxVal
	if r.Checksum > maxVal {
		maxVal = r.Checksum
	}
	minVal := s.MinVal
	if r.Checksum < minVal {
		minVal = r.Checksum
	}
	return Summary{Acc: acc, Count: count, MaxVal: maxVal, MinVal: minVal}
}

type Stage interface {
	Apply(x uint64, ctx Context) uint64
	Tag() uint64
}

type Pipeline[A Stage, B Stage, C Stage] struct {
	S1 A
	S2 B
	S3 C
}

//go:noinline
func RunPipeline[A Stage, B Stage, C Stage](p Pipeline[A, B, C], ctx Context, initSeed uint64) Record {
	t1 := p.S1.Tag()
	t2 := p.S2.Tag()
	t3 := p.S3.Tag()
	v0 := Mix64(initSeed ^ t1)
	v1 := p.S1.Apply(v0, ctx)
	v2 := p.S2.Apply(v1^t2, ctx)
	v3 := p.S3.Apply(v2^t3, ctx)
	v4 := p.S1.Apply(Mix64(v3^v1), ctx)
	v5 := p.S2.Apply(Mix64(v4^v2), ctx)
	v6 := p.S3.Apply(Mix64(v5^v0), ctx)
	checksum := Mix64(v6 ^ Mix64(v4+v5+t1+t2+t3))
	return Record{ID: t1 ^ t2 ^ t3, Weight: v4 & 0xffff, Tag: v5 & 0xffff, Checksum: checksum}
}
""",
        encoding="utf-8",
    )

    mid_mod = num_modules // 2
    leaf_mod = num_modules - 1

    # 2. internal/modNNN/mod.go + mod_test.go
    for k in range(num_modules):
        deps = mod_deps(k)
        mdir = out_dir / "internal" / f"mod{k:03d}"
        mdir.mkdir(parents=True, exist_ok=True)

        imports = ['"scaleapp/internal/core"'] + [f'"scaleapp/internal/mod{d:03d}"' for d in deps]
        imp_block = "\n\t".join(imports)

        lines: list[str] = [
            f"package mod{k:03d}",
            "",
            "import (",
            f"\t{imp_block}",
            ")",
            "",
            "type StageA struct{ Salt uint64 }",
            "type StageB struct{ Salt uint64 }",
            "type StageC struct{ Salt uint64 }",
            "",
            "//go:noinline",
            "func (s StageA) Apply(x uint64, ctx core.Context) uint64 {",
            "\treturn core.Mix64(x + s.Salt + core.KindWeight(ctx.Kind))",
            "}",
            f"func (s StageA) Tag() uint64 {{ return {k * 3 + 1} }}",
            "",
            "//go:noinline",
            "func (s StageB) Apply(x uint64, ctx core.Context) uint64 {",
            "\treturn core.Mix64((x ^ s.Salt) + (ctx.Flags & 0xff) + ctx.Epoch)",
            "}",
            f"func (s StageB) Tag() uint64 {{ return {k * 3 + 2} }}",
            "",
            "//go:noinline",
            "func (s StageC) Apply(x uint64, ctx core.Context) uint64 {",
            "\treturn core.Mix64(x*(s.Salt|1) + ctx.Seed)",
            "}",
            f"func (s StageC) Tag() uint64 {{ return {k * 3 + 3} }}",
            "",
            f"func NewStageA() StageA {{ return StageA{{Salt: 0x{ref_stage_a_salt(k):016x}}} }}",
            f"func NewStageB() StageB {{ return StageB{{Salt: 0x{ref_stage_b_salt(k):016x}}} }}",
            f"func NewStageC() StageC {{ return StageC{{Salt: 0x{ref_stage_c_salt(k):016x}}} }}",
            "",
            "type Action uint8",
            "",
            "const (",
            "\tActionAlpha Action = 0",
            "\tActionBeta  Action = 1",
            "\tActionGamma Action = 2",
            "\tActionDelta Action = 3",
            ")",
            "",
            "type Input struct {",
            "\tBase   uint64",
            "\tDelta  uint64",
            "\tAction Action",
            "}",
            "",
            "type State struct {",
            "\tA     uint64",
            "\tB     uint64",
            "\tC     uint64",
            "\tSteps uint64",
            "}",
            "",
            "type Output struct {",
            "\tRecord core.Record",
            "\tScore  uint64",
            "}",
            "",
            "func actionFromU64(v uint64) Action {",
            "\tswitch v % 4 {",
            "\tcase 0:",
            "\t\treturn ActionAlpha",
            "\tcase 1:",
            "\t\treturn ActionBeta",
            "\tcase 2:",
            "\t\treturn ActionGamma",
            "\tdefault:",
            "\t\treturn ActionDelta",
            "\t}",
            "}",
            "",
            "func actionWeight(a Action, shift uint64) uint64 {",
            "\tswitch (uint64(a) + shift) % 4 {",
            "\tcase 0:",
            "\t\treturn 3",
            "\tcase 1:",
            "\t\treturn 7",
            "\tcase 2:",
            "\t\treturn 13",
            "\tdefault:",
            "\t\treturn 19",
            "\t}",
            "}",
            "",
        ]

        for j in range(num_funcs):
            kc = step_const(k, j)
            lines.append("//go:noinline")
            lines.append(f"func step{j:02d}(s State, inp Input) State {{")
            lines.append(f"\tconst kc uint64 = 0x{kc:016x}")
            lines.append(f"\tactW := actionWeight(inp.Action, {j})")
            if j % 3 == 0:
                lines.append("\ts.A = core.Mix64(s.A + kc + inp.Delta)")
                lines.append("\ts.B = (s.B ^ s.A) + actW")
                lines.append(f"\ts.C = s.C + (s.A >> {j % 13})")
            elif j % 3 == 1:
                lines.append("\tfor r := uint64(0); r < 4; r++ {")
                lines.append("\t\ts.A = s.A + core.Mix64(s.B^kc^r)")
                lines.append("\t\ts.B = s.B + actW + r")
                lines.append("\t}")
                lines.append("\ts.C = s.C ^ s.A ^ s.B")
            else:
                lines.append("\tif ((s.A ^ s.B) & 1) == 0 {")
                lines.append("\t\ts.A = s.A + s.B*actW + kc")
                lines.append("\t} else {")
                lines.append("\t\ts.B = s.B + s.A*actW + kc")
                lines.append("\t}")
                lines.append("\ts.C = core.Mix64(s.C + s.A + s.B + kc)")
            lines.append("\ts.Steps++")
            lines.append("\treturn s")
            lines.append("}")
            lines.append("")

        lines.extend([
            "//go:noinline",
            "func ScoreLocal(ctx core.Context) core.Record {",
        ])
        if k == mid_mod:
            lines.append("\t// MID_BODY_EDIT_MARKER")
        lines.extend([
            f"\taction := actionFromU64(ctx.Seed + ctx.Epoch + {k})",
            f"\tbase := core.Mix64(ctx.Seed ^ 0x{u64(k * GAMMA):016x})",
            f"\tdelta := core.KindWeight(ctx.Kind) + (ctx.Flags & 0xff) + {k}",
            "\tinp := Input{Base: base, Delta: delta, Action: action}",
            "\ts := State{",
            "\t\tA:     base,",
            "\t\tB:     delta ^ core.Gamma,",
            "\t\tC:     ctx.Epoch + core.KindWeight(ctx.Kind),",
            "\t\tSteps: 0,",
            "\t}",
        ])
        for j in range(num_funcs):
            lines.append(f"\ts = step{j:02d}(s, inp)")
        lines.extend([
            "\tchecksum := core.Mix64(s.A ^ core.Mix64(s.B+s.C+s.Steps+core.CoreRev))",
            f"\treturn core.Record{{ID: {k}, Weight: s.A & 0xffff, Tag: s.B & 0xffff, Checksum: checksum}}",
            "}",
            "",
        ])
        lines.extend([
            "//go:noinline",
            "func Evaluate(ctx core.Context) Output {",
        ])
        if k == leaf_mod:
            lines.append("\t// LEAF_EDIT_MARKER")
        lines.extend([
            "\trec := ScoreLocal(ctx)",
            "\tsa := NewStageA()",
            "\tsb := NewStageB()",
            "\tsc := NewStageC()",
            "\tp1 := core.RunPipeline(core.Pipeline[StageA, StageB, StageC]{S1: sa, S2: sb, S3: sc}, ctx, rec.Checksum)",
            "\tp2 := core.RunPipeline(core.Pipeline[StageB, StageC, StageA]{S1: sb, S2: sc, S3: sa}, ctx, rec.Checksum^core.Gamma)",
            "\tp3 := core.RunPipeline(core.Pipeline[StageC, StageA, StageB]{S1: sc, S2: sa, S3: sb}, ctx, rec.Checksum+1)",
            "\trec = core.CombineRecord(rec, p1)",
            "\trec = core.CombineRecord(rec, p2)",
            "\trec = core.CombineRecord(rec, p3)",
        ])
        for d in deps:
            lines.extend([
                f"\tdepCtx{d} := core.Context{{",
                f"\t\tSeed:  core.Mix64(ctx.Seed + {d + 1}),",
                "\t\tEpoch: ctx.Epoch + 1,",
                f"\t\tKind:  core.KindFromU64(uint64(ctx.Kind) + {d}),",
                f"\t\tFlags: ctx.Flags ^ {d},",
                "\t}",
                f"\tdepRec{d} := mod{d:03d}.ScoreLocal(depCtx{d})",
                f"\trec = core.CombineRecord(rec, depRec{d})",
                f"\tdp{d} := core.RunPipeline(core.Pipeline[StageA, mod{d:03d}.StageA, StageC]{{S1: sa, S2: mod{d:03d}.NewStageA(), S3: sc}}, depCtx{d}, depRec{d}.Checksum)",
                f"\trec = core.CombineRecord(rec, dp{d})",
            ])
        lines.extend([
            f"\tscore := core.Mix64(rec.Checksum + rec.Weight + rec.Tag + {k})",
            "\treturn Output{Record: rec, Score: score}",
            "}",
        ])
        (mdir / "mod.go").write_text("\n".join(lines) + "\n", encoding="utf-8")

        (mdir / "mod_test.go").write_text(
            f"""package mod{k:03d}

import (
	"scaleapp/internal/core"
	"testing"
)

func TestMod{k:03d}Deterministic(t *testing.T) {{
	ctx := core.Context{{Seed: 42 + {k}, Epoch: 1, Kind: core.EventCreate, Flags: {k}}}
	a := Evaluate(ctx)
	b := Evaluate(ctx)
	if a != b {{
		t.Fatalf("non-deterministic: %+v != %+v", a, b)
	}}
	if a.Record.Checksum == 0 {{
		t.Fatal("unexpected zero checksum")
	}}
}}
""",
            encoding="utf-8",
        )

    # 3. cmd/app/main.go
    cmd_dir = out_dir / "cmd" / "app"
    cmd_dir.mkdir(parents=True, exist_ok=True)
    main_imports = ['"flag"', '"fmt"', '"math"', '"scaleapp/internal/core"'] + [
        f'"scaleapp/internal/mod{k:03d}"' for k in range(num_modules)
    ]
    main_lines = [
        "package main",
        "",
        "import (",
        "\t" + "\n\t".join(main_imports),
        ")",
        "",
    ]
    chunk_size = 16
    num_chunks = (num_modules + chunk_size - 1) // chunk_size
    for ci in range(num_chunks):
        start = ci * chunk_size
        end = min(start + chunk_size, num_modules)
        main_lines.extend([
            "//go:noinline",
            f"func runChunk{ci:02d}(summary core.Summary, seed uint64, r uint64) core.Summary {{",
        ])
        for k in range(start, end):
            main_lines.extend([
                f"\tout{k} := mod{k:03d}.Evaluate(core.Context{{",
                f"\t\tSeed:  core.Mix64(seed + r*1009 + {k * 37}),",
                "\t\tEpoch: r,",
                f"\t\tKind:  core.KindFromU64(r + {k}),",
                f"\t\tFlags: (r << 8) | ({k} & 0xff),",
                "\t})",
                f"\tsummary = core.FoldSummary(summary, out{k}.Record, out{k}.Score)",
            ])
        main_lines.extend([
            "\treturn summary",
            "}",
            "",
        ])
    main_lines.extend([
        "func main() {",
        f'\tseed := flag.Uint64("seed", {DEFAULT_SEED}, "seed")',
        f'\trounds := flag.Uint64("rounds", {DEFAULT_ROUNDS}, "rounds")',
        "\tflag.Parse()",
        "",
        "\tsummary := core.Summary{",
        "\t\tAcc:    core.Mix64(*seed ^ core.Gamma),",
        "\t\tCount:  0,",
        "\t\tMaxVal: 0,",
        "\t\tMinVal: math.MaxUint64,",
        "\t}",
        "\tfor r := uint64(0); r < *rounds; r++ {",
    ])
    for ci in range(num_chunks):
        main_lines.append(f"\t\tsummary = runChunk{ci:02d}(summary, *seed, r)")
    main_lines.extend([
        "\t}",
        "\tfinalChecksum := core.Mix64(summary.Acc ^ summary.Count ^ summary.MaxVal ^ summary.MinVal)",
        f'\tfmt.Printf("{{\\"modules\\":{num_modules},\\"rounds\\":%d,\\"checksum\\":%d}}\\n", *rounds, finalChecksum)',
        "}",
    ])
    (cmd_dir / "main.go").write_text("\n".join(main_lines) + "\n", encoding="utf-8")


# ---------------------------------------------------------------------------
# C++20 emitter (shared by Fil-C and ftlc, incremental Makefile)
# ---------------------------------------------------------------------------


def emit_cpp(out_dir: Path, num_modules: int, num_funcs: int) -> None:
    if out_dir.exists():
        for child in out_dir.iterdir():
            if child.name.startswith(("bin-", "obj-")):
                continue
            if child.is_dir():
                shutil.rmtree(child)
            else:
                child.unlink()
    src_dir = out_dir / "src"
    src_dir.mkdir(parents=True, exist_ok=True)

    # 1. src/core.hpp & src/core.cpp
    (src_dir / "core.hpp").write_text(
        """#pragma once

#include <cstdint>

namespace core {

inline constexpr uint64_t GAMMA = 0x9e3779b97f4a7c15ULL;
inline constexpr uint64_t MUL1 = 0xbf58476d1ce4e5b9ULL;
inline constexpr uint64_t MUL2 = 0x94d049bb133111ebULL;
inline constexpr uint64_t CORE_REV = 1; // CORE_EDIT_MARKER

enum class EventKind : uint8_t {
    Create = 0,
    Update = 1,
    Delete = 2,
    Audit = 3,
    Sync = 4,
    Flush = 5,
};

struct Context {
    uint64_t seed;
    uint64_t epoch;
    EventKind kind;
    uint64_t flags;
};

struct Record {
    uint64_t id;
    uint64_t weight;
    uint64_t tag;
    uint64_t checksum;
};

struct Summary {
    uint64_t acc;
    uint64_t count;
    uint64_t max_val;
    uint64_t min_val;
};

uint64_t mix64(uint64_t x);
uint64_t kind_weight(EventKind k);
EventKind kind_from_u64(uint64_t v);
Record combine_record(Record a, Record b);
Summary fold_summary(Summary s, Record r, uint64_t score);

template <typename A, typename B, typename C>
struct Pipeline {
    A s1;
    B s2;
    C s3;
};

template <typename A, typename B, typename C>
__attribute__((noinline))
Record run_pipeline(Pipeline<A, B, C> p, Context ctx, uint64_t init_seed) {
    uint64_t t1 = p.s1.tag();
    uint64_t t2 = p.s2.tag();
    uint64_t t3 = p.s3.tag();
    uint64_t v0 = mix64(init_seed ^ t1);
    uint64_t v1 = p.s1.apply(v0, ctx);
    uint64_t v2 = p.s2.apply(v1 ^ t2, ctx);
    uint64_t v3 = p.s3.apply(v2 ^ t3, ctx);
    uint64_t v4 = p.s1.apply(mix64(v3 ^ v1), ctx);
    uint64_t v5 = p.s2.apply(mix64(v4 ^ v2), ctx);
    uint64_t v6 = p.s3.apply(mix64(v5 ^ v0), ctx);
    uint64_t checksum = mix64(v6 ^ mix64(v4 + v5 + t1 + t2 + t3));
    return Record{t1 ^ t2 ^ t3, v4 & 0xffffULL, v5 & 0xffffULL, checksum};
}

} // namespace core
""",
        encoding="utf-8",
    )

    (src_dir / "core.cpp").write_text(
        """#include "core.hpp"

namespace core {

__attribute__((noinline))
uint64_t mix64(uint64_t x) {
    // CORE_BODY_EDIT_MARKER
    uint64_t z = x;
    z = (z ^ (z >> 30)) * MUL1;
    z = (z ^ (z >> 27)) * MUL2;
    return z ^ (z >> 31);
}

uint64_t kind_weight(EventKind k) {
    switch (k) {
        case EventKind::Create: return 11;
        case EventKind::Update: return 23;
        case EventKind::Delete: return 37;
        case EventKind::Audit:  return 53;
        case EventKind::Sync:   return 71;
        case EventKind::Flush:  return 97;
    }
    return 97;
}

EventKind kind_from_u64(uint64_t v) {
    switch (v % 6) {
        case 0: return EventKind::Create;
        case 1: return EventKind::Update;
        case 2: return EventKind::Delete;
        case 3: return EventKind::Audit;
        case 4: return EventKind::Sync;
        default: return EventKind::Flush;
    }
}

Record combine_record(Record a, Record b) {
    uint64_t id = a.id ^ mix64(b.id + GAMMA);
    uint64_t weight = a.weight + b.weight;
    uint64_t tag = (a.tag ^ b.tag) + (a.tag & b.tag);
    uint64_t checksum = mix64(a.checksum + mix64(b.checksum ^ weight));
    return Record{id, weight, tag, checksum};
}

Summary fold_summary(Summary s, Record r, uint64_t score) {
    uint64_t acc = mix64(s.acc ^ r.checksum ^ score);
    uint64_t count = s.count + 1;
    uint64_t max_val = r.checksum > s.max_val ? r.checksum : s.max_val;
    uint64_t min_val = r.checksum < s.min_val ? r.checksum : s.min_val;
    return Summary{acc, count, max_val, min_val};
}

} // namespace core
""",
        encoding="utf-8",
    )

    mid_mod = num_modules // 2
    leaf_mod = num_modules - 1

    # 2. src/mod_NNN.hpp & src/mod_NNN.cpp
    make_dep_rules: list[str] = []
    for k in range(num_modules):
        deps = mod_deps(k)
        (src_dir / f"mod_{k:03d}.hpp").write_text(
            f"""#pragma once

#include "core.hpp"

namespace mod_{k:03d} {{

enum class Action : uint8_t {{
    Alpha = 0,
    Beta = 1,
    Gamma = 2,
    Delta = 3,
}};

struct Input {{
    uint64_t base;
    uint64_t delta;
    Action action;
}};

struct State {{
    uint64_t a;
    uint64_t b;
    uint64_t c;
    uint64_t steps;
}};

struct Output {{
    core::Record record;
    uint64_t score;
}};

struct StageA {{
    uint64_t salt;
    __attribute__((noinline)) uint64_t apply(uint64_t x, core::Context ctx) const {{
        return core::mix64(x + salt + core::kind_weight(ctx.kind));
    }}
    uint64_t tag() const {{ return {k * 3 + 1}ULL; }}
}};

struct StageB {{
    uint64_t salt;
    __attribute__((noinline)) uint64_t apply(uint64_t x, core::Context ctx) const {{
        return core::mix64((x ^ salt) + (ctx.flags & 0xffULL) + ctx.epoch);
    }}
    uint64_t tag() const {{ return {k * 3 + 2}ULL; }}
}};

struct StageC {{
    uint64_t salt;
    __attribute__((noinline)) uint64_t apply(uint64_t x, core::Context ctx) const {{
        return core::mix64(x * (salt | 1ULL) + ctx.seed);
    }}
    uint64_t tag() const {{ return {k * 3 + 3}ULL; }}
}};

inline StageA stage_a() {{ return StageA{{0x{ref_stage_a_salt(k):016x}ULL}}; }}
inline StageB stage_b() {{ return StageB{{0x{ref_stage_b_salt(k):016x}ULL}}; }}
inline StageC stage_c() {{ return StageC{{0x{ref_stage_c_salt(k):016x}ULL}}; }}

core::Record score_local(core::Context ctx);
Output evaluate(core::Context ctx);

}} // namespace mod_{k:03d}
""",
            encoding="utf-8",
        )

        inc_lines = [f'#include "mod_{k:03d}.hpp"'] + [f'#include "mod_{d:03d}.hpp"' for d in deps]
        cpp_lines: list[str] = inc_lines + [
            "",
            f"namespace mod_{k:03d} {{",
            "",
            "static Action action_from_u64(uint64_t v) {",
            "    switch (v % 4) {",
            "        case 0: return Action::Alpha;",
            "        case 1: return Action::Beta;",
            "        case 2: return Action::Gamma;",
            "        default: return Action::Delta;",
            "    }",
            "}",
            "",
            "static uint64_t action_weight(Action a, uint64_t shift) {",
            "    switch ((static_cast<uint64_t>(a) + shift) % 4) {",
            "        case 0: return 3;",
            "        case 1: return 7;",
            "        case 2: return 13;",
            "        default: return 19;",
            "    }",
            "}",
            "",
        ]

        for j in range(num_funcs):
            kc = step_const(k, j)
            cpp_lines.append("__attribute__((noinline))")
            cpp_lines.append(f"static State step_{j:02d}(State s, Input inp) {{")
            cpp_lines.append(f"    const uint64_t kc = 0x{kc:016x}ULL;")
            cpp_lines.append(f"    uint64_t act_w = action_weight(inp.action, {j});")
            if j % 3 == 0:
                cpp_lines.append("    s.a = core::mix64(s.a + kc + inp.delta);")
                cpp_lines.append("    s.b = (s.b ^ s.a) + act_w;")
                cpp_lines.append(f"    s.c = s.c + (s.a >> {j % 13});")
            elif j % 3 == 1:
                cpp_lines.append("    for (uint64_t r = 0; r < 4; ++r) {")
                cpp_lines.append("        s.a = s.a + core::mix64(s.b ^ kc ^ r);")
                cpp_lines.append("        s.b = s.b + act_w + r;")
                cpp_lines.append("    }")
                cpp_lines.append("    s.c = s.c ^ s.a ^ s.b;")
            else:
                cpp_lines.append("    if (((s.a ^ s.b) & 1ULL) == 0ULL) {")
                cpp_lines.append("        s.a = s.a + s.b * act_w + kc;")
                cpp_lines.append("    } else {")
                cpp_lines.append("        s.b = s.b + s.a * act_w + kc;")
                cpp_lines.append("    }")
                cpp_lines.append("    s.c = core::mix64(s.c + s.a + s.b + kc);")
            cpp_lines.append("    s.steps += 1;")
            cpp_lines.append("    return s;")
            cpp_lines.append("}")
            cpp_lines.append("")

        cpp_lines.extend([
            "__attribute__((noinline))",
            "core::Record score_local(core::Context ctx) {",
        ])
        if k == mid_mod:
            cpp_lines.append("    // MID_BODY_EDIT_MARKER")
        cpp_lines.extend([
            f"    Action action = action_from_u64(ctx.seed + ctx.epoch + {k}ULL);",
            f"    uint64_t base = core::mix64(ctx.seed ^ 0x{u64(k * GAMMA):016x}ULL);",
            f"    uint64_t delta = core::kind_weight(ctx.kind) + (ctx.flags & 0xffULL) + {k}ULL;",
            "    Input inp{base, delta, action};",
            "    State s{base, delta ^ core::GAMMA, ctx.epoch + core::kind_weight(ctx.kind), 0};",
        ])
        for j in range(num_funcs):
            cpp_lines.append(f"    s = step_{j:02d}(s, inp);")
        cpp_lines.extend([
            "    uint64_t checksum = core::mix64(s.a ^ core::mix64(s.b + s.c + s.steps + core::CORE_REV));",
            f"    return core::Record{{{k}ULL, s.a & 0xffffULL, s.b & 0xffffULL, checksum}};",
            "}",
            "",
            "__attribute__((noinline))",
            "Output evaluate(core::Context ctx) {",
        ])
        if k == leaf_mod:
            cpp_lines.append("    // LEAF_EDIT_MARKER")
        cpp_lines.extend([
            "    core::Record rec = score_local(ctx);",
            "    StageA sa = stage_a();",
            "    StageB sb = stage_b();",
            "    StageC sc = stage_c();",
            "    core::Record p1 = core::run_pipeline(core::Pipeline<StageA, StageB, StageC>{sa, sb, sc}, ctx, rec.checksum);",
            "    core::Record p2 = core::run_pipeline(core::Pipeline<StageB, StageC, StageA>{sb, sc, sa}, ctx, rec.checksum ^ core::GAMMA);",
            "    core::Record p3 = core::run_pipeline(core::Pipeline<StageC, StageA, StageB>{sc, sa, sb}, ctx, rec.checksum + 1ULL);",
            "    rec = core::combine_record(rec, p1);",
            "    rec = core::combine_record(rec, p2);",
            "    rec = core::combine_record(rec, p3);",
        ])
        for d in deps:
            cpp_lines.extend([
                f"    core::Context dep_ctx_{d}{{",
                f"        core::mix64(ctx.seed + {d + 1}ULL),",
                "        ctx.epoch + 1,",
                f"        core::kind_from_u64(static_cast<uint64_t>(ctx.kind) + {d}ULL),",
                f"        ctx.flags ^ {d}ULL,",
                "    };",
                f"    core::Record dep_rec_{d} = mod_{d:03d}::score_local(dep_ctx_{d});",
                f"    rec = core::combine_record(rec, dep_rec_{d});",
                f"    core::Record dp_{d} = core::run_pipeline(core::Pipeline<StageA, mod_{d:03d}::StageA, StageC>{{sa, mod_{d:03d}::stage_a(), sc}}, dep_ctx_{d}, dep_rec_{d}.checksum);",
                f"    rec = core::combine_record(rec, dp_{d});",
            ])
        cpp_lines.extend([
            f"    uint64_t score = core::mix64(rec.checksum + rec.weight + rec.tag + {k}ULL);",
            "    return Output{rec, score};",
            "}",
            "",
            f"}} // namespace mod_{k:03d}",
        ])
        (src_dir / f"mod_{k:03d}.cpp").write_text("\n".join(cpp_lines) + "\n", encoding="utf-8")

        hdr_deps = " ".join(["src/core.hpp", f"src/mod_{k:03d}.hpp"] + [f"src/mod_{d:03d}.hpp" for d in deps])
        make_dep_rules.append(f"$(OBJDIR)/mod_{k:03d}.o: src/mod_{k:03d}.cpp {hdr_deps}")

    # 3. src/main.cpp (chunked into helper functions so Fil-C's per-function pass stays linear)
    main_incs = ["#include <cstdint>", "#include <cstdio>", "#include <cstdlib>", "#include <cstring>", '#include "core.hpp"'] + [
        f'#include "mod_{k:03d}.hpp"' for k in range(num_modules)
    ]
    chunk_size = 16
    num_chunks = (num_modules + chunk_size - 1) // chunk_size
    main_lines = main_incs + [""]
    for ci in range(num_chunks):
        start = ci * chunk_size
        end = min(start + chunk_size, num_modules)
        main_lines.append("__attribute__((noinline))")
        main_lines.append(f"static core::Summary run_chunk_{ci:02d}(core::Summary summary, uint64_t seed, uint64_t r) {{")
        for k in range(start, end):
            main_lines.extend([
                "    {",
                "        core::Context ctx{",
                f"            core::mix64(seed + r * 1009ULL + {k * 37}ULL),",
                "            r,",
                f"            core::kind_from_u64(r + {k}ULL),",
                f"            (r << 8) | ({k}ULL & 0xffULL),",
                "        };",
                f"        auto out = mod_{k:03d}::evaluate(ctx);",
                "        summary = core::fold_summary(summary, out.record, out.score);",
                "    }",
            ])
        main_lines.append("    return summary;")
        main_lines.append("}")
        main_lines.append("")

    main_lines.extend([
        "int main(int argc, char** argv) {",
        f"    uint64_t seed = {DEFAULT_SEED}ULL;",
        f"    uint64_t rounds = {DEFAULT_ROUNDS}ULL;",
        "    for (int i = 1; i + 1 < argc; ++i) {",
        '        if (std::strcmp(argv[i], "--seed") == 0) {',
        "            seed = std::strtoull(argv[++i], nullptr, 10);",
        '        } else if (std::strcmp(argv[i], "--rounds") == 0) {',
        "            rounds = std::strtoull(argv[++i], nullptr, 10);",
        "        }",
        "    }",
        "    core::Summary summary{core::mix64(seed ^ core::GAMMA), 0, 0, ~0ULL};",
        "    for (uint64_t r = 0; r < rounds; ++r) {",
    ])
    for ci in range(num_chunks):
        main_lines.append(f"        summary = run_chunk_{ci:02d}(summary, seed, r);")
    main_lines.extend([
        "    }",
        "    uint64_t final_checksum = core::mix64(summary.acc ^ summary.count ^ summary.max_val ^ summary.min_val);",
        f'    std::printf("{{\\"modules\\":{num_modules},\\"rounds\\":%llu,\\"checksum\\":%llu}}\\n",',
        "                static_cast<unsigned long long>(rounds),",
        "                static_cast<unsigned long long>(final_checksum));",
        "    return 0;",
        "}",
    ])
    (src_dir / "main.cpp").write_text("\n".join(main_lines) + "\n", encoding="utf-8")

    # 4. src/tests.cpp (chunked into helper functions)
    test_incs = ["#include <cstdint>", "#include <cstdio>", '#include "core.hpp"'] + [
        f'#include "mod_{k:03d}.hpp"' for k in range(num_modules)
    ]
    test_lines = test_incs + [""]
    for ci in range(num_chunks):
        start = ci * chunk_size
        end = min(start + chunk_size, num_modules)
        test_lines.append("__attribute__((noinline))")
        test_lines.append(f"static int test_chunk_{ci:02d}() {{")
        for k in range(start, end):
            test_lines.extend([
                "    {",
                f"        core::Context ctx{{42ULL + {k}ULL, 1ULL, core::EventKind::Create, {k}ULL}};",
                f"        auto a = mod_{k:03d}::evaluate(ctx);",
                f"        auto b = mod_{k:03d}::evaluate(ctx);",
                "        if (a.record.checksum != b.record.checksum || a.score != b.score || a.record.checksum == 0ULL) {",
                f'            std::fprintf(stderr, "mod_{k:03d} test failed\\n");',
                "            return 1;",
                "        }",
                "    }",
            ])
        test_lines.append("    return 0;")
        test_lines.append("}")
        test_lines.append("")

    test_lines.append("int main() {")
    for ci in range(num_chunks):
        test_lines.append(f"    if (test_chunk_{ci:02d}() != 0) return 1;")
    test_lines.extend([
        f'    std::printf("ok: {num_modules} tests passed\\n");',
        "    return 0;",
        "}",
    ])
    (src_dir / "tests.cpp").write_text("\n".join(test_lines) + "\n", encoding="utf-8")

    # 5. Makefile with exact per-file header dependencies
    mod_objs = " ".join(f"$(OBJDIR)/mod_{k:03d}.o" for k in range(num_modules))
    all_hdrs = " ".join(["src/core.hpp"] + [f"src/mod_{k:03d}.hpp" for k in range(num_modules)])
    makefile = f"""CXX ?= fil++
CXXFLAGS ?= -std=c++20 -O0 -fno-exceptions
LDFLAGS ?=
OBJDIR ?= obj-filc-dev
BINDIR ?= bin-filc-dev
STRIP ?=

LIB_OBJS := $(OBJDIR)/core.o {mod_objs}

.PHONY: all tests clean

all: $(BINDIR)/scale-app

tests: $(BINDIR)/scale-tests
\t./$(BINDIR)/scale-tests

$(OBJDIR):
\tmkdir -p $(OBJDIR)

$(BINDIR):
\tmkdir -p $(BINDIR)

$(OBJDIR)/%.o: src/%.cpp | $(OBJDIR)
\t$(CXX) $(CXXFLAGS) -c $< -o $@

$(OBJDIR)/core.o: src/core.cpp src/core.hpp
{chr(10).join(make_dep_rules)}
$(OBJDIR)/main.o: src/main.cpp {all_hdrs}
$(OBJDIR)/tests.o: src/tests.cpp {all_hdrs}

$(BINDIR)/scale-app: $(LIB_OBJS) $(OBJDIR)/main.o | $(BINDIR)
\t$(CXX) $(CXXFLAGS) $(LIB_OBJS) $(OBJDIR)/main.o $(LDFLAGS) -o $@
\t@if [ -n "$(STRIP)" ]; then $(STRIP) $@; fi

$(BINDIR)/scale-tests: $(LIB_OBJS) $(OBJDIR)/tests.o | $(BINDIR)
\t$(CXX) $(CXXFLAGS) $(LIB_OBJS) $(OBJDIR)/tests.o $(LDFLAGS) -o $@

clean:
\trm -rf $(OBJDIR) $(BINDIR)
"""
    (out_dir / "Makefile").write_text(makefile, encoding="utf-8")


def main() -> int:
    parser = argparse.ArgumentParser(description="Generate 02-scale-rebuild contender codebases")
    parser.add_argument("--modules", type=int, default=DEFAULT_MODULES)
    parser.add_argument("--funcs", type=int, default=DEFAULT_FUNCS)
    parser.add_argument("--crates", type=int, default=DEFAULT_CRATES)
    parser.add_argument(
        "--langs",
        default="rust,rattle,blood,go,cpp",
        help="Comma-separated languages to generate (rust,rattle,blood,go,cpp)",
    )
    parser.add_argument("--out", default=None, help="Output root directory (default: ../generated)")
    parser.add_argument("--if-missing", action="store_true", help="Skip languages already generated by this generator version with these options")
    parser.add_argument("--print-checksum", action="store_true")
    args = parser.parse_args()

    out_root = Path(args.out) if args.out else Path(__file__).resolve().parent.parent / "generated"
    langs = [x.strip() for x in args.langs.split(",") if x.strip()]

    options = f"{args.modules}/{args.funcs}/{args.crates}".encode()
    stamp = hashlib.sha256(Path(__file__).read_bytes() + options).hexdigest()

    for lang in langs:
        lang_dir = out_root / lang
        stamp_file = lang_dir / ".generator-stamp"
        if args.if_missing and stamp_file.is_file() and stamp_file.read_text(encoding="utf-8") == stamp:
            continue
        if lang == "rust":
            emit_rust(lang_dir, args.modules, args.funcs, args.crates)
        elif lang == "rattle":
            emit_rattle(lang_dir, args.modules, args.funcs, args.crates)
        elif lang == "blood":
            emit_blood(lang_dir, args.modules, args.funcs)
        elif lang == "go":
            emit_go(lang_dir, args.modules, args.funcs)
        elif lang == "cpp":
            emit_cpp(lang_dir, args.modules, args.funcs)
        else:
            raise SystemExit(f"Unsupported language emitter: {lang}")
        stamp_file.write_text(stamp, encoding="utf-8")

    if args.print_checksum:
        chk = compute_canonical_checksum(args.modules, args.funcs, DEFAULT_SEED, DEFAULT_ROUNDS)
        print(json.dumps({"modules": args.modules, "rounds": DEFAULT_ROUNDS, "checksum": chk}))
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
