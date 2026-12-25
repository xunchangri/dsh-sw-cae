"""普通圆柱蜗杆传动（轴交角 90°，变位系数 0）。公式取机械设计教材（濮良贵《机械设计》蜗杆传动章）。"""
from __future__ import annotations

import math
from dataclasses import dataclass

from swcae.core.errors import InputError
from swcae.core.result import CheckResult, check, info
from swcae.core.units import non_negative, positive

_BOOK = "机械设计教材 蜗杆传动章"


@dataclass(frozen=True)
class WormPair:
    """m 模数；d1 蜗杆分度圆；friction_angle_deg 为当量摩擦角 ρ′（钢-钢、低速、一般润滑约 5.7°~6.8°）。"""

    m: float = 1.5
    z1: int = 1
    z2: int = 25
    d1: float = 22.5
    pressure_angle_deg: float = 20.0
    friction_angle_deg: float = 6.0

    def __post_init__(self) -> None:
        positive(self.m, "m")
        positive(self.d1, "d1")
        if self.z1 < 1 or self.z2 < 1:
            raise InputError("z1、z2 ≥ 1")
        non_negative(self.friction_angle_deg, "ρ′")

    @property
    def q(self) -> float:
        """直径系数 q = d1/m。"""
        return self.d1 / self.m

    @property
    def d2(self) -> float:
        return self.m * self.z2

    @property
    def center_distance(self) -> float:
        """a = (d1+d2)/2。"""
        return (self.d1 + self.d2) / 2

    @property
    def lead_angle_deg(self) -> float:
        """tanγ = z1/q。"""
        return math.degrees(math.atan(self.z1 / self.q))

    @property
    def ratio(self) -> float:
        return self.z2 / self.z1

    @property
    def efficiency(self) -> float:
        """啮合效率（蜗杆主动）η = tanγ/tan(γ+ρ′)；不含轴承与搅油损失。"""
        g = math.radians(self.lead_angle_deg)
        return math.tan(g) / math.tan(g + math.radians(self.friction_angle_deg))

    @property
    def self_locking(self) -> bool:
        """γ ≤ ρ′ 时反行程自锁（静态判据；振动下不可靠）。"""
        return self.lead_angle_deg <= self.friction_angle_deg

    def output_torque(self, t1: float) -> float:
        """T2 = i·T1·η。"""
        return self.ratio * positive(t1, "T1") * self.efficiency


@dataclass(frozen=True)
class WormForces:
    """啮合力（N）：ft1=fa2 蜗杆圆周力，fa1=ft2 蜗轮圆周力，fr 径向力。"""

    ft1: float
    fa1: float
    fr: float


def worm_forces(pair: WormPair, t1: float) -> WormForces:
    """Ft1=2T1/d1，Ft2=2T2/d2=Fa1，Fr=Ft2·tanα。"""
    ft2 = 2 * pair.output_torque(t1) / pair.d2
    return WormForces(2 * t1 / pair.d1, ft2, ft2 * math.tan(math.radians(pair.pressure_angle_deg)))


def worm_checks(pair: WormPair, t1: float, *, z_e: float, allow_contact: float | None, allow_bending: float | None,
                k: float = 1.1, y_fa2: float = 2.62, notes: tuple[str, ...] = ()) -> list[CheckResult]:
    """接触 σH = Z_E·√(9K·T2/(m²·d1·z2²)) ≤ [σH]；弯曲 σF = 1.53K·T2·Y_Fa2·Y_β/(d1·d2·m) ≤ [σF]，Y_β = 1-γ/140°。

    z_e：材料弹性系数 √MPa（钢-钢 189.8；钢-青铜/铸铁约 160）。y_fa2 默认取当量齿数 zv2≈25 的直齿外齿轮齿形系数。
    教材的蜗轮许用应力表只有青铜和铸铁；钢-钢配对的承载常由胶合限制，因此另出一条 NEED_MORE_DATA。
    """
    t2 = pair.output_torque(t1)
    common: dict[str, float | str] = {"T1": t1, "T2": t2, "K": k, "m": pair.m, "d1": pair.d1, "z2": pair.z2}
    s_h = positive(z_e, "Z_E") * math.sqrt(9 * positive(k, "K") * t2 / (pair.m**2 * pair.d1 * pair.z2**2))
    y_b = 1 - pair.lead_angle_deg / 140
    s_f = 1.53 * k * t2 * positive(y_fa2, "Y_Fa2") * y_b / (pair.d1 * pair.d2 * pair.m)
    return [
        info("蜗杆副 效率 η", "tanγ/tan(γ+ρ′)", {"γ_deg": pair.lead_angle_deg, "ρ′_deg": pair.friction_angle_deg},
             pair.efficiency, "-", assumptions=("ρ′ 为假设值，未实测",), source=_BOOK),
        info("蜗轮输出转矩 T2", "i·T1·η", {"i": pair.ratio, "T1": t1, "η": pair.efficiency}, t2, "N·mm", source=_BOOK),
        check("蜗轮齿面接触 σH", "Z_E·√(9K·T2/(m²·d1·z2²))", {**common, "Z_E": z_e}, s_h, "MPa", allow_contact,
              assumptions=notes, source=_BOOK),
        check("蜗轮齿根弯曲 σF", "1.53K·T2·Y_Fa2·Y_β/(d1·d2·m)", {**common, "Y_Fa2": y_fa2, "Y_β": y_b}, s_f, "MPa",
              allow_bending, assumptions=notes, source=_BOOK),
        check("蜗杆副 抗胶合", "钢-钢配对无通用许用值", {"滑动副": "45/45"}, s_h, "MPa", None,
              assumptions=("需要润滑方式、滑动速度、齿面硬度或试验数据",)),
    ]
