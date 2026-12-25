"""run_cae_interference.py —— v1 装配的 SOLIDWORKS 静态干涉检测 + 件号分类。

用法：D:\\python.exe host\\run_cae_interference.py [装配路径]
产物：cae_out/interference_report.json/.md。COUNT_REAL 为真实干涉处数；status=unavailable 时计数无意义。
"""
from __future__ import annotations

import sys
from pathlib import Path

import cae_host as h
from swcae.analysis.interference import build_report
from swcae.cases.runs import interference_report
from swcae.cases.threading_table import ThreadingTable
from swcae.cases.v1_model import V1_CAUSES
from swcae.core.result import FindingKind, Status


def main() -> int:
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else h.DEFAULT_ASM
    table = ThreadingTable()
    with h.opened_assembly(source) as s:
        run = s.interferences()
        revision = s.revision
    found = build_report(run.facts, table.expected_policy())
    for f in found.findings:
        vol = "?" if f.volume_mm3 is None else f"{f.volume_mm3:.3f}"
        h.emit("INTERFERENCE", " x ".join(f.components), f.kind.value, f"volume_mm3={vol} {f.reason}")
    if run.status is not Status.UNAVAILABLE:
        h.emit("INTERFERENCE", "COUNT_REAL", run.status, len(found.of(FindingKind.REAL)))
        h.emit("INTERFERENCE", "COUNT_ALL", run.status,
               f"{dict(found.counts)} regions={run.reported_count} pairs={found.n_pairs}")
    report = interference_report(run, table, f"SOLIDWORKS {revision}，{source.name} 的只读副本", causes=V1_CAUSES)
    return h.save("INTERFERENCE", report, "interference_report")


if __name__ == "__main__":
    sys.exit(h.run("interference", 900, main, "interference_report.json"))
