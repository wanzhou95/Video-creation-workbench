# 清影动画创作 · editing-guide-skill
# 说明: 剪辑指南生成技能。基于 `seedance-ready` 与剧本输出可执行卡点、音效、BGM 与强化建议。
# 源文件: _internal\backend\resources\comic_studio_skills\film_storyboard\skills\editing-guide-skill\SKILL.md
# 字符数: 801
==========================================================================

---
name: editing-guide-skill
description: 剪辑指南生成技能。基于 `seedance-ready` 与剧本输出可执行卡点、音效、BGM 与强化建议。
---

# editing-guide-skill

## 定位
- 负责 `outputs/editing-guide-<集数>.md`。
- 只强化呈现，不改剧情事实、角色关系与原台词归属。
- 规则冲突时以 `AGENTS.md` 为准。

## 必读文件
- `AGENTS.md`
- `.codex/docs/contracts-stage.md`
- `.codex/docs/contracts-review.md`
- `.codex/docs/market-story-amplification.md`
- `.codex/docs/director-aesthetic-bible.md`
- `.codex/docs/seedance-prompt-craft.md`
- `.codex/docs/motion-transition.md`
- `.codex/skills/editing-guide-skill/editing-methodology.md`

## 必需输入
- `outputs/seedance-ready-<集数>.md`
- `script/Episode-<集数>.md`
- `.codex/runtime/artifacts/script-read-<集数>.md`

## 执行原则
- 只消费合法执行稿；若上游组时长、对白落点或节奏不合法，直接退回。
- 卡点、音效、BGM 必须和上游对白、动作、反应、余波对位。
- 不新增剧情，不替上游兜底改写。

## 输出路径
- `outputs/editing-guide-<集数>.md`
