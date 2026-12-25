"""螺栓/螺钉：拧紧与受剪（机械设计教材 螺纹联接）。"""
from __future__ import annotations

import math
import re
from dataclasses import dataclass

from swcae.core.errors import InputError
from swcae.core.result import CheckResult, check
from swcae.core.units import positive

_BOOK = "机械设计教材 螺纹联接；As 按 GB/T 3098.1 公式"
_PITCH = {3.0: 0.5, 4.0: 0.7, 5.0: 0.8, 6.0: 1.0, 8.0: 1.25, 10.0: 1.5}
_GRADE = re.compile(r"^(\d+)\.(\d+)$")


def grade_yield(grade: str) -> float:
    """性能等级 "x.y" → 名义屈服强度 σs = 10·x·y MPa（"8.8" → 640）。"""
    m = _GRADE.match(grade)
    if m is None:
        raise InputError(f"性能等级格式应为 x.y，得到 {grade!r}")
    return 10.0 * int(m.group(1)) * int(m.group(2))


@dataclass(frozen=True)
class BoltSize:
    d: float
    grade: str
    pitch: float | None = None

    @property
    def p(self) -> float:
        """粗牙螺距；表外规格必须显式给出。"""
        if self.pitch is not None:
            return positive(self.pitch, "pitch")
        if self.d not in _PITCH:
            raise InputError(f"M{self.d:g} 不在粗牙表内，请给出 pitch")
        return _PITCH[self.d]

    @property
    def stress_area(self) -> float:
        """As = π/4·(d-0.9382P)²。"""
        return math.pi / 4 * (positive(self.d, "d") - 0.9382 * self.p) ** 2

    def allowable(self, safety: float) -> float:
        return grade_yield(self.grade) / positive(safety, "S")


def preload_from_torque(bolt: BoltSize, torque: float, k: float = 0.2) -> float:
    """T = K·F0·d → F0（N）。K=0.2 为一般加工、无润滑的常用值，离散度约 ±30%。"""
    return positive(torque, "T") / (positive(k, "K") * bolt.d)


def max_tightening_torque(bolt: BoltSize, safety: float = 1.5, k: float = 0.2) -> float:
    """F0 = [σ]·As/1.3 对应的拧紧力矩 T = K·F0·d（N·mm）。"""
    return k * bolt.allowable(safety) * bolt.stress_area / 1.3 * bolt.d


def bolt_tension(item: str, bolt: BoltSize, preload: float, safety: float = 1.5) -> CheckResult:
    """紧联接螺栓 σca = 1.3·F0/As ≤ σs/S（1.3 计入拧紧扭转切应力）。S=1.5 对应控制预紧力。"""
    return check(f"{item} 拉伸 σca", "1.3F0/As", {"F0": preload, "As": bolt.stress_area, "等级": bolt.grade, "S": safety},
                 1.3 * positive(preload, "F0") / bolt.stress_area, "MPa", bolt.allowable(safety),
                 assumptions=("控制预紧力，S=σs/[σ]",), source=_BOOK)


def bolt_shear(item: str, bolt: BoltSize, force: float, safety: float = 2.5) -> CheckResult:
    """受剪 τ = F/(πd²/4) ≤ σs/S，按光杆承剪；若剪切面在螺纹段，应改用小径。"""
    return check(f"{item} 剪切 τ", "4F/(πd²)", {"F": force, "d": bolt.d, "等级": bolt.grade, "S": safety},
                 positive(force, "F") / (math.pi * bolt.d**2 / 4), "MPa", bolt.allowable(safety), source=_BOOK)
