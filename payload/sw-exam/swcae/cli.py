"""命令行：python -m swcae {kinematics,interference,reclassify,fea,strength} …（全部纯逻辑，不需要 SOLIDWORKS）。

退出码：0 正常；1 存在 FAIL 或真实干涉（仅在 --strict 时）；2 输入错误。
"""
from __future__ import annotations

import argparse
import json
import sys
from collections.abc import Sequence
from dataclasses import replace
from pathlib import Path

from swcae.adapters.base import InterferenceRun
from swcae.adapters.meshes import MeshAssembly
from swcae.analysis.interference import ComponentGeometry, InterferenceFact, InterferenceOptions
from swcae.cases.runs import fea_report, interference_report, kinematics_report, strength_report
from swcae.cases.threading_table import ThreadingTable
from swcae.cases.v1_model import V1_CAUSES
from swcae.core.errors import CaeError, InputError
from swcae.core.mesh import TriangleMesh
from swcae.core.result import PortError, Status
from swcae.core.units import Dimension, parse_quantity
from swcae.core.vec import RigidTransform, Vec3
from swcae.geom.primitives import box, cylinder_x, tube_x
from swcae.geom.stl import parse_stl
from swcae.report import Report, to_json, to_markdown


def write_report(report: Report, out_dir: Path, stem: str) -> tuple[Path, Path]:
    out_dir.mkdir(parents=True, exist_ok=True)
    js, md = out_dir / f"{stem}.json", out_dir / f"{stem}.md"
    js.write_text(to_json(report), encoding="utf-8")
    md.write_text(to_markdown(report), encoding="utf-8")
    return js, md


# ---------------- interference 的 JSON 规格 ----------------

def _numbers(d: dict[str, object], key: str, n: int) -> tuple[float, ...]:
    v = d.get(key)
    if not isinstance(v, list) or len(v) != n or not all(isinstance(x, (int, float)) for x in v):
        raise InputError(f"{key} 应为 {n} 个数，得到 {v!r}")
    return tuple(float(x) for x in v)


def _vec(d: dict[str, object], key: str, default: Vec3) -> Vec3:
    if key not in d:
        return default
    a, b, c = _numbers(d, key, 3)
    return (a, b, c)


def _shape(d: dict[str, object], base: Path) -> TriangleMesh:
    if "stl" in d:
        return parse_stl((base / str(d["stl"])).read_bytes())
    if "box" in d:
        return box(_vec(d, "box", (1, 1, 1)))
    if "cylinder" in d:                                      # [半径, x0, x1]
        r, x0, x1 = _numbers(d, "cylinder", 3)
        return cylinder_x(r, x0, x1)
    if "tube" in d:                                          # [内半径, 外半径, x0, x1]
        ri, ro, x0, x1 = _numbers(d, "tube", 4)
        return tube_x(ri, ro, x0, x1)
    raise InputError(f"组件缺少形状（stl/box/cylinder/tube）：{sorted(d)}")


def load_components(path: Path) -> list[ComponentGeometry]:
    """{"components":[{"name":"3_轴-1","cylinder":[10,0,50],"ex":[1,0,0],"ey":[0,1,0],"t":[0,0,0]}, …]}，单位 mm。"""
    spec = json.loads(path.read_text(encoding="utf-8"))
    items = spec.get("components") if isinstance(spec, dict) else None
    if not isinstance(items, list) or not items:
        raise InputError("规格文件需要非空的 components 列表")
    out: list[ComponentGeometry] = []
    for d in items:
        if not isinstance(d, dict) or "name" not in d:
            raise InputError(f"组件需要 name：{d!r}")
        pose = RigidTransform.from_axes(_vec(d, "ex", (1, 0, 0)), _vec(d, "ey", (0, 1, 0)), _vec(d, "t", (0, 0, 0)))
        out.append(ComponentGeometry(str(d["name"]), _shape(d, path.parent), pose))
    return out


# ---------------- 离线重判 ----------------

def _fact(d: object) -> InterferenceFact:
    if not isinstance(d, dict) or not isinstance(d.get("components"), list):
        raise InputError(f"raw_facts 条目格式不对：{d!r}"[:200])
    vol, region = d.get("volume_mm3"), d.get("box")
    box_: tuple[Vec3, Vec3] | None = None
    if isinstance(region, list):
        (a, b, c), (e, f, g) = region
        box_ = (float(a), float(b), float(c)), (float(e), float(f), float(g))
    return InterferenceFact(tuple(str(c) for c in d["components"]), None if vol is None else float(vol),
                            is_fastener=d.get("is_fastener"), is_possible=d.get("is_possible"), box=box_)


def load_run(path: Path) -> tuple[InterferenceRun, str]:
    """从 interference_report.json 取回原始事实，规则改了以后不用再开 SOLIDWORKS。"""
    d = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(d, dict) or not isinstance(d.get("raw_facts"), list):
        raise InputError(f"{path} 没有 raw_facts（检测未跑成的报告不能重判）")
    errors = tuple(PortError(e["step"], e["type"], e["message"], e.get("hresult")) for e in d.get("errors", []))
    return InterferenceRun(Status(d["status"]), tuple(_fact(f) for f in d["raw_facts"]), errors,
                           d.get("reported_count")), str(d.get("source", path.name))


# ---------------- 子命令 ----------------

def _table(a: argparse.Namespace) -> ThreadingTable:
    t = ThreadingTable()
    if getattr(a, "hand_force", None):
        t = replace(t, loads=replace(t.loads, hand_force_n=parse_quantity(a.hand_force, Dimension.FORCE)))
    if getattr(a, "torque", None):
        sweep = tuple(parse_quantity(x, Dimension.TORQUE) for x in a.torque)
        loads = (replace(t.loads, input_torque_sweep_nmm=sweep) if a.command == "strength"
                 else replace(t.loads, spindle_torque_sweep_nmm=sweep))
        t = replace(t, loads=loads)
    if getattr(a, "cutting_force", None):
        forces = tuple(parse_quantity(x, Dimension.FORCE) for x in a.cutting_force)
        t = replace(t, loads=replace(t.loads, cutting_force_sweep_n=forces))
    return t


def _run(a: argparse.Namespace) -> tuple[Report, bool]:
    if a.command == "kinematics":
        return kinematics_report(_table(a), a.pitch, a.turns, a.frames), False
    if a.command == "fea":
        return fea_report(_table(a), n_per_segment=a.mesh), False
    if a.command == "strength":
        rep = strength_report(_table(a))
        counts = rep.data["counts"]
        return rep, isinstance(counts, dict) and bool(counts.get("FAIL") or counts.get("ERROR"))
    if a.command == "reclassify":
        run, source = load_run(a.facts)
        rep = interference_report(run, ThreadingTable(), source, causes=V1_CAUSES)
        counts = rep.data["counts"]
        return rep, isinstance(counts, dict) and bool(counts.get("real"))
    opt = InterferenceOptions(contact_depth_mm=a.contact_depth, resolution=a.resolution)
    rep = interference_report(MeshAssembly(load_components(a.spec), opt).interferences(), ThreadingTable(),
                              f"网格引擎 {a.spec.name}", opt)
    counts = rep.data["counts"]
    return rep, isinstance(counts, dict) and bool(counts.get("real"))


def build_parser() -> argparse.ArgumentParser:
    p = argparse.ArgumentParser(prog="python -m swcae", description="螺纹加工台 CAE：运动学 / 干涉 / 有限元 / 强度（纯计算）")
    common = argparse.ArgumentParser(add_help=False)
    common.add_argument("--out", type=Path, help="写 <子命令>.json/.md 的目录；不给则把 markdown 打到标准输出")
    common.add_argument("--strict", action="store_true", help="有 FAIL 或真实干涉时退出码为 1")
    sub = p.add_subparsers(dest="command", required=True)
    k = sub.add_parser("kinematics", parents=[common], help="传动比、螺距表、行程、时间线")
    k.add_argument("--pitch", type=float, default=2.0, help="选中的螺距 mm")
    k.add_argument("--turns", type=float, default=1.0, help="手轮圈数")
    k.add_argument("--frames", type=int, default=24)
    i = sub.add_parser("interference", parents=[common], help="网格静态干涉")
    i.add_argument("--spec", type=Path, required=True, help="组件规格 JSON")
    i.add_argument("--contact-depth", type=float, default=0.02, help="贴合深度容差 mm（≥ 两侧弦高之和）")
    i.add_argument("--resolution", type=int, default=48)
    r = sub.add_parser("reclassify", parents=[common], help="用当前规则重判已有的 SOLIDWORKS 干涉事实（v1 装配）")
    r.add_argument("--facts", type=Path, required=True, help="interference_report.json")
    f = sub.add_parser("fea", parents=[common], help="主轴弯扭、小轴扭转的一维有限元")
    f.add_argument("--mesh", type=int, default=4, help="每段单元数")
    f.add_argument("--torque", nargs="+", metavar="'20 N·m'", help="主轴扭矩扫描，必须带单位")
    f.add_argument("--cutting-force", nargs="+", metavar="'200 N'")
    s = sub.add_parser("strength", parents=[common], help="解析强度校核")
    s.add_argument("--torque", nargs="+", metavar="'5 N·m'", help="手轮扭矩扫描，必须带单位")
    s.add_argument("--hand-force", metavar="'50 N'")
    s.add_argument("--cutting-force", nargs="+", metavar="'200 N'")
    return p


def main(argv: Sequence[str] | None = None) -> int:
    a = build_parser().parse_args(argv)
    try:
        report, bad = _run(a)
    except (CaeError, OSError, json.JSONDecodeError) as e:
        print(f"错误：{type(e).__name__}: {e}", file=sys.stderr)
        return 2
    if a.out is None:
        print(to_markdown(report))
    else:
        stem = "interference_report" if a.command == "reclassify" else a.command
        for path in write_report(report, a.out, stem):
            print(path)
    return 1 if a.strict and bad else 0
