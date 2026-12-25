"""封闭网格基本体。回转体用 n 边形内接近似：半径方向最大缩小量（弦高）= r(1-cos(π/n))，见 sagitta()。"""
from __future__ import annotations

import math
from collections.abc import Sequence

from swcae.core.errors import InputError
from swcae.core.mesh import Triangle, TriangleMesh
from swcae.core.units import positive
from swcae.core.vec import Vec3

Profile = Sequence[tuple[float, float]]


def sagitta(radius: float, segments: int) -> float:
    return radius * (1.0 - math.cos(math.pi / segments))


def box(size: Vec3, center: Vec3 = (0.0, 0.0, 0.0)) -> TriangleMesh:
    hx, hy, hz = (positive(s, "size") / 2 for s in size)
    v = tuple((center[0] + sx * hx, center[1] + sy * hy, center[2] + sz * hz)
              for sx in (-1, 1) for sy in (-1, 1) for sz in (-1, 1))
    quads = ((0, 1, 3, 2), (4, 6, 7, 5), (0, 4, 5, 1), (2, 3, 7, 6), (0, 2, 6, 4), (1, 5, 7, 3))
    return TriangleMesh(v, tuple(f for a, b, c, d in quads for f in ((a, b, c), (a, c, d))))


def _signed_area(poly: Profile) -> float:
    return sum(x0 * y1 - x1 * y0 for (x0, y0), (x1, y1) in zip(poly, [*poly[1:], poly[0]], strict=True)) / 2


def revolve_x(profile: Profile, segments: int = 48, phase_deg: float = 0.0) -> TriangleMesh:
    """(x, r) 闭合轮廓绕 X 轴转 360°。r ≥ 0；r=0 的点收缩到轴上。轮廓方向任意，自动统一为外法线朝外。"""
    if segments < 3 or len(profile) < 3:
        raise InputError("revolve_x 需要 ≥3 个轮廓点与 ≥3 段")
    if any(r < 0 for _, r in profile):
        raise InputError("轮廓半径不能为负")
    area = _signed_area(profile)
    if abs(area) < 1e-12:
        raise InputError("轮廓面积为零")
    prof = list(profile) if area < 0 else list(profile)[::-1]
    ph = math.radians(phase_deg)
    ring = [(math.cos(ph + 2 * math.pi * k / segments), math.sin(ph + 2 * math.pi * k / segments))
            for k in range(segments)]
    tris: list[Triangle] = []
    for (x0, r0), (x1, r1) in zip(prof, [*prof[1:], prof[0]], strict=True):
        if r0 == 0 and r1 == 0:
            continue
        for k in range(segments):
            (c0, s0), (c1, s1) = ring[k], ring[(k + 1) % segments]
            a, b = (x0, r0 * c0, r0 * s0), (x1, r1 * c0, r1 * s0)
            c, d = (x1, r1 * c1, r1 * s1), (x0, r0 * c1, r0 * s1)
            if r1 > 0:
                tris.append((a, c, b))
            if r0 > 0:
                tris.append((a, d, c))
    return TriangleMesh.from_triangles(tris)


def cylinder_x(radius: float, x0: float, x1: float, segments: int = 48, phase_deg: float = 0.0) -> TriangleMesh:
    positive(radius, "radius")
    return revolve_x([(x0, 0.0), (x0, radius), (x1, radius), (x1, 0.0)], segments, phase_deg)


def tube_x(r_in: float, r_out: float, x0: float, x1: float, segments: int = 48, phase_deg: float = 0.0) -> TriangleMesh:
    if not 0 < r_in < r_out:
        raise InputError(f"圆管半径非法 {r_in} {r_out}")
    return revolve_x([(x0, r_in), (x0, r_out), (x1, r_out), (x1, r_in)], segments, phase_deg)
