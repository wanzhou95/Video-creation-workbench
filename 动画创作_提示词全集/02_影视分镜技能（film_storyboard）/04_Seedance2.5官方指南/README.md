# 清影动画创作 · README
# 源文件: _internal\backend\resources\comic_studio_skills\film_storyboard\seedance-2.5\README.md
# 字符数: 1126
==========================================================================

# Seedance 2.5 提示词覆盖层

本目录只在工作区视频模型为 `doubao-seedance-2-5` 时被读取；Seedance 2.0 工作区完全不加载，
`film_storyboard/docs/` 与 `film_storyboard/skills/` 下的 2.0 规则保持原样（一字不改）。

## 目录结构

| 路径 | 内容 | 来源 |
|---|---|---|
| `docs/seedance-25-overrides.md` | 2.5 覆盖规则：6-30 秒阶段法、审核档位适配、素材上限 30/10/10、职责句式、时间结构、语速口径 | 本项目桥接（依据官方指南） |
| `official-guide/` | 字节官方《Seedance 2.5 提示词指南》可执行版全套（SKILL + 01-09 + templates） | 官方指南收录（2026-08-05 校准） |
| `scripts/validate_prompt.py` | 提示词确定性机检：素材职责缺失、时间区间重叠/跳空、模糊词、符号统计 | 官方指南配套脚本 |

## 加载机制

- `comic_storyboard_prompt_runtime.build_storyboard_stage_messages` 在
  `workspace_seedance_capability(workspace).tier == "seedance-2.5"` 时，把
  `docs/seedance-25-overrides.md` 追加到 segment-plan / seedance-ready 提示词末尾。
- 覆盖语义：overrides 条款覆盖基础规则中冲突的数字与判定；未提及条款沿用基础规则。
- 读取走 `read_film_storyboard_reference("seedance-2.5/docs/...")`，与既有资源同一条链路。

## 变更记录

- 2026-08-08 新建覆盖层。不修改任何 2.0 规则文件；`rule-changelog.md` 属 2.0 文档链，
  按「2.0 冻结」约定不追加，2.5 侧变更记录在本 README。

## 待实拍校准（上线前必须验证）

1. 人物栏 `[图1=角色名]` 绑定语法在 2.5 下的人物一致性表现（错了不报错、只画得不像）。
2. 语速口径：本项目 5-6 字/秒 vs 官方速查 3-4 字/秒，用 2.5 实拍数据定夺。
3. 15-30 秒长组的阶段法产出质量：先拍几组 20-30 秒高负载戏验证再放量。
