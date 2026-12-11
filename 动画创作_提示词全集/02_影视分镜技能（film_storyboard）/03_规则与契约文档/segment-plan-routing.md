# 清影动画创作 · segment-plan-routing
# 源文件: _internal\backend\resources\comic_studio_skills\film_storyboard\docs\segment-plan-routing.md
# 字符数: 916
==========================================================================

# Segment-Plan 路线

本文件只定义执行路线，不承载业务规则；`segment-plan` 的业务规则一律以 [segment-plan-global-invariants.md](E:\智能体\官网稳定执行\.codex\docs\segment-plan-global-invariants.md) 为准。

本文件只保留执行路线：

## 默认路线
- 先生成 `Outline`，立即运行 `scripts/check-segment-plan-outline.ps1`。
- `Outline` 机检只负责放行或拦截；当前主路径不再在脚本内部自动返工、自动回并、自动缩小范围或自动重跑。
- 只有 `Outline` 本地机检 `PASS`，才允许进入 `Core segment-plan` 补全。
- `Core segment-plan` 生成后立即运行 `scripts/check-segment-plan.ps1`。
- `Core` 机检只负责放行或拦截；当前主路径不再在脚本内部自动回收时长、自动改秒数或自动局部修辞补救。
- 只有本地机检 `PASS`，才允许进入后续 `Full segment-plan` 或正式 `review`。

## 返工边界
- 若机检 `FAIL`，脚本只输出 `failed_groups / failed_rules / repair_ranges`，由下一次明确返工任务处理；禁止在同一轮执行里边生成边自修。
- 字段级修复只允许用于：`结果链ID`、`同组闭合依据`、桥接表机械补位、组间衔接备注机械补位。
- 只要命中 `scene.single_space`、`source_evidence.single_owner_adjacent_repeat`、任何时长成立性问题、任何同组闭合切断问题，一律按范围返工，不得只改措辞保组。

## 整篇重跑
- 仅当总组数整体失真、总时长整体失真、首组钩子或主结果链等全局骨架同时失真，或 `repair_plan` 无法给出有效失败范围时，才允许整篇重跑。
- 除这些全局问题外，默认不允许整篇重跑。
