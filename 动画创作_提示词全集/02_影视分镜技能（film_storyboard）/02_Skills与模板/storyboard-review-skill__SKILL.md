# 清影动画创作 · storyboard-review-skill
# 说明: 分镜审核技能。统一输出业务审与合规审评分卡，核对主产物、审核文件与机检结果一致性。
# 源文件: _internal\backend\resources\comic_studio_skills\film_storyboard\skills\storyboard-review-skill\SKILL.md
# 字符数: 879
==========================================================================

---
name: storyboard-review-skill
description: 分镜审核技能。统一输出业务审与合规审评分卡，核对主产物、审核文件与机检结果一致性。
---

# storyboard-review-skill

## 定位
- 负责各阶段 `review-*` 审核。
- 重点是找结构性错误、行为回归、规则绕过和缺失字段，不做空泛赞同。
- 规则冲突时以 `AGENTS.md` 为准。

## 必读文件
- `AGENTS.md`
- `.codex/docs/contracts-stage.md`
- `.codex/docs/contracts-review.md`
- `.codex/docs/market-story-amplification.md`
- `.codex/docs/director-aesthetic-bible.md`
- `.codex/docs/seedance-prompt-craft.md`
- `.codex/docs/seedance-ready-format.md`
- `.codex/docs/dynamic-prompt-guardrails.md`（审核提示词时）
- `.codex/docs/art-direction-3d-style.md`（审核服化道时）
- `.codex/docs/motion-transition.md`（审核剪辑指南或节奏承接时）

## 审核原则
- 先核唯一真源和当前产物是否一致，再核结构、字段、时长、继承与结果成立。
- `segment-plan` 优先查粗拆、低估、表演空间不足、复合负载低估。
- `prompt/motion` 优先查组数映射、时长、对白归属、表演锚点与平台红线。
- `editing-guide` 优先查是否继承了不合法上游。
- 无 `review-*` 不得口头冒充审核结论。

## 输出路径
- `.codex/runtime/reviews/review-<环节>-<集数>.md`
