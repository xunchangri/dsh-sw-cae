"""点与网格：内外判断（广义环绕数）与最近距离。"""
from __future__ import annotations

import math

from swcae.core.mesh import Triangle, TriangleMesh
from swcae.core.vec import Vec3, add, cross, dot, norm, scale, sub


def winding_number(p: Vec3, mesh: TriangleMesh) -> float:
    """Σ 立体角 / 4π（van Oosterom & Strackee 1983）。封闭外法线网格：内部 1，外部 0；不需要射线，无掠射问题。"""
    total = 0.0
    for t in mesh.triangles:
        a, b, c = sub(t[0], p), sub(t[1], p), sub(t[2], p)
        la, lb, lc = norm(a), norm(b), norm(c)
        num = dot(a, cross(b, c))
        den = la * lb * lc + dot(a, b) * lc + dot(b, c) * la + dot(c, a) * lb
        total += 2.0 * math.atan2(num, den)
    return total / (4.0 * math.pi)


def point_in_mesh(p: Vec3, mesh: TriangleMesh) -> bool:
    """严格内部判断；恰在表面上的点结果不定，调用方应另用距离判断。"""
    mesh.require_closed()
    return mesh.aabb.lo[0] <= p[0] <= mesh.aabb.hi[0] and winding_number(p, mesh) > 0.5


def closest_on_triangle(p: Vec3, t: Triangle) -> Vec3:
    """Ericson, Real-Time Collision Detection §5.1.5。"""
    a, b, c = t
    ab, ac, ap = sub(b, a), sub(c, a), sub(p, a)
    d1, d2 = dot(ab, ap), dot(ac, ap)
    if d1 <= 0 and d2 <= 0:
        return a
    bp = sub(p, b)
    d3, d4 = dot(ab, bp), dot(ac, bp)
    if d3 >= 0 and d4 <= d3:
        return b
    vc = d1 * d4 - d3 * d2
    if vc <= 0 and d1 >= 0 and d3 <= 0 and d1 != d3:
        return add(a, scale(ab, d1 / (d1 - d3)))
    cp = sub(p, c)
    d5, d6 = dot(ab, cp), dot(ac, cp)
    if d6 >= 0 and d5 <= d6:
        return c
    vb = d5 * d2 - d1 * d6
    if vb <= 0 and d2 >= 0 and d6 <= 0 and d2 != d6:
        return add(a, scale(ac, d2 / (d2 - d6)))
    va = d3 * d6 - d5 * d4
    if va <= 0 and d4 - d3 >= 0 and d5 - d6 >= 0 and (d4 - d3) + (d5 - d6) > 0:
        return add(b, scale(sub(c, b), (d4 - d3) / ((d4 - d3) + (d5 - d6))))
    s = va + vb + vc
    if s == 0:
        return a
    return add(a, add(scale(ab, vb / s), scale(ac, vc / s)))


def distance_to_surface(p: Vec3, mesh: TriangleMesh) -> float:
    """点到网格表面的无符号最近距离；用各三角形 AABB 下界剪枝。"""
    best = math.inf
    for t in mesh.triangles:
        lower = 0.0
        for i in range(3):
            lo, hi = min(t[0][i], t[1][i], t[2][i]), max(t[0][i], t[1][i], t[2][i])
            gap = lo - p[i] if p[i] < lo else p[i] - hi if p[i] > hi else 0.0
            lower += gap * gap
        if lower < best * best:
            best = min(best, norm(sub(p, closest_on_triangle(p, t))))
    return best
