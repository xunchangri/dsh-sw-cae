"""用 2026-12-25 真机的 123 条干涉事实（tests/data）回归分类、归因和位姿修正。"""
from __future__ import annotations

import json
import unittest
from pathlib import Path

from swcae.adapters.base import InterferenceRun
from swcae.analysis.interference import InterferenceFact, build_report, component_type, group_defects, item_number
from swcae.cases.runs import PhasePoint, interference_report, mesh_overlap, whatif_report
from swcae.cases.threading_table import SHOES, ThreadingTable
from swcae.cases.v1_model import V1_CAUSES, V1_CORRECTIONS, WORM_AXIS, corrected_poses, turn_worm_shaft
from swcae.core.errors import InputError
from swcae.core.result import FindingKind, Status
from swcae.core.vec import EX, EY, EZ, RigidTransform, norm, sub
from swcae.report import to_markdown

T = ThreadingTable()
RAW = json.loads(Path(__file__).with_name("data").joinpath("v1_facts_20261225.json").read_text(encoding="utf-8"))
FACTS = tuple(InterferenceFact((str(a), str(b)), float(v)) for (a, b), v in RAW)


class V1FactsTest(unittest.TestCase):
    def setUp(self) -> None:
        self.rep = build_report(FACTS, T.expected_policy())

    def test_counts(self) -> None:
        self.assertEqual((len(FACTS), self.rep.n_pairs), (123, 114))
        self.assertEqual(self.rep.counts, {"real": 58, "unknown": 0, "expected": 25, "placeholder": 40, "contact": 0})

    def test_known_defects_are_never_exempted(self) -> None:
        real = {tuple(sorted(item_number(c) or 0 for c in f.components)) for f in self.rep.of(FindingKind.REAL)}
        for pair in ((9, 21), (1, 36), (7, 27), (27, 29), (4, 11), (4, 7), (1, 4), (2, 14)):
            self.assertIn(pair, real)

    def test_expected_are_all_threads(self) -> None:
        for f in self.rep.of(FindingKind.EXPECTED):
            self.assertIn("螺纹重叠", f.reason)

    def test_every_real_defect_has_a_cause_and_every_cause_is_used(self) -> None:
        groups = group_defects(self.rep.findings, V1_CAUSES)
        self.assertNotIn(None, [g.cause for g in groups])
        self.assertEqual({g.cause.title for g in groups if g.cause}, {c.title for c in V1_CAUSES})
        self.assertEqual(sum(g.regions for g in groups), 58)
        self.assertEqual([g.total_mm3 for g in groups], sorted((g.total_mm3 for g in groups), reverse=True))

    def test_thread_shoe_theory_matches_solidworks(self) -> None:
        """理论重叠不计螺纹段端倒角，所以应略大于实测，差 <5%。"""
        got = {component_type(b if a.startswith("3_") else a): v for (a, b), v in RAW if "3_主轴-1" in (a, b)}
        for p, (prefix, _) in SHOES.items():
            theory, sw = T.shoe_overlap_volume(p), got[prefix[:-1]]
            self.assertLess(abs(theory - sw) / sw, 0.05, (p, theory, sw))
        with self.assertRaises(InputError):
            T.shoe_overlap_volume(6)

    def test_report_text(self) -> None:
        md = to_markdown(interference_report(InterferenceRun(Status.OK, FACTS, reported_count=123), T, "SW", causes=V1_CAUSES))
        self.assertIn("COUNT_REAL=58", md)
        self.assertIn("114 对", md)
        self.assertIn("拉杆 9 过长", md)

    def test_whatif_report_states_the_phase_it_was_measured_at(self) -> None:
        run = InterferenceRun(Status.OK, FACTS, reported_count=123)
        point = mesh_overlap(run, 150.0)
        self.assertEqual((point.regions, round(point.volume_mm3, 2)), (2, 39.26))
        rep = whatif_report(run, InterferenceRun(Status.OK, FACTS[:0]), T, V1_CAUSES, 150.0,
                            [PhasePoint(0.0, 199.3, 5), point])
        md = to_markdown(rep)
        self.assertIn("附加转角 150° 时测得", md)
        self.assertIn("修正前 58 处，修正后 0 处", md)
        self.assertIn("| 0 | 199.3 | 5 |", md)
        same = to_markdown(whatif_report(run, run, T, V1_CAUSES, 0.0))
        self.assertIn("20_手轮 × 34_键3x3x8；27_蜗杆 × 30_键4x4x16 |", same, "剩余件对要写明，不能只写缺陷名")
        dead = whatif_report(InterferenceRun(Status.UNAVAILABLE), run, T, V1_CAUSES, 0.0)
        self.assertIs(dead.status, Status.UNAVAILABLE)

    def test_unknown_defect_is_listed_as_unattributed(self) -> None:
        rep = build_report([InterferenceFact(("5_盖板-1", "3_主轴-1"), 9.0)], T.expected_policy())
        self.assertIsNone(group_defects(rep.findings, V1_CAUSES)[0].cause)


class CorrectionTest(unittest.TestCase):
    def test_worm_is_centred_on_the_gear_and_flipped(self) -> None:
        pose = RigidTransform.from_axes((0, 0, -1), EY, (33.5, -30, -17))
        new = corrected_poses({"27_蜗杆-1": pose})["27_蜗杆-1"]
        self.assertLess(norm(sub(new.t, (33.5, -30, 0.5))), 1e-9)
        self.assertLess(norm(sub(new.rotate(EY), (0, -1, 0))), 1e-9)

    def test_phase_turns_the_whole_keyed_shaft(self) -> None:
        """回归：只转蜗杆会让键 30 顶进轮毂。同组各件的相对位姿必须不变。"""
        poses = {n: RigidTransform.translation((33.5, -30.0 + k, 2.0 * k)) for k, n in enumerate(
            ("27_蜗杆-1", "30_键4x4x16-1", "29_小轴-1", "34_键3x3x8-1", "20_手轮-1", "18_手把-1", "19_锁紧螺母-2", "33_垫圈-1"))}
        fixed = {"26_蜗轮-1": RigidTransform(), "7_传动箱-1": RigidTransform(), "31_法兰盘-1": RigidTransform()}
        new = turn_worm_shaft(poses | fixed, 150.0)
        self.assertEqual(set(new), set(poses))
        for n in poses:
            before = poses[n].then(poses["27_蜗杆-1"].inverse())
            after = new[n].then(new["27_蜗杆-1"].inverse())
            self.assertLess(max(after.max_abs_diff(before)), 1e-9, n)
        turn = RigidTransform.rotation(EZ, 150.0, WORM_AXIS)
        self.assertLess(max(new["27_蜗杆-1"].max_abs_diff(poses["27_蜗杆-1"].then(turn))), 1e-12)

    def test_bolt_turns_about_its_own_axis(self) -> None:
        pose = RigidTransform.translation((2.5, 0, 22.5))
        new = corrected_poses({"8_螺栓M6x12-3": pose, "8_螺栓M6x12-1": pose})
        self.assertEqual(list(new), ["8_螺栓M6x12-3"])
        self.assertLess(norm(sub(new["8_螺栓M6x12-3"].t, pose.t)), 1e-12)
        self.assertLess(norm(sub(new["8_螺栓M6x12-3"].rotate(EX), EX)), 1e-12)

    def test_prefixes_do_not_catch_other_parts(self) -> None:
        names = ("5_盖板-1", "6_螺钉M4x10-2", "15_螺钉-1", "16_滑块-1", "26_蜗轮-1", "35_螺钉-1", "36_挡板-1", "3_主轴-1")
        moved = corrected_poses({n: RigidTransform() for n in names})
        self.assertEqual(sorted(moved), sorted(names[:5]))
        self.assertEqual(len(V1_CORRECTIONS), 6)


if __name__ == "__main__":
    unittest.main()
