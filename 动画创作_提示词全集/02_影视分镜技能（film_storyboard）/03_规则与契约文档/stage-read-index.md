# 清影动画创作 · stage-read-index
# 源文件: _internal\backend\resources\comic_studio_skills\film_storyboard\docs\stage-read-index.md
# 字符数: 2368
==========================================================================

# 阶段必读索引

> 通用治理文件：`AGENTS.md` 与 `.codex/docs/contracts-stage.md` 用于总口径与人工追溯；正文生成默认只读取本表“必读”列，且仅在显式触发审核时再读 `.codex/docs/contracts-review.md`。

| 环节 | 必读 | 按需补充 |
|---|---|---|
| `script-read` | `.codex/docs/script-reading.md`、`.codex/docs/sensitive-words.md`、`script/Episode-<集数>.md` | 无 |
| `director-analysis` | `.codex/runtime/artifacts/script-read-<集数>.md`、`.codex/docs/sensitive-words.md` | 无 |
| `segment-plan` | `.codex/docs/segment-plan-global-invariants.md`、`.codex/docs/segment-plan-routing.md`、`.codex/runtime/artifacts/script-read-<集数>.md`、`outputs/director-analysis-<集数>.md` | 骨架阶段追加 `.codex/docs/segment-plan-outline-rules.md`；补全/返工阶段追加 `.codex/docs/segment-plan-fill-rules.md` |
| `previs` | `.codex/runtime/artifacts/segment-plan-<集数>.md`、`outputs/director-analysis-<集数>.md` | 无 |
| `art-design` | `.codex/docs/art-direction-3d-style.md`、`.codex/runtime/artifacts/script-read-<集数>.md`、`outputs/director-analysis-<集数>.md`、`.codex/runtime/artifacts/segment-plan-<集数>.md`、最近有效历史 `outputs/art-design-<集数>.md`（若存在）、最近有效历史 `.codex/runtime/artifacts/asset-registry-<集数>.md`（若存在） | 无 |
| `register` | `assets/`、`.codex/runtime/artifacts/segment-plan-<集数>.md`、`outputs/art-design-<集数>.md`、最近有效历史 `.codex/runtime/artifacts/asset-registry-<集数>.md`（若存在） | 无 |
| `prompt` | `.codex/docs/dynamic-prompt-guardrails.md`、`.codex/docs/seedance-ready-format.md`、`.codex/docs/seedance-prompt-craft.md`、`.codex/docs/prompt-genre-enhancement.md`、`script/Episode-<集数>.md`、`.codex/runtime/artifacts/script-read-<集数>.md`、`outputs/director-analysis-<集数>.md`、`.codex/runtime/artifacts/segment-plan-<集数>.md`、`outputs/art-design-<集数>.md`、`.codex/runtime/artifacts/asset-registry-<集数>.md` | `.codex/docs/motion-transition.md`、可选后台审计稿 `video-prompt` |
| `editing-guide` | `.codex/docs/sensitive-words.md`、`.codex/runtime/artifacts/script-read-<集数>.md`、`outputs/seedance-ready-<集数>.md`、`script/Episode-<集数>.md` | `.codex/docs/motion-transition.md` |

约束：
- `director-analysis` 当前定位是前置风险约束层，不再默认读取市场化增强或导演审美长文。
- `previs` 与 `art-design` 主正文生成同样不再默认读取 `director-aesthetic-bible`，避免把长文审美说明再次塞回主链。
- `art-design` 若存在最近有效历史 `art-design/asset-registry`，必须显式据此判定 `新增/复用/变体`，不得把跨集已存在角色或场景重新写成 `新增`。
- `register` 若存在最近有效历史 `asset-registry`，必须显式延续资产身份与版本链，不得把跨集既有资产重置为新的 `v01`。
- `prompt` 主流程默认只生成 `seedance-ready`；`video-prompt` 仅在显式审计/排错时读取。
- `segment-plan` 与 `register` 主流程不再默认触发 `review`。
