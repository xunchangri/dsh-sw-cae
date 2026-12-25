# 示例：问法 → 工具调用 → 回答要点

> 工具名在 DSH 里就是 `sw_cae_*`。下面只示范参数；不必每次先 doctor（报错或首次用时才做）。

## 1. “这个装配有没有干涉？”
调用：`sw_cae_interference({"assembly": "D:\\proj\\ZP.SLDASM"})`
回答要点：先给 `自报 N 处 / M 对；real=… expected=… placeholder=… contact=…`，再列归并的前几条真实缺陷（名称、处数、mm³、改哪里），最后给报告路径。若 `real=0` 也要报 `expected/placeholder` 不算缺陷。

## 2. “没有 SolidWorks，用网格做干涉”
调用：`sw_cae_interference({"spec": "D:\\proj\\spec.json"})`
说明：规格格式 `{"components":[{"name":"a","box":[10,10,10],"t":[0,0,0]}, {"name":"b","cylinder":[5,0,20],"t":[2,0,0]}]}`（mm；形状可取 `box`/`cylinder`/`tube`/`stl`，姿态 `ex`/`ey`/`t`）。

## 3. “手轮转 1 圈主轴转多少？P=5 时进给多少？”
调用：`sw_cae_kinematics({"pitchMm": 5})`
回答要点：i=z2/z1=25；手轮 1 圈→主轴 14.4°；P=5 时轴向 0.2 mm/手轮圈；主轴 1 圈→手轮 25 圈、轴向 5 mm。行程上限单侧 7.5 mm、双侧 15 mm（与 P 无关）。

## 4. “回放手轮 50 圈，看主轴会不会碰到别的螺纹瓦”
调用：`sw_cae_motion({"assembly": "D:\\proj\\ZP.SLDASM", "pitchMm": 5, "turns": 50, "frames": 10, "collideEvery": 2})`
回答要点：轴向 0–10 mm，主轴转角读回误差；轴向 8、10 mm 帧 `new=9`（12-II…12-X × 3_主轴），验证单侧 7.5 mm 上限。若返回 exit=2 且 `SOLIDWORKS unavailable`，只能给运动学结论，不能给碰撞实测。

## 5. “主轴在 500 N、50 N·m 下强度够吗？”
调用：`sw_cae_fea({"cuttingForcesN": [500], "torquesNm": [50]})`
回答要点：最大 von Mises 与其位置、最大挠度、最小安全系数、与解析解相对误差；提醒是一维模型、未计应力集中，安全系数按两档屈服强度并列。

## 6. “2 N·m 手轮扭矩下哪些零件超许用？”
调用：`sw_cae_strength({"torquesNm": [2]})`
回答要点：计数；超许用项（如蜗轮接触 σH、小轴 29 弯扭、键 34 挤压等）；强调是假设工况。

## 7. “帮我全面分析这个装配”
依次调用：`sw_cae_interference` →（需要运动）`sw_cae_motion` → `sw_cae_fea` → `sw_cae_strength`。每步先给一句结论，最后汇总四块即可；不要把原始 JSON 或上百行报告倒给用户。
