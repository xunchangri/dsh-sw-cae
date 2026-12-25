"""三维框架有限元。每节点 6 自由度 (u, v, w, φx, φy, φz)；力 N、力矩 N·mm、长度 mm、E/G MPa、转角 rad。

单元：两节点 Hermite 梁 + 线性杆 + 线性扭杆（Przemieniecki, Theory of Matrix Structural Analysis 的 12×12 矩阵）；
剪切项 Φ = 12EI/(κGAL²)，Φ=0 即 Euler-Bernoulli。假设：小变形、线弹性、单元内等截面、剪心与形心重合、自由扭转。
等截面单元在节点力和均布载荷下节点位移是精确解，离散误差只来自变截面近似。
"""
from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from enum import IntEnum

from swcae.analysis.fea.linalg import SkylineMatrix
from swcae.analysis.fea.section import Section
from swcae.core.errors import InputError
from swcae.core.materials import Material
from swcae.core.units import finite
from swcae.core.vec import EY, EZ, ZERO, RigidTransform, Vec3, add, cross, dot, norm, sub, unit


class Dof(IntEnum):
    UX = 0
    UY = 1
    UZ = 2
    RX = 3
    RY = 4
    RZ = 5


Matrix = list[list[float]]


@dataclass(frozen=True)
class Element:
    """节点 i→j 的直梁；局部 x 沿 i→j，局部 y 在 up 与 x 张成的平面内（up 默认全局 Y）。"""

    i: int
    j: int
    section: Section
    material: Material
    up: Vec3 = EY


@dataclass(frozen=True)
class NodalLoad:
    node: int
    force: Vec3 = ZERO
    moment: Vec3 = ZERO


@dataclass(frozen=True)
class UniformLoad:
    """满布整个单元的均布力 N/mm，局部坐标系。"""

    element: int
    q: Vec3


@dataclass(frozen=True)
class LoadCase:
    name: str
    nodal: tuple[NodalLoad, ...] = ()
    uniform: tuple[UniformLoad, ...] = ()

    @staticmethod
    def combine(name: str, parts: Sequence[tuple[float, LoadCase]]) -> LoadCase:
        """线性组合 Σ k·工况。"""
        def s(k: float, v: Vec3) -> Vec3:
            return (k * v[0], k * v[1], k * v[2])
        return LoadCase(name, tuple(NodalLoad(n.node, s(k, n.force), s(k, n.moment)) for k, c in parts for n in c.nodal),
                        tuple(UniformLoad(u.element, s(k, u.q)) for k, c in parts for u in c.uniform))


@dataclass(frozen=True)
class SectionForces:
    """截面内力（作用在外法线为 +x 的截面上，局部系）。"""

    n: float
    vy: float
    vz: float
    t: float
    my: float
    mz: float


def local_stiffness(length: float, sec: Section, mat: Material, shear: bool) -> Matrix:
    e, g = mat.e_mpa, mat.g_mpa
    k: Matrix = [[0.0] * 12 for _ in range(12)]

    def put(i: int, j: int, v: float) -> None:
        k[i][j] = k[j][i] = v

    for a, stiff in ((0, e * sec.a / length), (3, g * sec.j / length)):
        put(a, a, stiff)
        put(a + 6, a + 6, stiff)
        put(a, a + 6, -stiff)
    # (挠度, 转角) 自由度与转角符号：xy 平面 (v, φz) 为 +；xz 平面 (w, φy) 为 -
    for d, r, inertia, sg in ((1, 5, sec.iz, 1.0), (2, 4, sec.iy, -1.0)):
        phi = 12 * e * inertia / (sec.kappa * g * sec.a * length**2) if shear else 0.0
        c = e * inertia / ((1 + phi) * length**3)
        put(d, d, 12 * c)
        put(d + 6, d + 6, 12 * c)
        put(d, d + 6, -12 * c)
        put(d, r, sg * 6 * length * c)
        put(d, r + 6, sg * 6 * length * c)
        put(d + 6, r, -sg * 6 * length * c)
        put(d + 6, r + 6, -sg * 6 * length * c)
        put(r, r, (4 + phi) * length**2 * c)
        put(r + 6, r + 6, (4 + phi) * length**2 * c)
        put(r, r + 6, (2 - phi) * length**2 * c)
    return k


def equivalent_load(length: float, q: Vec3) -> list[float]:
    """均布载荷的一致节点力：qL/2 与 ±qL²/12。"""
    f = [0.0] * 12
    for a in range(3):
        f[a] = f[a + 6] = q[a] * length / 2
    m = length**2 / 12
    f[5], f[11] = q[1] * m, -q[1] * m
    f[4], f[10] = -q[2] * m, q[2] * m
    return f


@dataclass(frozen=True)
class FrameSolution:
    model: FrameModel
    case: LoadCase
    displacements: tuple[tuple[float, ...], ...]     # 每节点 6 个，全局系
    reactions: Mapping[int, tuple[float, ...]]       # 有约束的节点 → 6 个反力分量（自由方向为 0）
    end_forces: tuple[tuple[float, ...], ...]        # 每单元 12 个节点力，局部系
    residual: float                                  # 全局力/力矩不平衡量，相对外载

    def forces_at(self, element: int, s: float) -> SectionForces:
        """距单元 i 端 s (mm) 处的截面内力，由 [0,s] 段平衡得到。"""
        length = self.model.length(element)
        if not -1e-9 <= finite(s, "s") <= length * (1 + 1e-9):
            raise InputError(f"s={s} 超出单元长度 {length}")
        f = self.end_forces[element]
        q = self.model.element_q(self.case, element)
        return SectionForces(-(f[0] + q[0] * s), -(f[1] + q[1] * s), -(f[2] + q[2] * s), -f[3],
                             -f[4] - s * f[2] - q[2] * s * s / 2, -f[5] + s * f[1] + q[1] * s * s / 2)


@dataclass(frozen=True)
class FrameModel:
    nodes: tuple[Vec3, ...]
    elements: tuple[Element, ...]
    supports: Mapping[int, frozenset[Dof]]
    shear: bool = False

    def __post_init__(self) -> None:
        for k, el in enumerate(self.elements):
            if not (0 <= el.i < len(self.nodes) and 0 <= el.j < len(self.nodes)):
                raise InputError(f"单元 {k} 的节点越界")
            if self.length(k) <= 0:
                raise InputError(f"单元 {k} 长度为零")
        if any(n not in range(len(self.nodes)) for n in self.supports):
            raise InputError("支承节点越界")

    def length(self, element: int) -> float:
        el = self.elements[element]
        return norm(sub(self.nodes[el.j], self.nodes[el.i]))

    def element_q(self, case: LoadCase, element: int) -> Vec3:
        q = ZERO
        for u in case.uniform:
            if u.element == element:
                q = add(q, u.q)
        return q

    def axes(self, element: int) -> tuple[Vec3, Vec3, Vec3]:
        """局部轴在全局系中的方向（3 行）。"""
        el = self.elements[element]
        x = unit(sub(self.nodes[el.j], self.nodes[el.i]))
        up = el.up if norm(cross(x, el.up)) > 1e-6 else EZ
        z = unit(cross(x, up))
        frame = RigidTransform.from_axes(x, cross(z, x))
        r = frame.r
        return ((r[0][0], r[1][0], r[2][0]), (r[0][1], r[1][1], r[2][1]), (r[0][2], r[1][2], r[2][2]))

    def _to_local(self, element: int, g: Sequence[float]) -> list[float]:
        ax = self.axes(element)
        return [dot(ax[a], (g[b], g[b + 1], g[b + 2])) for b in range(0, 12, 3) for a in range(3)]

    def _to_global(self, element: int, v: Sequence[float]) -> list[float]:
        ax = self.axes(element)
        return [sum(ax[a][c] * v[b + a] for a in range(3)) for b in range(0, 12, 3) for c in range(3)]

    def _global_stiffness(self, element: int) -> Matrix:
        el = self.elements[element]
        k = local_stiffness(self.length(element), el.section, el.material, self.shear)
        half = [self._to_global(element, row) for row in k]                       # K_l·T
        cols = [self._to_global(element, [half[r][c] for r in range(12)]) for c in range(12)]
        return cols                                                               # 对称，行列互换无影响

    def _element_dofs(self, element: int) -> list[int]:
        el = self.elements[element]
        return [6 * el.i + a for a in range(6)] + [6 * el.j + a for a in range(6)]

    def solve(self, cases: Sequence[LoadCase]) -> list[FrameSolution]:
        """一次分解，解全部工况。约束不足时抛 SingularSystemError。"""
        n = 6 * len(self.nodes)
        fixed = {6 * node + int(d) for node, dofs in self.supports.items() for d in dofs}
        free = [i for i in range(n) if i not in fixed]
        if not free:
            raise InputError("没有自由自由度")
        pos = {g: k for k, g in enumerate(free)}
        kmat = SkylineMatrix(len(free))
        for e in range(len(self.elements)):
            ke, dofs = self._global_stiffness(e), self._element_dofs(e)
            for a in range(12):
                for b in range(a + 1):
                    if dofs[a] in pos and dofs[b] in pos:
                        kmat.add(pos[dofs[a]], pos[dofs[b]], ke[a][b])
        factor = kmat.factor()
        out: list[FrameSolution] = []
        for case in cases:
            f = self._load_vector(case, n)
            x = factor.solve([f[g] for g in free])
            u = [0.0] * n
            for g, v in zip(free, x, strict=True):
                u[g] = v
            out.append(self._recover(case, u, f))
        return out

    def _load_vector(self, case: LoadCase, n: int) -> list[float]:
        f = [0.0] * n
        for ld in case.nodal:
            if not 0 <= ld.node < len(self.nodes):
                raise InputError(f"载荷节点越界 {ld.node}")
            for a, v in enumerate((*ld.force, *ld.moment)):
                f[6 * ld.node + a] += finite(v, "load")
        for u in case.uniform:
            if not 0 <= u.element < len(self.elements):
                raise InputError(f"载荷单元越界 {u.element}")
            fe = self._to_global(u.element, equivalent_load(self.length(u.element), u.q))
            for d, v in zip(self._element_dofs(u.element), fe, strict=True):
                f[d] += v
        return f

    def _recover(self, case: LoadCase, u: list[float], f: list[float]) -> FrameSolution:
        internal = [0.0] * len(u)
        ends: list[tuple[float, ...]] = []
        for e, el in enumerate(self.elements):
            dofs = self._element_dofs(e)
            ul = self._to_local(e, [u[d] for d in dofs])
            k = local_stiffness(self.length(e), el.section, el.material, self.shear)
            fl = [sum(a * b for a, b in zip(row, ul, strict=True)) for row in k]
            for d, v in zip(dofs, self._to_global(e, fl), strict=True):
                internal[d] += v
            feq = equivalent_load(self.length(e), self.element_q(case, e))
            ends.append(tuple(a - b for a, b in zip(fl, feq, strict=True)))
        react = {node: tuple(internal[6 * node + a] - f[6 * node + a] if Dof(a) in dofs_ else 0.0 for a in range(6))
                 for node, dofs_ in self.supports.items()}
        disp = tuple(tuple(u[6 * i:6 * i + 6]) for i in range(len(self.nodes)))
        return FrameSolution(self, case, disp, react, tuple(ends), self._imbalance(f, react))

    def _imbalance(self, f: Sequence[float], react: Mapping[int, tuple[float, ...]]) -> float:
        """Σ力 与 Σ对原点力矩 的残差 / 外载量级。"""
        total, mom, fscale, mscale = ZERO, ZERO, 0.0, 0.0
        for i, p in enumerate(self.nodes):
            r = react.get(i, (0.0,) * 6)
            fv: Vec3 = (f[6 * i] + r[0], f[6 * i + 1] + r[1], f[6 * i + 2] + r[2])
            mv: Vec3 = (f[6 * i + 3] + r[3], f[6 * i + 4] + r[4], f[6 * i + 5] + r[5])
            total, mom = add(total, fv), add(mom, add(mv, cross(p, fv)))
            fscale += sum(map(abs, f[6 * i:6 * i + 3]))
            mscale += sum(map(abs, f[6 * i + 3:6 * i + 6])) + norm(p) * sum(map(abs, f[6 * i:6 * i + 3]))
        return max(norm(total) / fscale if fscale else norm(total), norm(mom) / mscale if mscale else norm(mom))
