"""阶梯/锥形空心轴：由分段几何、支承、载荷自动划分网格 → FrameModel → 沿轴内力、应力、挠度。

轴线为全局 X。应力（圆截面）：σ = |N|/A + M·r/I，M=√(My²+Mz²)；扭转 τ = T·r/J；
外表面 von Mises = √(σ²+3τ²)。中性轴处另核横向剪切 τmax = |T|r/J + V/A·4/3·(ro²+ro·ri+ri²)/(ro²+ri²)，取两处较大者。
不含应力集中（退刀槽、键槽、花键根部需另乘 Kσ）。
"""
from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass

from swcae.analysis.fea.frame import Dof, Element, FrameModel, FrameSolution, LoadCase, NodalLoad, SectionForces, UniformLoad
from swcae.analysis.fea.section import circular
from swcae.core.errors import InputError
from swcae.core.materials import Material
from swcae.core.result import Record, SolveResult
from swcae.core.units import finite, positive
from swcae.core.vec import ZERO, Vec3, norm

RADIAL = frozenset({Dof.UY, Dof.UZ})


@dataclass(frozen=True)
class ShaftSegment:
    """[x0, x1] 段；外径/内径在两端给定，段内线性变化（d*_end=None 表示等径）。"""

    x0: float
    x1: float
    d_out: float
    d_in: float = 0.0
    d_out_end: float | None = None
    d_in_end: float | None = None

    def diameters(self, x: float) -> tuple[float, float]:
        s = (x - self.x0) / (self.x1 - self.x0)
        oe = self.d_out if self.d_out_end is None else self.d_out_end
        ie = self.d_in if self.d_in_end is None else self.d_in_end
        return self.d_out + (oe - self.d_out) * s, self.d_in + (ie - self.d_in) * s


@dataclass(frozen=True)
class ShaftSpec:
    name: str
    segments: tuple[ShaftSegment, ...]
    material: Material

    def __post_init__(self) -> None:
        if not self.segments:
            raise InputError("轴没有分段")
        for a in self.segments:
            positive(a.x1 - a.x0, f"{self.name} 段长")
        for a, b in zip(self.segments, self.segments[1:], strict=False):
            if abs(a.x1 - b.x0) > 1e-9:
                raise InputError(f"{self.name} 分段不连续：{a.x1} → {b.x0}")

    @property
    def x0(self) -> float:
        return self.segments[0].x0

    @property
    def x1(self) -> float:
        return self.segments[-1].x1

    def volume(self) -> float:
        """各段空心圆台体积之和 Σ πL/12·(D0²+D0·D1+D1²)（外减内），mm³。"""
        def cone(a: float, b: float) -> float:
            return a * a + a * b + b * b
        return sum(math.pi * (s.x1 - s.x0) / 12 * (cone(s.diameters(s.x0)[0], s.diameters(s.x1)[0])
                                                   - cone(s.diameters(s.x0)[1], s.diameters(s.x1)[1]))
                   for s in self.segments)


@dataclass(frozen=True)
class ShaftSupport:
    x: float
    dofs: frozenset[Dof] = RADIAL


@dataclass(frozen=True)
class PointLoad:
    x: float
    force: Vec3 = ZERO
    moment: Vec3 = ZERO


@dataclass(frozen=True)
class ShaftCase:
    """q 为沿全长的均布力 N/mm（全局 Y/Z，例如自重）。"""

    name: str
    loads: tuple[PointLoad, ...]
    q: Vec3 = ZERO


@dataclass(frozen=True)
class StationResult(Record):
    x: float
    d_out: float
    d_in: float
    axial_n: float
    shear_n: float
    torque_nmm: float
    bending_nmm: float
    sigma_mpa: float
    tau_mpa: float
    von_mises_mpa: float


@dataclass(frozen=True)
class ShaftSolution:
    spec: ShaftSpec
    case: ShaftCase
    x: tuple[float, ...]
    frame: FrameSolution
    stations: tuple[StationResult, ...]

    def deflection(self, x: float) -> float:
        """节点处横向合成挠度 √(v²+w²)；x 必须是节点（分段点、支承点、载荷点总是节点）。"""
        d = self.frame.displacements[self.node(x)]
        return math.hypot(d[1], d[2])

    def displacement(self, x: float, dof: Dof) -> float:
        return self.frame.displacements[self.node(x)][int(dof)]

    def node(self, x: float) -> int:
        k = min(range(len(self.x)), key=lambda i: abs(self.x[i] - x))
        if abs(self.x[k] - x) > 1e-6:
            raise InputError(f"x={x} 不是节点")
        return k

    def summary(self) -> SolveResult:
        disp = self.frame.displacements
        defl = [math.hypot(d[1], d[2]) for d in disp]
        k = max(range(len(defl)), key=lambda i: defl[i])
        worst = max(self.stations, key=lambda s: s.von_mises_mpa)
        twist = [d[3] for d in disp]
        limit = self.spec.material.strength_limit
        return SolveResult(self.case.name, defl[k], self.x[k], max(twist) - min(twist), worst.von_mises_mpa, worst.x,
                           limit / worst.von_mises_mpa if worst.von_mises_mpa > 0 else None, self.frame.residual)


def _mesh(spec: ShaftSpec, marks: Sequence[float], n_per_segment: int) -> list[float]:
    for m in marks:
        if not spec.x0 - 1e-9 <= finite(m, "x") <= spec.x1 + 1e-9:
            raise InputError(f"位置 x={m} 不在轴 [{spec.x0}, {spec.x1}] 上")
    xs = {round(m, 9) for m in marks}
    for s in spec.segments:
        xs |= {round(s.x0 + (s.x1 - s.x0) * k / n_per_segment, 9) for k in range(n_per_segment + 1)}
    out = sorted(xs)
    return [x for i, x in enumerate(out) if i == 0 or x - out[i - 1] > 1e-7]


def _station(spec: ShaftSpec, x: float, d: tuple[float, float], f: SectionForces) -> StationResult:
    sec = circular(d[0], d[1], spec.material.nu)
    m, v = math.hypot(f.my, f.mz), math.hypot(f.vy, f.vz)
    sigma = abs(f.n) / sec.a + m * sec.r_out / sec.iz
    tau = abs(f.t) * sec.r_out / sec.j
    ro, ri = d[0] / 2, d[1] / 2
    tau_v = v / sec.a * 4 / 3 * (ro * ro + ro * ri + ri * ri) / (ro * ro + ri * ri)
    vm = max(math.sqrt(sigma**2 + 3 * tau**2), math.sqrt((f.n / sec.a) ** 2 + 3 * (tau + tau_v) ** 2))
    return StationResult(x, d[0], d[1], f.n, v, f.t, m, sigma, tau, vm)


def solve_shaft(spec: ShaftSpec, supports: Sequence[ShaftSupport], cases: Sequence[ShaftCase],
                n_per_segment: int = 2, shear: bool = False) -> list[ShaftSolution]:
    """单元截面取单元中点直径（锥段因此有 O(h²) 误差，等径段无误差）。"""
    if n_per_segment < 1:
        raise InputError("n_per_segment ≥ 1")
    xs = _mesh(spec, [s.x for s in supports] + [p.x for c in cases for p in c.loads], n_per_segment)
    dia: list[tuple[float, float]] = []
    for a, b in itertools.pairwise(xs):
        mid = (a + b) / 2
        dia.append(next(s for s in spec.segments if s.x0 <= mid <= s.x1).diameters(mid))
    nodes = tuple((x, 0.0, 0.0) for x in xs)
    elements = tuple(Element(i, i + 1, circular(d[0], d[1], spec.material.nu), spec.material) for i, d in enumerate(dia))

    def at(x: float) -> int:
        return min(range(len(xs)), key=lambda i: abs(xs[i] - x))

    fixed: dict[int, frozenset[Dof]] = {}
    for s in supports:
        fixed[at(s.x)] = fixed.get(at(s.x), frozenset()) | s.dofs
    model = FrameModel(nodes, elements, fixed, shear)
    lcs = [LoadCase(c.name, tuple(NodalLoad(at(p.x), p.force, p.moment) for p in c.loads),
                    tuple(UniformLoad(e, c.q) for e in range(len(elements))) if norm(c.q) > 0 else ()) for c in cases]
    out: list[ShaftSolution] = []
    for case, sol in zip(cases, model.solve(lcs), strict=True):
        cuts = 11 if norm(case.q) > 0 else 2
        st = tuple(_station(spec, xs[e] + s, dia[e], sol.forces_at(e, s)) for e in range(len(elements))
                   for s in (model.length(e) * k / (cuts - 1) for k in range(cuts)))
        out.append(ShaftSolution(spec, case, tuple(xs), sol, st))
    return out
