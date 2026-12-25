# swcae 使用规则

纯计算包 + 一个 SOLIDWORKS 适配器。算法只用标准库；COM 只出现在 `adapters/solidworks.py`。

## 分层（只能向上依赖）

```
core      单位 / 向量与刚性变换 / 网格 / 材料 / 结果数据类
geom      粗筛、三角形求交、内外判断、重叠体积、基本体、STL
analysis  interference | kinematics + replay | fea/ | strength/
adapters  base(Protocol) | mock | meshes(纯网格实现) | solidworks(COM) | sw_math | workspace
report    Report → JSON / Markdown
cases     threading_table(参数、默认值及来源) | runs(参数 → Report) | v1_model(只针对 v1 装配的归因与位姿修正)
cli       命令行；host/run_cae_*.py 是真机入口，共用 host/cae_host.py
```

`replay` 只认 `adapters/base.py` 的 Protocol，因此同一段回放可接 SOLIDWORKS、网格引擎或 mock。

## 跑（都在 sw-exam 目录下）

```
python3 -m unittest discover -s swcae/tests -t .
mypy --strict swcae          mypy --config-file swcae/pyproject.toml      # 后者含 host 脚本
ruff check swcae
python3 -m swcae kinematics --pitch 5 --turns 25
python3 -m swcae strength --torque "2 N·m" "5 N·m" --out cae_out
python3 -m swcae fea --torque "20 N·m" --cutting-force "300 N"
python3 -m swcae interference --spec my.json      # 组件规格格式见 cli.load_components
python3 -m swcae reclassify --facts cae_out/interference_report.json --out cae_out   # 改规则后离线重判
```

带量纲的命令行参数必须写单位。真机脚本（`D:\python.exe`，PYTHONPATH 设置见 `../TASK_CAE.md` §4）：

```
host\run_cae_interference.py                       # 约 35 秒
host\run_cae_motion.py --pitch 5 --turns 50 --frames 10 --collide-every 2     # 约 3 分钟
host\run_cae_fea.py        host\run_cae_strength.py
host\run_cae_whatif.py [--phase 150]                # v1 位姿修正；不带 --phase 会扫描，约 9 分钟
```

## 常见改动

- **改参数或工况**：`dataclasses.replace(ThreadingTable(), …)`；默认值旁标了来源：[卷] 图面、[v1] 建模值、[设] 假设。
- **加 FEA 工况**：在 `cases/runs.spindle_cases` 加一个 `ShaftCase(名字, (PointLoad(x, 力, 力矩), …))`。
- **加校核**：在 `analysis/strength/` 写返回 `CheckResult` 的函数，在 `runs` 里挂上；测试里放手算值。
- **加干涉豁免**：在 `ThreadingTable.expected_policy` 加 `ExpectedRule`（见下节）。
- **加缺陷归因**：在 `cases/v1_model.V1_CAUSES` 加 `RootCause`；没归因的真实干涉在报告里显示“未归因”。
- **换设备**：新增 `cases/xxx.py`，算法层不动。
- **换 CAD**：新增一个实现 `adapters/base.py` 端口的适配器。

内部单位：mm、N、MPa、N·mm、deg（FEA 位移结果里的转角是 rad）。

## 干涉豁免规则怎么写

1. 先问：模型画对了，这一对还会重叠吗？会（螺纹画成大径光杆/小径光孔）才豁免。
   花键、平键、蜗杆副、光孔、沉头窝画对了重叠都是 0，一律不豁免。
2. 必须指明两个件号，上限用建模尺寸算出理论重叠 × 1.05，不能拿实测值反推。
3. 上限按整对组件的合计体积比较，不按单处比较。
4. 占位件（现在只有弹簧 17）用 `FindingKind.PLACEHOLDER`，单独计数，不混进“设计内”。
5. 改完跑 `test_v1_model`：它用真机的 123 条事实做回归。

## 结果判读

- “处”是 SOLIDWORKS 自报的干涉数，“对”是去重后的组件对。一对可以有多处，v1 是 123 处 / 114 对。

- `status`：`ok` 全部拿到；`partial` 有缺失，看 `errors`；`unavailable` 没跑成，此时任何计数都无意义。
- 干涉 `real`：需要处理；`expected`：螺纹画法；`placeholder`：占位弹簧；`contact`：贴合；`unknown`：缺体积。
- 回放的“新增碰撞”相对首帧：新组件对、体积增大，或同一对的处数变多。
- `whatif_report` 的“修正后”只对报告里写明的蜗杆相位有效，换相位处数和体积都会变。对相位时要转整个蜗杆轴系，不能只转蜗杆。
- 强度 `FAIL`：该假设载荷下超许用。试卷没给载荷，不能据此说设计不合格。
- 强度 `NEED_MORE_DATA`：缺许用值，不是通过。
- FEA 对照表的误差只反映求解器；模型本身的误差来自支承、载荷和截面假设。

## 哪些是算的，哪些是实测

| 内容 | 来源 |
|---|---|
| 传动比、螺距表、行程、时间线、FEA、强度 | 纯计算，不需要 SOLIDWORKS |
| `interference_report`、`motion_report`、`whatif_report` | SOLIDWORKS 判碰；位姿由本包算出 |
| `v1_crosscheck*.txt`、`v1_mesh_phase.txt` | 独立复算（`host/cae_v1_*.py`，Cage 里跑，需要 numpy） |
| `fea_report` 的“几何核对”、Simulation 状态 | SOLIDWORKS 读数 |

## 限制

- 运动学不含力、惯量、间隙。
- FEA 是一维梁/轴：无应力集中、无接触、无实体网格。没有做 2D CST 单元。
- 材料与许用值按教材常用值录入，未联网核对原文；钢-钢蜗杆副没有通用许用值，胶合一项给 NEED_MORE_DATA。
- SOLIDWORKS Simulation 不可用（插件未加载或无许可），FEA 只有自编的一维结果。
- 干涉报告的“位置”取自 GetInterferenceBody 的包围盒，取不到时显示“—”，不影响分类；穿透深度 SOLIDWORKS 不提供。
- 网格引擎要求封闭网格；曲面件的 `contact_depth_mm` 要 ≥ 两侧弦高之和（`geom.primitives.sagitta`）。
- 适配器只认主版本 34（SW 2026），只读打开副本，不主动加载 Simulation 插件（无许可会弹框）。
