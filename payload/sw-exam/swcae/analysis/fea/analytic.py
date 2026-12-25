"""独立的解析对照（材料力学公式 + 单位载荷法），不使用任何刚度矩阵代码。单位 mm、N、MPa。"""
from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass

from swcae.core.errors import InputError
from swcae.core.units import positive


def cantilever_tip_load(p: float, length: float, e: float, i: float) -> tuple[float, float]:
    """(δ, θ) = (PL³/3EI, PL²/2EI)。"""
    ei = positive(e, "E") * positive(i, "I")
    return p * length**3 / (3 * ei), p * length**2 / (2 * ei)


def cantilever_uniform(q: float, length: float, e: float, i: float) -> tuple[float, float]:
    """(δ, θ) = (qL⁴/8EI, qL³/6EI)。"""
    ei = positive(e, "E") * positive(i, "I")
    return q * length**4 / (8 * ei), q * length**3 / (6 * ei)


def simply_supported_mid(p: float, length: float, e: float, i: float) -> tuple[float, float]:
    """(δ, Mmax) = (PL³/48EI, PL/4)。"""
    return p * length**3 / (48 * positive(e, "E") * positive(i, "I")), p * length / 4


def tapered_cantilever_tip(p: float, length: float, e: float, d_tip: float, d_root: float) -> float:
    """实心圆锥悬臂端载：δ = 64PL³/(3πE·d_tip·d_root³)（Gere, Mechanics of Materials 锥形梁例题）。"""
    return 64 * p * length**3 / (3 * math.pi * positive(e, "E") * positive(d_tip, "d") * positive(d_root, "d") ** 3)


@dataclass(frozen=True)
class Stretch:
    """一段等截面 [x0, x1]，惯性矩 i、极惯性矩 j。"""

    x0: float
    x1: float
    i: float
    j: float


def twist(stretches: Sequence[Stretch], x_from: float, x_to: float, torque: float, g: float) -> float:
    """φ = Σ T·ΔL/(G·J)，rad。"""
    if x_to < x_from:
        raise InputError("x_to ≥ x_from")
    return sum(torque * max(0.0, min(s.x1, x_to) - max(s.x0, x_from)) / (positive(g, "G") * s.j) for s in stretches)


@dataclass(frozen=True)
class TwoSupportBeam:
    """两径向支承（可外伸）的静定梁，受集中横力 (x, P) 与集中力偶 (x, M)。"""

    a: float
    b: float
    forces: tuple[tuple[float, float], ...] = ()
    couples: tuple[tuple[float, float], ...] = ()

    def __post_init__(self) -> None:
        positive(self.b - self.a, "支距")

    def reactions(self) -> tuple[float, float]:
        rb = -(sum(p * (x - self.a) for x, p in self.forces) + sum(m for _, m in self.couples)) / (self.b - self.a)
        return -sum(p for _, p in self.forces) - rb, rb

    def moment(self, x: float, right: bool = False) -> float:
        """x 截面弯矩（左段平衡），与 EI·v'' 同号：M(x) = Σ_{xi<x} Pi·(x-xi) - Σ_{xi<x} Mi。

        力偶作用点处弯矩有跳跃：right=False 取左极限，True 取右极限。
        """
        ra, rb = self.reactions()
        pts = [*self.forces, (self.a, ra), (self.b, rb)]
        return sum(p * (x - xi) for xi, p in pts if xi < x) - sum(m for xi, m in self.couples if xi < x or (right and xi == x))

    def marks(self) -> list[float]:
        return [self.a, self.b, *(x for x, _ in self.forces), *(x for x, _ in self.couples)]


def deflection(beam: TwoSupportBeam, stretches: Sequence[Stretch], at: float, e: float) -> float:
    """单位载荷法 v(at) = ∫ M·m/(EI) dx，m 为 at 处单位力的弯矩。

    分段内 M、m 均为线性，乘积为二次，Simpson 公式精确。纯弯曲（不含剪切变形）。
    """
    unit = TwoSupportBeam(beam.a, beam.b, ((at, 1.0),))
    xs = sorted({*beam.marks(), *unit.marks(), *(s.x0 for s in stretches), *(s.x1 for s in stretches)})
    total = 0.0
    for x0, x1 in itertools.pairwise(xs):
        mid = (x0 + x1) / 2
        s = next((s for s in stretches if s.x0 <= mid <= s.x1), None)
        if s is None:
            raise InputError(f"x={mid} 处没有截面")
        f = [beam.moment(x, r) * unit.moment(x, r) for x, r in ((x0, True), (mid, False), (x1, False))]
        total += (x1 - x0) / 6 * (f[0] + 4 * f[1] + f[2]) / (positive(e, "E") * s.i)
    return total
