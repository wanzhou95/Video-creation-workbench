# 清影动画创作 · project-layout
# 源文件: _internal\backend\resources\comic_studio_skills\film_storyboard\docs\project-layout.md
# 字符数: 1335
==========================================================================

# 项目文件结构

> 下列目录树为当前标准结构与校验基线；允许新增非冲突辅助文件，但不得缺失本树已声明的强约束目录与关键文件。

```text
project/
├── assets/
│   ├── character-prompts.md（跨集累计，可选）
│   └── scene-prompts.md（跨集累计，可选）
├── script/
├── outputs/
│   ├── director-analysis-<集数>.md
│   ├── art-design-<集数>.md
│   ├── seedance-ready-<集数>.md
│   ├── editing-guide-<集数>.md
├── .agent-state.json
├── AGENTS.md
└── .codex/
    ├── agents/
    ├── docs/
    ├── runtime/
    │   ├── artifacts/
    │   │   ├── script-read-<集数>.md
    │   │   ├── segment-plan-<集数>.md
    │   │   ├── previs-<集数>.md
    │   │   └── asset-registry-<集数>.md
    │   ├── prompt/
    │   │   └── video-prompt-<集数>.md
    │   ├── reviews/
    │   ├── checks/
    │   ├── replacements/
    │   ├── replay/
    │   ├── retry/
    │   ├── feedback/
    │   ├── pipeline/
    │   ├── logs/
    │   ├── incidents/
    │   ├── maintenance/
    │   │   └── *-<集数>.prompt.txt（运行时自动生成，可覆盖，不是输入真源）
    │   └── metrics/
    ├── _runtime-host/
    │   ├── scratch/
    │   ├── logs/
    │   └── maintenance/
    │       └── *-<集数>.prompt.txt（仅当当前执行身份对 `.codex/runtime/*` 拒写时作为 host-writable mirror 使用）
    └── skills/
```

补充目录（`segment-plan` 双路线对照兜底）：
- `.codex/runtime/candidates/segment-plan-<集数>.fallback.md`
- `.codex/runtime/compare/segment-plan-<集数>.dual-route.md`
- `.codex/runtime/compare/segment-plan-<集数>.dual-route.json`
