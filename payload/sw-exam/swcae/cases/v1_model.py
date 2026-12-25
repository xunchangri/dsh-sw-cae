"""v1 装配（SAVED_deliverables_182950/ZP.SLDASM）的缺陷归因与位姿修正。

只描述这一版模型，不是设计知识；v1 不再使用后可整个删除。依据：2026-12-25 真机干涉体积 + host/parts_b*.py 与
host/run_asm.py 的建模尺寸独立复算（host/cae_v1_crosscheck.py）。
"""
from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass, field

from swcae.analysis.interference import RootCause, item_number
from swcae.cases.threading_table import WORM, ThreadingTable
from swcae.core.vec import EX, EZ, RigidTransform, Vec3

POSE, PART = "装配位姿", "零件特征"
WORM_AXIS: Vec3 = (33.5, -30.0, 0.0)

V1_CAUSES: tuple[RootCause, ...] = (
    RootCause("拉杆 9 过长", ((9, 21),), PART,
              "改件 9：Ø11 杆身止于装配 X≤283，M10 段止于 X≤303（局部 314→287.5、330→≤307）",
              "杆身 Ø11 伸到 X=309.5，而心轴盘 21 的底孔只有 Ø8.5、孔深到 X=303"),
    RootCause("压盖 11 / 传动箱 7 / 支架 1 缺螺钉过孔", ((4, 11), (4, 7), (1, 4)), PART,
              "改件 11：补 6×Ø7 沉孔；改件 7：补 ±120° 两个 Ø7 沉孔；改件 1：补右下 2×Ø7。"
              "螺钉 4-14/4-15 与套筒没有重叠，补孔时一并复核它们的位置",
              "单颗重叠等于 Ø6 杆整段埋入实体；建模脚本写明这些孔 v1 未做"),
    RootCause("套筒 2 缺 M6/M4 螺纹底孔", ((2, 4), (2, 14)), PART,
              "改件 2：补 M6 底孔 Ø5（传动箱侧 2、支架侧 4、压盖侧 6）和右端面 3×M4 底孔 Ø3.3",
              "套筒上只建了 +Y 方向一个 M6 底孔，那一处（螺钉 4-1）重叠 62 mm³，与螺纹理论值相符"),
    RootCause("挡板 36 支脚过长", ((1, 36),), PART,
              "改件 36：支脚左端由局部 X=-23 缩到 -10（2×M4 孔在 X=-3，不受影响）",
              "支脚伸入支架轴座 12.5 mm：12.5×30×3.5 = 1312.5 mm³，与实测一致"),
    RootCause("蜗杆 27 轴向错位 17.5 mm", ((7, 27), (27, 29)), POSE,
              "改 host/run_asm.py 的 gear_frames：蜗杆局部 xmin 应取实体的 -12.5，不是含螺旋线草图的 -30",
              "装配日志 27 xmin=-30.0；蜗杆占 Z -29.5~-4.5，撞上箱壁和小轴 Ø16 轴肩。居中后这两处复算为 0"),
    RootCause("蜗轮 26 与主轴 3 花键错位半齿", ((3, 26),), POSE,
              "把蜗轮绕主轴转 22.5°（或主轴转 22.5°）",
              "主轴齿在 22.5°+45°k，蜗轮槽在 45°k；转 22.5° 后复算为 0"),
    RootCause("蜗轮 26 旋向做反（左旋）", ((26, 27),), PART,
              "改件 26：把方程式模板里两条螺旋线的方向对调，做成右旋；"
              "再把蜗杆轴系整组（20/18/19/27/29/30/33/34）转约 150° 对相位",
              "STEP 齿面：蜗杆右旋，蜗轮螺旋角约 -3.7°（左旋），而图纸默认和答卷 Q3 都是右旋。真机扫描中最优相位仍重叠 "
              "51.6 mm³；复算改成右旋后最小约 10.7 mm³，剩余部分来自近似齿廓（host/cae_v1_mesh_phase.py）"),
    RootCause("手轮 20 与蜗杆 27 的键槽装反 180°", ((20, 34), (27, 30)), POSE,
              "把手轮 20（连同手把 18）和蜗杆 27 绕蜗杆轴各转 180°",
              "两件的键槽在 -Y 侧，小轴 29 的键槽和两只键在 +Y 侧；转 180° 后复算为 0。"
              "键 30 现在只露出 3 mm，蜗杆居中后若不转，重叠会从 16 增到约 97 mm³"),
    RootCause("盖板 5 / 法兰盘 31 缺沉头窝", ((5, 6), (31, 32)), PART,
              "改件 5、31：Ø4.5 孔口加 90° 沉头窝",
              "两种都是 GB/T 68 沉头螺钉，孔却是直孔"),
    RootCause("盖板 5 与螺钉 6 偏离箱体螺孔", ((6, 7),), POSE,
              "盖板 5 和 4 颗螺钉 6 一起移动 (+0.4, 0, -0.5) mm",
              "箱体孔位 X=16.5/50.5、Z=±29.5，螺钉在 16.1/50.1、-29/+30；移动后重叠降到螺纹理论值内"),
    RootCause("滑块 16 / 螺钉 15 未对准顶销", ((13, 16),), POSE,
              "滑块 16 和螺钉 15 移动 -1.5 mm（run_asm.py 的 xs 266 → 264.5）",
              "滑块孔中心 X=266，顶销 13-10 与螺纹瓦 12-X 中心 X=264.5；移动后复算为 0"),
    RootCause("螺栓 8 六角头碰法兰盘凸台", ((8, 10),), POSE,
              "把 ±Z 两颗螺栓（8-3、8-4）绕自身轴转 30°，让平边朝向凸台",
              "头部尖角到主轴线 16.7，小于凸台半径 17.5；平边朝内为 17.5，刚好不碰"),
    RootCause("垫圈 33 外径过大", ((20, 33),), PART,
              "改件 33：外径 Ø20 → Ø18（GB/T 848 小垫圈）",
              "手轮锥形辐板在垫圈处的内侧半径为 9.5，小于垫圈半径 10"),
)


@dataclass(frozen=True)
class PoseCorrection:
    """只动位姿就能消除的缺陷。prefixes 选中组件名；delta 是世界系增量，own_axis 非空时改为绕组件自身原点轴旋转。"""

    title: str
    prefixes: tuple[str, ...]
    delta: RigidTransform = field(default_factory=RigidTransform)
    own_axis_deg: float | None = None

    def apply(self, pose: RigidTransform) -> RigidTransform:
        if self.own_axis_deg is None:
            return pose.then(self.delta)
        return RigidTransform.rotation(EX, self.own_axis_deg).then(pose)      # 局部 X 为螺栓轴


_HALF_TURN = RigidTransform.rotation(EZ, 180.0, WORM_AXIS)
V1_CORRECTIONS: tuple[PoseCorrection, ...] = (
    PoseCorrection("蜗杆居中并转 180°", ("27_",), _HALF_TURN.then(RigidTransform.translation((0.0, 0.0, 17.5)))),
    PoseCorrection("蜗轮转 22.5°", ("26_",), RigidTransform.rotation(EX, 22.5)),
    PoseCorrection("手轮与手把转 180°", ("20_", "18_"), _HALF_TURN),
    PoseCorrection("滑块与螺钉 15 移 -1.5", ("16_", "15_"), RigidTransform.translation((-1.5, 0.0, 0.0))),
    PoseCorrection("盖板与螺钉 6 移 (0.4,0,-0.5)", ("5_", "6_"), RigidTransform.translation((0.4, 0.0, -0.5))),
    PoseCorrection("螺栓 8-3/8-4 转 30°", ("8_螺栓M6x12-3", "8_螺栓M6x12-4"), own_axis_deg=30.0),
)


def corrected_poses(poses: dict[str, RigidTransform], corrections: Sequence[PoseCorrection] = V1_CORRECTIONS
                    ) -> dict[str, RigidTransform]:
    """只返回需要移动的组件的新位姿。"""
    out: dict[str, RigidTransform] = {}
    for name, pose in poses.items():
        for c in corrections:
            if name.startswith(c.prefixes):
                out[name] = c.apply(out.get(name, pose))
    return out


def turn_worm_shaft(poses: dict[str, RigidTransform], deg: float, table: ThreadingTable | None = None
                    ) -> dict[str, RigidTransform]:
    """蜗杆轴系整组绕蜗杆轴转 deg，只返回被移动的组件。

    蜗杆由键 30 固定在小轴 29 上，单转蜗杆会让键槽离开键，凭空多出一处 27×30 重叠（2026-12-25 真机 96.4 mm³）。
    """
    group = next(g for g in (table or ThreadingTable()).moving_groups() if g.body == WORM)
    turn = RigidTransform.rotation(group.axis, deg, group.origin)
    return {name: pose.then(turn) for name, pose in poses.items() if item_number(name) in group.members}
