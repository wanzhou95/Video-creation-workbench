# 清影动画创作 · review-scorecard-template
# 源文件: _internal\backend\resources\comic_studio_skills\film_storyboard\skills\storyboard-review-skill\templates\review-scorecard-template.md
# 字符数: 3583
==========================================================================

﻿# 审核评分卡模板（增强版）

## 审核元信息
- 审核人agentId：`<当前真实agentId>`
- 被审文件：`<path>`
- 被审文件SHA256：`<64位十六进制>`
- 审核时间（ISO8601）：`2026-03-04T12:00:00+08:00`
- 审核环节：`script-read|director-analysis|segment-plan|previs|art-design|register|prompt|editing-guide`
- 平台：`Seedance|Jimeng|NanoBanana|Generic`（`prompt` 阶段必填，并与后检 JSON 一致）
- 无等义替换：`是|否`（`prompt` 阶段必填；若为 `否`，必须存在 `equivalent-replacements-<集数>.md`）

## 审核边界（强制）
- `【被审文件】` 是唯一正文判定真源。
- `【补充上下文】`、原始剧本、上游稿、历史失败稿、示例句只用于核对事实、归属、结果链与上游约束，不得直接当作正文违规证据。
- 若判定“残留旧词 / 未完成等义转写 / replacements 不一致”，必须在审核正文中指出该问题在 `【被审文件】` 的具体字段、证据ID、段号、组号或原文位置；不得只引用补充上下文。
- 若判定“同一替换映射在正文多处口径不一致”，必须一次性列出 `【被审文件】` 内所有直接耦合位置，并在 `优先级修复表` 与 `局部修复范围（机器）` 中同步列全；不得拆成多轮滴答式报错。
- 若判定“`Dxx` 已拆开而 `E` 仍压成单条”或“不同分表对同一结果写成不同口径”，必须在审核正文中同时列出成对位置，并说明为何会影响下游继承。

## 评分结果
- 业务审：`PASS|FAIL`
- 合规审：`PASS|FAIL`
- 业务分：`0-100`

## 分维度评分（1-10）
| 维度 | 分数 | 证据 | 备注 |
|---|---|---|---|
| 一致性（对上游锚点） |  |  |  |
| 可执行性（动作/镜头/时长） |  |  |  |
| 连续性（空间/朝向/状态） |  |  |  |
| 表演与情绪准确性 |  |  |  |
| 合规性（平台红线） |  |  |  |

## 逐条比对
1. 规则条目：`PASS|FAIL`（证据）
2. 规则条目：`PASS|FAIL`（证据）
3. 规则条目：`PASS|FAIL`（证据）

## 脑内预演
- 预演结论：`<可执行/不可执行>`
- 主要风险：`<列表>`
- 风险触发位置：`<段号/组号/时间片>`

## 优先级修复表
| 优先级 | 问题 | 修复建议 | 责任环节 |
|---|---|---|---|
| P0 | 示例问题 | 示例修复 | prompt |

## 市场化增强专项复核（适用于 `director-analysis` / `segment-plan` / `prompt` / `editing-guide`）
- 只增不改：`PASS|FAIL`
- 原台词与独白零删减（若有合规转写，仅限平台词一对一降敏）：`PASS|FAIL`
- 新增补强未改变信息归属与事件事实：`PASS|FAIL`
- 钩子/名场面/角色记忆点已落实为可执行内容：`PASS|FAIL`
- 证据与落点：`<字段/段号/组号/时间片>`

## 导演审美专项复核（适用于 `director-analysis` / `segment-plan` / `art-design` / `prompt` / `editing-guide`）
- 首组钩子在 `0-3秒` 内成立：`PASS|FAIL`
- 峰值已区分“峰前蓄压 / 峰值落锤 / 峰后余波”：`PASS|FAIL`
- 尾组存在尾钩或有效余波：`PASS|FAIL`
- 角色记忆点已落成可拍动作与镜头承载：`PASS|FAIL`
- 功能镜头使用按剧本触发，而非模板平均分配：`PASS|FAIL`
- 静压镜头不是空镜拖时长：`PASS|FAIL`
- 空镜/环境镜头只承担空间建立/压差切换/余波/缓冲，不替代人物反应和结果：`PASS|FAIL`
- 反应镜头明确指出受击者变化：`PASS|FAIL`
- 未使用抽象审美词替代镜头与表演：`PASS|FAIL`
- 证据与落点：`<字段/段号/组号/时间片/设定锚点>`

## 剧本细节继承专项复核（适用于 `script-read` / `director-analysis` / `segment-plan` / `prompt` / `editing-guide`）
- 证据提取完整：`PASS|FAIL`
- `证据ID` 可追溯：`PASS|FAIL`
- 易漏细节未被摘要吞掉：`PASS|FAIL`
- 结果链未跳步：`PASS|FAIL`
- 对动态提示词与剪辑均有可执行价值：`PASS|FAIL`
- 证据与落点：`<证据ID/段号/组号/时间片/秒点>`

## Segment-plan 阶段附加校验（仅当审核环节=`segment-plan`）
- `总时长` 与各段时长求和一致：`PASS|FAIL`
- `台词字数/安全时长` 与段时长口径一致，未复用旧值：`PASS|FAIL`
- 时长判断覆盖对白/独白 + 动作/表情/反应 + 结果/转场负载：`PASS|FAIL`
- 未以固定整集总秒数或“对白未超上限”替代时长判断：`PASS|FAIL`
- 证据与落点：`<段号/字段/求和结果/秒点>`

## Seedance 写法专项复核（适用于 `prompt` 与存在 `seedance-ready` 的执行稿）
- 导演式叙事整句：`PASS|FAIL`
- 运镜具体到方向/路径、目标、速度/力度：`PASS|FAIL`
- 动作为可见物理动作：`PASS|FAIL`
- 变化优先，未重复静态描述：`PASS|FAIL`
- 以正向约束为主：`PASS|FAIL`
- 证据与落点：`<组号/时间片>`

## Prompt 阶段附加校验（仅当审核环节=`prompt`）
- `video-prompt`：`存在/非空`
- `check-video-prompt-<集数>.json.error_count`：`0`
- `continuity_score`：`>=80`
- `performance_score`：`>=80`
- `upstream_anchor_score`：`>=80`
- `key_segment_score`：`>=80`
- `platform` 与审核声明一致：`PASS|FAIL`
- 关键段（峰前/峰值/峰后）表演锚点完整：`PASS|FAIL`
- `@素材` 用途与强约束完整：`PASS|FAIL`
- `asset-registry` 版本锚点完整（资产ID/版本号/版本状态/上一版本ID/变更原因）：`PASS|FAIL`
- `seedance-ready` 与后台执行版说话人/对白落点一致：`PASS|FAIL`
- `check-seedance-ready-<集数>.json` 路径与 SHA 绑定正确：`PASS|FAIL`

## Art-design 阶段附加校验（仅当审核环节=`art-design`）
- 人物提示词包含“AI虚构角色脸”约束：`PASS|FAIL`
- 人物提示词包含“非真人摄影脸”约束：`PASS|FAIL`
- 人物提示词包含“非名人/公众人物拟合”约束：`PASS|FAIL`
- 全文未出现真人/名人拟合高危词：`PASS|FAIL`

## Editing-guide 阶段附加校验（仅当审核环节=`editing-guide`）
- `剧本细节保留清单` 存在且非空：`PASS|FAIL`
- 来源证据ID可追溯到 `script-read`：`PASS|FAIL`
- 不可剪碎动作/停顿/反应/结果点已落到具体组号或秒点：`PASS|FAIL`
- 未用剪辑建议改写剧情事实、对白归属或结果链：`PASS|FAIL`
- 组数与 `seedance-ready` / `video-prompt` 一致：`PASS|FAIL`

## 一票否决项命中
- 是否命中：`是|否`
- 命中项：`<列表>`

## 唯一结论行
`PASS ...` 或 `FAIL ...`
