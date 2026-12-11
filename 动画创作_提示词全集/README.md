# 动画创作 · 提示词全集

> 提取自 `E:\清影动画创作`（PyInstaller 打包，后端 FastAPI + 前端 React）。
> 共 **108** 个提示词文件 / **441,070** 字。

## ★ 哪些提示词属于「智能漫剧」模块

侧边栏的 **智能漫剧**（路由 `/comic-studio`）就是本软件的 `Comic Studio`，
它从 `_internal\backend\resources\comic_studio_skills\` 加载技能包，
**本导出 108 个文件中有 96 个（418,711 字，占 95%）属于它**：

| 技能包 | 文件数 | 字数 | 作用 | 对应目录 |
|---|---|---|---|---|
| `film_storyboard` | 63 | 298,916 | 剧本→分镜→出视频全链路的生产规则 | `02_影视分镜技能（film_storyboard）/` |
| `webtoon` | 33 | 119,795 | 小说→条漫剧本改编（含 12 种题材库） | `03_条漫技能（webtoon）/` |

前端代码可交叉验证：`ComicMarkdown-*.js` 里按 `plot-breakdown`、`breakdown-aligner`、
`webtoon-aligner`、`hook-agent`、`segment-plan`、`seedance-ready` 等标识识别产物，
正对应 `webtoon/agents/` 与 `film_storyboard/skills/` 下的文件名。

## 另一个模块：小说 Agent（与智能漫剧无关）

`01_小说Agent提示词（Jinja2模板）/` 共 12 个文件 / 22,359 字，
来自 `backend\application\services\novel_agent\prompts\`，是**网文创作**流水线，
服务于「灵思创作」「小说改写」等入口，**不属于智能漫剧**。

## 与洛水2026的对比

| | 洛水2026 | 清影动画创作 |
|---|---|---|
| 提示词存储 | Python 编译模块（Nuitka）内硬编码 | **明文 `.md` / `.j2` 文件** |
| 是否加密 | 社区模板 Fernet 密文 | **不加密** |
| 组织形态 | 散落的提示词条目 | **技能包目录（agents / skills / docs）** |
| 前端是否内嵌 | 无 | **无**（已扫描验证） |
| 可扩展性 | 社区联网同步 | **可导入技能包**（`/comic-studio/skill-packages/import`） |

## 目录结构

```
清影动画创作_提示词全集/
├─ 01_小说Agent提示词（Jinja2模板）/
│   └─ novel_agent/                  12 个 /    22,359 字
├─ 02_影视分镜技能（film_storyboard）/
│   └─ 01_Agents角色/                   4 个 /     1,802 字
├─ 02_影视分镜技能（film_storyboard）/
│   └─ 02_Skills与模板/                 22 个 /    46,054 字
├─ 02_影视分镜技能（film_storyboard）/
│   └─ 03_规则与契约文档/                   24 个 /   202,997 字
├─ 02_影视分镜技能（film_storyboard）/
│   └─ 04_Seedance2.5官方指南/           13 个 /    48,063 字
├─ 03_条漫技能（webtoon）/
│   └─ 01_Agents角色/                   5 个 /    17,599 字
├─ 03_条漫技能（webtoon）/
│   └─ 02_Skill与题材库/                 27 个 /   100,776 字
├─ 03_条漫技能（webtoon）/
│   └─ 03_参考规则/                       1 个 /     1,420 字
├─ 索引.csv        全部文件一览（含所属模块/技能包/用途）
├─ manifest.json   机器可读清单
└─ README.md       本文件
```

## 各部分说明

### 01_小说Agent提示词（Jinja2模板）/novel_agent（12 个 / 22,359 字）

网文创作 Agent 流水线的 12 个环节提示词。带 Jinja2 变量（`{{ }}`），实际使用时由后端填充；`{% if %}` 为条件段落。

| 文件 | 用途 | 字符数 |
|---|---|---|
| `observer.j2` | 网文创作流水线 | 3,401 |
| `reflector.j2` | 网文创作流水线 | 2,479 |
| `auditor.j2` | 网文创作流水线 | 2,379 |
| `writer.j2` | 网文创作流水线 | 1,959 |
| `normalizer.j2` | 网文创作流水线 | 1,877 |
| `composer.j2` | 网文创作流水线 | 1,826 |
| `book_planner.j2` | 网文创作流水线 | 1,756 |
| `planner.j2` | 网文创作流水线 | 1,688 |
| `architect.j2` | 网文创作流水线 | 1,491 |
| `style_analyst.j2` | 网文创作流水线 | 1,432 |
| `radar.j2` | 网文创作流水线 | 1,308 |
| `reviser.j2` | 网文创作流水线 | 763 |

### 02_影视分镜技能（film_storyboard）/01_Agents角色（4 个 / 1,802 字）

分镜流水线的 Agent 定义（导演、分镜师、美术、动画）

| 文件 | 用途 | 字符数 |
|---|---|---|
| `animator.md` | 分镜生成规则 | 539 |
| `director.md` | 分镜生成规则 | 461 |
| `art-designer.md` | 分镜生成规则 | 426 |
| `storyboard-artist.md` | 分镜生成规则 | 376 |

### 02_影视分镜技能（film_storyboard）/02_Skills与模板（22 个 / 46,054 字）

各技能方法论 + 标准输出模板（分镜表、美术设计、动效、剪辑、评审评分卡）

| 文件 | 用途 | 字符数 |
|---|---|---|
| `film-storyboard-skill__segment-plan-template.md` | 分镜小节规划 | 5,965 |
| `editing-guide-skill__editing-guide-template.md` | 输出模板 | 4,806 |
| `animator-skill__seedance-ready-template.md` | 输出模板 | 4,418 |
| `art-design-skill__art-design-template.md` | 输出模板 | 4,052 |
| `film-storyboard-skill__director-analysis-template.md` | 输出模板 | 4,031 |
| `editing-guide-skill__editing-methodology.md` | 分镜生成规则 | 3,714 |
| `storyboard-review-skill__review-scorecard-template.md` | 输出模板 | 3,583 |
| `animator-skill__motion-prompt-methodology.md` | 分镜生成规则 | 2,638 |
| `animator-skill__motion-prompt-template.md` | 输出模板 | 2,186 |
| `film-storyboard-skill__asset-registry-template.md` | 输出模板 | 1,750 |
| `film-storyboard-skill__script-read-template.md` | 输出模板 | 1,710 |
| `film-storyboard-skill__SKILL.md` | 分镜生成规则 | 1,643 |
| `animator-skill__SKILL.md` | 分镜生成规则 | 1,410 |
| `art-design-skill__SKILL.md` | 分镜生成规则 | 1,117 |
| `storyboard-review-skill__SKILL.md` | 分镜生成规则 | 879 |
| `editing-guide-skill__SKILL.md` | 分镜生成规则 | 801 |
| `film-storyboard-skill__previs-template.md` | 输出模板 | 330 |
| `film-storyboard-skill__openai.yaml` | 分镜生成规则 | 215 |
| `storyboard-review-skill__openai.yaml` | 分镜生成规则 | 209 |
| `animator-skill__openai.yaml` | 分镜生成规则 | 200 |
| `art-design-skill__openai.yaml` | 分镜生成规则 | 200 |
| `editing-guide-skill__openai.yaml` | 分镜生成规则 | 197 |

### 02_影视分镜技能（film_storyboard）/03_规则与契约文档（24 个 / 202,997 字）

体量最大：生成规则、阶段契约、质量门禁、敏感词、动态提示词护栏等

| 文件 | 用途 | 字符数 |
|---|---|---|
| `rule-changelog.md` | 分镜生成规则 | 108,741 |
| `contracts-review.md` | 阶段契约与评审 | 19,502 |
| `contracts-stage.md` | 阶段契约与评审 | 14,691 |
| `dynamic-prompt-guardrails.md` | 分镜生成规则 | 12,032 |
| `seedance-ready-format.md` | 分镜生成规则 | 6,059 |
| `segment-plan-global-invariants.md` | 分镜小节规划 | 4,578 |
| `segment-planning.md` | 分镜小节规划 | 4,550 |
| `art-direction-3d-style.md` | 分镜生成规则 | 4,443 |
| `sensitive-words.md` | 分镜生成规则 | 3,650 |
| `prompt-genre-enhancement.md` | 分镜生成规则 | 3,562 |
| `motion-transition.md` | 分镜生成规则 | 3,212 |
| `process-governance.md` | 分镜生成规则 | 2,982 |
| `script-reading.md` | 分镜生成规则 | 2,938 |
| `stage-read-index.md` | 分镜生成规则 | 2,368 |
| `execution-routing.md` | 分镜生成规则 | 2,348 |
| `project-layout.md` | 分镜生成规则 | 1,335 |
| `quality-gates.md` | 分镜生成规则 | 950 |
| `operator-commands.md` | 分镜生成规则 | 943 |
| `segment-plan-routing.md` | 分镜小节规划 | 916 |
| `runtime-state.md` | 分镜生成规则 | 913 |
| `segment-plan-fill-rules.md` | 分镜小节规划 | 887 |
| `segment-plan-outline-rules.md` | 分镜小节规划 | 582 |
| `director-aesthetic-bible.md` | 分镜生成规则 | 426 |
| `market-story-amplification.md` | 分镜生成规则 | 389 |

### 02_影视分镜技能（film_storyboard）/04_Seedance2.5官方指南（13 个 / 48,063 字）

Seedance 2.5 提示词核心公式、资产路由、长视频时长、运镜情绪、官方示例

| 文件 | 用途 | 字符数 |
|---|---|---|
| `09-timed-script-prompter.md` | Seedance 视频提示词方法论 | 7,643 |
| `08-official-examples.md` | Seedance 视频提示词方法论 | 6,918 |
| `templates.md` | Seedance 视频提示词方法论 | 6,106 |
| `SKILL.md` | Seedance 视频提示词方法论 | 5,192 |
| `04-edit-extend-keyframe.md` | Seedance 视频提示词方法论 | 3,648 |
| `seedance-25-overrides.md` | Seedance 视频提示词方法论 | 3,610 |
| `05-advanced-playbook.md` | Seedance 视频提示词方法论 | 3,490 |
| `02-assets-routing.md` | Seedance 视频提示词方法论 | 3,276 |
| `03-long-video-timing.md` | Seedance 视频提示词方法论 | 1,958 |
| `01-core-formula.md` | Seedance 视频提示词方法论 | 1,881 |
| `06-camera-and-emotion.md` | Seedance 视频提示词方法论 | 1,843 |
| `07-checklist-and-limits.md` | Seedance 视频提示词方法论 | 1,372 |
| `README.md` | Seedance 视频提示词方法论 | 1,126 |

### 03_条漫技能（webtoon）/01_Agents角色（5 个 / 17,599 字）

条漫改编流水线的 Agent 定义（钩子、事件读取、故事图分析、对齐器）

| 文件 | 用途 | 字符数 |
|---|---|---|
| `hook-agent.md` | 钩子设计 | 5,366 |
| `webtoon-aligner.md` | 剧本对齐/审校 | 5,242 |
| `breakdown-aligner.md` | 剧情拆解 | 4,585 |
| `story-map-analyzer.md` | 条漫改编方法论 | 1,672 |
| `event-reader.md` | 条漫改编方法论 | 734 |

### 03_条漫技能（webtoon）/02_Skill与题材库（27 个 / 100,776 字）

条漫改编方法论 + 12 种题材适配库（重生/都市/玄幻/历史/灵异/年代…）

| 文件 | 用途 | 字符数 |
|---|---|---|
| `adapt-method.md` | 条漫改编方法论 | 18,033 |
| `output-style.md` | 条漫改编方法论 | 14,508 |
| `examples__rewrite-guide.md` | 条漫改编方法论 | 9,821 |
| `adapt-types__lishi.md` | 题材适配（lishi） | 7,109 |
| `SKILL.md` | 条漫改编方法论 | 6,372 |
| `adapt-types__xiangcun.md` | 题材适配（xiangcun） | 4,973 |
| `manju-friendly-writing.md` | 条漫改编方法论 | 4,483 |
| `adapt-types__lingyi.md` | 题材适配（lingyi） | 3,928 |
| `templates__plot-breakdown-template.md` | 剧情拆解 | 3,852 |
| `adapt-types__niandai.md` | 题材适配（niandai） | 3,747 |
| `adapt-types__chongsheng.md` | 题材适配（chongsheng） | 3,178 |
| `advance-techniques.md` | 条漫改编方法论 | 3,133 |
| `examples__script-example.md` | 条漫改编方法论 | 2,045 |
| `templates__story-map-template.md` | 条漫改编方法论 | 1,881 |
| `templates__story-map-delta-schema.md` | 条漫改编方法论 | 1,858 |
| `adapt-ops__summary.md` | 条漫改编方法论 | 1,687 |
| `templates__script-template.md` | 条漫改编方法论 | 1,528 |
| `manju-feasibility.md` | 条漫改编方法论 | 1,363 |
| `adapt-ops__characters.md` | 条漫改编方法论 | 1,161 |
| `adapt-types__youxi.md` | 题材适配（youxi） | 1,027 |
| `adapt-types__wuxian.md` | 题材适配（wuxian） | 981 |
| `adapt-types__xitong.md` | 题材适配（xitong） | 879 |
| `adapt-types__xuanhuan.md` | 题材适配（xuanhuan） | 783 |
| `adapt-types__dushi.md` | 题材适配（dushi） | 778 |
| `adapt-types__yanqing.md` | 题材适配（yanqing） | 745 |
| `adapt-types__kehuan.md` | 题材适配（kehuan） | 476 |
| `adapt-types__xuanyi.md` | 题材适配（xuanyi） | 447 |

### 03_条漫技能（webtoon）/03_参考规则（1 个 / 1,420 字）

条漫参考规则

| 文件 | 用途 | 字符数 |
|---|---|---|
| `reference-rules.md` | 条漫改编方法论 | 1,420 |

## 文件格式

每个文件开头 4~6 行 `#` 注释为元信息（标题、说明、依赖技能、源路径、字符数），
之后 `====` 分隔线以下是**原文件原样内容**。

### 关于 Jinja2 模板（01 目录）

- `{{ 变量名 }}` — 运行时替换为实际内容（如 `{{ architect_plan }}`、`{{ target_words }}`）
- `{% if 条件 %} ... {% endif %}` — 条件段落，条件不成立时整段不发送

## 验证记录

| 检查项 | 方法 | 结果 |
|---|---|---|
| 源文件覆盖 | 逐文件比对 `backend` 下所有 `.md`/`.j2`/`.yaml` | **108/108，零遗漏** |
| 主程序 exe 是否有硬编码提示词 | 扫描 25.7MB exe 找长中文串 | **0 个**（仅 3.9 万字节位置含中文，无长串） |
| 前端 bundle 是否内嵌提示词 | 扫描全部 `.js`（含 497KB / 464KB 大包） | **0 个** |
| `data\` 目录 | 遍历 | 仅音频/视频/临时文件 |
| `sidecars\` / `runtime\` | 遍历 | ffmpeg、超分模型，无提示词 |
| `AGENTS.md` / `.codex/skills/` | 全盘查找 | **安装包内不存在**（是技能包开发侧的引用） |

## 关于「还有没有更多提示词」

后端提供 `POST /comic-studio/skill-packages/import` 接口，支持**运行时导入额外技能包**。
前端也出现了 `comic-harness-skill`、`comic-official-skill`、`actiongrid-skill`、
`storyboard-export-skill` 等技能标识。

但**磁盘上已安装的只有内置的 `film_storyboard` 与 `webtoon` 两套**（全盘搜 `SKILL.md` 仅命中这两处）。
其余技能属可选/在线包，需要用户在软件内导入才会落盘。
如果你在软件里导入过技能包，重新运行 `E:\DSH\ls_extract\qy_export.py` 即可把它们一并提取。