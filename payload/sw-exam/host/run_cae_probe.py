"""run_cae_probe.py —— 一次探明四块 CAE 的 SOLIDWORKS 接口可用性。只读，≤3 分钟（看门狗 180 s）。

用法：D:\\python.exe host\\run_cae_probe.py [装配路径]
产物：cae_out/probe_latest.json（每步后即时落盘，中途挂死也留有已完成部分）、cae_out/host_logs/probe_*.log
"""
from __future__ import annotations

import sys
import time
from collections.abc import Callable
from pathlib import Path

import cae_host as h
from swcae.adapters.base import Capability
from swcae.adapters.solidworks import SolidWorksSession, port_error
from swcae.cases.runs import interference_report
from swcae.cases.threading_table import ThreadingTable
from swcae.core.result import PortError, Status, jsonable
from swcae.core.vec import EX, RigidTransform

INTERFACES = ("IInterferenceDetectionMgr", "IInterference", "ICollisionDetectionManager", "ICollisionDetectionGroup",
              "ICollision", "ISimulationMotorFeatureData")


class Probe:
    def __init__(self) -> None:
        self.data: dict[str, object] = {"status": Status.PARTIAL, "steps": {}}
        self.steps: dict[str, object] = {}
        self.bad = 0

    def step(self, area: str, name: str, fn: Callable[[], tuple[Status, str, object]]) -> None:
        t0 = time.time()
        try:
            status, detail, raw = fn()
        except Exception as e:
            err = port_error(name, e)
            status, detail, raw = Status.UNAVAILABLE, f"{err.type}: {err.message} hresult={err.hresult}", err
        self.bad += status is not Status.OK
        h.emit(area, name, status, f"{detail} ({time.time() - t0:.1f}s)")
        self.steps[f"{area}.{name}"] = {"status": status, "detail": detail, "seconds": round(time.time() - t0, 2),
                                        "raw": jsonable(raw)}
        self.data["steps"] = self.steps
        h.write_json("probe_latest.json", self.data)


def _capability(c: Capability) -> tuple[Status, str, object]:
    return c.status, f"{c.item}: {c.detail}", c


def _status(errors: tuple[PortError, ...]) -> Status:
    return Status.PARTIAL if errors else Status.OK


def _pose_round_trip(s: SolidWorksSession) -> tuple[Status, str, object]:
    """把主轴绕 X 转 10° 再转回，确认 Transform2 真的生效。"""
    poses, errors = s.poses()
    name = next((n for n in poses if n.startswith("3_")), None)
    if name is None:
        return Status.UNAVAILABLE, f"没有主轴组件；读到 {len(poses)} 个位姿", errors
    target = poses[name].then(RigidTransform.rotation(EX, 10.0))
    errors += s.place({name: target})
    dr, dt = s.poses()[0][name].max_abs_diff(target)
    errors += s.place({name: poses[name]})
    return _status(errors), f"{name} 读回差 rot={dr:.2e} t={dt:.2e}mm", errors


def main() -> int:
    source = Path(sys.argv[1]) if len(sys.argv) > 1 else h.DEFAULT_ASM
    p = Probe()
    with h.opened_assembly(source) as s:
        p.data["revision"] = s.revision
        sig = s.signatures(INTERFACES)
        p.step("SW", "signatures", lambda: (Status.OK, f"{sum(map(len, sig.values()))} methods", sig))

        def poses() -> tuple[Status, str, object]:
            got, errors = s.poses()
            return _status(errors) if got else Status.UNAVAILABLE, f"poses={len(got)} errors={len(errors)}", errors
        p.step("MOTION", "poses", poses)
        p.step("MOTION", "place", lambda: _pose_round_trip(s))
        p.step("MOTION", "motion_study", lambda: _capability(s.motion_study()))
        p.step("MOTION", "collision_manager", lambda: _capability(s.collision_manager()))
        p.step("FEA", "simulation", lambda: _capability(s.simulation()))

        def interference() -> tuple[Status, str, object]:
            r = s.interferences()
            rep = interference_report(r, ThreadingTable(), "SOLIDWORKS")
            return r.status, f"reported={r.reported_count} read={len(r.facts)} counts={rep.data['counts']}", r
        p.step("INTERFERENCE", "detect", interference)          # 最慢，放最后
    p.data["status"] = Status.OK if p.bad == 0 else Status.PARTIAL
    h.write_json("probe_latest.json", p.data)
    h.write_json(f"probe_{time.strftime('%Y%m%d_%H%M%S')}.json", p.data)
    return h.EXIT_OK if p.bad == 0 else h.EXIT_PARTIAL


if __name__ == "__main__":
    sys.exit(h.run("probe", 180, main, "probe_latest.json"))
