"""轴的弯扭合成与扭转刚度（机械设计教材 轴章；第三强度理论）。"""
from __future__ import annotations

import math

from swcae.core.errors import InputError
from swcae.core.materials import Material
from swcae.core.result import CheckResult, Limit, check
from swcae.core.units import non_negative, positive

_BOOK = "机械设计教材 轴章"


def _moduli(d: float, d_in: float) -> tuple[float, float]:
    """W = πd³(1-β⁴)/32，Wt = 2W，β = d_in/d。"""
    if non_negative(d_in, "d_in") >= positive(d, "d"):
        raise InputError(f"内径 {d_in} ≥ 外径 {d}")
    w = math.pi * d**3 / 32 * (1 - (d_in / d) ** 4)
    return w, 2 * w


def shaft_torsion(item: str, torque: float, d: float, allow_tau: float | None, d_in: float = 0.0) -> CheckResult:
    """τ = T/Wt；实心轴即 16T/(πd³)。"""
    _, wt = _moduli(d, d_in)
    return check(f"{item} 扭转 τ", "T/Wt", {"T": torque, "d": d, "d_in": d_in}, non_negative(torque, "T") / wt, "MPa",
                 allow_tau, source=_BOOK)


def shaft_combined(item: str, bending: float, torque: float, d: float, mat: Material, d_in: float = 0.0,
                   alpha: float = 0.6) -> CheckResult:
    """当量弯矩 Me = √(M²+(αT)²)，σca = Me/W ≤ [σ-1]。α：扭矩脉动循环取 0.6，对称循环取 1，不变取 0.3。"""
    w, _ = _moduli(d, d_in)
    me = math.hypot(non_negative(bending, "M"), non_negative(alpha, "α") * non_negative(torque, "T"))
    return check(f"{item} 弯扭合成 σca", "√(M²+(αT)²)/W", {"M": bending, "T": torque, "α": alpha, "d": d, "d_in": d_in},
                 me / w, "MPa", mat.allow_m1, assumptions=(f"材料 {mat.name}，[σ-1] 见材料表", "未计应力集中"), source=_BOOK)


def shaft_safety(item: str, bending: float, torque: float, d: float, mat: Material, d_in: float = 0.0,
                 required: float = 1.5) -> CheckResult:
    """静强度安全系数 S = σs/√(σ²+3τ²) ≥ 要求值（第四强度理论）。"""
    w, wt = _moduli(d, d_in)
    vm = math.hypot(non_negative(bending, "M") / w, math.sqrt(3) * non_negative(torque, "T") / wt)
    return check(f"{item} 静强度安全系数 S", "σs/√(σ²+3τ²)",
                 {"M": bending, "T": torque, "d": d, "d_in": d_in, "σlim": mat.strength_limit},
                 mat.strength_limit / positive(vm, "σvm"), "-", required, limit=Limit.AT_LEAST,
                 assumptions=(f"材料 {mat.name}",), source=_BOOK)


def shaft_twist(item: str, torque: float, d: float, mat: Material, d_in: float = 0.0,
                allow_deg_per_m: float = 0.5) -> CheckResult:
    """单位长度扭转角 φ' = T/(G·J)，换算成 °/m；一般传动轴 [φ'] = 0.5~1 °/m。"""
    w, _ = _moduli(d, d_in)
    phi = math.degrees(non_negative(torque, "T") / (mat.g_mpa * w * d)) * 1000        # J = W·d
    return check(f"{item} 扭转刚度 φ′", "T/(G·J)", {"T": torque, "G": mat.g_mpa, "d": d, "d_in": d_in}, phi, "°/m",
                 allow_deg_per_m, source=_BOOK)
