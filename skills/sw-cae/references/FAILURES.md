# 报错对照

| 工具返回/症状 | 含义 | 该怎么做 |
|---|---|---|
| `[sw_cae_doctor] Python 不可用 — 找不到 Python 3.11+` | 插件没找到解释器 | 告诉用户设插件配置 `python` 或环境变量 `SWCAE_PYTHON` 为绝对路径；不要自行重装 Python |
| doctor `pure_cae_ready=false` | Python 太旧 / swcae 包或 host 脚本缺失 | 需要 Python ≥3.11；重装插件或同步 payload（开发用 `tools/sync-payload.ps1`） |
| doctor `solidworks_ready=false`，`solidworks_registry` 报未注册 | SolidWorks 没装或 COM 未注册（或非 Windows） | 装配干涉/回放不可用；纯计算四块仍可跑，如实说明 |
| doctor `comtypes/win32com 缺失` | 当前 Python 没有 COM 依赖 | 告诉用户在该 Python 里装 `comtypes` 与 `pywin32`；纯计算照常 |
| 返回 `exit=2（完成但有 unavailable/部分失败）` + `SOLIDWORKS|solidworks|unavailable` | 连不上 SolidWorks（未启动/许可/弹窗/COM 错误） | 先把原因报给用户；可建议启动 SolidWorks 后重试一次；不要编造实测数据 |
| `[region] … TypeError`（历史问题，已修） | 取重叠区坐标失败但计数仍对 | 现在不应出现；若出现把 JSON 的 errors 给用户 |
| `未找到 .SLDASM` / `有多个装配` | 自动发现失败 | 让调用带 `assembly` 绝对路径 |
| `PermissionError … WinError 32` | 输出文件被另一个程序占用 | 稍后重试或关闭打开该报告的软件 |
| `错误：InputError …` 或 exit=2 且 stderr 有 `错误：` | 参数不合法（例如空数组、负值、spec JSON 缺字段） | 修正参数；数值用纯数字，别把单位写进数字字段 |
| `错误: 超时` | 调用超过 timeoutMs（大装配/帧数多） | 减 `frames`/增 `collideEvery`；或让用户调大 `timeoutSec` |
| `exit=1` | 一般只在显式 `--strict` 时出现；本插件未用 | 看诊断行/stderr；按失败处理 |
| 运动报告 `新增碰撞对: 0` 但 `real` 非零 | 首帧本来就有装配干涉 | 先单独跑 `sw_cae_interference` 看真实缺陷；运动 `new` 是相对首帧的增量 |

## 不要做

- 不要手工复算一遍公式来“验证”工具；工具内部已有解析对照和 176 个自动测试。
- 不要把 `expected`（螺纹画法）和 `placeholder`（占位弹簧）当成缺陷汇报。
- 不要把默认扫描载荷说成用户给定载荷。
- 不要在 SOLIDWORKS 不可用时给出“真机实测”的干涉数或碰撞结果。
