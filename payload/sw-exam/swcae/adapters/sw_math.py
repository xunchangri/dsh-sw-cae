"""SOLIDWORKS MathTransform.ArrayData（16 个 double）与 RigidTransform 互转。纯函数，不碰 COM。

约定（v1 装配真机自检确认，见 host/swasm.py：convention=rows）：[0:9] 依次是局部 x/y/z 轴在装配中的像，
[9:12] 平移（米），[12] 比例，[13:16] 未用。
"""
from __future__ import annotations

from collections.abc import Sequence

from swcae.core.errors import InputError
from swcae.core.vec import RigidTransform


def to_array16(xf: RigidTransform) -> list[float]:
    r, t = xf.r, xf.t
    return [r[i][j] for j in range(3) for i in range(3)] + [t[0] / 1000, t[1] / 1000, t[2] / 1000, 1.0, 0.0, 0.0, 0.0]


def from_array16(a: Sequence[float]) -> RigidTransform:
    if len(a) < 13:
        raise InputError(f"ArrayData 长度 {len(a)} < 13")
    if abs(a[12] - 1.0) > 1e-9:
        raise InputError(f"变换带比例 {a[12]}，不是刚性变换")
    return RigidTransform(((a[0], a[3], a[6]), (a[1], a[4], a[7]), (a[2], a[5], a[8])),
                          (a[9] * 1000, a[10] * 1000, a[11] * 1000))
