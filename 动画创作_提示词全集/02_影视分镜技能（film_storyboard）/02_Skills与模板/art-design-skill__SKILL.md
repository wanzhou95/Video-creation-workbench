# 清影动画创作 · art-design-skill
# 说明: 服化道设计技能。基于剧本与前链产物输出可执行视觉设定。
# 源文件: _internal\backend\resources\comic_studio_skills\film_storyboard\skills\art-design-skill\SKILL.md
# 字符数: 1117
==========================================================================

---
name: art-design-skill
description: 服化道设计技能。基于剧本与前链产物输出可执行视觉设定。
---

# art-design-skill

## 定位
- 负责 `outputs/art-design-<集数>.md`。
- 给 `register` 与 `prompt/motion` 提供稳定视觉锚点，不负责改戏。
- 若规则冲突，以 `AGENTS.md` 为准。

## 必读文件
- `AGENTS.md`
- `.codex/docs/contracts-stage.md`
- `.codex/docs/contracts-review.md`（仅审核、放行时必读）
- `.codex/docs/art-direction-3d-style.md`
- `.codex/docs/director-aesthetic-bible.md`
- `.codex/docs/sensitive-words.md`
- 对应模板文件

## 必需输入
- `script/Episode-<集数>.md`
- `.codex/runtime/artifacts/script-read-<集数>.md`
- `outputs/director-analysis-<集数>.md`
- `.codex/runtime/artifacts/segment-plan-<集数>.md`
- `.codex/runtime/artifacts/previs-<集数>.md`（若已触发）
- 最近有效历史 `outputs/art-design-<集数>.md`（若存在）
- 最近有效历史 `.codex/runtime/artifacts/asset-registry-<集数>.md`（若存在）

## 执行原则
- 先锁视觉基线，再写角色、场景、道具与材质光影。
- 场景图必须服从 `4宫格4视角` 和院落类拓扑硬约束。
- 关键道具必须锁定固定摆位或动作绑定位。
- 视觉记忆点只能增强原戏，不新增独立剧情事实。
- 若历史 `art-design/asset-registry` 已存在同一角色、场景或道具，默认先判 `复用`；只有明确命中服装、损伤、脏污、潮湿、季节或情境差异时才判 `变体`。
- 同一视觉身份不得因“本集首次完整展开描述”回标 `新增`。
- 命中 `复用/变体` 时，必须写清继承依据；命中 `变体` 时，必须补写“与原版差异”，供 `register` 续接版本链。

## 输出路径
- `outputs/art-design-<集数>.md`
