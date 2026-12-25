# dsh-sw-cae — SolidWorks CAE 工具包（DeepSeek Harness 插件）

仓库：<https://github.com/xunchangri/dsh-sw-cae>　·　下载：仓库 Releases 里的 `dsh-sw-cae-0.1.0.zip` / `.tgz`（或直接 git clone 后把目录作为本地插件安装）。

把 SolidWorks CAE 的四块能力——**干涉检查、运动学/位姿回放、一维有限元 FEA、解析强度校核**——做成可安装的 DSH 插件：
6 个确定性工具 + 1 个随包技能 `sw-cae`。装上后用户只要用自然语言说“检查这个装配的干涉 / 回放 50 圈 / 算 500 N、50 N·m 下主轴的应力 / 2 N·m 下哪些件超许用”，任何模型都应调用同一套代码得到同一组数字，而不是靠模型记忆公式或现写脚本。

**单插件、零依赖**：不需要在目标电脑装 `dsh-purge-community` 或任何别的插件，不需要 sw-exam 源码树，不需要 npm 依赖；`package.json` 没有 dependencies/peerDependencies，JS 只 import Node 内置模块，Python 载荷纯标准库。原版 DSH 装上本插件即可用（已在只有官方 base/web bundle 的干净 profile 里验证加载）。唯一外部前提是运行环境：纯计算需 Python ≥3.11；SolidWorks 模式还需 Windows + SolidWorks COM + 该 Python 有 comtypes/pywin32。

## 安装

1. 把整个 `dsh-sw-cae/` 目录拷到目标机器（它自包含 Python 载荷，不需要 sw-exam 源码树）。
2. DSH：**Plugins → Add plugin**，选这个目录；或让 agent 调 `plugin_manager install_bundle`，`target` 传该目录绝对路径。安装后应出现两行：`dsh-sw-cae`（6 个 `sw_cae_*` 工具）和 `dsh-sw-cae/skill`（`sw-cae` 技能）。
3. 新开一个会话，问一句 CAE 问题即可；模型自动看到工具描述与系统提示里的技能名。

## 环境要求

| 能力 | 要求 |
|---|---|
| 运动学、一维 FEA、强度、纯网格干涉（`spec` 模式） | 任意系统 + Python ≥ 3.11（仅标准库）。`sw_cae_doctor` 的 `pure_cae_ready=true` |
| 真实装配干涉、位姿回放（SolidWorks 模式） | Windows + 已装 SolidWorks 且 COM `SldWorks.Application` 注册 + 当前 Python 有 `comtypes`、`pywin32`。`solidworks_ready=true` |

插件会按顺序找 Python：配置 `python` → 环境变量 `SWCAE_PYTHON` → PATH 里的 `python`/`python3`。找到后自动把 payload 根目录与 Python 的 `Lib\site-packages`、`win32`、`win32\lib`、`pythonwin` 等拼进 `PYTHONPATH`，子进程设 `PYTHONIOENCODING=utf-8`。

## 插件配置（可选，全在 `cordis.patch.yml` 的 `config`）

| 键 | 默认 | 说明 |
|---|---|---|
| `python` | `""` 自动 | Python 3.11+ 解释器绝对路径。多 Python 机器建议显式指定 |
| `assembly` | `""` 自动 | 默认 `.SLDASM` 路径。空时工具先看 `SWCAE_ASSEMBLY`，否则在会话工作区及一级子目录找唯一 `.SLDASM` |
| `outputDir` | `"sw-cae-out"` | 报告输出根目录；相对路径相对会话工作目录。每次写出 `sw-cae-out/<工具>/…json/.md` |
| `extraPythonPath` | `""` | 额外 `PYTHONPATH` 条目（`;`/`:` 分隔） |
| `timeoutSec` | `1800` | 单次工具调用的硬上限；各工具另有更小的自身上限 |

## 六个工具

| 工具 | 作用 | 主要参数 |
|---|---|---|
| `sw_cae_doctor` | 只读环境体检（约 1 秒，不连 SolidWorks） | — |
| `sw_cae_kinematics` | 传动比、螺距档位、手轮/主轴转角、进给、行程、时间线 | `pitchMm`, `turns`, `frames` |
| `sw_cae_interference` | SolidWorks 静态干涉（只读副本、分类归并真实缺陷）或传 `spec` 切纯网格引擎 | `assembly` 或 `spec` |
| `sw_cae_motion` | 运动学算位姿 → SW 逐帧 `Transform2` 摆位、读回转角/位移、判碰 | `assembly`, `pitchMm`, `turns`, `frames`, `collideEvery` |
| `sw_cae_fea` | 主轴 3 弯扭、小轴 29/蜗杆 27 扭转、解析对照 | `torquesNm[]`, `cuttingForcesN[]`, `mesh` |
| `sw_cae_strength` | 蜗杆副/轴/键/螺栓/压簧/螺纹牙校核扫描 | `torquesNm[]`, `handForceN`, `cuttingForcesN[]` |

技能 `sw-cae`（`skills/sw-cae/SKILL.md` + `references/EXAMPLES.md`、`FAILURES.md`）告诉模型：先体检、按意图一对一选工具、装配路径怎么给、结果怎么读、哪些是假设值、失败怎么处理。

## 架构（代码第一）

```
dsh-sw-cae/
  index.js              # Cordis 插件入口：只做参数校验/路径解析/调用/返回文本，无 CAE 数学、无 COM
  lib/config.js         # 纯函数：配置归一化 + 环境变量覆盖
  lib/runner.js         # 唯一 spawn/fs 的适配层：找 Python、拼 PYTHONPATH、超时/取消、采集 stdout
  lib/protocol.js       # 纯函数：CAE 行解析、报告 JSON → 紧凑摘要、失败诊断格式
  lib/skilldoc.js       # 纯函数：SKILL.md frontmatter 解析
  lib/skill/index.js    # 注册 sw-cae 技能 provider + 一条短系统提示
  skills/sw-cae/        # 过程性知识（何时用哪个工具、怎么读结果）
  payload/sw-exam/
    swcae/              # 领域包：core → geom → analysis(interference|kinematics+replay|fea|strength) → adapters/report/cases
    host/               # SolidWorks 真机入口（run_cae_*.py）与环境体检 cae_doctor.py
  payload-manifest.json # 每个载荷文件的 sha256/字节数（漂移守护）
  tests/                # node:test 纯逻辑测试 + manifest 哈希守护
  tools/sync-payload.ps1# 开发时从 sw-exam 源树同步载荷并重写 manifest
```

- 工具契约稳定：DSH 只依赖 `sw_cae_*` 名字与返回文本；换 CAD 或换引擎只改 `payload` 适配器。
- Python 包本体有 176 个 `unittest`、`mypy --strict` 59 文件零错、`ruff` 全过（见 `CAE_STATE.md`）；本插件的 JS 层另有 `node --test` 与 TypeScript `checkJs`。

## 开发与自测

```powershell
cd plugins\dsh-sw-cae
node --test tests/*.test.mjs          # JS 单测 + manifest 哈希漂移
npm install --no-save typescript @types/node   # 仅开发
node node_modules/typescript/bin/tsc -p jsconfig.json
node tools/smoke.mjs                  # 宿主 Python 冒烟（doctor + 纯计算 CLI）
powershell -File tools/sync-payload.ps1        # 改了 sw-exam\swcae 或 host\cae_*.py 后同步
```

## 已知限制

- 领域案例是成图试卷第一题的**螺纹加工台**：运动学/FEA/强度参数默认取该卷 BOM，干涉分类规则按件号 1…38 编写。对别的装配，干涉检测本身仍有效，但分类/归因是参考值；运动学/FEA/强度需要扩展 `swcae/cases/`。
- 运动是**运动学 + 位姿回放/干涉判碰**，不是动力学（无质量、力、间隙）；v1 装配无 mates，不用马达。
- FEA 是自编**一维梁/轴/杆**（无应力集中、无接触、无实体网格、无疲劳）；SOLIDWORKS Simulation 无许可时不可用（doctor/报告如实显示）。
- 默认载荷/摩擦角/弹簧参数是假设值；材料许用值按教材常用值录入未联网核对。
- SOLIDWORKS 模式只支持“装配 + 同目录/parts 子目录零件”的平铺布局，只读打开副本不保存。
