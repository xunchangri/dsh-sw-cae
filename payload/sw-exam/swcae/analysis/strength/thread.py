"""螺旋副螺纹牙（机械设计教材 螺旋传动）：把一圈牙展开成悬臂梁的简化式。"""
from __future__ import annotations

import math
from dataclasses import dataclass

from swcae.core.errors import InputError
from swcae.core.result import CheckResult, check
from swcae.core.units import positive

_BOOK = "机械设计教材 螺旋传动 螺纹牙强度"


@dataclass(frozen=True)
class ThreadPair:
    """普通三角形螺纹 M d×P，旋合长 length，arc_fraction 为瓦片包住圆周的比例（整圈螺母 = 1）。"""

    d: float
    pitch: float
    length: float
    arc_fraction: float = 1.0

    def __post_init__(self) -> None:
        for name in ("d", "pitch", "length"):
            positive(getattr(self, name), name)
        if not 0 < self.arc_fraction <= 1:
            raise InputError(f"arc_fraction 应在 (0,1]，得到 {self.arc_fraction}")

    @property
    def d1(self) -> float:
        return self.d - 1.0825 * self.pitch

    @property
    def d2(self) -> float:
        return self.d - 0.6495 * self.pitch

    @property
    def work_height(self) -> float:
        return 0.5413 * self.pitch

    @property
    def root_width(self) -> float:
        """三角形螺纹牙根宽 b = 0.87P。"""
        return 0.87 * self.pitch

    @property
    def turns(self) -> float:
        """等效整圈数 = 旋合圈数 × 弧段比例。"""
        return self.length / self.pitch * self.arc_fraction


def thread_checks(item: str, tp: ThreadPair, axial: float, allow_crush: float | None, allow_shear: float | None,
                  allow_bend: float | None) -> list[CheckResult]:
    """挤压 F/(πd2·h·z)；剪切 F/(πd1·b·z)；弯曲 6F·l/(πd1·b²·z)，l=(d-d2)/2。校核主轴（外螺纹）牙，各圈均载。"""
    f, z = positive(axial, "F"), tp.turns
    arm = (tp.d - tp.d2) / 2
    base: dict[str, float | str] = {"F": f, "P": tp.pitch, "z": z, "弧段比例": tp.arc_fraction}
    note = ("各圈均匀受载（实际首圈偏高）",)
    return [check(f"{item} 挤压", "F/(πd2·h·z)", base, f / (math.pi * tp.d2 * tp.work_height * z), "MPa", allow_crush,
                  assumptions=note, source=_BOOK),
            check(f"{item} 剪切", "F/(πd1·b·z)", base, f / (math.pi * tp.d1 * tp.root_width * z), "MPa", allow_shear,
                  assumptions=note, source=_BOOK),
            check(f"{item} 弯曲", "6F·l/(πd1·b²·z)", {**base, "l": arm},
                  6 * f * arm / (math.pi * tp.d1 * tp.root_width**2 * z), "MPa", allow_bend, assumptions=note,
                  source=_BOOK)]
