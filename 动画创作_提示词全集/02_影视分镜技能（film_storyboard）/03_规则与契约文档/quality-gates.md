# 清影动画创作 · quality-gates
# 源文件: _internal\backend\resources\comic_studio_skills\film_storyboard\docs\quality-gates.md
# 字符数: 950
==========================================================================

# 质量硬门禁

> 本文件只保留当前主流程仍在生效的硬门禁。冲突时以 `AGENTS.md`、`contracts-stage.md`、`contracts-review.md` 为准。

## 1. Prompt 主链

- `prompt` 默认主产物只有 `outputs/seedance-ready-<集数>.md`。
- `video-prompt` 仅作为可选后台审计稿；默认主流程不生成、不检查、不阻断放行。
- `seedance-ready` 是当前前台直投稿，也是 `editing-guide` 的默认上游。

## 2. Segment-Plan 硬边界

- `segment-plan` 是唯一分组真源；`prompt`、`editing-guide` 不得自行改组、并组、跳组。
- `segment-plan` 单组时长当前只把 `>15秒` 视为硬失败；`3-5秒` 的过渡组、桥接组、轻收束组允许存在，不再单独因时长过短卡死。
- 但若短组需要靠抢对白、吞动作/反应、断掉桥接或结果建立才能成立，仍按“明显一镜演不完/明显跨独立执行台阶”等成立性规则拦截。
- 明显跨空间、明显一镜演不完、明显跨独立执行台阶的组，直接视为不合法。
- 其余偏挤、偏细、偏重问题可以降为 `warn`，不再一律卡死主流程。

## 3. Seedance-Ready 硬边界

- 组号必须与 `segment-plan` 一一对应，采用 `Gxx -> Pxx` 映射。
- 每组必须可直接投喂视频模型，不写后台审计字段、不写流程说明、不写评分字段。
- 每组必须显式写 `说话人`：有对白写角色名，无对白写 `无`。
- 末尾固定句必须存在：`画面中不出现任何文字。角色说中文。`
- 涉及明显屏幕文字、到账数字、字幕要求等，直接判 `FAIL`。

## 4. 审核策略

- `segment-plan`：机检优先，导演审核不是默认门禁。
- `prompt`：主链默认只跑 `check-seedance-ready`；`check-dynamic-prompt` 仅用于后台审计稿。
- 任何默认主流程，不再以 `video-prompt` 是否存在作为放行前提。
