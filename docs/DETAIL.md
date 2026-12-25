# SolidWorks CAE 工具包（dsh-sw-cae）

**一句话**：把“干涉检查、运动学/位姿回放、一维有限元、解析强度校核”做成 6 个确定性工具 + 1 个随包技能。装上后任何模型按同一个已验证的流程调用同一套代码，数字不依赖模型记性。

## 它解决什么

- 模型强弱差在“会不会选方法、记不记得公式/单位/边界、写脚本踩不踩 COM 坑”。本插件把这些搬进有类型、有 176 个自动测试的 Python 包 `swcae`，模型只负责选工具、传路径/数值、读摘要。
- 工具返回紧凑中文摘要 + 报告绝对路径；完整 `.json/.md` 落盘可复查。

## 安装与使用

1. **Plugins → Add plugin** 选本目录（或 `plugin_manager install_bundle` 传目录绝对路径）。会注册 6 个 `sw_cae_*` 工具与 `sw-cae` 技能。
2. 新会话直接问，例如：
   - “检查 `D:\proj\ZP.SLDASM` 有没有干涉”
   - “手轮转 50 圈 P=5，回放看会不会碰到别的螺纹瓦”
   - “主轴在 500 N、50 N·m 下的应力/挠度/安全系数”
   - “2 N·m 手轮扭矩下哪些件超许用？”
   等同 `sw_cae_interference` / `sw_cae_motion` / `sw_cae_fea` / `sw_cae_strength`。
3. 第一次或任何工具报错：先 `sw_cae_doctor`。`pure_cae_ready` 只需 Python ≥3.11；`solidworks_ready` 还需 Windows + SolidWorks COM 注册 + `comtypes`/`pywin32`。

## 配置

插件行的 `config` 可选键：`python`（默认自动找 PATH 的 python）、`assembly`（默认在工作区找唯一 `.SLDASM`）、`outputDir`（默认 `sw-cae-out`）、`extraPythonPath`、`timeoutSec`（默认 1800）。

## 实测证据（本机开发时）

- 干涉：v1 装配 104 组件，SOLIDWORKS 自报 123 处/114 对 → 真实 58、螺纹画法 25、占位弹簧 40；归为 13 个缺陷；what-if 位姿修正真机验证 58→44。
- 运动：手轮 1 圈→主轴 14.4°、轴向 P/25 mm；长行程 50 圈 10 mm 真机在 8、10 mm 帧新增 9 对碰撞（单侧 7.5 mm 上限）；位姿读回误差 ≤3.2e-13 mm。
- FEA：主轴 3 28 段空心变截面 117 节点；500 N + 50 N·m 时最大 von Mises 42.6 MPa；与解析解最大相对误差 6.4e-10。
- 强度：名义手轮 50 N（1.175 N·m）有许用值的项全过；2 N·m 起小轴 29、蜗轮接触超许用；PASS 77 / FAIL 16 / NEED_MORE_DATA 5。
- Python 载荷：176 unittest OK、mypy --strict 59 文件零错、ruff 通过（与源树一致，hash 记在 payload-manifest.json）。

## 限制

- 领域默认参数/分类规则绑定试卷第一题“螺纹加工台”（件号 1…38）；别的装配干涉可测但分类只能是参考，运动学/FEA/强度需扩展 `swcae/cases`。
- 运动是运动学 + 位姿回放/判碰，不是动力学；FEA 是一维梁/轴，不含应力集中/接触/实体网格/疲劳；SOLIDWORKS Simulation 无许可不可用。
- 默认载荷、摩擦角、弹簧参数为假设值；材料许用值按教材常用值，未联网核对。
- SW 模式只读平铺布局装配的副本，不保存、不改原件。
