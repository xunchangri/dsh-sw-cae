from __future__ import annotations

import unittest
from dataclasses import replace

from swcae.analysis.kinematics import (
    ConstantAcceleration,
    ConstantSpeed,
    Coupling,
    DriveTrain,
    Hand,
    MovingGroup,
    SampledProfile,
    ScrewStage,
    ThreadLayout,
    WormStage,
    build_timeline,
    frame_deltas,
    pitch_table,
    rotation_angle_deg,
    stroke_table,
    worm_gear_sign,
)
from swcae.cases.runs import replay_timeline
from swcae.cases.threading_table import GEAR, HANDWHEEL, SPINDLE, WORM, ThreadingTable
from swcae.core.errors import InputError
from swcae.core.vec import EX, EY, EZ, RigidTransform, cross, norm, sub

TOL = 1e-9
TABLE = ThreadingTable()


class DriveTrainTest(unittest.TestCase):
    def test_one_handwheel_turn(self) -> None:
        for p in TABLE.pitches:
            tr = TABLE.drive_train(p)
            self.assertAlmostEqual(tr.angles(360)[SPINDLE], 14.4, delta=TOL)
            self.assertAlmostEqual(tr.axial(360), p / 25, delta=TOL)
            self.assertAlmostEqual(tr.axial(360 * 25), p, delta=TOL)

    def test_same_angle_along_rigid_couplings(self) -> None:
        a = TABLE.drive_train().angles(77.0)
        self.assertEqual(a[HANDWHEEL], a[WORM])
        self.assertEqual(a[GEAR], a[SPINDLE])

    def test_input_for_inverts(self) -> None:
        self.assertAlmostEqual(TABLE.drive_train().input_for(SPINDLE, 360), 9000, delta=TOL)

    def test_no_shoe_means_no_feed(self) -> None:
        self.assertEqual(TABLE.drive_train().axial(1000), 0)

    def test_parameters_are_not_hard_coded(self) -> None:
        t = replace(TABLE, worm=replace(TABLE.worm, z1=2, z2=40))
        self.assertAlmostEqual(t.drive_train(2).angles(360)[SPINDLE], 18, delta=TOL)

    def test_invalid_chains(self) -> None:
        with self.assertRaises(InputError):
            DriveTrain("a", (Coupling("b", "c"),))
        with self.assertRaises(InputError):
            DriveTrain("a", (Coupling("a", "b"), Coupling("a", "b")))
        with self.assertRaises(InputError):
            DriveTrain("a", (), ScrewStage("b", 1))
        with self.assertRaises(InputError):
            WormStage("a", "b", 0, 25)
        with self.assertRaises(InputError):
            ScrewStage("a", -1)


class WormSignTest(unittest.TestCase):
    def test_sign_from_contact_velocity(self) -> None:
        """独立核对：啮合点处蜗轮齿的速度方向 = 右旋螺母在正转蜗杆上的移动方向（-w）。"""
        r = (0.0, -1.0, 0.0)
        s = worm_gear_sign(EZ, EX, r, Hand.RIGHT)
        tooth = cross((s * 1.0, 0.0, 0.0), r)
        self.assertLess(norm(sub(tooth, (0, 0, -1))), 1e-12)

    def test_flips(self) -> None:
        r = (0.0, -1.0, 0.0)
        base = worm_gear_sign(EZ, EX, r, Hand.RIGHT)
        self.assertEqual(worm_gear_sign(EZ, EX, r, Hand.LEFT), -base)
        self.assertEqual(worm_gear_sign((0, 0, -1), EX, r, Hand.RIGHT), -base)
        self.assertEqual(worm_gear_sign(EZ, EX, (0, 1, 0), Hand.RIGHT), -base)

    def test_parallel_axes_rejected(self) -> None:
        with self.assertRaises(InputError):
            worm_gear_sign(EX, EX, EY, Hand.RIGHT)


class TimelineTest(unittest.TestCase):
    def test_constant_speed(self) -> None:
        tl = replay_timeline(TABLE, 2.0, frames=24)
        self.assertEqual(len(tl.frames), 25)
        self.assertAlmostEqual(tl.frames[-1].angles_deg[SPINDLE], 14.4, delta=TOL)
        self.assertAlmostEqual(tl.frames[-1].axial_mm, 0.08, delta=TOL)
        steps = {round(b.t_s - a.t_s, 12) for a, b in zip(tl.frames, tl.frames[1:], strict=False)}
        self.assertEqual(len(steps), 1)

    def test_constant_acceleration(self) -> None:
        tl = build_timeline(TABLE.drive_train(5), ConstantAcceleration(10, 2, 1), 4, 0.5)
        for f in tl.frames:
            want = 1 + 2 * f.t_s + 5 * f.t_s**2
            self.assertAlmostEqual(f.angles_deg[HANDWHEEL], want, delta=TOL)
            self.assertAlmostEqual(f.axial_mm, 5 * want / 9000, delta=TOL)

    def test_sampled(self) -> None:
        p = SampledProfile(((0, 0), (1, 90), (3, 90), (4, -10)))
        self.assertAlmostEqual(p.angle(0.5), 45)
        self.assertAlmostEqual(p.angle(2), 90)
        self.assertAlmostEqual(p.angle(4), -10)
        with self.assertRaises(InputError):
            p.angle(4.1)
        with self.assertRaises(InputError):
            SampledProfile(((0, 0), (0, 1)))

    def test_partial_step_rejected(self) -> None:
        for dur, dt in ((1, 0.3), (0, 0.1), (1, -1)):
            with self.assertRaises(InputError):
                build_timeline(TABLE.drive_train(), ConstantSpeed(1), dur, dt)


class PoseTest(unittest.TestCase):
    def test_spindle_rotates_and_translates_gear_only_rotates(self) -> None:
        f = replay_timeline(TABLE, 5.0).frames[-1]
        d = frame_deltas(TABLE.moving_groups(), f)
        self.assertAlmostEqual(d[3].t[0], 0.2, delta=TOL)
        self.assertAlmostEqual(d[26].t[0], 0.0, delta=TOL)
        self.assertEqual(d[3].r, d[26].r)
        self.assertEqual(d[9], d[3])

    def test_worm_axis_is_fixed_and_angle_reads_back(self) -> None:
        f = replay_timeline(TABLE, 2.0, turns=0.25).frames[-1]
        d = frame_deltas(TABLE.moving_groups(), f)
        on_axis = (33.5, -30.0, 12.0)
        self.assertLess(norm(sub(d[27].apply(on_axis), on_axis)), 1e-12)
        start = RigidTransform.from_axes((0, 0, -1), EY, (33.5, -30, 13))
        self.assertAlmostEqual(rotation_angle_deg(start, start.then(d[27]), EZ), 90, delta=TOL)
        self.assertAlmostEqual(rotation_angle_deg(start, start.then(d[3]), EX), 3.6, delta=TOL)

    def test_item_cannot_be_in_two_groups(self) -> None:
        g = MovingGroup(SPINDLE, (3,), EX, (0, 0, 0))
        with self.assertRaises(InputError):
            frame_deltas([g, g], replay_timeline(TABLE, 2.0).frames[0])


class TablesTest(unittest.TestCase):
    def test_pitch_table(self) -> None:
        rows = pitch_table(TABLE.drive_train(1), TABLE.pitches)
        self.assertEqual(len(rows), 10)
        for r in rows:
            self.assertAlmostEqual(r.spindle_deg_per_input_rev, 14.4, delta=TOL)
            self.assertAlmostEqual(r.input_rev_per_spindle_rev, 25, delta=TOL)
            self.assertAlmostEqual(r.axial_mm_per_input_rev, r.pitch_mm / 25, delta=TOL)
        with self.assertRaises(InputError):
            pitch_table(TABLE.drive_train(), [1])

    def test_stroke_limits(self) -> None:
        lay = TABLE.thread_layout()
        self.assertEqual((lay.full_engagement_mm, lay.clear_of_neighbour_mm), (2.5, 7.5))
        row = stroke_table(TABLE.drive_train(1), [5], lay.clear_of_neighbour_mm)[0]
        self.assertAlmostEqual(row.spindle_revs, 3, delta=TOL)
        self.assertAlmostEqual(row.input_revs, 75, delta=TOL)
        with self.assertRaises(InputError):
            ThreadLayout(15, 20, 16)


if __name__ == "__main__":
    unittest.main()
