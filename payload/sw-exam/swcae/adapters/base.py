"""抽象端口。analysis / cli / host 只依赖这里；实现方保证不把 COM 对象漏出去，失败以 PortError 返回而不是抛异常。"""
from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from typing import Protocol

from swcae.analysis.interference import InterferenceFact
from swcae.core.result import PortError, Record, Status
from swcae.core.vec import RigidTransform, Vec3


@dataclass(frozen=True)
class InterferenceRun(Record):
    """一次检测的原始输出。reported_count 是来源自报的数量，用来发现“数量对不上”。"""

    status: Status
    facts: tuple[InterferenceFact, ...] = ()
    errors: tuple[PortError, ...] = ()
    reported_count: int | None = None


@dataclass(frozen=True)
class Capability(Record):
    """一项外部能力的探测结果。"""

    area: str
    item: str
    status: Status
    detail: str = ""


@dataclass(frozen=True)
class PartFacts(Record):
    name: str
    volume_mm3: float | None
    box_lo: Vec3 | None
    box_hi: Vec3 | None
    errors: tuple[PortError, ...] = ()


class InterferencePort(Protocol):
    def interferences(self) -> InterferenceRun:
        """当前位姿下的静态干涉。"""
        ...


class CollisionPort(Protocol):
    def collisions(self) -> InterferenceRun:
        """运动回放某一帧的判碰；可以比 interferences() 粗，但事实格式相同。"""
        ...


class MotionPort(Protocol):
    def poses(self) -> tuple[dict[str, RigidTransform], tuple[PortError, ...]]:
        """组件名 → 当前位姿（mm）。"""
        ...

    def place(self, poses: Mapping[str, RigidTransform]) -> tuple[PortError, ...]:
        """设置若干组件的绝对位姿，返回失败明细。"""
        ...


class SimulationPort(Protocol):
    def simulation(self) -> Capability:
        """外部 FEA（SOLIDWORKS Simulation）是否可用；纯数值结果不依赖它。"""
        ...


class FactSource(Protocol):
    def part_facts(self, path: str) -> PartFacts:
        """零件体积与包围盒，用于核对参数表。"""
        ...
