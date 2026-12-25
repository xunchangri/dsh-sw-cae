"""run_cae_motion.py —— v1 装配位姿回放：手轮转 --turns 圈，逐帧设 Transform2、读回、判碰。

用法：D:\\python.exe host\\run_cae_motion.py [--pitch 2] [--turns 1] [--frames 8] [--collide-every 4] [--asm 路径]
产物：cae_out/motion_report.json/.md，cae_out/motion_*.bmp（首/中/末帧）。
说明：运动由 swcae 的运动学算出，SOLIDWORKS 只负责摆位和判碰；不是 Motion Study 动力学仿真。
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import cae_host as h
from swcae.analysis.replay import ReplayFrame, replay
from swcae.cases.runs import angle_errors, replay_report, replay_timeline
from swcae.cases.threading_table import SPINDLE, ThreadingTable
from swcae.core.result import Status


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--pitch", type=float, default=2.0)
    ap.add_argument("--turns", type=float, default=1.0)
    ap.add_argument("--frames", type=int, default=8)
    ap.add_argument("--collide-every", type=int, default=4)
    ap.add_argument("--asm", type=Path, default=h.DEFAULT_ASM)
    a = ap.parse_args()
    table = ThreadingTable()
    timeline = replay_timeline(table, a.pitch, a.turns, a.frames)
    shots = {0, a.frames // 2, a.frames}
    with h.opened_assembly(a.asm) as s:
        def on_frame(f: ReplayFrame) -> None:
            h.emit("MOTION", f"frame{f.index}", Status.OK if f.placed else Status.UNAVAILABLE,
                   f"axial={f.axial_mm:.4f}mm spindle={f.measured_deg.get(SPINDLE)} pose_err_mm={f.pose_error_mm} "
                   f"pairs={f.n_pairs} regions={f.n_regions} new={len(f.new)}")
            if f.index in shots:
                h.emit_errors("MOTION", s.screenshot(str(h.OUT / f"motion_{f.index:03d}.bmp")))
        result = replay(timeline, table.moving_groups(), s, s, collide_every=a.collide_every, on_frame=on_frame)
        caps = (s.motion_study(), s.collision_manager())
    for body, err in angle_errors(result, timeline).items():
        h.emit("MOTION", f"angle_error {body}", Status.OK if err < 1e-3 else Status.PARTIAL, f"{err:.3e} deg")
    for pair in result.new_collision_pairs:
        h.emit("MOTION", " x ".join(pair), "new_collision")
    judged = sum(f.n_pairs is not None for f in result.frames)
    h.emit("MOTION", "COUNT_NEW", result.status, f"{len(result.new_collision_pairs)} (判碰 {judged} 帧)")
    return h.save("MOTION", replay_report(result, timeline, a.pitch, caps), "motion_report")


if __name__ == "__main__":
    sys.exit(h.run("motion", 1500, main, "motion_report.json"))
