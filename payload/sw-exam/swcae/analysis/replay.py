"""位姿回放 + 逐帧判碰。只依赖端口（adapters/base.py 的 Protocol），SolidWorks / 纯网格 / mock 均可接入。

判据：以第 0 帧的干涉为基线（v1 装配本来就有螺纹副等重叠），之后各帧只报“新出现的组件对”、
“体积比基线增大超过 growth_mm3 的组件对”和“干涉处数变多的组件对”（例如瓦离开本段、碰到相邻螺纹段时总体积反而减小）。
"""
from __future__ import annotations

from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field

from swcae.adapters.base import CollisionPort, MotionPort
from swcae.analysis.interference import InterferenceFact, item_number, pair_key
from swcae.analysis.kinematics import MotionTimeline, MovingGroup, frame_deltas, rotation_angle_deg
from swcae.core.errors import InputError
from swcae.core.result import PortError, Record, Status


@dataclass(frozen=True)
class NewCollision(Record):
    """相对首帧新出现、体积增大，或分裂出新的干涉处的组件对。"""

    components: tuple[str, ...]
    volume_mm3: float | None
    baseline_mm3: float | None
    regions: int
    baseline_regions: int


@dataclass(frozen=True)
class ReplayFrame(Record):
    index: int
    t_s: float
    axial_mm: float
    placed: int
    pose_error_rot: float | None        # 读回与设定的最大旋转元素差；None = 没有任何件读回成功
    pose_error_mm: float | None
    n_pairs: int | None                 # 有干涉的组件对数；None = 本帧没判碰或判碰失败
    n_regions: int | None               # 干涉处数（SW 的 GetInterferenceCount 口径）；一对组件可有多处
    new: tuple[NewCollision, ...] = ()
    measured_deg: Mapping[str, float] = field(default_factory=dict)   # 运动件 → 由读回位姿反算的转角，(-180, 180]


@dataclass(frozen=True)
class ReplayResult(Record):
    status: Status
    frames: tuple[ReplayFrame, ...]
    errors: tuple[PortError, ...] = ()

    @property
    def new_collision_pairs(self) -> list[tuple[str, ...]]:
        return sorted({n.components for f in self.frames for n in f.new})


@dataclass(frozen=True)
class _Pair:
    volume: float | None
    regions: int


def _by_pair(facts: Sequence[InterferenceFact]) -> dict[tuple[str, ...], _Pair]:
    """按组件对归并：体积相加（任一处未知则整对未知），并记录处数。"""
    out: dict[tuple[str, ...], _Pair] = {}
    for f in facts:
        old = out.get(pair_key(f.components), _Pair(0.0, 0))
        vol = None if old.volume is None or f.volume_mm3 is None else old.volume + f.volume_mm3
        out[pair_key(f.components)] = _Pair(vol, old.regions + 1)
    return out


def _diff(base: dict[tuple[str, ...], _Pair], now: dict[tuple[str, ...], _Pair], growth_mm3: float
          ) -> tuple[NewCollision, ...]:
    out: list[NewCollision] = []
    for k, v in sorted(now.items()):
        b = base.get(k)
        grown = b is not None and b.volume is not None and v.volume is not None and v.volume > b.volume + growth_mm3
        if b is None or grown or v.regions > b.regions:
            out.append(NewCollision(k, v.volume, b.volume if b else None, v.regions, b.regions if b else 0))
    return tuple(out)


def replay(timeline: MotionTimeline, groups: Sequence[MovingGroup], motion: MotionPort,
           collision: CollisionPort | None, growth_mm3: float = 1.0, collide_every: int = 1,
           on_frame: Callable[[ReplayFrame], None] | None = None) -> ReplayResult:
    """逐帧摆位 → 读回核对 → 判碰。collide_every=k 表示每 k 帧判碰一次（首末帧总是判）。

    on_frame 在该帧位姿仍在场时调用（截图、打日志）。结束或中途出错都会恢复初始位姿。
    """
    if collide_every < 1:
        raise InputError("collide_every ≥ 1")
    initial, errors = motion.poses()
    errs = list(errors)
    moving = {name: n for name in initial if (n := item_number(name)) is not None
              and any(n in g.members for g in groups)}
    if not moving:
        errs.append(PortError("replay", "NoMovingComponent", "装配里没有找到任何运动件号"))
        return ReplayResult(Status.UNAVAILABLE, (), tuple(errs))
    probes = {g.body: (name, g.axis) for g in groups for name, n in sorted(moving.items(), reverse=True) if n in g.members}
    base: dict[tuple[str, ...], _Pair] | None = None
    out: list[ReplayFrame] = []
    last = len(timeline.frames) - 1
    try:
        for fr in timeline.frames:
            deltas = frame_deltas(groups, fr)
            target = {name: initial[name].then(deltas[n]) for name, n in moving.items()}
            errs += motion.place(target)
            now, read_errs = motion.poses()
            errs += read_errs
            diffs = [target[k].max_abs_diff(now[k]) for k in target if k in now]
            n_pairs: int | None = None
            n_regions: int | None = None
            new: tuple[NewCollision, ...] = ()
            if collision is not None and (fr.index % collide_every == 0 or fr.index == last):
                run = collision.collisions()
                errs += run.errors
                if run.status is not Status.UNAVAILABLE:
                    pairs = _by_pair(run.facts)
                    n_pairs, n_regions = len(pairs), len(run.facts)
                    if base is None and fr.index == 0:
                        base = pairs
                    if base is not None:
                        new = _diff(base, pairs, growth_mm3)
            measured = {body: rotation_angle_deg(initial[name], now[name], axis)
                        for body, (name, axis) in probes.items() if name in now}
            out.append(ReplayFrame(fr.index, fr.t_s, fr.axial_mm, len(diffs),
                                   max((d[0] for d in diffs), default=None),
                                   max((d[1] for d in diffs), default=None), n_pairs, n_regions, new, measured))
            if on_frame is not None:
                on_frame(out[-1])
    finally:
        errs += motion.place({k: initial[k] for k in moving})
    return ReplayResult(_status(out, errs, len(moving), collision is not None), tuple(out), tuple(errs))


def _status(frames: Sequence[ReplayFrame], errs: Sequence[PortError], n_moving: int, want_collision: bool) -> Status:
    if not any(f.placed for f in frames):
        return Status.UNAVAILABLE
    complete = all(f.placed == n_moving for f in frames) and not errs
    judged = not want_collision or any(f.n_pairs is not None for f in frames)
    return Status.OK if complete and judged else Status.PARTIAL

