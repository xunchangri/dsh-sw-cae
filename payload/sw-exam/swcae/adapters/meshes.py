"""用纯网格引擎实现 InterferencePort / CollisionPort / MotionPort：没有 CAD 也能做整条回放。"""
from __future__ import annotations

from collections.abc import Mapping, Sequence

from swcae.adapters.base import InterferenceRun
from swcae.analysis.interference import ComponentGeometry, InterferenceOptions, mesh_facts
from swcae.core.result import PortError, Status
from swcae.core.vec import RigidTransform


class MeshAssembly:
    def __init__(self, components: Sequence[ComponentGeometry], options: InterferenceOptions | None = None) -> None:
        self._items = {c.name: c for c in components}
        self._options = options or InterferenceOptions()

    def interferences(self) -> InterferenceRun:
        facts = tuple(mesh_facts(list(self._items.values()), self._options))
        return InterferenceRun(Status.OK, facts, reported_count=len(facts))

    def collisions(self) -> InterferenceRun:
        """只保留有实质穿透的对：贴合不算碰撞。"""
        opt = self._options
        facts = tuple(f for f in self.interferences().facts
                      if (f.volume_mm3 or 0) > opt.contact_volume_mm3 and (f.depth_mm or 0) > opt.contact_depth_mm)
        return InterferenceRun(Status.OK, facts, reported_count=len(facts))

    def poses(self) -> tuple[dict[str, RigidTransform], tuple[PortError, ...]]:
        return {k: c.pose for k, c in self._items.items()}, ()

    def place(self, poses: Mapping[str, RigidTransform]) -> tuple[PortError, ...]:
        errs: list[PortError] = []
        for name, pose in poses.items():
            if name in self._items:
                self._items[name] = ComponentGeometry(name, self._items[name].mesh, pose)
            else:
                errs.append(PortError("place", "KeyError", f"没有组件 {name}"))
        return tuple(errs)
