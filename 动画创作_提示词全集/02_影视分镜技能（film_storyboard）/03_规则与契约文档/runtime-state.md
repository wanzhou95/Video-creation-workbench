# 清影动画创作 · runtime-state
# 源文件: _internal\backend\resources\comic_studio_skills\film_storyboard\docs\runtime-state.md
# 字符数: 913
==========================================================================

# 运行时状态

> 本文件承接 `.agent-state.json` 的结构、补建、自愈、切集与平台字段规则；业务门禁仍以 `AGENTS.md` 为准。

状态文件：`.agent-state.json`

```json
{
  "episode": "01",
  "platform": "Seedance",
  "agents": {
    "director": "<agentId>",
    "storyboard_artist": "<agentId>",
    "art_designer": "<agentId>",
    "animator": "<agentId>",
    "editor": "<agentId>"
  }
}
```

规则：
1. 同一集首次调用时创建并写入。
2. 当前集启动时若 `.agent-state.json` 缺失、为空、损坏或缺少当前角色键，必须在本轮自动补建最小可用状态并继续推进；不得把“缺少状态文件”本身作为对外 `BLOCKED` 理由。
3. 同一集后续调用优先 `resume`；`resume_agent` 不可恢复时，允许同角色重建并回写 `agents.<role>`。
4. 新集只允许在用户明确确认“切集”后更新 `episode` 并重置 `agents`；若 `episode` 不一致且上一集未完成，禁止覆盖并提示冲突。
5. 自动补建时，`episode` 必须写当前集，`agents` 至少补齐当前主链所需角色；`platform` 优先写当前已知平台，若用户尚未切换平台则沿用当前项目默认平台。
6. `platform` 为 `prompt/motion` 阶段必填；允许值仅为 `Seedance` / `Jimeng` / `NanoBanana` / `Generic`。
7. `Generic` 仅在用户明确指定“通用平台/未定平台”时可用，默认不得代替已知目标平台；当 `platform=Generic` 时，必须同时写 `platform_generic_confirmed=true`。
