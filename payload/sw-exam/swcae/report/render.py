"""Report → JSON / Markdown 字符串。"""
from __future__ import annotations

import json

from swcae.core.result import jsonable
from swcae.report.model import Cell, Report, Table


def fmt(v: Cell) -> str:
    """数值取 4 位有效数字；None 显示为“—”。"""
    if v is None:
        return "—"
    if isinstance(v, float):
        return "0" if v == 0 else f"{v:.4g}" if 1e-3 <= abs(v) < 1e5 else f"{v:.3e}"
    return str(v).replace("|", "\\|").replace("\n", " ")


def _table(t: Table) -> list[str]:
    head = ["| " + " | ".join(fmt(c) for c in t.columns) + " |", "|" + "---|" * len(t.columns)]
    return head + ["| " + " | ".join(fmt(c) for c in r) + " |" for r in t.rows]


def to_markdown(r: Report) -> str:
    out = [f"# {r.title}", "", f"状态：{r.status.value}", ""]
    for s in r.sections:
        out += [f"## {s.heading}", ""]
        for i, line in enumerate(s.lines):
            tight = line.startswith("- ") and i + 1 < len(s.lines) and s.lines[i + 1].startswith("- ")
            out += [line] if tight else [line, ""]
        if s.table is not None:
            out += [*_table(s.table), ""]
    if r.errors:
        rows = tuple((e.step, e.type, e.hresult, e.message) for e in r.errors)
        out += ["## 外部调用错误", "", *_table(Table(("步骤", "类型", "hresult", "原文"), rows)), ""]
    return "\n".join(out)


def to_json(r: Report) -> str:
    body = {"title": r.title, "status": r.status.value, "errors": jsonable(r.errors), **r.data}
    return json.dumps(body, ensure_ascii=False, indent=1, allow_nan=False)
