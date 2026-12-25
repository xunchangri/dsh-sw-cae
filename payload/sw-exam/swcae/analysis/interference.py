"""装配级静态干涉。

两条事实来源汇到同一个分类器：
  - 纯网格引擎 `mesh_facts()`（Cage 里可跑）；
  - SolidWorks InterferenceDetectionManager（adapters/solidworks.py 产出同样的 InterferenceFact）。
分类规则在 `ExpectedPolicy`：紧固件/螺纹副的重叠是“设计上就有”，但体积超过螺纹牙能解释的上限时仍判 REAL
（典型原因：对应的螺纹底孔没建）。
"""
from __future__ import annotations

import math
import re
from collections.abc import Mapping, Sequence
from dataclasses import dataclass, field

from swcae.core.errors import InputError
from swcae.core.mesh import Aabb, TriangleMesh
from swcae.core.result import Finding, FindingKind, Record
from swcae.core.units import non_negative
from swcae.core.vec import RigidTransform, Vec3
from swcae.geom.broadphase import cross_pairs, self_pairs
from swcae.geom.overlap import estimate_overlap
from swcae.geom.tritri import TriRelation, relate


@dataclass(frozen=True)
class ComponentGeometry:
    """一个组件：名字 + 局部网格 + 位姿。"""

    name: str
    mesh: TriangleMesh
    pose: RigidTransform = field(default_factory=RigidTransform)


@dataclass(frozen=True)
class InterferenceFact(Record):
    """未分类的原始事实。None 表示来源没给出这一项。"""

    components: tuple[str, ...]
    volume_mm3: float | None
    depth_mm: float | None = None
    points: tuple[Vec3, ...] = ()
    is_fastener: bool | None = None
    is_possible: bool | None = None
    touching: bool = False
    box: tuple[Vec3, Vec3] | None = None


# ---------------- 件号与豁免规则 ----------------

_ITEM = re.compile(r"^(\d+)")


def item_number(component: str) -> int | None:
    """"4_螺钉M6x10-3" → 4；"12-IV-1" → 12；子装配路径 "A-1/38-1" 取最后一段。"""
    m = _ITEM.match(component.replace("\\", "/").rsplit("/", 1)[-1])
    return int(m.group(1)) if m else None


_INSTANCE = re.compile(r"-\d+$")


def component_type(component: str) -> str:
    """去掉实例号："12-IV-1" → "12-IV"，"4_螺钉M6x10-13" → "4_螺钉M6x10"。"""
    return _INSTANCE.sub("", component.replace("\\", "/").rsplit("/", 1)[-1])


def pair_key(components: Sequence[str]) -> tuple[str, ...]:
    """与顺序无关的组件对标识。一对组件可以有多处互不相连的干涉。"""
    return tuple(sorted(components))


def thread_overlap_volume(d: float, d1: float, length: float) -> float:
    """外螺纹按大径 d 建光杆、内螺纹按小径 d1 建光孔时的理论重叠体积 π/4·(d²-d1²)·L（mm³）。"""
    if not 0 < d1 < d:
        raise InputError(f"螺纹直径非法 d={d} d1={d1}")
    return math.pi / 4 * (d * d - d1 * d1) * non_negative(length, "length")


@dataclass(frozen=True)
class ExpectedRule:
    """件号 a 与件号 b 之间、合计不超过 max_volume_mm3 的重叠可以由画法解释。

    上限必须来自建模尺寸算出的理论重叠，不能拿实测值反推，否则规则会把缺陷一起放行。
    a_prefix 用来区分同件号的不同变体（"12-IV-"）。
    """

    a: int
    b: int
    reason: str
    max_volume_mm3: float
    kind: FindingKind = FindingKind.EXPECTED
    a_prefix: str = ""

    def matches(self, components: Sequence[str]) -> bool:
        if len(components) != 2:
            return False
        p, q = components
        return any(item_number(x) == self.a and item_number(y) == self.b and x.startswith(self.a_prefix)
                   for x, y in ((p, q), (q, p)))


@dataclass(frozen=True)
class ExpectedPolicy:
    rules: tuple[ExpectedRule, ...] = ()

    def rule_for(self, components: Sequence[str]) -> ExpectedRule | None:
        """命中的规则中体积上限最大的一条。"""
        return max((r for r in self.rules if r.matches(components)), key=lambda r: r.max_volume_mm3, default=None)


@dataclass(frozen=True)
class InterferenceOptions:
    """contact_depth_mm：网格来源的穿透深度不超过它算贴合。应 ≥ 两侧网格弦高之和。
    contact_volume_mm3：体积不超过它算贴合（SW 数值噪声）。"""

    contact_depth_mm: float = 0.02
    contact_volume_mm3: float = 1e-3
    resolution: int = 48

    def __post_init__(self) -> None:
        non_negative(self.contact_depth_mm, "contact_depth_mm")
        non_negative(self.contact_volume_mm3, "contact_volume_mm3")


# ---------------- 分类 ----------------

def classify(fact: InterferenceFact, policy: ExpectedPolicy, opt: InterferenceOptions,
             pair_total_mm3: float | None = None) -> Finding:
    """pair_total_mm3：同一对组件全部干涉处的合计体积，规则上限按它比较（防止大重叠被拆成小块后逐块放行）。"""
    def out(kind: FindingKind, reason: str) -> Finding:
        return Finding(fact.components, kind, fact.volume_mm3, fact.depth_mm, fact.points, reason, fact.box)

    if fact.volume_mm3 is None:
        return out(FindingKind.UNKNOWN, "来源未给出体积")
    if fact.volume_mm3 <= opt.contact_volume_mm3:
        return out(FindingKind.CONTACT, f"体积 ≤ {opt.contact_volume_mm3:g} mm³")
    if fact.depth_mm is not None and fact.depth_mm <= opt.contact_depth_mm:
        return out(FindingKind.CONTACT, f"穿透深度 ≤ {opt.contact_depth_mm:g} mm（网格离散误差内）")
    rule = policy.rule_for(fact.components)
    if rule is not None:
        total = fact.volume_mm3 if pair_total_mm3 is None else pair_total_mm3
        if total <= rule.max_volume_mm3:
            return out(rule.kind, rule.reason)
        return out(FindingKind.REAL, f"合计 {total:.1f}，超出“{rule.reason}”可解释的 {rule.max_volume_mm3:.1f} mm³")
    flag = "；SW 标记为紧固件，但不在件号规则内" if fact.is_fastener else ""
    return out(FindingKind.REAL, f"正确建模时这一对不应有体积重叠{flag}")


@dataclass(frozen=True)
class InterferenceReport(Record):
    """counts 按“处”计；n_pairs 是去重后的组件对数。"""

    findings: tuple[Finding, ...]
    counts: Mapping[str, int]
    n_pairs: int

    def of(self, kind: FindingKind) -> list[Finding]:
        return [f for f in self.findings if f.kind is kind]


def build_report(facts: Sequence[InterferenceFact], policy: ExpectedPolicy | None = None,
                 options: InterferenceOptions | None = None) -> InterferenceReport:
    opt, pol = options or InterferenceOptions(), policy or ExpectedPolicy()
    totals: dict[tuple[str, ...], float] = {}
    for f in facts:
        totals[pair_key(f.components)] = totals.get(pair_key(f.components), 0.0) + (f.volume_mm3 or 0.0)
    found = [classify(f, pol, opt, totals[pair_key(f.components)]) for f in facts]
    order = [FindingKind.REAL, FindingKind.UNKNOWN, FindingKind.EXPECTED, FindingKind.PLACEHOLDER, FindingKind.CONTACT]
    found.sort(key=lambda f: (order.index(f.kind), -(f.volume_mm3 or 0.0), f.components))
    return InterferenceReport(tuple(found), {k.value: sum(1 for f in found if f.kind is k) for k in order}, len(totals))


# ---------------- 归因 ----------------

@dataclass(frozen=True)
class RootCause(Record):
    """一个缺陷的根因：涉及哪些件号对、改哪个件、怎么改、凭什么这么说。"""

    title: str
    pairs: tuple[tuple[int, int], ...]
    where: str                                # "装配位姿" 或 "零件特征"
    fix: str
    evidence: str

    def covers(self, components: Sequence[str]) -> bool:
        items = tuple(sorted(n for c in components if (n := item_number(c)) is not None))
        return any(tuple(sorted(p)) == items for p in self.pairs)


@dataclass(frozen=True)
class DefectGroup(Record):
    cause: RootCause | None                   # None = 还没有归因
    pairs: tuple[str, ...]                    # 件型对
    regions: int
    total_mm3: float
    max_mm3: float


def group_defects(findings: Sequence[Finding], causes: Sequence[RootCause]) -> list[DefectGroup]:
    """REAL 项按根因归并，合计体积大的在前；没有根因的按件型对各自成组。"""
    groups: dict[object, tuple[RootCause | None, list[Finding]]] = {}
    for f in findings:
        if f.kind is not FindingKind.REAL:
            continue
        cause = next((c for c in causes if c.covers(f.components)), None)
        key: object = cause if cause is not None else pair_key([component_type(c) for c in f.components])
        groups.setdefault(key, (cause, []))[1].append(f)
    out: list[DefectGroup] = []
    for cause, fs in groups.values():
        vols = [f.volume_mm3 or 0.0 for f in fs]
        types = sorted({" × ".join(pair_key([component_type(c) for c in f.components])) for f in fs})
        out.append(DefectGroup(cause, tuple(types), len(fs), sum(vols), max(vols)))
    return sorted(out, key=lambda g: -g.total_mm3)


# ---------------- 网格引擎 ----------------

def _surface_contact(a: TriangleMesh, b: TriangleMesh, gap: float) -> tuple[bool, tuple[Vec3, ...]]:
    region = a.aabb.intersection(Aabb((b.aabb.lo[0] - gap, b.aabb.lo[1] - gap, b.aabb.lo[2] - gap),
                                      (b.aabb.hi[0] + gap, b.aabb.hi[1] + gap, b.aabb.hi[2] + gap)))
    if region is None:
        return False, ()
    ta = [t for t in a.triangles if Aabb.of(t).overlaps(region, gap)]
    tb = [t for t in b.triangles if Aabb.of(t).overlaps(region, gap)]
    points: list[Vec3] = []
    for i, j in cross_pairs([Aabb.of(t) for t in ta], [Aabb.of(t) for t in tb], gap):
        rel, p = relate(ta[i], tb[j], max(gap, 1e-6))
        if rel is not TriRelation.NONE and p is not None:
            points.append(p)
            if len(points) >= 5:
                break
    return bool(points), tuple(points)


def pair_fact(a: ComponentGeometry, b: ComponentGeometry, opt: InterferenceOptions) -> InterferenceFact | None:
    """一对组件的窄相。完全分离返回 None。"""
    ma, mb = a.mesh.transformed(a.pose), b.mesh.transformed(b.pose)
    est = estimate_overlap(ma, mb, opt.resolution)
    if est.volume_mm3 > 0:
        return InterferenceFact((a.name, b.name), est.volume_mm3, est.depth_mm, est.points)
    touching, pts = _surface_contact(ma, mb, 1e-6)
    return InterferenceFact((a.name, b.name), 0.0, 0.0, pts, touching=True) if touching else None


def mesh_facts(components: Sequence[ComponentGeometry], options: InterferenceOptions | None = None
               ) -> list[InterferenceFact]:
    """粗筛 → 窄相，返回所有重叠或接触的组件对。"""
    opt = options or InterferenceOptions()
    names = [c.name for c in components]
    if len(set(names)) != len(names):
        raise InputError("组件名必须唯一")
    boxes = [c.mesh.transformed(c.pose).aabb for c in components]
    facts = (pair_fact(components[i], components[j], opt) for i, j in self_pairs(boxes, 1e-6))
    return [f for f in facts if f is not None]
