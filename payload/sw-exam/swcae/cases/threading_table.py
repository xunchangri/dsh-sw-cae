"""螺纹加工台（成图试卷第一题）：参数表 + 由参数派生的传动链、运动组、轴模型、豁免规则。

默认值来源标注：[卷] 试卷图面；[v1] host/parts_b*.py 与 host/run_asm.py 的 v1 建模值（部分件是按简图估的）；
[设] 本包假设。调用方用 dataclasses.replace() 覆盖任意一项。坐标系与 v1 装配一致：X=主轴轴线，Y 向上，主轴左端面 X=0。
"""
from __future__ import annotations

import itertools
import math
from collections.abc import Mapping
from dataclasses import dataclass, field

from swcae.analysis.fea.shaft import ShaftSegment, ShaftSpec
from swcae.analysis.interference import ExpectedPolicy, ExpectedRule, thread_overlap_volume
from swcae.analysis.kinematics import (
    Coupling,
    DriveTrain,
    Hand,
    MovingGroup,
    ScrewStage,
    ThreadLayout,
    WormStage,
    worm_gear_sign,
)
from swcae.analysis.strength import BoltSize, KeySize, SpringSpec, ThreadPair, WormPair
from swcae.core.errors import InputError
from swcae.core.materials import material
from swcae.core.result import FindingKind
from swcae.core.vec import EX, EZ, Vec3, sub

# 螺纹瓦 12-I…12-X：螺距 → (件名前缀, 开口边距 a)  [卷 p6 表]
SHOES: Mapping[float, tuple[str, float]] = {
    1: ("12-I-", 1.17), 1.5: ("12-II-", 1.4), 1.75: ("12-III-", 1.52), 2: ("12-IV-", 1.63), 2.5: ("12-V-", 1.84),
    3: ("12-VI-", 2.09), 3.5: ("12-VII-", 2.3), 4: ("12-VIII-", 2.55), 4.5: ("12-IX-", 2.76), 5: ("12-X-", 2.97)}

HANDWHEEL, SMALL_SHAFT, WORM, GEAR, SPINDLE = "手轮20", "小轴29", "蜗杆27", "蜗轮26", "主轴3"


@dataclass(frozen=True)
class SpindleGeometry:
    """主轴 3 [卷 p4 / v1]：Ø25h6 | 花键底径 Ø26 | 10 段 M36 (15) + 退刀槽 (5) | 凸肩 | Ø32h6；内 Ø12→Ø16→莫氏 2 号锥。"""

    groove_depth: tuple[float, ...] = (1.5, 1.5, 1.5, 2.0, 2.5, 3.0, 3.0, 3.5, 3.5, 5.0)
    thread_major: float = 36.0
    first_thread_x: float = 77.0
    segment: float = 15.0
    spacing: float = 20.0
    taper_ratio: float = 20.02
    taper_big_d: float = 17.78


@dataclass(frozen=True)
class Loads:
    """名义工况 [设]：试卷没有给载荷。"""

    hand_force_n: float = 50.0
    handwheel_d: float = 47.0                                   # [卷 p6] 手轮外径
    input_torque_sweep_nmm: tuple[float, ...] = (1000.0, 2000.0, 5000.0, 10000.0)
    spindle_torque_sweep_nmm: tuple[float, ...] = (5000.0, 10000.0, 20000.0, 50000.0)
    cutting_force_sweep_n: tuple[float, ...] = (100.0, 200.0, 500.0)
    tool_overhang_mm: float = 60.0                              # 切削点到主轴右端面的距离
    thread_axial_n: float = 500.0                               # 螺纹瓦承受的轴向力
    spring_deflection_mm: float = 2.0

    @property
    def hand_torque_nmm(self) -> float:
        """单手切向力：T = F·D/2。"""
        return self.hand_force_n * self.handwheel_d / 2


@dataclass(frozen=True)
class ScrewUse:
    """一种螺钉的规格与假设拧紧力矩。"""

    item: str
    size: BoltSize
    torque_nmm: float


@dataclass(frozen=True)
class ThreadingTable:
    worm: WormPair = field(default_factory=WormPair)            # [卷 p6/p7]
    hand: Hand = Hand.RIGHT                                     # [卷] 未注 LH → 右旋
    pitches: tuple[float, ...] = (1, 1.5, 1.75, 2, 2.5, 3, 3.5, 4, 4.5, 5)      # [卷 p4]
    nut_thickness: float = 10.0                                 # [卷 p6] 螺纹瓦厚 10f7
    worm_axis: Vec3 = EZ                                        # [v1]
    worm_origin: Vec3 = (33.5, -30.0, 0.0)                      # [v1]
    gear_origin: Vec3 = (33.5, 0.0, 0.0)                        # [v1]
    spindle: SpindleGeometry = field(default_factory=SpindleGeometry)
    spindle_material: str = "40Cr"
    spindle_material_conservative: str = "40Cr_d100"            # Ø36 毛坯对应的强度档
    support_left_x: float = 10.0                                # [v1] 法兰盘 10 的 Ø25H7 孔中部
    support_right_x: float = 300.5                              # [v1] 压紧圈 25 (Ø32H7) 中部
    gear_x: float = 41.0                                        # [v1] 蜗轮轮毂与花键重合段中点
    # 小轴 29 [v1，估]：Ø12 段装蜗杆，最小 Ø10；两轴承在蜗杆两侧
    small_shaft_d: float = 12.0
    small_shaft_min_d: float = 10.0
    worm_length: float = 25.0                                   # [卷 p7]
    worm_root_d: float = 18.9                                   # df1 = d1-2.4m
    bearing_left_mm: float = 21.0                               # 蜗杆中点到法兰盘 31 侧轴承
    bearing_right_mm: float = 28.5                              # 蜗杆中点到箱体侧轴承
    key_worm: KeySize = field(default_factory=lambda: KeySize(4, 4, 16))         # 件 30 [卷]
    key_handwheel: KeySize = field(default_factory=lambda: KeySize(3, 3, 8))     # 件 34 [卷]
    spring: SpringSpec = field(default_factory=lambda: SpringSpec(0.5, 3.1, 6, 8.0))   # 件 17 [设]，外包络 Ø3.6×8 [v1]
    spring_allow_factor: float = 0.4                            # [τ] = 0.4σb（II 类载荷，教材常用）
    screws: tuple[ScrewUse, ...] = (                            # 规格 [卷]，等级与拧紧力矩 [设]
        ScrewUse("螺钉4 M6×10", BoltSize(6, "8.8"), 5000.0),
        ScrewUse("螺栓8 M6×12", BoltSize(6, "8.8"), 5000.0),
        ScrewUse("螺钉22 M8×16", BoltSize(8, "8.8"), 12000.0),
        ScrewUse("螺钉6/14/24/32 M4", BoltSize(4, "4.8"), 1000.0),
    )
    chuck_pcd: float = 80.0                                     # [v1] 3×M8 分布圆
    chuck_screws: int = 3
    chuck_screw: BoltSize = field(default_factory=lambda: BoltSize(8, "8.8"))
    loads: Loads = field(default_factory=Loads)

    # ---------------- 运动 ----------------
    def drive_train(self, pitch: float | None = None) -> DriveTrain:
        """手轮 20 → 小轴 29 → 蜗杆 27 → 蜗轮 26 → 主轴 3；给 pitch 时加上对应螺纹瓦的螺旋副。

        依据试卷 p1「工作原理」：转动手轮，通过蜗杆和蜗轮使主轴带动工件转动。蜗轮孔为 8 键槽花键，故蜗轮只转、
        主轴既转又移。
        """
        sign = worm_gear_sign(self.worm_axis, EX, sub(self.worm_origin, self.gear_origin), self.hand)
        return DriveTrain(HANDWHEEL, (
            Coupling(HANDWHEEL, SMALL_SHAFT, "键34"),
            Coupling(SMALL_SHAFT, WORM, "键30"),
            WormStage(WORM, GEAR, self.worm.z1, self.worm.z2, sign),
            Coupling(GEAR, SPINDLE, "花键 8×Ø26×Ø30"),
        ), None if pitch is None else ScrewStage(SPINDLE, pitch, self.hand))

    def moving_groups(self) -> tuple[MovingGroup, ...]:
        """件号分组。23 套筒 / 37 刻度盘按简图判断随主轴转动 [设]；28 隔套视为不动（回转体，不影响判碰）。"""
        return (
            MovingGroup(WORM, (18, 19, 20, 27, 29, 30, 33, 34), self.worm_axis, self.worm_origin),
            MovingGroup(GEAR, (26,), EX, self.gear_origin),
            MovingGroup(SPINDLE, (3, 9, 21, 22, 23, 37), EX, (0.0, 0.0, 0.0), translates=True),
        )

    def thread_layout(self) -> ThreadLayout:
        return ThreadLayout(self.spindle.segment, self.spindle.spacing, self.nut_thickness)

    # ---------------- 轴模型 ----------------
    def spindle_shaft(self, material_key: str | None = None) -> ShaftSpec:
        """承载截面偏安全处理：花键取底径 Ø26，螺纹段取小径 d3 = d-1.2269P，忽略倒角。"""
        g = self.spindle
        outer: list[tuple[float, float, float]] = [(0, 30, 25), (30, 33, 24), (33, 72, 26), (72, 77, 30)]
        for k, (p, depth) in enumerate(zip(self.pitches, g.groove_depth, strict=True)):
            x = g.first_thread_x + g.spacing * k
            outer.append((x, x + g.segment, g.thread_major - 1.2269 * p))
            outer.append((x + g.segment, x + g.spacing, g.thread_major - 2 * depth))
        end = g.first_thread_x + g.spacing * len(self.pitches)
        outer += [(end, end + 3, 36), (end + 3, end + 6, 30), (end + 6, 340, 32)]
        small = g.taper_big_d - 60 / g.taper_ratio
        bores = [(0.0, 270.0, 12.0, 12.0), (270.0, 280.0, 16.0, 16.0), (280.0, 340.0, small, g.taper_big_d)]
        cuts = sorted({v for a, b, _ in outer for v in (a, b)} | {v for b in bores for v in b[:2]})
        segs: list[ShaftSegment] = []
        for x0, x1 in itertools.pairwise(cuts):
            mid = (x0 + x1) / 2
            d = next(d for a, b, d in outer if a <= mid <= b)
            b0, b1, i0, i1 = next(b for b in bores if b[0] <= mid <= b[1])
            segs.append(ShaftSegment(x0, x1, d, i0 + (i1 - i0) * (x0 - b0) / (b1 - b0),
                                     d_in_end=i0 + (i1 - i0) * (x1 - b0) / (b1 - b0)))
        return ShaftSpec("主轴3", tuple(segs), material(material_key or self.spindle_material))

    def worm_shaft_segment(self) -> ShaftSpec:
        """小轴 29 的 Ø12 段，长度取蜗杆长 L=25（任务书写作“蜗杆 27 的 Ø12 段”；Ø12 实为蜗杆孔径，实心轴是件 29）。"""
        return ShaftSpec("小轴29 Ø12 段", (ShaftSegment(0, self.worm_length, self.small_shaft_d),), material("45"))

    def worm_body(self) -> ShaftSpec:
        """蜗杆 27 本体：外径取齿根圆、内孔 Ø12。"""
        return ShaftSpec("蜗杆27 本体", (ShaftSegment(0, self.worm_length, self.worm_root_d, self.small_shaft_d),),
                         material("45"))

    # ---------------- 螺纹副 ----------------
    def _shoe(self, pitch: float) -> tuple[str, float, float]:
        """(件名前缀, 开口边距 a, 内螺纹小径半径 r1)。"""
        if pitch not in SHOES:
            raise InputError(f"没有螺距 {pitch} 的螺纹瓦，可用 {sorted(SHOES)}")
        prefix, a = SHOES[pitch]
        return prefix, a, (self.spindle.thread_major - 1.0825 * pitch) / 2

    def shoe_arc_fraction(self, pitch: float) -> float:
        """螺纹瓦为 u≥a、v≥a 的角扇形：包角 90°-2·asin(a/r1)，r1 为内螺纹小径半径。"""
        _, a, r1 = self._shoe(pitch)
        return (90 - 2 * math.degrees(math.asin(a / r1))) / 360

    def shoe_overlap_volume(self, pitch: float) -> float:
        """主轴大径光杆与螺纹瓦小径光孔的理论重叠：L·∫_{r1}^{R} r·(acos(a/r)-asin(a/r)) dr（Simpson），不计段端倒角。"""
        _, a, r1 = self._shoe(pitch)
        n, big = 64, self.spindle.thread_major / 2
        h = (big - r1) / n
        f = [r * (math.acos(a / r) - math.asin(a / r)) for r in (r1 + h * k for k in range(n + 1))]
        return self.nut_thickness * h / 3 * (f[0] + f[-1] + 4 * sum(f[1:-1:2]) + 2 * sum(f[2:-1:2]))

    def thread_pair(self, pitch: float) -> ThreadPair:
        return ThreadPair(self.spindle.thread_major, pitch, self.nut_thickness, self.shoe_arc_fraction(pitch))

    # ---------------- 干涉豁免 ----------------
    def expected_policy(self, margin: float = 1.05) -> ExpectedPolicy:
        """只豁免“模型画对了也会重叠”的件对，上限 = 按建模尺寸算的理论重叠 × margin。

        螺纹副：外螺纹画成大径光杆、内螺纹画成底孔（孔径见各行）。弹簧 17 是 Ø3.6/Ø2.6×8 的占位圆管，单列 PLACEHOLDER。
        不豁免的配合（孔和轴按同一名义尺寸建模，画对了重叠应为 0）：花键 26×3、平键 30/34、蜗杆副 26×27、
        螺钉与光孔/沉头窝、顶销 13×滑块 16。
        """
        threads = (                                       # (外螺纹件, 内螺纹件, d, 底孔径, 最大旋合长, 说明)
            (4, 2, 6.0, 5.0, 7.5, "M6 旋入套筒壁"),
            (8, 7, 6.0, 5.0, 7.0, "M6 旋入传动箱"),
            (6, 7, 4.0, 3.3, 7.0, "M4 旋入传动箱"),
            (32, 7, 4.0, 3.3, 4.0, "M4 旋入传动箱"),
            (24, 38, 4.0, 3.3, 4.5, "M4 旋入法兰盘 38"),
            (14, 2, 4.0, 3.3, 6.8, "M4 旋入套筒端面"),
            (35, 2, 8.0, 6.8, 8.0, "M8 旋入套筒壁"),
            (15, 16, 6.0, 5.0, 4.0, "M6 旋入滑块"),
            (29, 19, 10.0, 10 - 1.0825 * 1.5, 5.0, "M10 锁紧螺母"),
            (9, 21, 10.0, 8.5, 20.0, "M10 拉杆旋入心轴盘"),
        )
        rules = [ExpectedRule(a, b, f"螺纹重叠：{why}", margin * thread_overlap_volume(d, d1, length))
                 for a, b, d, d1, length, why in threads]
        rules += [ExpectedRule(12, 3, f"螺纹重叠：螺纹瓦 M36×{p:g}", margin * self.shoe_overlap_volume(p),
                               a_prefix=self._shoe(p)[0]) for p in self.pitches]
        tube = math.pi * (1.8**2 - 1.3**2)
        rules += [ExpectedRule(17, 2, "占位弹簧埋入套筒 6 mm（座孔未建）", margin * tube * 6, FindingKind.PLACEHOLDER),
                  ExpectedRule(17, 12, "占位弹簧埋入螺纹瓦 2 mm（座孔未建）", margin * tube * 2, FindingKind.PLACEHOLDER)]
        return ExpectedPolicy(tuple(rules))
