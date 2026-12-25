# dsh-sw-cae 验证记录（2026-12-25 SGT）

## 1. 静态检查与自动化测试

| 检查 | 命令（在 `plugins\dsh-sw-cae` 下） | 结果 |
|---|---|---|
| JS 单元测试 | `D:\node.exe --test tests/*.test.mjs` | **19 tests, 19 pass, 0 fail** |
| JS 严格类型检查（checkJs, strict） | `D:\node.exe node_modules\typescript\bin\tsc -p jsconfig.json` | **exit 0，无报错**（TypeScript 7.1.2） |
| Python 载荷测试（与源树同一份哈希） | `D:\python.exe -m unittest discover -s payload\sw-exam\swcae\tests -t payload\sw-exam`（带本机 PYTHONPATH） | **Ran 176 tests in 1.6s, OK** |
| Python 载荷类型/风格（源树） | `mypy --strict swcae` / `mypy --config-file swcae/pyproject.toml` / `ruff check` | 59/66 文件无错；ruff 全过；新增 `host/cae_doctor.py` 与改过的 `host/cae_host.py` 另经 `mypy --strict --follow-imports=skip` 检查 2 文件无错（旧 swexam 不在 strict 范围，沿用原状） |
| 宿主冒烟（不经 DSH） | `D:\node.exe tools\smoke.mjs` | doctor `pure_cae_ready=true solidworks_ready=true`；kinematics/fea/strength 均 exit=0；`SMOKE OK` |
| 载荷漂移守护 | `tests\package.test.mjs` 对 `payload-manifest.json` 的 70 个文件逐个 sha256/字节数比对 | 通过 |

JS 测试覆盖：配置归一化与环境变量覆盖、Python 候选排序、PYTHONPATH 拼装/去重/自动 site-packages、环境变量 SWCAE_OUT/SWCAE_ASSEMBLY 设置、CAE 协议行解析、五种报告摘要（含真实报告字段形状）、失败/超时/exit=2 诊断格式、doctor 摘要、SKILL.md frontmatter 解析、六个工具名一致性、包元数据/图标/patch、载荷 manifest 哈希。

## 2. 插件安装（真实 DSH Profile）

- `plugin_manager install_bundle(target = plugins\dsh-sw-cae 绝对路径)` → `application: applied`，bundle `dsh-sw-cae@0.1.0`。
- 安装前清掉了一个 2026-12-15 遗留的 `.plugin-manager/run.json`（其 PID 22152 已被 svchost 复用；已备份为 `run.json.bak-stale-20261225-0108`）。
- 安装后 DSH skill 目录自动出现 `sw-cae`，`skill` 工具加载出的说明即插件内 `skills/sw-cae/SKILL.md`；`cordis_inspect Tool.listTools` 可见六个 `sw_cae_*` 工具。
- 修改文件后 `plugin_manager set_plugin include:sw-cae enabled=true` 触发重载，后续工具调用输出反映新代码（摘要修复经真机回放复验）。

## 3. 本会话（DSH 自身）直接调用工具实测

| 调用 | 结果 |
|---|---|
| `sw_cae_doctor()` | ok=true, pure_cae_ready=true, solidworks_ready=true, Python 3.14.4 @ D:\python.exe, swcae 0.1.0, comtypes 1.5, win32com/pythoncom installed, SolidWorks COM 注册 ok |
| `sw_cae_kinematics(pitchMm=5, turns=25)` | 10 档螺距表，P=5 手轮 1 圈→主轴 14.4°、轴向 0.2 mm；主轴 1 圈←手轮 25 圈、轴向 5 mm；行程单侧 7.5/双侧 15 mm |
| `sw_cae_strength(torquesNm=[2])` | PASS=62 FAIL=4 NEED_MORE_DATA=2 ERROR=0 INFO=6；FAIL 含 T1=2 N·m 下蜗轮接触 466.046 MPa（许用 440）、小轴 29 弯扭 67.478 MPa（许用 60）、扭转刚度 1.473 °/m（许用 1），另含主轴默认工况刚度 FAIL；胶合 NEED_MORE_DATA |
| `sw_cae_fea(torquesNm=[50], cuttingForcesN=[500])` | 主轴 3 最大 von Mises **42.61 MPa @ x=277 mm**，最大挠度 0.0283 mm，最小安全系数 **18.42**（σs=785 档；报告另列 540 档），与解析解最大相对误差 **6.38e-10**；扭转最不利小轴 29 Ø12 段 |
| `sw_cae_interference(assembly=...SAVED_deliverables_182950\ZP.SLDASM)` | SOLIDWORKS 34.3.2 只读副本：自报 123 处/114 对；real=58 unknown=0 expected=25 placeholder=40 contact=0；归并 13 个缺陷，列出前 6 并给“改哪里”；报告写到 `default-workspace\sw-cae-out\interference\` |
| `sw_cae_interference(spec=sw-cae-out/spec-test/spec.json)` | 纯 Python 网格引擎：A/B 重叠 1 处/1 对、real=1、500 mm³；摘要列 findings（不走 BOM 归因） |
| `sw_cae_motion(assembly=..., pitchMm=5, turns=50, frames=10, collideEvery=2)` | 11 帧、判碰 6 帧；frame0/2/4/6：pairs=114 regions=123 new=0；frame8/10：pairs=114 regions=132 **new=9**；新增件对 12-II…12-X（除 12-I）× 3_主轴；转角读回误差 0；自动写出 3 张 bmp 与 motion_report.json/md；摘要已正确列出 9 对（初版 `[object Object]` 已修并复验） |

## 3b. 无 purge 的干净 Profile 安装验证（2026-12-25 12:xx SGT）

- 用临时 `DSH_HOME=%TEMP%\dsh-clean-swcae`，以 `--from-default-profile web` 新建 `clean` profile；其 `dsh.profile.bundles` 只有 `@deepseek-ai/dsh-base`、`@deepseek-ai/dsh-web-app`，没有 `dsh-purge-community`，`package.json` 依赖只有本插件。
- 用 DSH 自带 pnpm 执行 `dsh plugin --profile clean add dsh-sw-cae-0.1.0.tgz` → exit 0，安装 `dsh-sw-cae 0.1.0`。
- `dsh --profile clean --dump-config` exit 0，组合树出现 `# == dsh-sw-cae` 两行：`id: sw-cae, name: dsh-sw-cae` 与 `id: sw-cae-skill, name: dsh-sw-cae/skill`。
- 插件源码/包内 `purge` 字样检索计数 = 0；`package.json` 无 dependencies / peerDependencies / devDependencies（运行只 import Node 内置模块）；随包 Python 只用标准库（SolidWorks 模式才需本机 comtypes/pywin32）。
- 说明：本机 DSH 安装目录本身早前被 purge 改过默认提示词（干净 profile 的 dump 里可见其留下的注释），所以这不是一台全新未动过的 DSH 安装；但 profile 层没有挂 purge 插件，本插件不读取、不调用 purge 的任何东西。别人的原版 DSH 只需 Add plugin / install_bundle 本插件即可。

## 4. 弱模型实测（DSH subagent `deepseek-flash`，全新上下文）

- 用 `subagent(provider=deepseek-account, model=deepseek-flash)` 开一个不知道本会话历史的子代理，只给自然语言任务：先体检，再问运动学 P=5、对同一装配做干涉、FEA 500N+50N·m、强度 T=2 N·m、位姿回放 P=5/50 圈/10 帧/每 2 帧判碰。
- 子代理自行加载 `sw-cae` 技能并调用了全部六个工具，回答与上表实测一致：14.4°/0.2 mm/7.5/15；123/114/58/25/40/13 与前两项缺陷；42.61 MPa@x=277、0.0283 mm、S=18.42、误差 6.38e-10；PASS62/FAIL4/NEED2 及 4 项 FAIL 明细；11 帧判碰 6 帧、frame8/10 new=9（它额外读了 motion_report.md 拿件对名，因为当时摘要显示 `[object Object]`——该 bug 已修，修复后 DSH 自身再次实跑摘要正确）。
- 结论：新上下文、较弱模型无需了解 swcae 源码即可走通全部四块能力并给出正确数字；不需要“问 Claude”。（本轮未调用 Claude Code；唯一遇到的环境问题——插件管理器遗留锁——按错误提示诊断解决。）

## 5. 未覆盖 / 限制

- 未在第二台干净 Windows + 另一 SolidWorks 版本的电脑上实装（本机同一套 DSH profile 安装并实测）。路径自动发现、site-packages 拼装、空配置默认值已在本机 `D:\python.exe`（非系统 Python，需手工 PYTHONPATH 的原环境）上证明有效——插件自动拼出了 pywin32 路径。其他机器若仍连不上 SolidWorks，`sw_cae_doctor` 会给出缺哪项。
- 插件自动发现装配只扫描会话工作区及一级子目录的唯一 `.SLDASM`；本机工作区没有模型，因此实测都显式传了 `assembly`。模型文件本身不在插件内（需用户自己的 .SLDASM/.SLDPRT）。
- 领域参数/分类规则绑定螺纹加工台试卷 v1；其他装配见 README 已知限制。
- 旧插件管理器遗留锁处理属本机环境一次性操作，不随包分发。
