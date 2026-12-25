from __future__ import annotations

import math
import struct
import unittest

from swcae.core.errors import InputError, MeshError
from swcae.core.mesh import Aabb, Triangle, TriangleMesh
from swcae.core.vec import EZ, RigidTransform
from swcae.geom.broadphase import cross_pairs, self_pairs
from swcae.geom.overlap import estimate_overlap
from swcae.geom.pointmesh import distance_to_surface, point_in_mesh, winding_number
from swcae.geom.primitives import box, cylinder_x, revolve_x, sagitta, tube_x
from swcae.geom.stl import parse_stl
from swcae.geom.tritri import TriRelation, relate

T0: Triangle = ((0, 0, 0), (4, 0, 0), (0, 4, 0))


class BroadPhaseTest(unittest.TestCase):
    def test_matches_brute_force(self) -> None:
        boxes = [Aabb((x := (7 * i) % 23, y := (5 * i) % 11, z := (3 * i) % 7), (x + 3, y + 2, z + 2)) for i in range(40)]
        brute = [(i, j) for i in range(40) for j in range(i + 1, 40) if boxes[i].overlaps(boxes[j])]
        self.assertEqual(self_pairs(boxes), brute)
        a, b = boxes[:15], boxes[15:]
        self.assertEqual(cross_pairs(a, b, 0.5),
                         [(i, j) for i in range(15) for j in range(25) if a[i].overlaps(b[j], 0.5)])


class TriTriTest(unittest.TestCase):
    def rel(self, b: Triangle) -> TriRelation:
        r = relate(T0, b)[0]
        self.assertIs(relate(b, T0)[0], r, "关系应对称")
        return r

    def test_crossing(self) -> None:
        self.assertIs(self.rel(((1, 1, -1), (1, 1, 1), (2, 1, 1))), TriRelation.CROSS)

    def test_separated(self) -> None:
        self.assertIs(self.rel(((0, 0, 1), (4, 0, 1), (0, 4, 1))), TriRelation.NONE)
        self.assertIs(self.rel(((9, 9, -1), (9, 9, 1), (10, 9, 1))), TriRelation.NONE)

    def test_coplanar(self) -> None:
        self.assertIs(self.rel(((1, 1, 0), (5, 1, 0), (1, 5, 0))), TriRelation.TOUCH)
        self.assertIs(self.rel(((10, 10, 0), (12, 10, 0), (10, 12, 0))), TriRelation.NONE)

    def test_vertex_touch_is_not_cross(self) -> None:
        self.assertIs(self.rel(((1, 1, 0), (1, 1, 3), (2, 1, 3))), TriRelation.TOUCH)

    def test_degenerate(self) -> None:
        self.assertIs(self.rel(((0, 0, 0), (0, 0, 0), (1, 0, 0))), TriRelation.NONE)


class PointMeshTest(unittest.TestCase):
    def test_inside_outside(self) -> None:
        m = tube_x(5, 10, 0, 20)
        self.assertTrue(point_in_mesh((10, 7, 0), m))
        self.assertFalse(point_in_mesh((10, 0, 0), m))       # 孔内
        self.assertFalse(point_in_mesh((25, 7, 0), m))
        self.assertAlmostEqual(winding_number((10, 7, 0), m), 1, places=9)

    def test_distance(self) -> None:
        m = box((2, 2, 2))
        self.assertAlmostEqual(distance_to_surface((0, 0, 0), m), 1)
        self.assertAlmostEqual(distance_to_surface((4, 0, 0), m), 3)
        self.assertAlmostEqual(distance_to_surface((2, 2, 2), m), math.sqrt(3))


class PrimitiveTest(unittest.TestCase):
    def test_revolved_volume_converges_to_exact(self) -> None:
        exact = math.pi * 100 * 20
        errs = [abs(cylinder_x(10, 0, 20, n).volume() - exact) / exact for n in (12, 24, 48, 96)]
        self.assertEqual(errs, sorted(errs, reverse=True))
        self.assertLess(errs[-1], 1e-3)

    def test_profile_direction_does_not_matter(self) -> None:
        prof = [(0.0, 5.0), (0.0, 10.0), (4.0, 10.0), (4.0, 5.0)]
        a, b = revolve_x(prof), revolve_x(prof[::-1])
        self.assertGreater(a.volume(), 0)
        self.assertAlmostEqual(a.volume(), b.volume())
        self.assertTrue(a.is_closed and b.is_closed)

    def test_invalid(self) -> None:
        with self.assertRaises(InputError):
            tube_x(5, 5, 0, 1)
        with self.assertRaises(InputError):
            revolve_x([(0, 0), (1, 0), (2, 0)])
        with self.assertRaises(InputError):
            box((1, -1, 1))


class OverlapTest(unittest.TestCase):
    def test_box_box_exact(self) -> None:
        e = estimate_overlap(box((10, 10, 10)), box((10, 10, 10), (9, 8, 0)))
        self.assertAlmostEqual(e.volume_mm3, 1 * 2 * 10, delta=20 * 1e-6)
        self.assertAlmostEqual(e.depth_mm, 1.0, delta=0.05)
        self.assertEqual(e.bad_columns, 0)

    def test_rotated_box_inside_big_box(self) -> None:
        inner = box((4, 4, 4)).transformed(RigidTransform.rotation((1, 1, 1), 37))
        e = estimate_overlap(inner, box((40, 40, 40)), resolution=64)
        self.assertAlmostEqual(e.volume_mm3, 64, delta=64 * 0.02)

    def test_thin_ring_volume(self) -> None:
        """轴比孔大 0.5 mm：重叠是薄环，体积 ≈ π(18²-17.5²)·10，深度 ≈ 0.5。"""
        shaft, sleeve = cylinder_x(18, -5, 15, 96), tube_x(17.5, 25, 0, 10, 96)
        e = estimate_overlap(shaft, sleeve, resolution=80)
        want = shaft.volume() / 20 * 10 - cylinder_x(17.5, 0, 10, 96).volume()
        self.assertAlmostEqual(e.volume_mm3, want, delta=want * 0.05)
        self.assertAlmostEqual(e.depth_mm, 0.5, delta=0.05)

    def test_face_contact_and_separation_have_no_volume(self) -> None:
        a = box((2, 2, 2))
        self.assertEqual(estimate_overlap(a, box((2, 2, 2), (2, 0, 0))).volume_mm3, 0)
        self.assertEqual(estimate_overlap(a, box((2, 2, 2), (9, 0, 0))).volume_mm3, 0)

    def test_open_mesh_rejected(self) -> None:
        m = box((1, 1, 1))
        with self.assertRaises(MeshError):
            estimate_overlap(TriangleMesh(m.vertices, m.faces[1:]), m)

    def test_sagitta(self) -> None:
        self.assertAlmostEqual(sagitta(10, 48), 10 * (1 - math.cos(math.pi / 48)))


class StlTest(unittest.TestCase):
    def binary(self, m: TriangleMesh) -> bytes:
        body = b"".join(struct.pack("<12fH", 0, 0, 0, *a, *b, *c, 0) for a, b, c in m.triangles)
        return b"solid but binary".ljust(80) + struct.pack("<I", len(m.faces)) + body

    def test_binary_round_trip(self) -> None:
        m = parse_stl(self.binary(box((3, 4, 5)).transformed(RigidTransform.rotation(EZ, 30))))
        self.assertTrue(m.is_closed)
        self.assertAlmostEqual(m.volume(), 60, places=3)

    def test_ascii(self) -> None:
        text = "solid x\n" + "".join(
            "facet normal 0 0 0\nouter loop\n" + "".join(f"vertex {p[0]} {p[1]} {p[2]}\n" for p in t)
            + "endloop\nendfacet\n" for t in box((1, 1, 1)).triangles) + "endsolid\n"
        self.assertAlmostEqual(parse_stl(text.encode()).volume(), 1)

    def test_garbage(self) -> None:
        for data in (b"", b"PK\x03\x04", b"solid\nvertex 1 2\n", self.binary(box((1, 1, 1)))[:-7]):
            with self.assertRaises(MeshError):
                parse_stl(data)


if __name__ == "__main__":
    unittest.main()
