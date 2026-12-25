"""圆柱螺旋压缩弹簧（机械设计教材 弹簧章；曲度系数用 Wahl 公式）。"""
from __future__ import annotations

import math
from dataclasses import dataclass

from swcae.core.errors import InputError
from swcae.core.materials import Material
from swcae.core.result import CheckResult, check, info
from swcae.core.units import positive

_BOOK = "机械设计教材 弹簧章"


@dataclass(frozen=True)
class SpringSpec:
    """d 线径，d2 中径，n 有效圈，free_length 自由高，dead_coils 支承圈。"""

    d: float
    d2: float
    n: float
    free_length: float
    dead_coils: float = 2.0

    def __post_init__(self) -> None:
        for name in ("d", "d2", "n", "free_length"):
            positive(getattr(self, name), name)
        if self.index <= 1:
            raise InputError(f"旋绕比 C={self.index:.3g} ≤ 1")

    @property
    def index(self) -> float:
        return self.d2 / self.d

    @property
    def wahl(self) -> float:
        """K = (4C-1)/(4C-4) + 0.615/C。"""
        c = self.index
        return (4 * c - 1) / (4 * c - 4) + 0.615 / c

    def rate(self, g: float) -> float:
        """k = G·d⁴/(8·D2³·n)，N/mm。"""
        return positive(g, "G") * self.d**4 / (8 * self.d2**3 * self.n)

    @property
    def solid_height(self) -> float:
        return (self.n + self.dead_coils) * self.d

    def stress(self, force: float) -> float:
        """τ = K·8F·D2/(πd³)。"""
        return self.wahl * 8 * positive(force, "F") * self.d2 / (math.pi * self.d**3)


def spring_checks(item: str, sp: SpringSpec, deflection: float, mat: Material, allow_tau: float | None
                  ) -> list[CheckResult]:
    """给定工作压缩量 λ：F=kλ，校核切应力、并圈余量、旋绕比仅报数。"""
    k = sp.rate(mat.g_mpa)
    force = k * positive(deflection, "λ")
    note = ("d/D2/n 为按包络选取的假设值，试卷未给", f"材料 {mat.name}")
    base: dict[str, float | str] = {"d": sp.d, "D2": sp.d2, "n": sp.n, "λ": deflection}
    return [info(f"{item} 刚度 k", "G·d⁴/(8·D2³·n)", {**base, "G": mat.g_mpa}, k, "N/mm", assumptions=note, source=_BOOK),
            info(f"{item} 工作力 F", "k·λ", {**base, "k": k}, force, "N", assumptions=note, source=_BOOK),
            check(f"{item} 切应力 τ", "K·8F·D2/(πd³)", {**base, "F": force, "K": sp.wahl}, sp.stress(force), "MPa",
                  allow_tau, assumptions=note, source=_BOOK),
            check(f"{item} 压缩量不并圈", "λ ≤ H0-(n+n2)·d", {**base, "H0": sp.free_length}, deflection, "mm",
                  sp.free_length - sp.solid_height, assumptions=note, source=_BOOK)]
