"""与渲染方式无关的报告结构：标题 + 若干小节（段落 / 表格） + 机器可读 data。"""
from __future__ import annotations

from dataclasses import dataclass, field

from swcae.core.errors import InputError
from swcae.core.result import Json, PortError, Status

Cell = str | float | int | None


@dataclass(frozen=True)
class Table:
    columns: tuple[str, ...]
    rows: tuple[tuple[Cell, ...], ...]

    def __post_init__(self) -> None:
        for r in self.rows:
            if len(r) != len(self.columns):
                raise InputError(f"表格行宽 {len(r)} ≠ 列数 {len(self.columns)}：{r}")


@dataclass(frozen=True)
class Section:
    heading: str
    lines: tuple[str, ...] = ()
    table: Table | None = None


@dataclass(frozen=True)
class Report:
    title: str
    status: Status
    sections: tuple[Section, ...]
    data: dict[str, Json] = field(default_factory=dict)
    errors: tuple[PortError, ...] = ()
