"""材料表。强度值为教材/标准中的常用名义值，按记忆录入，未联网逐条核对原文；重要用途请以实物材质单替换。

单位：E/G/σ/τ 为 MPa，ρ 为 g/cm³。毛坯尺寸对调质钢强度影响很大（40Cr 见两条记录）。
"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from types import MappingProxyType

from swcae.core.errors import InputError
from swcae.core.units import positive


@dataclass(frozen=True)
class Material:
    key: str
    name: str
    e_mpa: float
    nu: float
    rho_g_cm3: float
    sigma_b: float                     # 抗拉强度
    sigma_s: float | None              # 屈服强度；脆性材料为 None
    source: str
    sigma_m1: float | None = None      # 弯曲疲劳极限 σ-1
    tau_m1: float | None = None        # 扭转疲劳极限 τ-1
    allow_m1: float | None = None      # 轴的许用弯曲应力 [σ-1]
    shear_modulus_mpa: float | None = None

    def __post_init__(self) -> None:
        positive(self.e_mpa, "E")
        positive(self.rho_g_cm3, "ρ")
        positive(self.sigma_b, "σb")
        if not 0.0 <= self.nu < 0.5:
            raise InputError(f"泊松比越界 {self.nu}")
        if self.sigma_s is not None and positive(self.sigma_s, "σs") > self.sigma_b:
            raise InputError(f"{self.key}: σs > σb")

    @property
    def g_mpa(self) -> float:
        """剪切模量：给定值优先，否则各向同性 G = E/(2(1+ν))。"""
        return self.shear_modulus_mpa or self.e_mpa / (2.0 * (1.0 + self.nu))

    @property
    def strength_limit(self) -> float:
        """静强度极限：塑性材料取 σs，脆性材料取 σb。"""
        return self.sigma_b if self.sigma_s is None else self.sigma_s

    def allowable_static(self, safety: float) -> float:
        return self.strength_limit / positive(safety, "safety")


_SHAFT = "机械设计教材（濮良贵）轴常用材料表"
_ALL = (
    Material("45", "45 钢 调质（毛坯 ≤200）", 206000, 0.30, 7.85, 640, 355, f"{_SHAFT}", 275, 155, 60),
    Material("35", "35 钢 正火", 206000, 0.30, 7.85, 530, 315, "GB/T 699 名义值"),
    Material("40Cr", "40Cr 调质（试样毛坯 25 的名义值）", 206000, 0.30, 7.85, 980, 785,
             "GB/T 3077 名义值，TASK_CAE §3C 指定 σs≈785；仅适用于小截面", 355, 200, 70),
    Material("40Cr_d100", "40Cr 调质（毛坯 ≤100）", 206000, 0.30, 7.85, 735, 540,
             f"{_SHAFT}；主轴 Ø36 属此档，偏安全", 355, 200, 70),
    Material("HT200", "灰铸铁 HT200", 110000, 0.25, 7.2, 200, None, "GB/T 9439 牌号值；E 取 100~130 GPa 中偏低值"),
    Material("65Mn", "65Mn 弹簧钢丝（d≈0.5）", 206000, 0.30, 7.85, 1800, None,
             "弹簧钢丝教材常用区间假设值；σb 随丝径变化，需材质单确认", shear_modulus_mpa=79000),
)
MATERIALS: Mapping[str, Material] = MappingProxyType({m.key: m for m in _ALL})


def material(key: str) -> Material:
    try:
        return MATERIALS[key]
    except KeyError:
        raise InputError(f"未知材料 {key!r}，可用 {sorted(MATERIALS)}") from None
