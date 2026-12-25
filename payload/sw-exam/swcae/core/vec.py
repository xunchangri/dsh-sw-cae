"""三维向量（tuple）与刚性变换。长度单位 mm，角度 deg。"""
from __future__ import annotations

import math
from dataclasses import dataclass

from swcae.core.errors import InputError
from swcae.core.units import finite

Vec3 = tuple[float, float, float]
Mat3 = tuple[Vec3, Vec3, Vec3]

ZERO: Vec3 = (0.0, 0.0, 0.0)
EX: Vec3 = (1.0, 0.0, 0.0)
EY: Vec3 = (0.0, 1.0, 0.0)
EZ: Vec3 = (0.0, 0.0, 1.0)
IDENTITY3: Mat3 = (EX, EY, EZ)


def add(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] + b[0], a[1] + b[1], a[2] + b[2])


def sub(a: Vec3, b: Vec3) -> Vec3:
    return (a[0] - b[0], a[1] - b[1], a[2] - b[2])


def scale(a: Vec3, s: float) -> Vec3:
    return (a[0] * s, a[1] * s, a[2] * s)


def dot(a: Vec3, b: Vec3) -> float:
    return a[0] * b[0] + a[1] * b[1] + a[2] * b[2]


def cross(a: Vec3, b: Vec3) -> Vec3:
    return (a[1] * b[2] - a[2] * b[1], a[2] * b[0] - a[0] * b[2], a[0] * b[1] - a[1] * b[0])


def norm(a: Vec3) -> float:
    return math.sqrt(dot(a, a))


def unit(a: Vec3) -> Vec3:
    n = norm(a)
    if not math.isfinite(n) or n < 1e-300:
        raise InputError(f"零向量或非有限向量不能单位化：{a}")
    return scale(a, 1.0 / n)


@dataclass(frozen=True)
class RigidTransform:
    """p' = R·p + t。`r` 按行存 3×3 旋转矩阵（列 = 局部轴在世界中的像）。构造时校验正交且 det=+1。"""

    r: Mat3 = IDENTITY3
    t: Vec3 = ZERO

    def __post_init__(self) -> None:
        for row in (*self.r, self.t):
            for v in row:
                finite(v, "transform")
        a, b, c = self.r
        err = max(abs(dot(a, a) - 1), abs(dot(b, b) - 1), abs(dot(c, c) - 1),
                  abs(dot(a, b)), abs(dot(b, c)), abs(dot(a, c)), abs(dot(cross(a, b), c) - 1))
        if err > 1e-6:
            raise InputError(f"旋转矩阵不是正交右手系（误差 {err:.3g}）")

    @staticmethod
    def translation(t: Vec3) -> RigidTransform:
        return RigidTransform(IDENTITY3, t)

    @staticmethod
    def from_axes(ex: Vec3, ey: Vec3, t: Vec3 = ZERO) -> RigidTransform:
        """由局部 x/y 轴在世界中的像构造（z = x×y）。与 host/swasm.py 的 Frame 同义。"""
        x, y = unit(ex), unit(ey)
        z = cross(x, y)
        return RigidTransform(((x[0], y[0], z[0]), (x[1], y[1], z[1]), (x[2], y[2], z[2])), t)

    @staticmethod
    def rotation(axis: Vec3, angle_deg: float, origin: Vec3 = ZERO) -> RigidTransform:
        """绕过 origin、方向 axis 的轴按右手定则转 angle_deg（Rodrigues 公式）。"""
        k = unit(axis)
        a = math.radians(finite(angle_deg, "angle_deg"))
        c, s, v = math.cos(a), math.sin(a), 1.0 - math.cos(a)
        r: Mat3 = ((c + k[0] * k[0] * v, k[0] * k[1] * v - k[2] * s, k[0] * k[2] * v + k[1] * s),
                   (k[1] * k[0] * v + k[2] * s, c + k[1] * k[1] * v, k[1] * k[2] * v - k[0] * s),
                   (k[2] * k[0] * v - k[1] * s, k[2] * k[1] * v + k[0] * s, c + k[2] * k[2] * v))
        ro = (dot(r[0], origin), dot(r[1], origin), dot(r[2], origin))
        return RigidTransform(r, sub(origin, ro))

    def apply(self, p: Vec3) -> Vec3:
        return add(self.rotate(p), self.t)

    def rotate(self, v: Vec3) -> Vec3:
        return (dot(self.r[0], v), dot(self.r[1], v), dot(self.r[2], v))

    def then(self, outer: RigidTransform) -> RigidTransform:
        """先做 self 再做 outer，即 outer ∘ self。"""
        cols = [outer.rotate((self.r[0][j], self.r[1][j], self.r[2][j])) for j in range(3)]
        r: Mat3 = ((cols[0][0], cols[1][0], cols[2][0]), (cols[0][1], cols[1][1], cols[2][1]),
                   (cols[0][2], cols[1][2], cols[2][2]))
        return RigidTransform(r, outer.apply(self.t))

    def inverse(self) -> RigidTransform:
        a, b, c = self.r
        rt: Mat3 = ((a[0], b[0], c[0]), (a[1], b[1], c[1]), (a[2], b[2], c[2]))
        return RigidTransform(rt, (-dot(rt[0], self.t), -dot(rt[1], self.t), -dot(rt[2], self.t)))

    def max_abs_diff(self, other: RigidTransform) -> tuple[float, float]:
        """（旋转元素最大差，平移最大差 mm）——位姿读回校验用。"""
        dr = max(abs(self.r[i][j] - other.r[i][j]) for i in range(3) for j in range(3))
        return dr, max(abs(self.t[i] - other.t[i]) for i in range(3))
