# 清影动画创作 · animator-skill
# 说明: 动态提示词生成技能。基于剧本与前链产物生成 `video-prompt` 与 `seedance-ready`。
# 源文件: _internal\backend\resources\comic_studio_skills\film_storyboard\skills\animator-skill\SKILL.md
# 字符数: 1410
==========================================================================

---
name: animator-skill
description: 动态提示词生成技能。基于剧本与前链产物生成 `video-prompt` 与 `seedance-ready`。
---

# animator-skill

## 定位
- 负责 `prompt/motion` 主产物：`.codex/runtime/prompt/video-prompt-<集数>.md` 与 `outputs/seedance-ready-<集数>.md`。
- 目标是写出可机检、可执行、可直投的提示词，而不是补做上游分段。
- 规则冲突时以 `AGENTS.md` 为准。

## 必读文件
- `AGENTS.md`
- `.codex/docs/contracts-stage.md`
- `.codex/docs/contracts-review.md`（仅审核、放行时必读）
- `.codex/docs/script-reading.md`
- `.codex/docs/dynamic-prompt-guardrails.md`
- `.codex/docs/seedance-ready-format.md`
- `.codex/docs/seedance-prompt-craft.md`
- `.codex/docs/market-story-amplification.md`
- `.codex/docs/director-aesthetic-bible.md`
- `.codex/docs/motion-transition.md`（需要处理节奏、转场、剪辑承接时再读）
- `.codex/docs/sensitive-words.md`
- 对应模板文件

## 必需输入
- `script/Episode-<集数>.md`
- `.codex/runtime/artifacts/script-read-<集数>.md`
- `outputs/director-analysis-<集数>.md`
- `.codex/runtime/artifacts/segment-plan-<集数>.md`
- `outputs/art-design-<集数>.md`
- `.codex/runtime/artifacts/asset-registry-<集数>.md`

## 执行原则
- `segment-plan` 是唯一分组真源，禁止自行并组、跳组、改组。
- 先建立 `Gx -> video-prompt -> seedance-ready` 对照，再写稿。
- 前后台对白归属、落点、组号必须一致。
- 命中平台词风险时，只允许一对一等义安全转写，并记录替换。
- 若发现上游组无法在 `6-15秒` 内保戏成立，直接退回上游，不硬写。

## 输出路径
- `.codex/runtime/prompt/video-prompt-<集数>.md`
- `outputs/seedance-ready-<集数>.md`
- `.codex/runtime/reviews/review-video-prompt-<集数>.md`
- `.codex/runtime/replacements/equivalent-replacements-<集数>.md`（仅发生替换时）
