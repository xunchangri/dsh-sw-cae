"""用例：参数表 → 计算 → Report。CLI 与 host 脚本共用；不做 I/O，也不知道 SOLIDWORKS 的存在。"""
from __future__ import annotations

import itertools
import math
from collections import Counter
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from swcae.adapters.base import Capability, InterferenceRun
from swcae.analysis.fea import Dof, PointLoad, ShaftCase, ShaftSegment, ShaftSolution, ShaftSpec, ShaftSupport, solve_shaft
from swcae.analysis.fea.analytic import Stretch, TwoSupportBeam, deflection, twist
from swcae.analysis.fea.section import circular
from swcae.analysis.interference import DefectGroup, InterferenceOptions, RootCause, build_report, group_defects, item_number
from swcae.analysis.kinematics import (
    ConstantSpeed,
    MotionTimeline,
    build_timeline,
    pitch_table,
    stroke_table,
)
from swcae.analysis.replay import ReplayResult
from swcae.analysis.strength import (
    bolt_shear,
    bolt_tension,
    key_checks,
    max_tightening_torque,
    preload_from_torque,
    shaft_combined,
    shaft_safety,
    shaft_twist,
    spring_checks,
    thread_checks,
    worm_checks,
    worm_forces,
)
from swcae.cases.threading_table import SPINDLE, ThreadingTable
from swcae.core.errors import CaeError
from swcae.core.materials import material
from swcae.core.result import (
    CheckResult,
    Finding,
    FindingKind,
    Json,
    Level,
    PortError,
    Record,
    Status,
    Verdict,
    failed_check,
    jsonable,
)
from swcae.core.vec import Vec3
from swcae.report import Report, Section, Table

# ---------------- 运动 ----------------

def replay_timeline(table: ThreadingTable, pitch: float, turns: float = 1.0, frames: int = 24,
                    speed_deg_s: float = 60.0) -> MotionTimeline:
    """手轮匀速转 turns 圈，均分 frames 步。"""
    duration = 360.0 * turns / speed_deg_s
    return build_timeline(table.drive_train(pitch), ConstantSpeed(speed_deg_s), duration, duration / frames)


def kinematics_report(table: ThreadingTable, pitch: float = 2.0, turns: float = 1.0, frames: int = 24) -> Report:
    train = table.drive_train(pitch)
    tl = replay_timeline(table, pitch, turns, frames)
    layout = table.thread_layout()
    rows = pitch_table(train, table.pitches)
    strokes = stroke_table(train, table.pitches, layout.clear_of_neighbour_mm)
    end = tl.frames[-1]
    return Report("螺纹加工台 运动学", Status.OK, (
        Section("模型与假设", (
            "手轮20 →(键34) 小轴29 →(键30) 蜗杆27 →(啮合) 蜗轮26 →(花键) 主轴3 →(螺旋副, 螺纹瓦12) 轴向进给。",
            f"i = z2/z1 = {table.worm.ratio:g}；手轮 1 圈 = 主轴 {360 / table.worm.ratio:g}°。",
            "只做运动学：无力、无惯量、无间隙。从手轮端看顺时针转 = 绕 +Z 正转 → 主轴绕 +X 正转并沿 +X（卡盘侧）前进。",
        )),
        Section("各档螺距", (), Table(
            ("P (mm)", "手轮1圈 主轴角 (°)", "手轮1圈 轴向 (mm)", "主轴1圈 手轮圈数", "主轴1圈 轴向 (mm)"),
            tuple((r.pitch_mm, r.spindle_deg_per_input_rev, r.axial_mm_per_input_rev, r.input_rev_per_spindle_rev,
                   r.axial_mm_per_spindle_rev) for r in rows))),
        Section("可用行程", (
            f"10 段螺纹合计 {table.spindle.segment * len(table.pitches):g} mm，但不是行程：每次只有一块瓦与自己那一段啮合。",
            f"从对中位置单侧 {layout.full_engagement_mm:g} mm 内保持瓦全宽啮合；超过 {layout.clear_of_neighbour_mm:g} mm "
            "选中的瓦会碰到相邻的另一螺距段。下表按后者计算上限。",
        ), Table(("P (mm)", "单侧 (mm)", "总行程 (mm)", "主轴圈数", "手轮圈数"),
                 tuple((s.pitch_mm, s.one_side_mm, s.total_mm, s.spindle_revs, s.input_revs) for s in strokes))),
        Section(f"时间线（P={pitch:g}，{turns:g} 圈，{len(tl.frames)} 帧）", (
            f"末帧：主轴 {end.angles_deg[SPINDLE]:.6g}°，轴向 {end.axial_mm:.6g} mm。",
        ), Table(("帧", "t (s)", *end.angles_deg.keys(), "轴向 (mm)"),
                 tuple((f.index, f.t_s, *f.angles_deg.values(), f.axial_mm) for f in tl.frames))),
    ), {"pitch_table": jsonable(rows), "stroke_table": jsonable(strokes), "timeline": tl.to_dict()})


def angle_errors(result: ReplayResult, timeline: MotionTimeline) -> dict[str, float]:
    """各运动件：由位姿反算的转角与运动学理论值之差的最大绝对值（按 360° 取模）。"""
    out: dict[str, float] = {}
    for f in result.frames:
        for body, got in f.measured_deg.items():
            diff = (got - timeline.frames[f.index].angles_deg[body] + 180.0) % 360.0 - 180.0
            out[body] = max(out.get(body, 0.0), abs(diff))
    return out


def replay_report(result: ReplayResult, timeline: MotionTimeline, pitch: float,
                  capabilities: Sequence[Capability] = ()) -> Report:
    pairs = result.new_collision_pairs
    judged = [f for f in result.frames if f.n_pairs is not None]
    verdict = ("没有任何一帧完成判碰，不能下结论" if not judged else
               f"判碰 {len(judged)} 帧，相对首帧新增碰撞对 {len(pairs)} 个")
    lines = [verdict, "“组件对数”是有干涉的不同组件对，“干涉处数”是 SOLIDWORKS 自报的数量；同一对可以有多处（例如花键 8 处）。"]
    errors = angle_errors(result, timeline)
    if result.frames and SPINDLE in result.frames[-1].measured_deg:
        theory = timeline.frames[-1].angles_deg[SPINDLE]
        lines.append(f"末帧主轴转角：由读回位姿反算 {result.frames[-1].measured_deg[SPINDLE]:.6f}°，理论累计 {theory:.6f}°"
                     f"（折算到 ±180° 内为 {(theory + 180.0) % 360.0 - 180.0:.6f}°）")
    return Report(f"螺纹加工台 位姿回放（P={pitch:g}）", result.status, (
        Section("结论", tuple(lines)),
        Section("逐帧", (), Table(("帧", "t (s)", "轴向 (mm)", "已摆位件数", "旋转读回误差", "平移读回误差 (mm)",
                                   "组件对数", "干涉处数",
                                   "新增"),
                                  tuple((f.index, f.t_s, f.axial_mm, f.placed, f.pose_error_rot, f.pose_error_mm,
                                         f.n_pairs, f.n_regions, len(f.new)) for f in result.frames))),
        Section("新增碰撞对", () if pairs else ("无",) if judged else ("未判定",), Table(
            ("帧", "轴向 (mm)", "组件对", "体积 (mm³)", "首帧体积", "处数", "首帧处数"),
            tuple((f.index, f.axial_mm, " × ".join(n.components), n.volume_mm3, n.baseline_mm3, n.regions,
                   n.baseline_regions) for f in result.frames for n in f.new)) if pairs else None),
        Section("转角误差（全程最大）", (), Table(("运动件", "误差 (°)"), tuple(errors.items()))),
        *_capability_section(capabilities),
    ), {"replay": result.to_dict(), "timeline": timeline.to_dict(), "angle_errors_deg": jsonable(errors),
        "capabilities": jsonable(tuple(capabilities))}, result.errors)


def _capability_section(caps: Sequence[Capability]) -> tuple[Section, ...]:
    if not caps:
        return ()
    return (Section("外部能力", (), Table(("领域", "项目", "状态", "细节"),
                                          tuple((c.area, c.item, c.status.value, c.detail) for c in caps))),)


# ---------------- 干涉 ----------------

def _place_text(f: Finding) -> str | None:
    if f.box is None:
        return None
    return "(" + ", ".join(f"{(a + b) / 2:.1f}" for a, b in zip(*f.box, strict=True)) + ")"


def interference_report(run: InterferenceRun, table: ThreadingTable, source: str,
                        options: InterferenceOptions | None = None, causes: Sequence[RootCause] = ()) -> Report:
    rep = build_report(run.facts, table.expected_policy(), options)
    groups = group_defects(rep.findings, causes)
    head: tuple[str, ...]
    if run.status is Status.UNAVAILABLE:
        head = ("检测没有跑成，下面的 0 不代表没有干涉。",)
    else:
        head = (f"来源：{source}；自报 {run.reported_count} 处，读到 {len(run.facts)} 处，涉及 {rep.n_pairs} 对组件。",
                "  ".join(f"{'COUNT_REAL' if k == 'real' else k.upper()}={n}" for k, n in rep.counts.items())
                + f"（按处计）；真实缺陷归为 {len(groups)} 组。",
                "一对组件可以有多处互不相连的干涉，所以处数 ≥ 对数。")
    names = {FindingKind.REAL: "真实干涉明细", FindingKind.UNKNOWN: "事实不全",
             FindingKind.EXPECTED: "设计内重叠（螺纹画法，豁免）",
             FindingKind.PLACEHOLDER: "占位件重叠（弹簧用圆管代替，座孔未建）",
             FindingKind.CONTACT: "贴合"}
    sections = [Section("汇总", head)]
    if groups:
        sections.append(Section("真实缺陷清单（按合计体积排序）", (), Table(
            ("#", "缺陷", "件对", "处数", "合计 (mm³)", "最大单处", "改哪里", "建议"),
            tuple((i, g.cause.title if g.cause else "未归因", "；".join(g.pairs), g.regions, g.total_mm3, g.max_mm3,
                   g.cause.where if g.cause else None, g.cause.fix if g.cause else "需要人工查看")
                  for i, g in enumerate(groups, 1)))))
        known = [g.cause for g in groups if g.cause]
        if known:
            sections.append(Section("判断依据", tuple(f"- {c.title}：{c.evidence}。" for c in known)))
    for kind, title in names.items():
        found = rep.of(kind)
        if found:
            sections.append(Section(f"{title}：{len(found)}", (), Table(
                ("组件", "体积 (mm³)", "深度 (mm)", "位置", "判定理由"),
                tuple((" × ".join(f.components), f.volume_mm3, f.depth_mm, _place_text(f), f.reason) for f in found))))
    return Report("螺纹加工台 静态干涉", run.status, tuple(sections),
                  {"source": source, "reported_count": run.reported_count, "n_pairs": rep.n_pairs,
                   "counts": jsonable(rep.counts), "defects": jsonable(groups), "findings": jsonable(rep.findings),
                   "raw_facts": jsonable(run.facts)}, run.errors)


@dataclass(frozen=True)
class PhasePoint(Record):
    """蜗杆附加转角 deg 时 26×27 的合计重叠体积与处数。"""

    deg: float
    volume_mm3: float
    regions: int


def mesh_overlap(run: InterferenceRun, deg: float) -> PhasePoint:
    vols = [f.volume_mm3 or 0.0 for f in run.facts if sorted(item_number(c) or 0 for c in f.components) == [26, 27]]
    return PhasePoint(deg, sum(vols), len(vols))


def whatif_report(before: InterferenceRun, after: InterferenceRun, table: ThreadingTable, causes: Sequence[RootCause],
                  after_phase_deg: float, phases: Sequence[PhasePoint] = (), errors: tuple[PortError, ...] = ()) -> Report:
    """位姿修正前后的缺陷对比 + 蜗杆相位扫描。after 必须是蜗杆附加转角为 after_phase_deg 时测的。"""
    policy = table.expected_policy()
    old, new = build_report(before.facts, policy), build_report(after.facts, policy)
    g_old = {(g.cause.title if g.cause else "未归因：" + g.pairs[0]): g for g in group_defects(old.findings, causes)}
    g_new = {(g.cause.title if g.cause else "未归因：" + g.pairs[0]): g for g in group_defects(new.findings, causes)}
    rows = []
    for name in [*g_old, *(k for k in g_new if k not in g_old)]:
        a, b = g_old.get(name), g_new.get(name)
        cause = (a or b or DefectGroup(None, (), 0, 0.0, 0.0)).cause
        rows.append((name, cause.where if cause else None, a.regions if a else 0, a.total_mm3 if a else 0.0,
                     b.regions if b else 0, b.total_mm3 if b else 0.0, "；".join(b.pairs) if b else None))
    ran = Status.UNAVAILABLE not in (before.status, after.status)
    status = Status.UNAVAILABLE if not ran else Status.PARTIAL if errors else Status.OK
    sections = [
        Section("汇总", (f"真实干涉：修正前 {old.counts['real']} 处，修正后 {new.counts['real']} 处。" if ran else
                        "检测没有跑成，不能比较。", f"“修正后”在蜗杆附加转角 {after_phase_deg:g}° 时测得。",
                        "只移动了组件，没有改零件；所有改动都在副本的内存里，未保存。")),
        Section("逐项对比", (), Table(("缺陷", "改哪里", "修正前处数", "修正前 mm³", "修正后处数", "修正后 mm³",
                                         "修正后剩余件对"), tuple(rows))),
    ]
    if phases:
        best = min(phases, key=lambda p: p.volume_mm3)
        sections.append(Section("蜗杆相位扫描", (
            f"蜗杆转一圈对应一个齿距。重叠最小在 {best.deg:g}°，为 {best.volume_mm3:.3f} mm³，{best.regions} 处。",),
            Table(("蜗杆附加转角 (°)", "26×27 重叠 (mm³)", "处数"),
                  tuple((p.deg, p.volume_mm3, p.regions) for p in sorted(phases, key=lambda p: p.deg)))))
    return Report("v1 装配 位姿修正验证", status, tuple(sections),
                  {"before": jsonable(old.counts), "after": jsonable(new.counts), "after_findings": jsonable(new.findings),
                   "after_phase_deg": after_phase_deg, "phases": jsonable(sorted(phases, key=lambda p: p.deg))}, errors)


# ---------------- 有限元 ----------------

@dataclass(frozen=True)
class Comparison:
    """FEA 与独立解析解的一项对照。"""

    case: str
    item: str
    fea: float
    exact: float

    @property
    def rel_error(self) -> float:
        return abs(self.fea - self.exact) / abs(self.exact) if self.exact else abs(self.fea)


def _stretches(spec: ShaftSpec, xs: Sequence[float]) -> list[Stretch]:
    """解析对照用的分段截面：与有限元同一离散（单元中点直径），误差因此只反映求解器本身。"""
    out: list[Stretch] = []
    for a, b in itertools.pairwise(xs):
        mid = (a + b) / 2
        seg: ShaftSegment = next(s for s in spec.segments if s.x0 <= mid <= s.x1)
        sec = circular(*seg.diameters(mid), nu=spec.material.nu)
        out.append(Stretch(a, b, sec.iz, sec.j))
    return out


def spindle_supports(table: ThreadingTable) -> tuple[ShaftSupport, ...]:
    """左：法兰盘 10 孔（径向 + 轴向止推）；右：压紧圈 25（径向）；扭转约束放在蜗轮处。"""
    return (ShaftSupport(table.support_left_x, frozenset({Dof.UX, Dof.UY, Dof.UZ})),
            ShaftSupport(table.gear_x, frozenset({Dof.RX})), ShaftSupport(table.support_right_x))


def spindle_cases(table: ThreadingTable) -> list[ShaftCase]:
    """F×T 全组合，两种位置：跨中径向力；主轴端部悬伸切削（把力平移到端面并附加 M=F·悬伸）。"""
    ld, nose = table.loads, table.spindle_shaft().x1
    mid = (table.support_left_x + table.support_right_x) / 2
    out: list[ShaftCase] = []
    for f, t in itertools.product(ld.cutting_force_sweep_n, ld.spindle_torque_sweep_nmm):
        force: Vec3 = (0.0, -f, 0.0)
        tag = f"F={f:g}N T={t / 1000:g}N·m"
        out.append(ShaftCase(f"跨中 {tag}", (PointLoad(mid, force), PointLoad(nose, moment=(t, 0.0, 0.0)))))
        out.append(ShaftCase(f"端部 {tag}", (PointLoad(nose, force, (t, 0.0, -f * ld.tool_overhang_mm)),)))
    return out


def spindle_comparisons(table: ThreadingTable, sols: Sequence[ShaftSolution]) -> list[Comparison]:
    out: list[Comparison] = []
    for s in sols:
        cuts = _stretches(s.spec, s.x)
        beam = TwoSupportBeam(table.support_left_x, table.support_right_x,
                              tuple((p.x, p.force[1]) for p in s.case.loads if p.force[1]),
                              tuple((p.x, p.moment[2]) for p in s.case.loads if p.moment[2]))
        at = next(p.x for p in s.case.loads if p.force[1])
        torque = sum(p.moment[0] for p in s.case.loads)
        mat = s.spec.material
        out += [
            Comparison(s.case.name, "载荷点挠度 (mm)", s.displacement(at, Dof.UY), deflection(beam, cuts, at, mat.e_mpa)),
            Comparison(s.case.name, "最大弯矩 (N·mm)", max(x.bending_nmm for x in s.stations),
                       max(abs(beam.moment(x, right)) for x in s.x for right in (False, True))),
            Comparison(s.case.name, "蜗轮至端面扭转角 (rad)", s.displacement(s.spec.x1, Dof.RX),
                       twist(cuts, table.gear_x, s.spec.x1, torque, mat.g_mpa)),
        ]
    return out


def torsion_solutions(table: ThreadingTable, spec: ShaftSpec) -> list[ShaftSolution]:
    """一端固定、另一端加 T 的纯扭转。"""
    clamp = frozenset(Dof)
    torques = (table.loads.hand_torque_nmm, *table.loads.input_torque_sweep_nmm)
    return solve_shaft(spec, [ShaftSupport(spec.x0, clamp)],
                       [ShaftCase(f"T={t / 1000:g}N·m", (PointLoad(spec.x1, moment=(t, 0.0, 0.0)),)) for t in torques])


def fea_report(table: ThreadingTable, simulation: Capability | None = None, extra: Sequence[Section] = (),
               n_per_segment: int = 4) -> Report:
    spec = table.spindle_shaft()
    low = material(table.spindle_material_conservative)
    cases, sup = spindle_cases(table), spindle_supports(table)
    sols = solve_shaft(spec, sup, cases, n_per_segment)
    shear = solve_shaft(spec, sup, cases, n_per_segment, shear=True)
    comp = spindle_comparisons(table, sols)
    rows = []
    for s, sh in zip(sols, shear, strict=True):
        r = s.summary()
        rows.append((r.case, r.max_deflection_mm, sh.summary().max_deflection_mm, r.max_twist_rad * 180 / math.pi,
                     r.max_von_mises_mpa, r.max_von_mises_at_mm, r.safety_factor, low.strength_limit / r.max_von_mises_mpa))
    small = [table.worm_shaft_segment(), table.worm_body()]
    tors = [(sp, s) for sp in small for s in torsion_solutions(table, sp)]
    for sp, s in tors:
        sec = circular(*sp.segments[0].diameters(sp.x0))
        t = sum(p.moment[0] for p in s.case.loads)
        comp += [Comparison(f"{sp.name} {s.case.name}", "扭转角 (rad)", s.displacement(sp.x1, Dof.RX),
                            t * (sp.x1 - sp.x0) / (sp.material.g_mpa * sec.j)),
                 Comparison(f"{sp.name} {s.case.name}", "τ (MPa)", max(x.tau_mpa for x in s.stations),
                            t * sec.r_out / sec.j)]
    worst: dict[str, Comparison] = {}
    for c in comp:
        if c.item not in worst or c.rel_error > worst[c.item].rel_error:
            worst[c.item] = c
    residual = max(s.frame.residual for s in sols)
    return Report("螺纹加工台 一维有限元", Status.OK, (
        Section("模型与假设", (
            f"主轴 3：{len(spec.segments)} 段变截面空心轴，{len(sols[0].x)} 节点；花键取底径、螺纹取小径、莫氏锥孔按线性变化。",
            f"支承 x={table.support_left_x:g}（法兰盘10）与 x={table.support_right_x:g}（压紧圈25）。",
            f"扭矩由蜗轮 x={table.gear_x:g} 平衡。",
            f"端部工况的切削点悬伸 {table.loads.tool_overhang_mm:g} mm。力和扭矩是假设的扫描值，试卷没有给载荷。",
            f"屈服强度并列两档：{spec.material.sigma_s:g} MPa（{spec.material.name}）与 {low.sigma_s:g} MPa（{low.name}）。",
            "未计应力集中；静强度结论不能代替疲劳校核。",
        )),
        Section("主轴 3 弯扭合成", (), Table(
            ("工况", "最大挠度 (mm)", "含剪切变形 (mm)", "扭转角 (°)", "von Mises (MPa)", "位置 x (mm)",
             f"S (σs={spec.material.sigma_s:g})", f"S (σs={low.sigma_s:g})"), tuple(rows))),
        Section("小轴 29 / 蜗杆 27 扭转（L=25）", ("Ø12 是蜗杆 27 的孔径，实心 Ø12 段属于小轴 29，因此两者都算。",), Table(
            ("件", "工况", "τ (MPa)", "扭转角 (°)"),
            tuple((sp.name, s.case.name, max(x.tau_mpa for x in s.stations),
                   math.degrees(s.displacement(sp.x1, Dof.RX))) for sp, s in tors))),
        Section("与解析解对照（每项取全部工况中最差的一个）", (
            "解析侧用单位载荷法和 ΣTL/GJ，不经过刚度矩阵。", f"最大整体平衡残差 {residual:.2e}。",
        ), Table(("项目", "工况", "FEA", "解析", "相对误差"),
                 tuple((c.item, c.case, c.fea, c.exact, c.rel_error) for c in worst.values()))),
        *extra, *_capability_section([simulation] if simulation else []),
    ), {"spindle": [_solution_dict(s) for s in sols], "torsion": [_solution_dict(s) for _, s in tors],
        "comparison": [{**_as_dict(c), "rel_error": c.rel_error} for c in comp],
        "simulation": jsonable(simulation)})


def _as_dict(c: Comparison) -> dict[str, Json]:
    return {"case": c.case, "item": c.item, "fea": c.fea, "exact": c.exact}


def _solution_dict(s: ShaftSolution) -> dict[str, Json]:
    return {"shaft": s.spec.name, "summary": s.summary().to_dict(), "stations": jsonable(s.stations)}


# ---------------- 强度 ----------------

ALLOW_CONTACT_45 = 440.0       # 45 调质齿轮 σHlim≈550 / S=1.25
ALLOW_BENDING_45 = 125.0       # σFlim≈190 / S=1.5，取整
WORM_NOTES = ("[σH]=σHlim/S≈550/1.25、[σF]≈190/1.5，借用 45 钢调质圆柱齿轮的数据；蜗杆副教材表不含钢-钢配对",)


def _guard(item: str, fn: Callable[[], list[CheckResult]]) -> list[CheckResult]:
    """参数非法时记一条 ERROR，其它校核照常进行。"""
    try:
        return fn()
    except CaeError as e:
        return [failed_check(item, e)]


def input_side_checks(table: ThreadingTable, t1: float) -> list[CheckResult]:
    """手轮扭矩 T1 作用下：蜗杆副、两只键、小轴 29。"""
    def small_shaft() -> list[CheckResult]:
        f = worm_forces(table.worm, t1)
        a, b = table.bearing_left_mm, table.bearing_right_mm
        span = a + b
        m_v = f.fr * a * b / span + f.fa1 * table.worm.d1 / 2 * max(a, b) / span      # 径向力 + 轴向力偏心力偶
        m_h = f.ft1 * a * b / span
        m45 = material("45")
        return [shaft_combined("小轴29 蜗杆截面 Ø12", math.hypot(m_v, m_h), t1, table.small_shaft_d, m45),
                shaft_safety("小轴29 最小截面 Ø10（纯扭）", 0.0, t1, table.small_shaft_min_d, m45),
                shaft_twist("小轴29 Ø10", t1, table.small_shaft_min_d, m45, allow_deg_per_m=1.0)]
    return [
        *_guard("蜗杆副", lambda: worm_checks(table.worm, t1, z_e=189.8, allow_contact=ALLOW_CONTACT_45,
                                              allow_bending=ALLOW_BENDING_45, notes=WORM_NOTES)),
        *_guard("键34", lambda: key_checks("键34 3×3×8（手轮 Ø10）", table.key_handwheel, t1, table.small_shaft_min_d)),
        *_guard("键30", lambda: key_checks("键30 4×4×16（蜗杆 Ø12）", table.key_worm, t1, table.small_shaft_d)),
        *_guard("小轴29", small_shaft),
    ]


def spindle_checks(table: ThreadingTable, torque: float, force: float) -> list[CheckResult]:
    """主轴端部切削：逐段取弯矩最大的截面算 Me/W，报最危险的一段；扭转刚度按最弱段。"""
    spec = table.spindle_shaft(table.spindle_material_conservative)
    nose, xb, xa = spec.x1, table.support_right_x, table.support_left_x
    beam = TwoSupportBeam(xa, xb, ((nose, -force),), ((nose, -force * table.loads.tool_overhang_mm),))
    combined: list[CheckResult] = []
    for s in spec.segments:
        m = max(abs(beam.moment(x)) for x in (s.x0, s.x1, *([xb] if s.x0 < xb < s.x1 else [])))
        for d_out, d_in in {s.diameters(s.x0), s.diameters(s.x1)}:
            combined.append(shaft_combined(f"主轴3 x={s.x0:g}~{s.x1:g}", m, torque, d_out, spec.material, d_in))
    loaded = [s for s in spec.segments if s.x1 > table.gear_x]
    weakest = min(loaded, key=lambda s: circular(*s.diameters(s.x1)).j)
    return [max(combined, key=lambda c: c.ratio or 0.0),
            shaft_twist(f"主轴3 最弱段 x={weakest.x0:g}~{weakest.x1:g}", torque, weakest.d_out, spec.material,
                        weakest.diameters(weakest.x1)[1])]


def fixed_checks(table: ThreadingTable) -> list[CheckResult]:
    """与输入扭矩无关的项：螺钉、弹簧、各档螺纹牙。"""
    out: list[CheckResult] = []
    for s in table.screws:
        out += _guard(s.item, lambda s=s: [bolt_tension(  # type: ignore[misc]
            f"{s.item}（拧紧 {s.torque_nmm / 1000:g} N·m，上限 {max_tightening_torque(s.size) / 1000:.2g}）", s.size,
            preload_from_torque(s.size, s.torque_nmm))])
    spring_mat = material("65Mn")
    out += _guard("弹簧17", lambda: spring_checks("弹簧17", table.spring, table.loads.spring_deflection_mm, spring_mat,
                                                  table.spring_allow_factor * spring_mat.sigma_b))
    m45 = material("45")
    for p in table.pitches:
        out += _guard(f"螺纹牙 P={p:g}", lambda p=p: thread_checks(  # type: ignore[misc]
            f"螺纹牙 M36×{p:g}", table.thread_pair(p), table.loads.thread_axial_n,
            allow_crush=m45.allowable_static(5), allow_shear=0.6 * m45.allowable_static(4),
            allow_bend=1.1 * m45.allowable_static(4)))
    return out


def strength_report(table: ThreadingTable) -> Report:
    ld = table.loads
    groups: list[tuple[str, list[CheckResult]]] = []
    for t1 in (ld.hand_torque_nmm, *ld.input_torque_sweep_nmm):
        tag = "（名义：手轮 50 N × Ø47/2）" if t1 == ld.hand_torque_nmm else ""
        groups.append((f"输入扭矩 T1 = {t1 / 1000:g} N·m{tag}", input_side_checks(table, t1)))
    f = max(ld.cutting_force_sweep_n)
    for t2 in ld.spindle_torque_sweep_nmm:
        groups.append((f"主轴扭矩 {t2 / 1000:g} N·m + 端部径向力 {f:g} N", [
            *_guard("主轴3", lambda t2=t2: spindle_checks(table, t2, f)),  # type: ignore[misc]
            *_guard("螺钉22", lambda t2=t2: [bolt_shear(  # type: ignore[misc]
                "螺钉22 M8 传扭（不计摩擦）", table.chuck_screw, 2 * t2 / (table.chuck_pcd * table.chuck_screws))])]))
    groups.append((f"与扭矩无关（螺纹瓦轴向力 {ld.thread_axial_n:g} N）", fixed_checks(table)))
    checks = [c for _, cs in groups for c in cs]
    counts = Counter(c.verdict.value for c in checks)
    bad = [f"{g}：{c.item} = {c.value:.4g} {c.unit}，许用 {c.allowable:.4g}" for g, cs in groups for c in cs
           if c.verdict is Verdict.FAIL and c.value is not None and c.allowable is not None]
    notes = sorted({a for c in checks for a in c.assumptions})
    level = Level.ERROR if counts.get("ERROR") else Level.WARNING if bad else Level.INFO
    return Report("螺纹加工台 强度校核", Status.PARTIAL if counts.get("ERROR") else Status.OK, (
        Section("汇总", (
            "  ".join(f"{v.value}={counts.get(v.value, 0)}" for v in Verdict),
            "试卷没有给载荷；这里的力和扭矩都是假设的扫描工况，FAIL 表示“该扭矩下超许用”，不是“设计不合格”。",
        )),
        Section("超许用项", tuple(f"- {b}" for b in bad) or ("无",)),
        *(Section(g, (), Table(("项目", "公式", "值", "单位", "许用", "利用率", "结论"),
                               tuple((c.item, c.formula, c.value, c.unit, c.allowable, c.ratio, c.verdict.value) for c in cs)))
          for g, cs in groups),
        Section("假设", tuple(f"- {n}" for n in notes)),
    ), {"level": level.value, "counts": jsonable(counts),
        "groups": [{"load": g, "checks": jsonable(cs)} for g, cs in groups]})
