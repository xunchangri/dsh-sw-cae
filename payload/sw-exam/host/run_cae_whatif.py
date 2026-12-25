"""run_cae_whatif.py —— 验证“只改位姿”的修正：在 v1 副本上移动组件、重测干涉，再整组转动蜗杆轴系扫描相位。不保存任何文件。

用法：D:\\python.exe host\\run_cae_whatif.py [--phase 150]
  不带 --phase：扫描 16 个相位，再在最优相位测一次“修正后”（约 9 分钟，看门狗 20 分钟）
  带 --phase：跳过扫描，直接在该相位测（约 2 分钟）
产物：扫描写 cae_out/whatif_report.json/.md；--phase 写 whatif_phase_report.json/.md，不覆盖扫描结果
"""
from __future__ import annotations

import argparse
import sys

import cae_host as h
from swcae.adapters.solidworks import SolidWorksSession
from swcae.cases.runs import PhasePoint, interference_report, mesh_overlap, whatif_report
from swcae.cases.threading_table import ThreadingTable
from swcae.cases.v1_model import V1_CAUSES, corrected_poses, turn_worm_shaft
from swcae.core.result import PortError, Status
from swcae.core.vec import RigidTransform


def scan(s: SolidWorksSession, poses: dict[str, RigidTransform], errors: list[PortError]) -> list[PhasePoint]:
    """蜗杆轴系转一圈 = 一个齿距，30° 步长粗扫，再在最小值两侧细化。"""
    out: list[PhasePoint] = []

    def measure(deg: float) -> None:
        errors.extend(s.place(turn_worm_shaft(poses, deg)))
        run = s.interferences()
        if run.status is Status.UNAVAILABLE:
            errors.extend(run.errors)
            return
        out.append(mesh_overlap(run, deg % 360.0))
        h.emit("WHATIF", f"phase {out[-1].deg:g}", run.status, f"mesh_mm3={out[-1].volume_mm3:.3f} regions={out[-1].regions}")

    for k in range(12):
        measure(30.0 * k)
    for step in (15.0, 7.5):
        if out:
            best = min(out, key=lambda p: p.volume_mm3).deg
            measure(best - step)
            measure(best + step)
    return out


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--phase", type=float, help="蜗杆轴系附加转角 °；给出则不扫描")
    ap.add_argument("--asm", type=h.Path, default=h.DEFAULT_ASM)
    a = ap.parse_args()
    table, errors = ThreadingTable(), list[PortError]()
    phases: list[PhasePoint] = []
    phase = a.phase or 0.0
    with h.opened_assembly(a.asm) as s:
        before = s.interferences()
        poses, e = s.poses()
        errors += e
        target = corrected_poses(poses)
        errors += s.place(target)
        h.emit("WHATIF", "place", Status.PARTIAL if errors else Status.OK, f"moved={len(target)}")
        corrected = poses | target
        if a.phase is None:
            phases = scan(s, corrected, errors)
            phase = min(phases, key=lambda p: p.volume_mm3).deg if phases else 0.0
        errors += s.place(turn_worm_shaft(corrected, phase))
        after = s.interferences()
    errors += [*before.errors, *after.errors]
    for tag, run in (("before", before), ("after", after)):
        rep = interference_report(run, table, tag, causes=V1_CAUSES)
        h.emit("WHATIF", tag, run.status, rep.data["counts"])
    mesh = mesh_overlap(after, phase)
    h.emit("WHATIF", "mesh_after", after.status, f"phase={phase:g} mesh_mm3={mesh.volume_mm3:.3f} regions={mesh.regions}")
    report = whatif_report(before, after, table, V1_CAUSES, phase, phases, tuple(errors))
    return h.save("WHATIF", report, "whatif_report" if a.phase is None else "whatif_phase_report")


if __name__ == "__main__":
    sys.exit(h.run("whatif", 1200, main))
