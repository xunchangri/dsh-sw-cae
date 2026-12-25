from __future__ import annotations

import itertools
import math
import unittest

from swcae.analysis.fea import (
    Dof,
    Element,
    FrameModel,
    LoadCase,
    NodalLoad,
    PointLoad,
    ShaftCase,
    ShaftSegment,
    ShaftSolution,
    ShaftSpec,
    ShaftSupport,
    UniformLoad,
    circular,
    solve_shaft,
)
from swcae.analysis.fea import analytic as an
from swcae.analysis.fea.linalg import SkylineMatrix, solve_dense
from swcae.cases.runs import spindle_cases, spindle_comparisons, spindle_supports
from swcae.cases.threading_table import ThreadingTable
from swcae.core.errors import InputError, SingularSystemError
from swcae.core.materials import material
from swcae.core.vec import Vec3

M45 = material("45")
E, G = M45.e_mpa, M45.g_mpa
L, D = 200.0, 20.0
I = math.pi * D**4 / 64       # noqa: E741
J, A = 2 * I, math.pi * D**2 / 4
CLAMP = frozenset(Dof)
ROD = ShaftSpec("rod", (ShaftSegment(0, L, D),), M45)


class LinalgTest(unittest.TestCase):
    def test_hand_solved_3x3(self) -> None:
        """[[4,2,0],[2,5,1],[0,1,3]]·[1,2,3]ᵀ = [8,15,11]ᵀ（手算）。"""
        x = solve_dense([[4, 2, 0], [2, 5, 1], [0, 1, 3]], [8, 15, 11])
        for got, want in zip(x, (1, 2, 3), strict=True):
            self.assertAlmostEqual(got, want, places=14)

    def test_variable_bandwidth_residual(self) -> None:
        n = 30
        a = [[0.0] * n for _ in range(n)]
        for i in range(n):
            a[i][i] = 10.0 + i
            for j in (i - 1, i - 2 - i % 5):
                if j >= 0:
                    a[i][j] = a[j][i] = -1.0 - 0.1 * j
        b = [float(i % 7 - 3) for i in range(n)]
        x = solve_dense(a, b)
        self.assertLess(max(abs(sum(p * q for p, q in zip(row, x, strict=True)) - r) for row, r in zip(a, b, strict=True)),
                        1e-11)

    def test_singular_and_malformed(self) -> None:
        with self.assertRaises(SingularSystemError):
            solve_dense([[1, 1], [1, 1]], [1, 1])
        with self.assertRaises(InputError):
            solve_dense([[1, 2], [3, 4]], [1, 1])
        with self.assertRaises(InputError):
            SkylineMatrix(0)


class SectionTest(unittest.TestCase):
    def test_solid_and_hollow(self) -> None:
        s = circular(20, 10)
        self.assertAlmostEqual(s.a, math.pi * 75)
        self.assertAlmostEqual(s.j, math.pi / 32 * (20**4 - 10**4))
        self.assertAlmostEqual(circular(20).kappa, 6 * 1.3 / (7 + 1.8))
        with self.assertRaises(InputError):
            circular(10, 10)


class ClosedFormTest(unittest.TestCase):
    def solve(self, loads: tuple[PointLoad, ...], supports: tuple[ShaftSupport, ...] = (ShaftSupport(0, CLAMP),),
              q: Vec3 = (0, 0, 0), n: int = 4) -> ShaftSolution:
        return solve_shaft(ROD, supports, [ShaftCase("c", loads, q)], n)[0]

    def close(self, got: float, want: float, rel: float = 1e-8) -> None:
        self.assertLess(abs(got - want), rel * abs(want), f"{got} vs {want}")

    def test_cantilever_tip_load(self) -> None:
        s = self.solve((PointLoad(L, (0, -300, 0)),))
        d, th = an.cantilever_tip_load(300, L, E, I)
        self.close(-s.displacement(L, Dof.UY), d)
        self.close(-s.displacement(L, Dof.RZ), th)
        self.close(max(x.bending_nmm for x in s.stations), 300 * L)
        self.close(s.summary().max_von_mises_mpa, 32 * 300 * L / (math.pi * D**3))

    def test_both_bending_planes_agree(self) -> None:
        y, z = self.solve((PointLoad(L, (0, 300, 0)),)), self.solve((PointLoad(L, (0, 0, 300)),))
        self.close(z.displacement(L, Dof.UZ), y.displacement(L, Dof.UY))
        self.close(-z.displacement(L, Dof.RY), y.displacement(L, Dof.RZ))

    def test_simply_supported_midspan(self) -> None:
        sup = (ShaftSupport(0, frozenset({Dof.UX, Dof.UY, Dof.UZ, Dof.RX})), ShaftSupport(L))
        s = self.solve((PointLoad(L / 2, (0, -1000, 0)),), sup)
        d, m = an.simply_supported_mid(1000, L, E, I)
        self.close(s.deflection(L / 2), d)
        self.close(max(x.bending_nmm for x in s.stations), m)
        self.close(s.frame.reactions[0][1], 500)

    def test_axial(self) -> None:
        s = self.solve((PointLoad(L, (5000, 0, 0)),))
        self.close(s.displacement(L, Dof.UX), 5000 * L / (E * A))
        self.close(max(x.sigma_mpa for x in s.stations), 5000 / A)

    def test_torsion(self) -> None:
        s = self.solve((PointLoad(L, moment=(20000, 0, 0)),))
        self.close(s.displacement(L, Dof.RX), 20000 * L / (G * J))
        self.close(max(x.tau_mpa for x in s.stations), 16 * 20000 / (math.pi * D**3))
        self.close(s.summary().max_von_mises_mpa, math.sqrt(3) * 16 * 20000 / (math.pi * D**3))

    def test_uniform_load_cantilever(self) -> None:
        s = self.solve((), q=(0, -2.0, 0))
        self.close(s.deflection(L), an.cantilever_uniform(2, L, E, I)[0])
        self.close(max(x.bending_nmm for x in s.stations), 2 * L**2 / 2)
        self.assertLess(s.frame.residual, 1e-8)

    def test_uniform_load_simply_supported_peak_inside_element(self) -> None:
        sup = (ShaftSupport(0, frozenset({Dof.UX, Dof.UY, Dof.UZ, Dof.RX})), ShaftSupport(L))
        s = self.solve((), sup, (0, -2.0, 0), n=1)
        self.close(max(x.bending_nmm for x in s.stations), 2 * L**2 / 8)

    def test_combined_bending_torsion(self) -> None:
        s = self.solve((PointLoad(L, (0, -300, 0), (20000, 0, 0)),))
        w = math.pi * D**3 / 32
        self.close(s.summary().max_von_mises_mpa, math.sqrt((300 * L / w) ** 2 + 3 * (20000 / (2 * w)) ** 2))

    def test_shear_correction(self) -> None:
        """Timoshenko 悬臂：δ = PL³/3EI + PL/(κGA)。"""
        s = solve_shaft(ROD, [ShaftSupport(0, CLAMP)], [ShaftCase("c", (PointLoad(L, (0, 300, 0)),))], 3, shear=True)[0]
        want = an.cantilever_tip_load(300, L, E, I)[0] + 300 * L / (circular(D).kappa * G * A)
        self.close(s.displacement(L, Dof.UY), want)


class ConvergenceTest(unittest.TestCase):
    """等截面梁的节点解本来就是精确的，不能用来看收敛；用锥形梁（截面分段近似）检验。"""

    def test_tapered_cantilever_converges_second_order(self) -> None:
        spec = ShaftSpec("cone", (ShaftSegment(0, L, 30, d_out_end=15),), M45)
        exact = an.tapered_cantilever_tip(100, L, E, 15, 30)
        errs = []
        for n in (2, 4, 8, 16, 32):
            s = solve_shaft(spec, [ShaftSupport(0, CLAMP)], [ShaftCase("c", (PointLoad(L, (0, -100, 0)),))], n)[0]
            errs.append(abs(s.deflection(L) - exact) / exact)
        self.assertTrue(all(b < a for a, b in itertools.pairwise(errs)), errs)
        self.assertLess(errs[-1], 1e-3)
        self.assertAlmostEqual(errs[-2] / errs[-1], 4, delta=0.3)


class FrameTest(unittest.TestCase):
    def test_inclined_member_matches_axis_aligned(self) -> None:
        """同一悬臂转到空间斜方向，端部位移大小不变。"""
        u = (2 / 3, 1 / 3, 2 / 3)
        sec = circular(D)
        m = FrameModel(((0, 0, 0), (L * u[0], L * u[1], L * u[2])), (Element(0, 1, sec, M45),), {0: CLAMP})
        perp = (1 / math.sqrt(5), -2 / math.sqrt(5), 0.0)
        s = m.solve([LoadCase("c", (NodalLoad(1, (300 * perp[0], 300 * perp[1], 0.0)),))])[0]
        got = sum(a * b for a, b in zip(s.displacements[1][:3], perp, strict=True))
        self.assertAlmostEqual(got / an.cantilever_tip_load(300, L, E, I)[0], 1, places=9)

    def test_right_angle_frame(self) -> None:
        """L 形平面内：竖臂端受水平力 → 竖臂弯曲 + 横臂受端弯矩 FH。手算水平位移 F·H³/3EI + (F·H)·L/EI·H。"""
        h = 100.0
        sec = circular(D)
        m = FrameModel(((0, 0, 0), (L, 0, 0), (L, h, 0)), (Element(0, 1, sec, M45), Element(1, 2, sec, M45)), {0: CLAMP})
        s = m.solve([LoadCase("c", (NodalLoad(2, (50, 0, 0)),))])[0]
        want = 50 * h**3 / (3 * E * I) + 50 * h * L / (E * I) * h + 50 * L / (E * A)
        self.assertAlmostEqual(s.displacements[2][0] / want, 1, places=8)

    def test_load_combination_is_linear(self) -> None:
        m = FrameModel(((0, 0, 0), (L, 0, 0)), (Element(0, 1, circular(D), M45),), {0: CLAMP})
        a = LoadCase("a", (NodalLoad(1, (0, 100, 0)),))
        b = LoadCase("b", uniform=(UniformLoad(0, (0, 0, 3)),))
        sa, sb, sc = m.solve([a, b, LoadCase.combine("c", [(2, a), (-1, b)])])
        for i in range(6):
            self.assertAlmostEqual(sc.displacements[1][i], 2 * sa.displacements[1][i] - sb.displacements[1][i], places=12)

    def test_mechanism_is_detected(self) -> None:
        with self.assertRaises(SingularSystemError):
            solve_shaft(ROD, [ShaftSupport(0), ShaftSupport(L)], [ShaftCase("c", (PointLoad(L, moment=(1, 0, 0)),))])

    def test_bad_input(self) -> None:
        with self.assertRaises(InputError):
            solve_shaft(ROD, [ShaftSupport(0, CLAMP)], [ShaftCase("c", (PointLoad(L + 1, (0, 1, 0)),))])
        with self.assertRaises(InputError):
            solve_shaft(ROD, [ShaftSupport(0, CLAMP)], [ShaftCase("c", (PointLoad(L, (0, math.nan, 0)),))])
        with self.assertRaises(InputError):
            ShaftSpec("gap", (ShaftSegment(0, 1, 5), ShaftSegment(2, 3, 5)), M45)
        with self.assertRaises(InputError):
            FrameModel(((0, 0, 0),), (Element(0, 1, circular(1), M45),), {})


class AnalyticTest(unittest.TestCase):
    def test_unit_load_method_against_formulas(self) -> None:
        s = [an.Stretch(0, L, I, J)]
        mid = an.TwoSupportBeam(0, L, ((L / 2, -1000),))
        self.assertAlmostEqual(-an.deflection(mid, s, L / 2, E) / an.simply_supported_mid(1000, L, E, I)[0], 1, places=12)
        # 外伸端载：δ = P·c²(L+c)/(3EI)
        c, a = 50.0, 150.0
        over = an.TwoSupportBeam(0, a, ((L, -1000),))
        self.assertAlmostEqual(-an.deflection(over, s, L, E) / (1000 * c**2 * (a + c) / (3 * E * I)), 1, places=12)

    def test_end_couple(self) -> None:
        """右端力偶 M：跨中挠度 ML²/16EI。"""
        b = an.TwoSupportBeam(0, L, couples=((L, 7000),))
        self.assertAlmostEqual(abs(an.deflection(b, [an.Stretch(0, L, I, J)], L / 2, E)) / (7000 * L**2 / (16 * E * I)), 1,
                               places=12)


class SpindleTest(unittest.TestCase):
    def test_fea_matches_independent_solution_on_real_spindle(self) -> None:
        t = ThreadingTable()
        sols = solve_shaft(t.spindle_shaft(), spindle_supports(t), spindle_cases(t), 4)
        worst = max(spindle_comparisons(t, sols), key=lambda c: c.rel_error)
        self.assertLess(worst.rel_error, 1e-8, worst)

    def test_spindle_profile(self) -> None:
        spec = ThreadingTable().spindle_shaft()
        self.assertEqual((spec.x0, spec.x1), (0, 340))
        weakest = min(spec.segments, key=lambda s: s.d_out**4 - s.d_in**4 if s.x0 >= 72 else math.inf)
        self.assertEqual((weakest.x0, weakest.x1, weakest.d_out, weakest.d_in), (272, 277, 26, 16))


if __name__ == "__main__":
    unittest.main()
