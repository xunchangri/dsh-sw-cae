"""期望值均为手算（公式代入，计算器求值），不是从被测代码复制的。"""
from __future__ import annotations

import math
import unittest
from dataclasses import replace

from swcae.analysis.strength import (
    BoltSize,
    KeySize,
    SpringSpec,
    ThreadPair,
    WormPair,
    bolt_shear,
    bolt_tension,
    key_checks,
    max_tightening_torque,
    preload_from_torque,
    shaft_combined,
    shaft_safety,
    shaft_torsion,
    shaft_twist,
    spring_checks,
    thread_checks,
    worm_checks,
    worm_forces,
)
from swcae.analysis.strength.bolt import grade_yield
from swcae.cases.runs import strength_report
from swcae.cases.threading_table import Loads, ThreadingTable
from swcae.core.errors import InputError
from swcae.core.materials import material
from swcae.core.result import CheckResult, Status, Verdict

M45 = material("45")


def val(c: CheckResult) -> float:
    assert c.value is not None
    return c.value


class WormTest(unittest.TestCase):
    pair = WormPair()

    def test_geometry(self) -> None:
        self.assertEqual((self.pair.q, self.pair.d2, self.pair.center_distance, self.pair.ratio), (15, 37.5, 30, 25))
        self.assertAlmostEqual(self.pair.lead_angle_deg, 3.8141, places=4)       # = 3°49′，与图面一致

    def test_efficiency_and_torque(self) -> None:
        """η = tan3.8141°/tan9.8141° = 0.066667/0.172985 = 0.38539；T2 = 25·1175·0.38539 = 11321。"""
        self.assertAlmostEqual(self.pair.efficiency, 0.38539, places=4)
        self.assertAlmostEqual(self.pair.output_torque(1175), 11321, delta=2)
        self.assertTrue(self.pair.self_locking)
        self.assertAlmostEqual(replace(self.pair, friction_angle_deg=0).efficiency, 1)

    def test_forces(self) -> None:
        """Ft1=2·1175/22.5=104.4；Fa1=2·11321/37.5=603.8；Fr=603.8·tan20°=219.8。"""
        f = worm_forces(self.pair, 1175)
        for got, want in ((f.ft1, 104.44), (f.fa1, 603.8), (f.fr, 219.8)):
            self.assertAlmostEqual(got, want, delta=0.2)

    def test_stresses(self) -> None:
        """σH=189.8·√(9·1.1·11321/(2.25·22.5·625))=357.2；σF=1.53·1.1·11321·2.62·0.97276/(22.5·37.5·1.5)=38.4。"""
        c = {x.item: x for x in worm_checks(self.pair, 1175, z_e=189.8, allow_contact=440, allow_bending=125)}
        self.assertAlmostEqual(val(c["蜗轮齿面接触 σH"]), 357.2, delta=0.3)
        self.assertAlmostEqual(val(c["蜗轮齿根弯曲 σF"]), 38.4, delta=0.1)
        self.assertIs(c["蜗杆副 抗胶合"].verdict, Verdict.NEED_MORE_DATA)

    def test_missing_allowable_is_not_a_pass(self) -> None:
        got = worm_checks(self.pair, 1175, z_e=189.8, allow_contact=None, allow_bending=None)
        self.assertNotIn(Verdict.PASS, {c.verdict for c in got})

    def test_invalid(self) -> None:
        for bad in (0.0, -1.0, math.nan):
            with self.assertRaises(InputError):
                self.pair.output_torque(bad)
        with self.assertRaises(InputError):
            WormPair(z1=0)


class ShaftTest(unittest.TestCase):
    def test_torsion(self) -> None:
        """16·10000/(π·12³) = 29.47 MPa。"""
        self.assertAlmostEqual(val(shaft_torsion("s", 10000, 12, 40)), 29.47, places=2)

    def test_combined(self) -> None:
        """M=30000, T=50000, α=0.6：Me=42426；W=π·20³/32=785.4；σ=54.02。"""
        c = shaft_combined("s", 30000, 50000, 20, M45)
        self.assertAlmostEqual(val(c), 54.02, places=2)
        self.assertIs(c.verdict, Verdict.PASS)
        self.assertIs(shaft_combined("s", 60000, 50000, 20, M45).verdict, Verdict.FAIL)

    def test_hollow_factor(self) -> None:
        """β=0.5 → W 乘 1-1/16=0.9375。"""
        self.assertAlmostEqual(val(shaft_torsion("s", 1000, 20, None)) / val(shaft_torsion("s", 1000, 20, None, 10)), 0.9375)

    def test_safety(self) -> None:
        """纯扭 τ=29.47 → S=355/(√3·29.47)=6.954。"""
        self.assertAlmostEqual(val(shaft_safety("s", 0, 10000, 12, M45)), 6.954, places=2)

    def test_twist(self) -> None:
        """T=1175, d=10：J=981.75, G=79231 → 1.5106e-5 rad/mm = 0.8655 °/m。"""
        self.assertAlmostEqual(val(shaft_twist("s", 1175, 10, M45)), 0.8655, places=3)

    def test_invalid(self) -> None:
        with self.assertRaises(InputError):
            shaft_torsion("s", 1, 10, 40, 10)
        with self.assertRaises(InputError):
            shaft_safety("s", 0, 0, 10, M45)


class KeyTest(unittest.TestCase):
    def test_values(self) -> None:
        """3×3×8、d=10、T=1175：l=5，σp=4700/150=31.33，τ=2350/150=15.67。"""
        crush, shear = key_checks("k", KeySize(3, 3, 8), 1175, 10)
        self.assertAlmostEqual(val(crush), 31.333, places=3)
        self.assertAlmostEqual(val(shear), 15.667, places=3)

    def test_round_end_reduces_length(self) -> None:
        self.assertEqual(KeySize(4, 4, 16).effective_length, 12)
        self.assertEqual(KeySize(4, 4, 16, round_ends=False).effective_length, 16)
        with self.assertRaises(InputError):
            key_checks("k", KeySize(4, 4, 4), 1, 10)

    def test_zero_diameter(self) -> None:
        with self.assertRaises(InputError):
            key_checks("k", KeySize(4, 4, 16), 1, 0)


class BoltTest(unittest.TestCase):
    def test_stress_areas_match_standard_table(self) -> None:
        for d, want in ((4, 8.78), (6, 20.1), (8, 36.6)):
            self.assertAlmostEqual(BoltSize(d, "8.8").stress_area, want, delta=0.05)

    def test_tightening(self) -> None:
        """M6 8.8：[σ]=640/1.5=426.7，F0=426.7·20.12/1.3=6604，T=0.2·6604·6=7925。"""
        b = BoltSize(6, "8.8")
        t = max_tightening_torque(b)
        self.assertAlmostEqual(t, 7925, delta=10)
        limit = bolt_tension("b", b, preload_from_torque(b, t))
        self.assertAlmostEqual(limit.ratio or 0, 1, places=9)
        self.assertIs(bolt_tension("b", b, preload_from_torque(b, 1.01 * t)).verdict, Verdict.FAIL)

    def test_shear(self) -> None:
        self.assertAlmostEqual(val(bolt_shear("b", BoltSize(8, "8.8"), 1000)), 19.89, places=2)

    def test_grade(self) -> None:
        self.assertEqual((grade_yield("4.8"), grade_yield("10.9")), (320, 900))
        for bad in ("8", "A2-70", ""):
            with self.assertRaises(InputError):
                grade_yield(bad)
        with self.assertRaises(InputError):
            _ = BoltSize(7, "8.8").p


class SpringTest(unittest.TestCase):
    sp = SpringSpec(0.5, 3.1, 6, 8)

    def test_values(self) -> None:
        """C=6.2，K=23.8/20.8+0.615/6.2=1.2434；k=79000·0.0625/(8·29.791·6)=3.4529；λ=2 → F=6.906，τ=542.3。"""
        self.assertAlmostEqual(self.sp.wahl, 1.2434, places=4)
        c = {x.item: val(x) for x in spring_checks("s", self.sp, 2, material("65Mn"), 720)}
        self.assertAlmostEqual(c["s 刚度 k"], 3.4529, places=3)
        self.assertAlmostEqual(c["s 切应力 τ"], 542.3, delta=0.5)

    def test_coil_bind_fails(self) -> None:
        c = {x.item: x for x in spring_checks("s", self.sp, 4.5, material("65Mn"), 5000)}
        self.assertIs(c["s 压缩量不并圈"].verdict, Verdict.FAIL)

    def test_invalid(self) -> None:
        with self.assertRaises(InputError):
            SpringSpec(1, 1, 5, 10)


class ThreadTest(unittest.TestCase):
    def test_values(self) -> None:
        """M36×5，10 mm 整圈：z=2，d2=32.7525，h=2.7065，d1=30.5875，b=4.35；F=5000。"""
        crush, shear, bend = (val(c) for c in thread_checks("t", ThreadPair(36, 5, 10), 5000, 70, 50, 90))
        self.assertAlmostEqual(crush, 5000 / (math.pi * 32.7525 * 2.7065 * 2), places=6)
        self.assertAlmostEqual(shear, 5000 / (math.pi * 30.5875 * 4.35 * 2), places=6)
        self.assertAlmostEqual(bend, 6 * 5000 * 1.62375 / (math.pi * 30.5875 * 4.35**2 * 2), places=6)

    def test_quarter_shoe_carries_four_times_stress(self) -> None:
        full = thread_checks("t", ThreadPair(36, 2, 10), 500, 70, 50, 90)
        part = thread_checks("t", ThreadPair(36, 2, 10, 0.25), 500, 70, 50, 90)
        for a, b in zip(full, part, strict=True):
            self.assertAlmostEqual(val(b) / val(a), 4)
        with self.assertRaises(InputError):
            ThreadPair(36, 2, 10, 0)


class ReportTest(unittest.TestCase):
    def test_nominal_hand_torque(self) -> None:
        self.assertAlmostEqual(Loads().hand_torque_nmm, 1175)

    def test_bad_parameter_becomes_error_not_crash(self) -> None:
        t = replace(ThreadingTable(), key_worm=KeySize(4, 4, 3))
        rep = strength_report(t)
        self.assertIs(rep.status, Status.PARTIAL)
        counts = rep.data["counts"]
        assert isinstance(counts, dict)
        self.assertEqual(counts["ERROR"], 5)
        self.assertGreater(int(str(counts["PASS"])), 20)


if __name__ == "__main__":
    unittest.main()
