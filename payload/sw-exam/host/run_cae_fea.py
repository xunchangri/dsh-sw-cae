"""run_cae_fea.py —— 主轴 3 弯扭、小轴 29/蜗杆 27 扭转的一维有限元 + 解析对照；可选用 SW 核对几何、探测 Simulation。

用法：D:\\python.exe host\\run_cae_fea.py [--no-sw]
产物：cae_out/fea_report.json/.md。数值结果不依赖 SOLIDWORKS：SW 不可用时照样写出，退出码 2。
"""
from __future__ import annotations

import argparse
import shutil
import sys

import cae_host as h
from swcae.adapters.base import Capability
from swcae.adapters.solidworks import SolidWorksSession, SolidWorksUnavailable
from swcae.cases.runs import fea_report
from swcae.cases.threading_table import ThreadingTable
from swcae.core.result import PortError, Status
from swcae.report import Section, Table


def check_geometry(table: ThreadingTable) -> tuple[Section, Capability, tuple[PortError, ...]]:
    """读 v1 主轴零件的长度/最大直径，与有限元模型参数对照。"""
    h.TMP.mkdir(parents=True, exist_ok=True)
    part = h.TMP / "cae_3_主轴.SLDPRT"
    shutil.copy2(h.SAVED / "parts" / "3_主轴.SLDPRT", part)
    try:
        s = SolidWorksSession()
        facts = s.part_facts(str(part))
        sim = s.simulation()
    finally:
        part.unlink(missing_ok=True)
    spec = table.spindle_shaft()
    rows: list[tuple[str | float | None, ...]] = []
    if facts.box_lo is not None and facts.box_hi is not None:
        rows = [("轴长 (mm)", facts.box_hi[0] - facts.box_lo[0], spec.x1 - spec.x0),
                ("最大外径 (mm)", facts.box_hi[1] - facts.box_lo[1], table.spindle.thread_major)]
    rows.append(("体积 (mm³)；模型取花键底径、螺纹小径、无倒角，应偏小", facts.volume_mm3, spec.volume()))
    for r in rows:
        h.emit("FEA", f"geometry {r[0]}", Status.OK, f"CAD={r[1]} model={r[2]}")
    return Section("几何核对（v1 主轴零件）", (), Table(("量", "CAD", "模型参数"), tuple(rows))), sim, facts.errors


def main() -> int:
    ap = argparse.ArgumentParser()
    ap.add_argument("--no-sw", action="store_true")
    table = ThreadingTable()
    if ap.parse_args().no_sw:
        return h.save("FEA", fea_report(table), "fea_report")
    try:
        section, sim, errors = check_geometry(table)
        extra: tuple[Section, ...] = (section,)
    except SolidWorksUnavailable as e:
        extra, errors = (), e.errors
        sim = Capability("FEA", "SOLIDWORKS Simulation", Status.UNAVAILABLE, str(e))
    h.emit("FEA", "simulation", sim.status, sim.detail)
    h.emit_errors("FEA", errors)
    code = h.save("FEA", fea_report(table, sim, extra), "fea_report")
    return code if sim.status is Status.OK and not errors else h.EXIT_PARTIAL


if __name__ == "__main__":
    sys.exit(h.run("fea", 300, main, "fea_report.json"))
