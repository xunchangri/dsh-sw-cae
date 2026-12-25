"""run_cae_strength.py —— 解析强度校核报告（纯计算，不连 SOLIDWORKS）。

用法：D:\\python.exe host\\run_cae_strength.py        产物：cae_out/strength_report.json/.md
"""
from __future__ import annotations

import sys

import cae_host as h
from swcae.cases.runs import strength_report
from swcae.cases.threading_table import ThreadingTable


def main() -> int:
    report = strength_report(ThreadingTable())
    h.emit("STRENGTH", "counts", report.status, report.data["counts"])
    return h.save("STRENGTH", report, "strength_report")


if __name__ == "__main__":
    sys.exit(h.run("strength", 120, main, "strength_report.json"))
