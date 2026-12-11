# 清影动画创作 · film-storyboard-skill
# 说明: 影视分镜前链技能。负责 script-read、director-analysis、segment-plan、art-design、register，previs 为可选增强。
# 源文件: _internal\backend\resources\comic_studio_skills\film_storyboard\skills\film-storyboard-skill\SKILL.md
# 字符数: 1643
==========================================================================

---
name: film-storyboard-skill
description: 影视分镜前链技能。负责 script-read、director-analysis、segment-plan、art-design、register，previs 为可选增强。
---

# film-storyboard-skill

## 定位
- 负责前链主产物：`script-read`、`director-analysis`、`segment-plan`、`art-design`、`register`。
- 目标是给 `prompt/motion` 和 `editing-guide` 提供稳定、可追溯、可执行的上游约束。
- 若规则冲突，以 `AGENTS.md` 为唯一真源。

## 必读文件
- `AGENTS.md`
- `.codex/docs/contracts-stage.md`
- `.codex/docs/contracts-review.md`（仅在审核、放行、回看时必读）
- `.codex/docs/script-reading.md`
- `.codex/docs/segment-planning.md`
- `.codex/docs/market-story-amplification.md`
- `.codex/docs/director-aesthetic-bible.md`
- `.codex/docs/art-direction-3d-style.md`（仅 `art-design` 必读）
- `script/Episode-<集数>.md`
- 对应运行时产物与模板文件

## 阶段读法
- `script-read`：读 `AGENTS.md`、`contracts-stage.md`、`script-reading.md`、剧本。
- `director-analysis`：再加读 `script-read` 产物、`market-story-amplification.md`、`director-aesthetic-bible.md`。
- `segment-plan`：再加读 `director-analysis` 产物、`segment-planning.md`。
- `art-design`：再加读 `art-direction-3d-style.md` 与 `segment-plan`。
- `register`：再加读 `assets/`、`art-design`。
- `previs`：只在用户明确要求或复杂调度需要时触发。

## 执行原则
- 只增不改，不改剧本关系、动机、事实与结论。
- 关键对白、动作、反应、结果链必须可追溯到剧本或 `script-read`。
- `director-analysis` 只做风险锚定，不提前锁死正式 `Gxx`。
- `segment-plan` 必须按剧本原始顺序切段，不得先做结构分章再回套内容。
- `art-design` 只负责视觉锁定，不反向改戏。
- `register` 缺实图时保留 `待生成/待上传` 占位并完成身份、版本链和逐组映射；实图门禁在后续资产生成/视频提交阶段执行。

## 输出路径
- `.codex/runtime/artifacts/script-read-<集数>.md`
- `outputs/director-analysis-<集数>.md`
- `.codex/runtime/artifacts/segment-plan-<集数>.md`
- `outputs/art-design-<集数>.md`
- `.codex/runtime/artifacts/asset-registry-<集数>.md`
- `.codex/runtime/artifacts/previs-<集数>.md`
