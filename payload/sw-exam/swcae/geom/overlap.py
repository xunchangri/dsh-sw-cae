"""两个封闭网格的重叠体积与穿透深度估计。

体积：柱状切片。在 AABB 交集里沿某轴打 n×n 根平行线，每根线与两网格求交得到内部区间，
区间交集长度沿线方向是精确的，只在横向有离散误差。三个轴向各算一遍，取中位数为体积、极差之半为不确定度。
深度：取重叠区内采样点，depth = min(max d(p, ∂A), max d(p, ∂B))；对平板状重叠等于板厚，
对一般形状是“把一个推出另一个”所需位移的下界估计。
"""
from __future__ import annotations

import math
from dataclasses import dataclass

from swcae.core.errors import InputError
from swcae.core.mesh import Aabb, TriangleMesh
from swcae.core.vec import Vec3
from swcae.geom.pointmesh import distance_to_surface

# 网格线相对单元中心的偏移：避开对称模型的顶点/棱边（只改变采样位置，不改变权重）
_JITTER_U, _JITTER_V = 0.0137, -0.0213


@dataclass(frozen=True)
class OverlapEstimate:
    volume_mm3: float
    volume_spread_mm3: float
    depth_mm: float
    points: tuple[Vec3, ...]          # 最深处的若干采样点
    bad_columns: int                  # 交点数为奇数而丢弃的线数（网格有缝或线擦过棱边）


def _crossings(mesh: TriangleMesh, box: Aabb, axis: int, n: tuple[int, int]) -> dict[tuple[int, int], list[float]]:
    """每根线与网格的交点坐标（沿 axis）。逐三角形光栅化，代价 ∝ 覆盖的线数。"""
    u, v = (axis + 1) % 3, (axis + 2) % 3
    hu, hv = box.size()[u] / n[0], box.size()[v] / n[1]
    u0, v0 = box.lo[u] + (0.5 + _JITTER_U) * hu, box.lo[v] + (0.5 + _JITTER_V) * hv
    out: dict[tuple[int, int], list[float]] = {}
    for a, b, c in mesh.triangles:
        area = (b[u] - a[u]) * (c[v] - a[v]) - (c[u] - a[u]) * (b[v] - a[v])
        if area == 0.0:
            continue
        i0 = max(0, math.ceil((min(a[u], b[u], c[u]) - u0) / hu))
        i1 = min(n[0] - 1, math.floor((max(a[u], b[u], c[u]) - u0) / hu))
        j0 = max(0, math.ceil((min(a[v], b[v], c[v]) - v0) / hv))
        j1 = min(n[1] - 1, math.floor((max(a[v], b[v], c[v]) - v0) / hv))
        for i in range(i0, i1 + 1):
            pu = u0 + i * hu
            for j in range(j0, j1 + 1):
                pv = v0 + j * hv
                wa = ((b[u] - pu) * (c[v] - pv) - (c[u] - pu) * (b[v] - pv)) / area
                wb = ((c[u] - pu) * (a[v] - pv) - (a[u] - pu) * (c[v] - pv)) / area
                wc = 1.0 - wa - wb
                if wa >= 0 and wb >= 0 and wc >= 0:
                    out.setdefault((i, j), []).append(wa * a[axis] + wb * b[axis] + wc * c[axis])
    return out


def _column_overlap(a: TriangleMesh, b: TriangleMesh, box: Aabb, axis: int, res: int
                    ) -> tuple[float, list[tuple[float, Vec3, Vec3]], int]:
    u, v = (axis + 1) % 3, (axis + 2) % 3
    size = box.size()
    longest = max(size[u], size[v])
    n = (max(4, math.ceil(res * size[u] / longest)), max(4, math.ceil(res * size[v] / longest)))
    ca, cb = _crossings(a, box, axis, n), _crossings(b, box, axis, n)
    hu, hv = size[u] / n[0], size[v] / n[1]
    total, bad = 0.0, 0
    chords: list[tuple[float, Vec3, Vec3]] = []
    for key in ca.keys() & cb.keys():
        xa, xb = sorted(ca[key]), sorted(cb[key])
        if len(xa) % 2 or len(xb) % 2:
            bad += 1
            continue
        pu = box.lo[u] + (key[0] + 0.5 + _JITTER_U) * hu
        pv = box.lo[v] + (key[1] + 0.5 + _JITTER_V) * hv
        for ia in range(0, len(xa), 2):
            for ib in range(0, len(xb), 2):
                lo, hi = max(xa[ia], xb[ib]), min(xa[ia + 1], xb[ib + 1])
                if hi > lo:
                    total += hi - lo
                    chords.append((hi - lo, _place(axis, lo, pu, pv), _place(axis, hi, pu, pv)))
    return total * hu * hv, chords, bad


def _place(axis: int, w: float, pu: float, pv: float) -> Vec3:
    p = [0.0, 0.0, 0.0]
    p[axis], p[(axis + 1) % 3], p[(axis + 2) % 3] = w, pu, pv
    return (p[0], p[1], p[2])


def estimate_overlap(a: TriangleMesh, b: TriangleMesh, resolution: int = 48, depth_samples: int = 90
                     ) -> OverlapEstimate:
    """估计 A∩B 的体积、深度、代表点。两网格须封闭；AABB 不相交或交集无厚度时返回零。"""
    if resolution < 4 or depth_samples < 3:
        raise InputError("resolution ≥ 4 且 depth_samples ≥ 3")
    a.require_closed("A")
    b.require_closed("B")
    box = a.aabb.intersection(b.aabb)
    if box is None or min(box.size()) <= 1e-9:
        return OverlapEstimate(0.0, 0.0, 0.0, (), 0)
    vols: list[float] = []
    samples: list[Vec3] = []
    bad = 0
    for axis in range(3):
        vol, chords, nb = _column_overlap(a, b, box, axis, resolution)
        vols.append(vol)
        bad += nb
        chords.sort(key=lambda c: -c[0])
        quota = max(1, depth_samples // 9)
        step = max(1, len(chords) // quota)
        for _, lo, hi in chords[::step][:quota]:
            samples += [lo, hi, ((lo[0] + hi[0]) / 2, (lo[1] + hi[1]) / 2, (lo[2] + hi[2]) / 2)]
    if not samples:
        return OverlapEstimate(0.0, 0.0, 0.0, (), bad)
    da = [distance_to_surface(p, a) for p in samples]
    db = [distance_to_surface(p, b) for p in samples]
    deepest = sorted(range(len(samples)), key=lambda i: -min(da[i], db[i]))[:5]
    vols.sort()
    return OverlapEstimate(vols[1], (vols[2] - vols[0]) / 2, min(max(da), max(db)),
                           tuple(samples[i] for i in deepest), bad)
