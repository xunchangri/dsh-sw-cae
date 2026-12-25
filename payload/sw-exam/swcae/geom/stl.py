"""STL（二进制/ASCII）解析为 TriangleMesh。输入是 bytes，不碰文件系统。STL 无单位，按 mm 解释。"""
from __future__ import annotations

import struct

from swcae.core.errors import MeshError
from swcae.core.mesh import Triangle, TriangleMesh
from swcae.core.vec import Vec3


def parse_stl(data: bytes, weld_mm: float = 1e-4) -> TriangleMesh:
    if len(data) >= 84:
        n = struct.unpack_from("<I", data, 80)[0]
        if len(data) == 84 + 50 * n:
            return TriangleMesh.from_triangles([_binary(data, 84 + 50 * k) for k in range(n)], weld_mm)
    if not data.lstrip().startswith(b"solid"):
        raise MeshError("既不是长度自洽的二进制 STL，也不是 ASCII STL")
    pts: list[Vec3] = []
    for line in data.decode("ascii", errors="replace").splitlines():
        w = line.split()
        if w[:1] == ["vertex"]:
            if len(w) != 4:
                raise MeshError(f"vertex 行格式错误：{line!r}")
            pts.append((float(w[1]), float(w[2]), float(w[3])))
    if not pts or len(pts) % 3:
        raise MeshError(f"ASCII STL 顶点数 {len(pts)} 不是 3 的正倍数")
    return TriangleMesh.from_triangles([(pts[i], pts[i + 1], pts[i + 2]) for i in range(0, len(pts), 3)], weld_mm)


def _binary(data: bytes, off: int) -> Triangle:
    f = struct.unpack_from("<9f", data, off + 12)
    return (f[0], f[1], f[2]), (f[3], f[4], f[5]), (f[6], f[7], f[8])
