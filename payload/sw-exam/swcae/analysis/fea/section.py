"""截面特性（mm 制）。目前只有实心/空心圆截面；其它截面直接构造 Section 即可接入单元。"""
from __future__ import annotations

import math
from dataclasses import dataclass

from swcae.core.errors import InputError
from swcae.core.units import non_negative, positive


@dataclass(frozen=True)
class Section:
    """a 面积；iy/iz 惯性矩；j 扭转常数；kappa 剪切修正系数；r_out 最外纤维半径（算应力用）。"""

    a: float
    iy: float
    iz: float
    j: float
    kappa: float
    r_out: float

    def __post_init__(self) -> None:
        for name in ("a", "iy", "iz", "j", "kappa", "r_out"):
            positive(getattr(self, name), f"section.{name}")


def circular(d_out: float, d_in: float = 0.0, nu: float = 0.3) -> Section:
    """圆/圆环截面：A=π(D²-d²)/4，I=π(D⁴-d⁴)/64，J=2I。

    κ 用 Cowper (1966)：m=d/D，κ = 6(1+ν)(1+m²)² / [(7+6ν)(1+m²)² + (20+12ν)m²]，m=0 时退化为实心圆。
    """
    positive(d_out, "d_out")
    if non_negative(d_in, "d_in") >= d_out:
        raise InputError(f"内径 {d_in} ≥ 外径 {d_out}")
    i = math.pi * (d_out**4 - d_in**4) / 64
    m2 = (d_in / d_out) ** 2
    q = (1 + m2) ** 2
    kappa = 6 * (1 + nu) * q / ((7 + 6 * nu) * q + (20 + 12 * nu) * m2)
    return Section(math.pi * (d_out**2 - d_in**2) / 4, i, i, 2 * i, kappa, d_out / 2)
