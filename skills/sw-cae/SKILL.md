---
name: sw-cae
description: 用 dsh-sw-cae 插件的 sw_cae_* 工具做 SolidWorks CAE：静态干涉检查、运动学/位姿回放、一维有限元 FEA、解析强度校核。先 sw_cae_doctor，再按意图选工具；不要手算、不要重写脚本。
whenToUse: 用户提到干涉检查、运动仿真/回放、传动比/进给/行程、FEA/有限元/应力/挠度、强度校核/许用/安全系数，或螺纹加工台的蜗杆蜗轮/主轴/键/螺栓/弹簧 CAE 时。
---

# sw-cae：SolidWorks CAE 工具使用规则

本插件把一个有类型、有自动测试的 Python 包 `swcae` 暴露成 6 个确定性工具。**你的工作是选对工具、传对参数、读懂结果**；计算与 SolidWorks COM 都由工具完成，不靠模型记忆公式。

## 第一步：环境不对先体检

任何 `sw_cae_*` 工具报错、或本会话第一次做 CAE，先调用 `sw_cae_doctor`（只读、约 1 秒）。看两个字段：

- `pure_cae_ready=true`：运动学、FEA、强度、纯网格干涉可用（只要 Python 3.11+）。
- `solidworks_ready=true`：装配干涉、位姿回放可用（还要 Windows + SolidWorks COM 注册 + comtypes/pywin32）。
- Python 找不到时：告诉用户在插件配置里设 `python`（或环境变量 `SWCAE_PYTHON`）为解释器绝对路径，然后重试。**不要**自己去找一个 Python 去装包。

## 第二步：按意图选工具（一对一）

| 用户要什么 | 调用工具 | 关键参数 |
|---|---|---|
| 传动比、手轮/主轴转角、进给、行程、时间线 | `sw_cae_kinematics` | `pitchMm`（默认 2）、`turns`、`frames` |
| 干涉检查（真实 SolidWorks 装配） | `sw_cae_interference` | `assembly` = .SLDASM 绝对路径 |
| 干涉检查（没有 SolidWorks / 有网格 JSON） | `sw_cae_interference` | `spec` = 组件规格 JSON 路径 |
| 运动仿真、位姿回放、逐帧碰撞 | `sw_cae_motion` | `assembly`、`pitchMm`、`turns`、`frames`、`collideEvery` |
| FEA、有限元、弯曲/扭转/挠度/von Mises | `sw_cae_fea` | 可选 `torquesNm`、`cuttingForcesN`、`mesh` |
| 强度校核、许用应力、安全系数、键/螺栓/弹簧/蜗杆副 | `sw_cae_strength` | 可选 `torquesNm`、`handForceN`、`cuttingForcesN` |

参数尽量少传，让默认值生效；只有用户明确给了数值才传对应参数。**数值参数只传纯数字**（如 `torquesNm: [2, 5]`），单位由工具负责。

## 第三步：装配路径怎么给

- 把用户给的路径原样传给 `assembly`（`D:\...\ZP.SLDASM` 或相对当前工作目录）。
- 用户没给时先省略 `assembly`：工具会用插件配置 `assembly`，否则在当前工作目录及一级子目录里找唯一的 `.SLDASM`。
- 如果报“未找到 .SLDASM / 有多个装配”：从用户消息或工作区里找到唯一装配路径再传，不要猜。
- 输出默认写到会话工作目录的 `sw-cae-out/<工具>/`；工具会返回绝对路径。

## 第四步：读结果并如实回答

- 工具返回的第一行 `[工具名] exit=…（OK / 完成但有 unavailable / 失败）`；下面是摘要和报告路径。
- **干涉**：`real` 才是需处理缺陷；`expected` 是螺纹画法豁免、`placeholder` 是占位件、`contact` 是贴合。`defects` 每项有件对、处数、体积、位置和改法。直接汇报 `real` 数字与最严重的几条，不要把 100 多条逐条倾倒；需要细节读返回的 `.md` 报告。
- **运动**：看各判碰帧的 `axial`、主轴角度、`pairs/regions` 与 `new`。`new>0` 要报出新增碰撞对。说清这是“运动学 + 位姿回放/判碰”，不是动力学仿真。
- **FEA**：报最大 von Mises、位置、最大挠度、最小安全系数、与解析解最大相对误差。说清是一维梁/轴模型，不含应力集中/接触/实体网格。
- **强度**：`PASS/FAIL/NEED_MORE_DATA` 计数 + 最严重的 FAIL/缺数据项。**若载荷不是用户给的而是默认扫描值，必须说明是假设工况；FAIL 只表示该载荷下超许用，不等于设计不合格。** `NEED_MORE_DATA` 不是通过。`torquesNm` 只替换“手轮输入扭矩”扫描，未传 `cuttingForcesN` 时主轴切削力/主轴扭矩的默认扫描仍会出现在计数里——按每项前面的 load 文案区分，不要把主轴默认工况的 FAIL 说成该手轮扭矩下的结果。
- **运动学**：手轮 1 圈→主轴 14.4°（i=25），每手轮圈轴向进给 P/25 mm；从对中位置单侧最多 7.5 mm（双侧总行程 15 mm）。150 mm 是 10 段螺纹总长，不是行程。

## 失败时

1. 先看返回的诊断行/stderr 尾；再调 `sw_cae_doctor`。
2. `solidworks_ready=false` 或 `SolidWorksUnavailable`：如实说 SOLIDWORKS 侧做不了（原因照抄），纯计算工具照常可用；不要编造真机结果。
3. 超时：`assembly` 太大或 `frames/collideEvery` 太多；减少帧数/把 `collideEvery` 调大，或在插件配置调大 `timeoutSec`。
4. 不要为了绕过问题去手算或另写一套脚本顶替工具；工具确实不可用时只报告限制与已有纯计算结果。

## 边界（回答里不要越界）

- 所有默认载荷/摩擦角/弹簧参数是**假设值**；材料许用值按教材常用值录入，未联网核对。
- 干涉分类规则针对 v1 螺纹加工台装配（件号 1…38）写死；其他装配只把分类结果当参考，`unknown/real` 需人工判断。
- SOLIDWORKS Simulation 插件通常不可用；`sw_cae_fea` 的一维自编 FE 是主交付，不声称是 SW Simulation 结果。
- 不要声称做过疲劳寿命/3D 实体 FEA/多体动力学；未做的就说未做。

参考：`references/EXAMPLES.md`（问法→调用→回答要点）、`references/FAILURES.md`（报错对照）。
