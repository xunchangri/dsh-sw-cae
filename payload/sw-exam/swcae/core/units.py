"""量纲与单位换算。

内部统一制：mm、N、MPa（= N/mm²）、N·mm、deg（公共 API 的角度）、s。
在边界处（CLI、参数文件）用 `parse_quantity("5 N·m", Dimension.TORQUE)`：缺单位直接抛 UnitError。
"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass
from enum import Enum

from swcae.core.errors import InputError, UnitError


class Dimension(Enum):
    LENGTH = "length"
    FORCE = "force"
    TORQUE = "torque"
    STRESS = "stress"
    ANGLE = "angle"
    TIME = "time"
    ANGULAR_SPEED = "angular_speed"


# 每个量纲：单位 → 换成内部基准单位的系数；系数为 1 的就是基准单位
_FACTORS: dict[Dimension, dict[str, float]] = {
    Dimension.LENGTH: {"mm": 1.0, "cm": 10.0, "m": 1000.0, "um": 1e-3, "in": 25.4},
    Dimension.FORCE: {"N": 1.0, "kN": 1000.0, "kgf": 9.80665},
    Dimension.TORQUE: {"N·mm": 1.0, "N·m": 1000.0, "kN·m": 1e6},
    Dimension.STRESS: {"MPa": 1.0, "Pa": 1e-6, "kPa": 1e-3, "GPa": 1000.0, "N/mm²": 1.0},
    Dimension.ANGLE: {"deg": 1.0, "rad": 180.0 / math.pi, "rev": 360.0},
    Dimension.TIME: {"s": 1.0, "ms": 1e-3, "min": 60.0},
    Dimension.ANGULAR_SPEED: {"deg/s": 1.0, "rad/s": 180.0 / math.pi, "rpm": 6.0},
}
_ALIASES = {"N.m": "N·m", "Nm": "N·m", "N*m": "N·m", "N.mm": "N·mm", "Nmm": "N·mm", "N*mm": "N·mm",
            "kN.m": "kN·m", "°": "deg", "r/min": "rpm", "N/mm2": "N/mm²", "μm": "um", "µm": "um"}
_QUANTITY = re.compile(r"^\s*([-+]?(?:\d+\.?\d*|\.\d+)(?:[eE][-+]?\d+)?)\s*(.*?)\s*$")


def _factor(unit: str, dim: Dimension) -> float:
    if not unit:
        raise UnitError(f"缺少单位：需要 {dim.value}，可用 {sorted(_FACTORS[dim])}")
    name = _ALIASES.get(unit, unit)
    try:
        return _FACTORS[dim][name]
    except KeyError:
        raise UnitError(f"单位 {unit!r} 不是 {dim.value}，可用 {sorted(_FACTORS[dim])}") from None


def convert(value: float, src: str, dst: str, dim: Dimension) -> float:
    """在同一量纲内换算；量纲不符抛 UnitError。"""
    return finite(value, "value") * _factor(src, dim) / _factor(dst, dim)


@dataclass(frozen=True)
class Quantity:
    """带单位的标量，只用于输入/输出边界；计算函数内部用基准单位的 float。"""

    value: float
    unit: str
    dimension: Dimension

    def base(self) -> float:
        return finite(self.value, "quantity") * _factor(self.unit, self.dimension)


def parse_quantity(text: str, dim: Dimension) -> float:
    """"5 N·m" → 基准单位数值（此例 5000.0 N·mm）。"""
    m = _QUANTITY.match(text)
    if m is None:
        raise UnitError(f"无法解析数量 {text!r}")
    return Quantity(float(m.group(1)), m.group(2), dim).base()


# ---------------- 输入校验 ----------------

def finite(value: float, name: str) -> float:
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        raise InputError(f"{name} 必须是数值，得到 {value!r}")
    if not math.isfinite(value):
        raise InputError(f"{name} 必须是有限数，得到 {value!r}")
    return float(value)


def positive(value: float, name: str) -> float:
    if finite(value, name) <= 0:
        raise InputError(f"{name} 必须 > 0，得到 {value!r}")
    return float(value)


def non_negative(value: float, name: str) -> float:
    if finite(value, name) < 0:
        raise InputError(f"{name} 必须 ≥ 0，得到 {value!r}")
    return float(value)
