from __future__ import annotations

import json
import math
import unittest

from swcae.core.errors import InputError, MeshError, UnitError
from swcae.core.materials import MATERIALS, Material, material
from swcae.core.mesh import Aabb, TriangleMesh
from swcae.core.result import Limit, Verdict, check, failed_check, jsonable
from swcae.core.units import Dimension, convert, non_negative, parse_quantity, positive
from swcae.core.vec import EX, EY, EZ, RigidTransform, Vec3, norm, sub, unit
from swcae.geom.primitives import box


class UnitsTest(unittest.TestCase):
    def test_conversions(self) -> None:
        self.assertAlmostEqual(convert(1, "N·m", "N·mm", Dimension.TORQUE), 1000)
        self.assertAlmostEqual(convert(math.pi, "rad", "deg", Dimension.ANGLE), 180)
        self.assertAlmostEqual(convert(60, "rpm", "deg/s", Dimension.ANGULAR_SPEED), 360)
        self.assertAlmostEqual(convert(206, "GPa", "MPa", Dimension.STRESS), 206000)

    def test_parse_accepts_aliases(self) -> None:
        for text in ("5 N·m", "5N.m", "5 Nm", "5e0 N*m"):
            self.assertAlmostEqual(parse_quantity(text, Dimension.TORQUE), 5000)

    def test_missing_or_wrong_unit_raises(self) -> None:
        for text in ("5", "5 N", "5 furlong", "abc"):
            with self.assertRaises(UnitError, msg=text):
                parse_quantity(text, Dimension.TORQUE)

    def test_validators_reject_nan_and_sign(self) -> None:
        for bad in (math.nan, math.inf, 0.0, -1.0):
            with self.assertRaises(InputError):
                positive(bad, "x")
        self.assertEqual(non_negative(0, "x"), 0.0)
        with self.assertRaises(InputError):
            positive(True, "x")


class TransformTest(unittest.TestCase):
    def close(self, a: Vec3, b: Vec3, tol: float = 1e-12) -> None:
        self.assertLess(norm(sub(a, b)), tol, f"{a} != {b}")

    def test_rotation_about_offset_axis(self) -> None:
        xf = RigidTransform.rotation(EZ, 90, (1.0, 0.0, 5.0))
        self.close(xf.apply((2, 0, 7)), (1, 1, 7))
        self.close(xf.apply((1, 0, 9)), (1, 0, 9))

    def test_then_applies_left_to_right(self) -> None:
        a = RigidTransform.rotation(EX, 33, (0, 1, 2))
        b = RigidTransform.rotation(EY, -71, (3, 0, 1))
        p = (1.0, 2.0, 3.0)
        self.close(a.then(b).apply(p), b.apply(a.apply(p)))

    def test_inverse_round_trip(self) -> None:
        a = RigidTransform.rotation((1, 2, 3), 40, (4, 5, 6))
        self.close(a.then(a.inverse()).apply((7, 8, 9)), (7, 8, 9))

    def test_from_axes_maps_local_axes(self) -> None:
        xf = RigidTransform.from_axes((0, 0, -1), EY, (1, 2, 3))
        self.close(xf.rotate(EX), (0, 0, -1))
        self.close(xf.rotate(EZ), (1, 0, 0))

    def test_rejects_non_rigid(self) -> None:
        with self.assertRaises(InputError):
            RigidTransform(((2, 0, 0), EY, EZ))
        with self.assertRaises(InputError):
            RigidTransform(((-1, 0, 0), EY, EZ))        # 镜像
        with self.assertRaises(InputError):
            unit((0, 0, 0))


class MeshTest(unittest.TestCase):
    def test_box_volume_area_closed(self) -> None:
        m = box((2, 3, 4), (10, 0, 0))
        self.assertTrue(m.is_closed)
        self.assertAlmostEqual(m.volume(), 24)
        self.assertAlmostEqual(m.surface_area(), 52)

    def test_open_mesh_has_no_volume(self) -> None:
        m = box((1, 1, 1))
        broken = TriangleMesh(m.vertices, m.faces[:-1])
        with self.assertRaises(MeshError):
            broken.volume()

    def test_bad_meshes_rejected(self) -> None:
        with self.assertRaises(MeshError):
            TriangleMesh((), ())
        with self.assertRaises(MeshError):
            TriangleMesh((EX, EY, EZ), ((0, 1, 3),))
        with self.assertRaises(InputError):
            TriangleMesh((EX, EY, (math.nan, 0, 0)), ((0, 1, 2),))

    def test_aabb_intersection(self) -> None:
        a, b = Aabb((0, 0, 0), (2, 2, 2)), Aabb((1, 1, 1), (3, 3, 3))
        got = a.intersection(b)
        assert got is not None
        self.assertAlmostEqual(got.volume(), 1)
        self.assertIsNone(a.intersection(Aabb((5, 0, 0), (6, 1, 1))))
        self.assertTrue(a.overlaps(Aabb((2, 0, 0), (3, 1, 1))))


class MaterialsTest(unittest.TestCase):
    def test_required_materials_present_with_sources(self) -> None:
        for k in ("45", "40Cr", "HT200", "65Mn"):
            self.assertTrue(material(k).source)
        self.assertEqual(material("40Cr").sigma_s, 785)
        self.assertLess(MATERIALS["40Cr_d100"].strength_limit, MATERIALS["40Cr"].strength_limit)

    def test_shear_modulus_and_brittle_limit(self) -> None:
        self.assertAlmostEqual(material("45").g_mpa, 206000 / 2.6)
        self.assertEqual(material("HT200").strength_limit, 200)

    def test_bad_material(self) -> None:
        with self.assertRaises(InputError):
            material("unobtainium")
        with self.assertRaises(InputError):
            Material("x", "x", 1, 0.5, 1, 1, 1, "")


class ResultTest(unittest.TestCase):
    def test_verdicts(self) -> None:
        self.assertIs(check("a", "", {}, 50, "MPa", 100).verdict, Verdict.PASS)
        self.assertIs(check("a", "", {}, 101, "MPa", 100).verdict, Verdict.FAIL)
        self.assertIs(check("a", "", {}, 1, "MPa", None).verdict, Verdict.NEED_MORE_DATA)
        s = check("S", "", {}, 3.0, "-", 1.5, limit=Limit.AT_LEAST)
        self.assertEqual((s.verdict, s.ratio), (Verdict.PASS, 0.5))
        self.assertIs(check("S", "", {}, 1.0, "-", 1.5, limit=Limit.AT_LEAST).verdict, Verdict.FAIL)

    def test_nan_never_reaches_a_report(self) -> None:
        with self.assertRaises(InputError):
            check("a", "", {}, math.nan, "", 1)
        with self.assertRaises(InputError):
            jsonable({"x": [math.inf]})

    def test_to_dict_is_json(self) -> None:
        d = failed_check("x", InputError("boom")).to_dict()
        self.assertEqual(json.loads(json.dumps(d))["verdict"], "ERROR")


if __name__ == "__main__":
    unittest.main()
