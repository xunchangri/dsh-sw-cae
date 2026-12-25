"""Aabb 与 TriangleMesh（mm）。只含数据和直接派生量；求交算法在 geom/。"""
from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Sequence
from dataclasses import dataclass
from functools import cached_property

from swcae.core.errors import MeshError
from swcae.core.units import finite
from swcae.core.vec import RigidTransform, Vec3, cross, dot, norm, sub

Triangle = tuple[Vec3, Vec3, Vec3]


@dataclass(frozen=True)
class Aabb:
    lo: Vec3
    hi: Vec3

    def __post_init__(self) -> None:
        for v in (*self.lo, *self.hi):
            finite(v, "aabb")
        if any(self.lo[i] > self.hi[i] for i in range(3)):
            raise MeshError(f"AABB 上下界颠倒：{self.lo} {self.hi}")

    @staticmethod
    def of(points: Iterable[Vec3]) -> Aabb:
        pts = list(points)
        if not pts:
            raise MeshError("空点集没有包围盒")
        xs, ys, zs = zip(*pts, strict=True)
        return Aabb((min(xs), min(ys), min(zs)), (max(xs), max(ys), max(zs)))

    def overlaps(self, o: Aabb, gap: float = 0.0) -> bool:
        """间隙 ≤ gap 即视为重叠（gap=0 时面贴合算重叠）。"""
        return all(self.lo[i] <= o.hi[i] + gap and o.lo[i] <= self.hi[i] + gap for i in range(3))

    def intersection(self, o: Aabb) -> Aabb | None:
        lo = (max(self.lo[0], o.lo[0]), max(self.lo[1], o.lo[1]), max(self.lo[2], o.lo[2]))
        hi = (min(self.hi[0], o.hi[0]), min(self.hi[1], o.hi[1]), min(self.hi[2], o.hi[2]))
        return None if any(lo[i] > hi[i] for i in range(3)) else Aabb(lo, hi)

    def size(self) -> Vec3:
        return sub(self.hi, self.lo)

    def volume(self) -> float:
        s = self.size()
        return s[0] * s[1] * s[2]


@dataclass(frozen=True)
class TriangleMesh:
    """索引三角网格。外法线朝外（逆时针）。体积/内外判断要求封闭，用 require_closed() 显式检查。"""

    vertices: tuple[Vec3, ...]
    faces: tuple[tuple[int, int, int], ...]

    def __post_init__(self) -> None:
        if not self.vertices or not self.faces:
            raise MeshError("空网格")
        n = len(self.vertices)
        for f in self.faces:
            if min(f) < 0 or max(f) >= n:
                raise MeshError(f"面索引越界 {f}（顶点数 {n}）")
            if len(set(f)) != 3:
                raise MeshError(f"退化面 {f}")
        for v in self.vertices:
            for x in v:
                finite(x, "vertex")

    @staticmethod
    def from_triangles(tris: Sequence[Triangle], weld_mm: float = 1e-6) -> TriangleMesh:
        """三角形汤 → 索引网格；坐标按 weld_mm 取整合并，退化三角形丢弃。"""
        index: dict[tuple[int, int, int], int] = {}
        verts: list[Vec3] = []
        faces: list[tuple[int, int, int]] = []
        for tri in tris:
            ids: list[int] = []
            for p in tri:
                key = (round(p[0] / weld_mm), round(p[1] / weld_mm), round(p[2] / weld_mm))
                if key not in index:
                    index[key] = len(verts)
                    verts.append(p)
                ids.append(index[key])
            if len(set(ids)) == 3:
                faces.append((ids[0], ids[1], ids[2]))
        return TriangleMesh(tuple(verts), tuple(faces))

    def triangle(self, i: int) -> Triangle:
        a, b, c = self.faces[i]
        return self.vertices[a], self.vertices[b], self.vertices[c]

    @cached_property
    def triangles(self) -> tuple[Triangle, ...]:
        return tuple(self.triangle(i) for i in range(len(self.faces)))

    @cached_property
    def aabb(self) -> Aabb:
        return Aabb.of(self.vertices)

    @cached_property
    def is_closed(self) -> bool:
        """每条有向边恰有一条反向边（封闭且朝向一致）。"""
        edges = Counter((f[i], f[(i + 1) % 3]) for f in self.faces for i in range(3))
        return all(n == edges.get((b, a), 0) for (a, b), n in edges.items())

    def require_closed(self, name: str = "mesh") -> None:
        if not self.is_closed:
            raise MeshError(f"{name} 不是封闭且朝向一致的网格，无法判断内外/体积")

    def volume(self) -> float:
        """散度定理：V = Σ a·(b×c)/6。"""
        self.require_closed()
        o = self.vertices[0]
        return sum(dot(sub(a, o), cross(sub(b, o), sub(c, o))) for a, b, c in self.triangles) / 6.0

    def surface_area(self) -> float:
        return sum(norm(cross(sub(b, a), sub(c, a))) for a, b, c in self.triangles) / 2.0

    def transformed(self, xf: RigidTransform) -> TriangleMesh:
        return TriangleMesh(tuple(xf.apply(v) for v in self.vertices), self.faces)
