"""内存假实现：可注入失败、漂移、按帧变化的干涉，供测试驱动上层逻辑。"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence

from swcae.adapters.base import Capability, InterferenceRun, PartFacts
from swcae.analysis.interference import InterferenceFact
from swcae.core.result import PortError, Status
from swcae.core.vec import RigidTransform

FactFn = Callable[[Mapping[str, RigidTransform]], Sequence[InterferenceFact]]


class MockCad:
    """同时实现五个端口。stuck 里的组件拒绝移动（模拟固定件静默不动）；fail 里的接口报错。"""

    def __init__(self, poses: Mapping[str, RigidTransform], facts: FactFn = lambda _: (),
                 stuck: Sequence[str] = (), fail: Sequence[str] = ()) -> None:
        self._poses = dict(poses)
        self._facts = facts
        self._stuck, self._fail = frozenset(stuck), frozenset(fail)
        self.history: list[dict[str, RigidTransform]] = []

    def _error(self, step: str) -> PortError:
        return PortError(step, "com_error", "mock failure", -2147352573)

    def interferences(self) -> InterferenceRun:
        if "interferences" in self._fail:
            return InterferenceRun(Status.UNAVAILABLE, errors=(self._error("interferences"),))
        facts = tuple(self._facts(self._poses))
        return InterferenceRun(Status.OK, facts, reported_count=len(facts))

    def collisions(self) -> InterferenceRun:
        if "collisions" in self._fail:
            return InterferenceRun(Status.UNAVAILABLE, errors=(self._error("collisions"),))
        return self.interferences()

    def poses(self) -> tuple[dict[str, RigidTransform], tuple[PortError, ...]]:
        if "poses" in self._fail:
            return {}, (self._error("poses"),)
        return dict(self._poses), ()

    def place(self, poses: Mapping[str, RigidTransform]) -> tuple[PortError, ...]:
        if "place" in self._fail:
            return (self._error("place"),)
        self._poses.update({k: v for k, v in poses.items() if k not in self._stuck})
        self.history.append(dict(self._poses))
        return ()

    def simulation(self) -> Capability:
        return Capability("FEA", "mock", Status.UNAVAILABLE, "mock")

    def part_facts(self, path: str) -> PartFacts:
        return PartFacts(path, None, None, None, (self._error("part_facts"),))
