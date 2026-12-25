from __future__ import annotations

import math
import unittest

from swcae.analysis.interference import (
    ComponentGeometry,
    ExpectedPolicy,
    ExpectedRule,
    InterferenceFact,
    InterferenceOptions,
    build_report,
    classify,
    item_number,
    mesh_facts,
    thread_overlap_volume,
)
from swcae.cases.threading_table import ThreadingTable
from swcae.core.errors import InputError
from swcae.core.result import FindingKind
from swcae.core.vec import RigidTransform
from swcae.geom.primitives import box, cylinder_x, sagitta, tube_x


def fact(a: str, b: str, vol: float | None, fastener: bool | None = None) -> InterferenceFact:
    return InterferenceFact((a, b), vol, is_fastener=fastener)


class ItemNumberTest(unittest.TestCase):
    def test_names(self) -> None:
        for name, want in (("4_螺钉M6x10-3", 4), ("12-IV-1", 12), ("38-1", 38), ("Sub-1/30_键4x4x16-1", 30), ("底座-1", None)):
            self.assertEqual(item_number(name), want, name)


class PolicyTest(unittest.TestCase):
    def setUp(self) -> None:
        self.policy = ThreadingTable().expected_policy()
        self.opt = InterferenceOptions()

    def kind(self, f: InterferenceFact) -> FindingKind:
        return classify(f, self.policy, self.opt).kind

    def test_thread_overlap_formula(self) -> None:
        self.assertAlmostEqual(thread_overlap_volume(6, 5, 10), math.pi / 4 * 11 * 10)
        with self.assertRaises(InputError):
            thread_overlap_volume(5, 6, 10)

    def test_screw_thread_is_expected(self) -> None:
        self.assertIs(self.kind(fact("4_螺钉M6x10-1", "2_套筒-1", 62)), FindingKind.EXPECTED)

    def test_screw_without_tapped_hole_is_real(self) -> None:
        """整段 Ø6×10 埋在实体里 = 283 mm³，螺纹牙解释不了 → 不能被件号规则掩盖。"""
        self.assertIs(self.kind(fact("4_螺钉M6x10-1", "2_套筒-1", math.pi / 4 * 36 * 10)), FindingKind.REAL)

    def test_thread_shoe_only_exempt_with_spindle(self) -> None:
        self.assertIs(self.kind(fact("12-X-1", "3_主轴-1", 540)), FindingKind.EXPECTED)
        self.assertIs(self.kind(fact("12-I-1", "3_主轴-1", 540)), FindingKind.REAL, "上限随档位变化")
        self.assertIs(self.kind(fact("12-X-1", "2_套筒-1", 540)), FindingKind.REAL)

    def test_sw_fastener_flag_does_not_exempt(self) -> None:
        f = classify(fact("5_盖板-1", "7_传动箱-1", 50, fastener=True), self.policy, self.opt)
        self.assertIs(f.kind, FindingKind.REAL)
        self.assertIn("紧固件", f.reason)

    def test_many_small_regions_cannot_slip_under_the_limit(self) -> None:
        rep = build_report([fact("4_a-1", "2_b-1", 30)] * 4, self.policy)
        self.assertEqual((rep.counts["real"], rep.n_pairs), (4, 1))

    def test_nominal_fits_are_not_exempt(self) -> None:
        """按同一名义尺寸建模的配合，画对了重叠就是 0；有重叠说明相位或方位错了。"""
        for a, b in (("26_蜗轮-1", "3_主轴-1"), ("20_手轮-1", "34_键3x3x8-1"), ("27_蜗杆-1", "30_键4x4x16-1"),
                     ("13_顶销-10", "16_滑块-1"), ("26_蜗轮-1", "27_蜗杆-1"), ("10_法兰盘-1", "8_螺栓M6x12-3")):
            self.assertIs(self.kind(fact(a, b, 4.0)), FindingKind.REAL, (a, b))

    def test_spring_is_a_placeholder_only_where_it_sits(self) -> None:
        self.assertIs(self.kind(fact("17_弹簧-5", "2_套筒-1", 29.2)), FindingKind.PLACEHOLDER)
        self.assertIs(self.kind(fact("17_弹簧-5", "2_套筒-1", 39.0)), FindingKind.REAL)
        self.assertIs(self.kind(fact("17_弹簧-5", "3_主轴-1", 1.0)), FindingKind.REAL)

    def test_missing_volume_is_unknown_and_noise_is_contact(self) -> None:
        self.assertIs(self.kind(fact("1-1", "2-1", None)), FindingKind.UNKNOWN)
        self.assertIs(self.kind(fact("1-1", "2-1", 1e-6)), FindingKind.CONTACT)

    def test_report_orders_real_first(self) -> None:
        rep = build_report([fact("4_a", "2_b", 10), fact("1_a", "2_b", 5), fact("1_a", "7_b", 9)], self.policy)
        self.assertEqual([f.volume_mm3 for f in rep.findings], [9, 5, 10])
        self.assertEqual(rep.counts, {"real": 2, "unknown": 0, "expected": 1, "placeholder": 0, "contact": 0})

    def test_no_policy_exempts_nothing(self) -> None:
        self.assertEqual(build_report([fact("4_a", "2_b", 10)]).counts["real"], 1)
        rule = ExpectedPolicy((ExpectedRule(4, 2, "x", 20),))
        self.assertEqual(build_report([fact("4_a", "2_b", 10)], rule).counts["expected"], 1)


class MeshEngineTest(unittest.TestCase):
    def test_overlap_contact_and_clear(self) -> None:
        comps = [ComponentGeometry("1_a", box((10, 10, 10))),
                 ComponentGeometry("2_b", box((10, 10, 10)), RigidTransform.translation((9, 0, 0))),
                 ComponentGeometry("5_c", box((10, 10, 10)), RigidTransform.translation((0, 10, 0))),
                 ComponentGeometry("7_d", box((1, 1, 1)), RigidTransform.translation((0, 0, 50)))]
        rep = build_report(mesh_facts(comps))
        self.assertEqual([(f.components, f.kind) for f in rep.findings],
                         [(("1_a", "2_b"), FindingKind.REAL), (("1_a", "5_c"), FindingKind.CONTACT),
                          (("2_b", "5_c"), FindingKind.CONTACT)])
        self.assertAlmostEqual(rep.findings[0].volume_mm3 or 0, 100, places=6)

    def test_same_diameter_fit_is_contact(self) -> None:
        """同直径轴孔、网格相位错开：多边形近似造成的假重叠应归为贴合。"""
        n, r = 48, 12.5
        tol = 2 * sagitta(r, n)
        comps = [ComponentGeometry("3_轴", cylinder_x(r, 0, 30, n)),
                 ComponentGeometry("10_孔", tube_x(r, 20, 0, 14, n, phase_deg=180 / n))]
        rep = build_report(mesh_facts(comps), options=InterferenceOptions(contact_depth_mm=tol))
        self.assertEqual([f.kind for f in rep.findings], [FindingKind.CONTACT])

    def test_fully_contained_part_is_real(self) -> None:
        comps = [ComponentGeometry("1", box((10, 10, 10))), ComponentGeometry("2", box((2, 2, 2)))]
        rep = build_report(mesh_facts(comps))
        self.assertAlmostEqual(rep.of(FindingKind.REAL)[0].volume_mm3 or 0, 8, places=6)

    def test_duplicate_names_rejected(self) -> None:
        with self.assertRaises(InputError):
            mesh_facts([ComponentGeometry("1", box((1, 1, 1)))] * 2)


if __name__ == "__main__":
    unittest.main()
