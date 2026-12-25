from __future__ import annotations

import unittest
from collections.abc import Mapping

from swcae.adapters.base import CollisionPort, InterferencePort, MotionPort, SimulationPort
from swcae.adapters.meshes import MeshAssembly
from swcae.adapters.mock import MockCad
from swcae.analysis.interference import ComponentGeometry, InterferenceFact, InterferenceOptions
from swcae.analysis.kinematics import rotation_angle_deg
from swcae.analysis.replay import replay
from swcae.cases.runs import angle_errors, replay_report, replay_timeline
from swcae.cases.threading_table import SPINDLE, WORM, ThreadingTable
from swcae.core.result import Status
from swcae.core.vec import EX, RigidTransform
from swcae.geom.primitives import box, cylinder_x
from swcae.report import to_markdown

T = ThreadingTable()
GROUPS = T.moving_groups()
POSES = {"3_主轴-1": RigidTransform(), "26_蜗轮-1": RigidTransform.translation((33.5, 0, 0)),
         "20_手轮-1": RigidTransform.translation((33.5, -30, -40)), "1_支架-1": RigidTransform()}


class ProtocolTest(unittest.TestCase):
    def test_implementations_satisfy_ports(self) -> None:
        """赋值本身由 mypy --strict 检查；这里保证运行时也能构造。"""
        mock = MockCad(POSES)
        mesh = MeshAssembly([ComponentGeometry("1", box((1, 1, 1)))])
        ports: tuple[InterferencePort, CollisionPort, MotionPort, SimulationPort] = (mock, mock, mock, mock)
        others: tuple[InterferencePort, CollisionPort, MotionPort] = (mesh, mesh, mesh)
        self.assertEqual(len(ports) + len(others), 7)


class ReplayTest(unittest.TestCase):
    def test_moves_only_kinematic_items_and_restores(self) -> None:
        cad = MockCad(POSES)
        tl = replay_timeline(T, 2.0, frames=4)
        res = replay(tl, GROUPS, cad, cad)
        self.assertIs(res.status, Status.OK)
        self.assertEqual([f.placed for f in res.frames], [3] * 5)
        self.assertAlmostEqual(res.frames[-1].measured_deg[SPINDLE], 14.4, places=9)
        self.assertLess(max(angle_errors(res, tl).values()), 1e-9)
        end = cad.history[4]
        self.assertAlmostEqual(rotation_angle_deg(POSES["3_主轴-1"], end["3_主轴-1"], EX), 14.4, places=9)
        self.assertAlmostEqual(end["3_主轴-1"].t[0], 0.08, places=9)
        self.assertEqual(end["1_支架-1"], POSES["1_支架-1"])
        self.assertEqual(cad.poses()[0], POSES)

    def test_baseline_interference_is_not_new(self) -> None:
        base = InterferenceFact(("12-I-1", "3_主轴-1"), 100.0)

        def facts(p: Mapping[str, RigidTransform]) -> list[InterferenceFact]:
            moved = p["3_主轴-1"].t[0] > 0.05
            return [base, InterferenceFact(("1_支架-1", "3_主轴-1"), 7.0)] if moved else [base]
        cad = MockCad(POSES, facts)
        res = replay(replay_timeline(T, 2.0, frames=4), GROUPS, cad, cad)
        self.assertEqual(res.new_collision_pairs, [("1_支架-1", "3_主轴-1")])
        self.assertEqual([len(f.new) for f in res.frames], [0, 0, 0, 1, 1])

    def test_growth_of_existing_overlap_is_reported(self) -> None:
        cad = MockCad(POSES, lambda p: [InterferenceFact(("a", "b"), 10 + 1000 * p["3_主轴-1"].t[0])])
        res = replay(replay_timeline(T, 2.0, frames=2), GROUPS, cad, cad, growth_mm3=50)
        self.assertEqual([len(f.new) for f in res.frames], [0, 0, 1])

    def test_regions_and_pairs_are_counted_separately(self) -> None:
        """同一对 8 处 = 1 对 8 处（真机上 114 对 / 123 处的来由）。"""
        cad = MockCad(POSES, lambda _: [InterferenceFact(("26_蜗轮-1", "3_主轴-1"), 95.1)] * 8)
        f = replay(replay_timeline(T, 2.0, frames=1), GROUPS, cad, cad).frames[-1]
        self.assertEqual((f.n_pairs, f.n_regions, len(f.new)), (1, 8, 0))

    def test_split_into_more_regions_is_new_even_if_volume_shrinks(self) -> None:
        """螺纹瓦离开本段、碰到相邻段：总体积变小，但多出一处接触。"""
        pair = ("12-V-1", "3_主轴-1")

        def facts(p: Mapping[str, RigidTransform]) -> list[InterferenceFact]:
            if p["3_主轴-1"].t[0] < 0.05:
                return [InterferenceFact(pair, 300.0)]
            return [InterferenceFact(pair, 100.0), InterferenceFact(pair, 5.0)]
        cad = MockCad(POSES, facts)
        res = replay(replay_timeline(T, 2.0, frames=2), GROUPS, cad, cad)
        self.assertEqual([len(f.new) for f in res.frames], [0, 0, 1])
        self.assertEqual((res.frames[-1].new[0].regions, res.frames[-1].new[0].baseline_regions), (2, 1))

    def test_stuck_component_shows_up_as_pose_error(self) -> None:
        cad = MockCad(POSES, stuck=["20_手轮-1"])
        res = replay(replay_timeline(T, 2.0, turns=0.25, frames=1), GROUPS, cad, None)
        self.assertAlmostEqual(res.frames[-1].pose_error_rot or 0, 1.0, places=9)
        self.assertAlmostEqual(res.frames[-1].measured_deg[WORM], 0, places=9)
        self.assertGreater(angle_errors(res, replay_timeline(T, 2.0, turns=0.25, frames=1))[WORM], 89)

    def test_failures_degrade(self) -> None:
        tl = replay_timeline(T, 2.0, frames=2)
        no_col = MockCad(POSES, fail=["collisions"])
        res = replay(tl, GROUPS, no_col, no_col)
        self.assertIs(res.status, Status.PARTIAL)
        self.assertIn("没有任何一帧完成判碰", to_markdown(replay_report(res, tl, 2.0)))
        dead = MockCad(POSES, fail=["poses"])
        self.assertIs(replay(tl, GROUPS, dead, dead).status, Status.UNAVAILABLE)

    def test_collide_every_always_judges_ends(self) -> None:
        cad = MockCad(POSES)
        res = replay(replay_timeline(T, 2.0, frames=5), GROUPS, cad, cad, collide_every=3)
        self.assertEqual([f.index for f in res.frames if f.n_pairs is not None], [0, 3, 5])


class MeshReplayTest(unittest.TestCase):
    def test_spindle_runs_into_a_stop(self) -> None:
        """P=5：主轴前进 0.2 mm/圈；挡块离端面 0.5 mm，3 圈后应撞上，2 圈时不撞。"""
        asm = MeshAssembly([ComponentGeometry("3_主轴-1", cylinder_x(10, 0, 50, 24)),
                            ComponentGeometry("1_挡块-1", box((10, 40, 40), (55.5, 0, 0)))],
                           InterferenceOptions(resolution=16))
        res = replay(replay_timeline(T, 5.0, turns=3, frames=3), GROUPS, asm, asm)
        self.assertEqual([len(f.new) for f in res.frames], [0, 0, 0, 1])
        self.assertAlmostEqual(res.frames[-1].axial_mm, 0.6)

    def test_unknown_component(self) -> None:
        asm = MeshAssembly([ComponentGeometry("1", box((1, 1, 1)))])
        self.assertEqual(asm.place({"9": RigidTransform()})[0].type, "KeyError")


if __name__ == "__main__":
    unittest.main()
