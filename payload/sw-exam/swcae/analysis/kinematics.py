"""传动链运动学（只有几何约束：无力、无惯量、无间隙、无弹性）。

默认链（试卷 p1「工作原理」）：手轮20 ─键34→ 小轴29 ─键30→ 蜗杆27 ─啮合→ 蜗轮26 ─花键→ 主轴3 ─螺旋副(螺纹瓦12)→ 轴向进给。
角度 deg，正向按各自轴的右手定则；位移 mm，沿主轴正轴向。
"""
from __future__ import annotations

import itertools
import math
from collections.abc import Sequence
from dataclasses import dataclass
from enum import Enum
from typing import Protocol

from swcae.core.errors import InputError
from swcae.core.result import Frame, Record
from swcae.core.units import finite, non_negative, positive
from swcae.core.vec import RigidTransform, Vec3, add, cross, dot, scale, unit


class Hand(Enum):
    RIGHT = 1
    LEFT = -1


# ---------------- 传动级 ----------------

class Stage(Protocol):
    """一级传动：driven 角 = ratio × driver 角（ratio 带符号）。"""

    @property
    def driver(self) -> str: ...
    @property
    def driven(self) -> str: ...
    @property
    def ratio(self) -> float: ...


@dataclass(frozen=True)
class Coupling:
    """同轴刚性连接（键、花键、过盈）：同角。"""

    driver: str
    driven: str
    via: str = ""
    ratio: float = 1.0


def worm_gear_sign(worm_axis: Vec3, gear_axis: Vec3, gear_to_worm: Vec3, hand: Hand) -> int:
    """蜗轮相对蜗杆的转向符号（自行推导）。

    右旋蜗杆绕 w 正转、轴向固定时，啮合处的蜗轮齿相当于螺母，沿 -w 移动。蜗轮绕 g 以 ω 转动时，啮合点
    （从蜗轮中心指向蜗杆轴，方向 r）速度为 ω·g×r。两者同向 → 正号；左旋取反。
    """
    s = -dot(cross(unit(gear_axis), unit(gear_to_worm)), unit(worm_axis)) * hand.value
    if abs(s) < 1e-6:
        raise InputError("蜗杆轴与蜗轮轴/中心连线不构成交错传动")
    return 1 if s > 0 else -1


@dataclass(frozen=True)
class WormStage:
    """蜗杆副：|ratio| = z1/z2。sign 用 worm_gear_sign() 推出，或由调用方直接指定。"""

    driver: str
    driven: str
    z1: int
    z2: int
    sign: int = 1

    def __post_init__(self) -> None:
        if self.z1 < 1 or self.z2 < 1:
            raise InputError(f"齿数/头数必须 ≥ 1：z1={self.z1} z2={self.z2}")
        if self.sign not in (1, -1):
            raise InputError("sign 只能是 ±1")

    @property
    def ratio(self) -> float:
        return self.sign * self.z1 / self.z2


@dataclass(frozen=True)
class ScrewStage:
    """转子在固定螺母里旋进：s = ±P·θ/360°（单线，导程 = 螺距；右旋绕 +轴 正转 → 沿 +轴 前进）。"""

    rotor: str
    pitch_mm: float
    hand: Hand = Hand.RIGHT

    def __post_init__(self) -> None:
        positive(self.pitch_mm, "pitch")

    def travel(self, angle_deg: float) -> float:
        return self.hand.value * self.pitch_mm * finite(angle_deg, "angle") / 360.0


@dataclass(frozen=True)
class DriveTrain:
    """从 input_body 出发的串/树状传动链；screw=None 表示没有选中螺纹瓦（只转不进给）。"""

    input_body: str
    stages: tuple[Stage, ...]
    screw: ScrewStage | None = None

    def __post_init__(self) -> None:
        known = {self.input_body}
        for s in self.stages:
            if s.driver not in known:
                raise InputError(f"传动级 {s.driver}→{s.driven} 的主动件尚未定义")
            if s.driven in known:
                raise InputError(f"{s.driven} 被重复驱动")
            known.add(s.driven)
        if self.screw is not None and self.screw.rotor not in known:
            raise InputError(f"螺旋副转子 {self.screw.rotor} 不在链上")

    def ratios(self) -> dict[str, float]:
        r = {self.input_body: 1.0}
        for s in self.stages:
            r[s.driven] = r[s.driver] * s.ratio
        return r

    def angles(self, theta_in_deg: float) -> dict[str, float]:
        finite(theta_in_deg, "theta_in")
        return {k: v * theta_in_deg for k, v in self.ratios().items()}

    def axial(self, theta_in_deg: float) -> float:
        return 0.0 if self.screw is None else self.screw.travel(self.angles(theta_in_deg)[self.screw.rotor])

    def input_for(self, body: str, angle_deg: float) -> float:
        """反算：让 body 转 angle_deg 需要输入件转多少。"""
        try:
            return angle_deg / self.ratios()[body]
        except KeyError:
            raise InputError(f"{body} 不在传动链上") from None


# ---------------- 输入规律 ----------------

class MotionProfile(Protocol):
    def angle(self, t_s: float) -> float:
        """t 时刻输入件转角 deg。"""
        ...


@dataclass(frozen=True)
class ConstantSpeed:
    speed_deg_s: float
    start_deg: float = 0.0

    def angle(self, t_s: float) -> float:
        return self.start_deg + self.speed_deg_s * t_s


@dataclass(frozen=True)
class ConstantAcceleration:
    """θ = θ0 + ω0·t + a·t²/2。"""

    accel_deg_s2: float
    speed0_deg_s: float = 0.0
    start_deg: float = 0.0

    def angle(self, t_s: float) -> float:
        return self.start_deg + self.speed0_deg_s * t_s + 0.5 * self.accel_deg_s2 * t_s * t_s


@dataclass(frozen=True)
class SampledProfile:
    """任意采样序列 ((t, θ), …)，线性插值；超出范围抛错而不是外推。"""

    samples: tuple[tuple[float, float], ...]

    def __post_init__(self) -> None:
        if len(self.samples) < 2:
            raise InputError("采样序列至少 2 点")
        if any(b[0] <= a[0] for a, b in zip(self.samples, self.samples[1:], strict=False)):
            raise InputError("采样时间必须严格递增")

    def angle(self, t_s: float) -> float:
        s = self.samples
        if not s[0][0] - 1e-9 <= t_s <= s[-1][0] + 1e-9:
            raise InputError(f"t={t_s} 超出采样范围 [{s[0][0]}, {s[-1][0]}]")
        for (t0, a0), (t1, a1) in itertools.pairwise(s):
            if t_s <= t1:
                return a0 + (a1 - a0) * (t_s - t0) / (t1 - t0)
        return s[-1][1]


@dataclass(frozen=True)
class MotionTimeline(Record):
    dt_s: float
    frames: tuple[Frame, ...]


def build_timeline(train: DriveTrain, profile: MotionProfile, duration_s: float, dt_s: float) -> MotionTimeline:
    """t = 0, Δt, 2Δt … duration；时长不是 Δt 整数倍时抛错（避免悄悄丢掉末段）。"""
    positive(duration_s, "duration")
    n = round(duration_s / positive(dt_s, "dt"))
    if n < 1 or abs(n * dt_s - duration_s) > 1e-9 * max(1.0, duration_s):
        raise InputError(f"时长 {duration_s}s 不是步长 {dt_s}s 的整数倍")
    frames: list[Frame] = []
    for i in range(n + 1):
        t = duration_s * i / n
        th = profile.angle(t)
        frames.append(Frame(i, t, train.angles(th), train.axial(th)))
    return MotionTimeline(dt_s, tuple(frames))


# ---------------- 位姿 ----------------

@dataclass(frozen=True)
class MovingGroup:
    """随 body 一起动的一组组件。members 为件号；translates=True 的组同时随螺旋副轴向移动。"""

    body: str
    members: tuple[int, ...]
    axis: Vec3
    origin: Vec3
    translates: bool = False

    def delta(self, frame: Frame) -> RigidTransform:
        """相对初始位姿的世界系增量变换：新位姿 = 初始位姿.then(delta)。"""
        rot = RigidTransform.rotation(self.axis, frame.angles_deg[self.body], self.origin)
        if not self.translates:
            return rot
        return rot.then(RigidTransform.translation(scale(unit(self.axis), frame.axial_mm)))


def frame_deltas(groups: Sequence[MovingGroup], frame: Frame) -> dict[int, RigidTransform]:
    """件号 → 世界系增量变换。"""
    out: dict[int, RigidTransform] = {}
    for g in groups:
        d = g.delta(frame)
        for m in g.members:
            if m in out:
                raise InputError(f"件 {m} 同时属于两个运动组")
            out[m] = d
    return out


# ---------------- 螺距档位 ----------------

@dataclass(frozen=True)
class PitchRow(Record):
    pitch_mm: float
    spindle_deg_per_input_rev: float
    axial_mm_per_input_rev: float
    input_rev_per_spindle_rev: float
    axial_mm_per_spindle_rev: float


def pitch_table(train: DriveTrain, pitches_mm: Sequence[float]) -> list[PitchRow]:
    """每档螺距下「输入 1 圈」与「主轴 1 圈」的对应关系（取绝对值，方向看时间线）。"""
    if train.screw is None:
        raise InputError("传动链没有螺旋副")
    k = abs(train.ratios()[train.screw.rotor])
    return [PitchRow(positive(p, "pitch"), 360.0 * k, p * k, 1.0 / k, p) for p in pitches_mm]


@dataclass(frozen=True)
class ThreadLayout:
    """多档螺纹段沿轴等距排列、每档一块螺纹瓦，初始时瓦与段中心对齐。"""

    segment_mm: float
    segment_spacing_mm: float
    nut_mm: float

    def __post_init__(self) -> None:
        positive(self.nut_mm, "nut")
        if not self.nut_mm <= self.segment_mm < self.segment_spacing_mm:
            raise InputError("要求 瓦厚 ≤ 段长 < 段间距")

    @property
    def full_engagement_mm(self) -> float:
        """从对中位置单侧能走多远仍保持瓦全宽啮合。"""
        return (self.segment_mm - self.nut_mm) / 2

    @property
    def clear_of_neighbour_mm(self) -> float:
        """从对中位置单侧能走多远而选中的瓦不碰到相邻（不同螺距）螺纹段。"""
        return self.segment_spacing_mm - self.segment_mm / 2 - self.nut_mm / 2


@dataclass(frozen=True)
class StrokeRow(Record):
    pitch_mm: float
    one_side_mm: float
    total_mm: float
    spindle_revs: float
    input_revs: float


def stroke_table(train: DriveTrain, pitches_mm: Sequence[float], one_side_mm: float) -> list[StrokeRow]:
    """给定单侧可用行程，换算双侧总行程对应的主轴圈数和输入圈数。"""
    total = 2 * non_negative(one_side_mm, "stroke")
    return [StrokeRow(r.pitch_mm, one_side_mm, total, total / r.pitch_mm,
                      total / r.pitch_mm * r.input_rev_per_spindle_rev) for r in pitch_table(train, pitches_mm)]


def rotation_angle_deg(initial: RigidTransform, current: RigidTransform, axis: Vec3) -> float:
    """由两个位姿反算绕给定轴的转角（-180, 180]，用于核对 CAD 读回值。"""
    k = unit(axis)
    seed: Vec3 = (0.0, 1.0, 0.0) if abs(k[1]) < 0.9 else (1.0, 0.0, 0.0)
    u = unit(add(seed, scale(k, -dot(seed, k))))
    w = current.rotate(initial.inverse().rotate(u))
    return math.degrees(math.atan2(dot(cross(u, w), k), dot(u, w)))

