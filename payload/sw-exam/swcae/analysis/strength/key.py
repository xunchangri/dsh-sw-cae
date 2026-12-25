"""普通平键静联接（机械设计教材 键联接）。"""
from __future__ import annotations

from dataclasses import dataclass

from swcae.core.errors import InputError
from swcae.core.result import CheckResult, check
from swcae.core.units import positive

_BOOK = "机械设计教材 键联接；尺寸 GB/T 1096"


@dataclass(frozen=True)
class KeySize:
    b: float
    h: float
    length: float
    round_ends: bool = True           # A 型两端圆头

    @property
    def effective_length(self) -> float:
        """A 型 l = L-b；B 型 l = L。"""
        eff = self.length - self.b if self.round_ends else self.length
        if eff <= 0:
            raise InputError(f"键有效长度 {eff} ≤ 0")
        return eff


def key_checks(item: str, key: KeySize, torque: float, shaft_d: float, allow_crush: float | None = 100.0,
               allow_shear: float | None = 60.0) -> list[CheckResult]:
    """挤压 σp = 4T/(d·h·l)（接触高取 h/2）；剪切 τ = 2T/(d·b·l)。

    许用默认值：钢毂静联接、轻微冲击 [σp]=100~120 取下限；[τ]=60。
    """
    t, d = positive(torque, "T"), positive(shaft_d, "d")
    b, h, eff = positive(key.b, "b"), positive(key.h, "h"), key.effective_length
    inputs: dict[str, float | str] = {"T": t, "d": d, "b": b, "h": h, "l": eff}
    note = ("载荷沿键长均布", "键高一半与轮毂接触")
    return [check(f"{item} 挤压 σp", "4T/(d·h·l)", inputs, 4 * t / (d * h * eff), "MPa", allow_crush,
                  assumptions=note, source=_BOOK),
            check(f"{item} 剪切 τ", "2T/(d·b·l)", inputs, 2 * t / (d * b * eff), "MPa", allow_shear,
                  assumptions=note, source=_BOOK)]
