"""三角形-三角形关系：分离 / 接触 / 相交。

方法：Möller 区间法（T. Möller, "A Fast Triangle-Triangle Intersection Test", 1997）的带容差版本；
共面情形投影到主平面做 2D 分离轴测试。容差 eps 为长度（mm）。
"""
from __future__ import annotations

from enum import Enum

from swcae.core.mesh import Triangle
from swcae.core.vec import Vec3, add, cross, dot, norm, scale, sub


class TriRelation(Enum):
    NONE = 0
    TOUCH = 1       # 共面贴合，或仅点/边接触
    CROSS = 2       # 两个三角形互相穿过对方平面


def _on_line(tri: Triangle, d: tuple[float, float, float], axis: Vec3, eps: float) -> list[tuple[float, Vec3]]:
    """三角形与对方平面的交点（按交线参数）。"""
    pts = [(dot(axis, tri[i]), tri[i]) for i in range(3) if abs(d[i]) <= eps]
    for i in range(3):
        j = (i + 1) % 3
        if (d[i] > eps and d[j] < -eps) or (d[i] < -eps and d[j] > eps):
            p = add(tri[i], scale(sub(tri[j], tri[i]), d[i] / (d[i] - d[j])))
            pts.append((dot(axis, p), p))
    return sorted(pts, key=lambda x: x[0])


def _coplanar_overlap(a: Triangle, b: Triangle, n: Vec3, eps: float) -> bool:
    k = max(range(3), key=lambda i: abs(n[i]))
    u, v = [i for i in range(3) if i != k]
    pa = [(p[u], p[v]) for p in a]
    pb = [(p[u], p[v]) for p in b]
    for poly in (pa, pb):
        for i in range(3):
            (x0, y0), (x1, y1) = poly[i], poly[(i + 1) % 3]
            nx, ny = y0 - y1, x1 - x0
            ln = (nx * nx + ny * ny) ** 0.5
            if ln == 0.0:
                continue
            sa = [(nx * x + ny * y) / ln for x, y in pa]
            sb = [(nx * x + ny * y) / ln for x, y in pb]
            if max(sa) < min(sb) - eps or max(sb) < min(sa) - eps:
                return False
    return True


def relate(a: Triangle, b: Triangle, eps: float = 1e-6) -> tuple[TriRelation, Vec3 | None]:
    """返回（关系, 交线段中点或接触点）。退化三角形按 NONE 处理。"""
    na, nb = cross(sub(a[1], a[0]), sub(a[2], a[0])), cross(sub(b[1], b[0]), sub(b[2], b[0]))
    la, lb = norm(na), norm(nb)
    if la < 1e-14 or lb < 1e-14:
        return TriRelation.NONE, None
    na, nb = scale(na, 1 / la), scale(nb, 1 / lb)
    da = (dot(nb, sub(a[0], b[0])), dot(nb, sub(a[1], b[0])), dot(nb, sub(a[2], b[0])))
    if min(da) > eps or max(da) < -eps:
        return TriRelation.NONE, None
    db = (dot(na, sub(b[0], a[0])), dot(na, sub(b[1], a[0])), dot(na, sub(b[2], a[0])))
    if min(db) > eps or max(db) < -eps:
        return TriRelation.NONE, None
    axis = cross(na, nb)
    ln = norm(axis)
    if ln < 1e-9 or max(map(abs, da)) <= eps:
        if max(map(abs, da)) <= eps and _coplanar_overlap(a, b, nb, eps):
            return TriRelation.TOUCH, scale(add(add(a[0], a[1]), a[2]), 1 / 3)
        return TriRelation.NONE, None
    axis = scale(axis, 1 / ln)
    ia, ib = _on_line(a, da, axis, eps), _on_line(b, db, axis, eps)
    if not ia or not ib:
        return TriRelation.NONE, None
    lo, hi = max(ia[0], ib[0], key=lambda x: x[0]), min(ia[-1], ib[-1], key=lambda x: x[0])
    if lo[0] > hi[0] + eps:
        return TriRelation.NONE, None
    mid = scale(add(lo[1], hi[1]), 0.5)
    through = min(da) < -eps and max(da) > eps and min(db) < -eps and max(db) > eps
    return (TriRelation.CROSS if through and hi[0] - lo[0] > eps else TriRelation.TOUCH), mid
