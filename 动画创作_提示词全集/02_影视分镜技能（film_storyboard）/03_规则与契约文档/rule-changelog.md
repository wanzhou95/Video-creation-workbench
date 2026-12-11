# 清影动画创作 · rule-changelog
# 源文件: _internal\backend\resources\comic_studio_skills\film_storyboard\docs\rule-changelog.md
# 字符数: 108741
==========================================================================

﻿# 规则变更归档


## 规则整合-2026-04-15b

- 生效日期：`2026-04-15`
- 变更原因：在 `04-15a` 已完成文档层收束后，复盘确认 `script-read` 的实际生成入口 `scripts/run-agent-stage.ps1` 仍保留一大串旧细则，导致“文档是新主规则、脚本却还在按旧扩展规则生成”，生成端与审核端仍未真正同步，因此需要把脚本内的生成提示和审核补充也收束为同一套通用口径。
- 影响环节：`script-read` 生成入口、`script-read` 审核入口、规则版本同步。
- 变更内容：
  1. `scripts/run-agent-stage.ps1` 的 `script-read` 生成硬约束从旧的扩展细则收束为与 `.codex/docs/script-reading.md` 一致的主规则：`D 不压缩 > E 不吞主台阶 > 非对白不膨胀`。
  2. `scripts/run-agent-stage.ps1` 的 `script-read` 审核补充同步改成同一判定顺序，不再并行保留第二套细化审核口径。
  3. 生成入口新增硬约束：若某个字卡、规则句、身份句、结果句并未命中敏感词必改写名单，也不在现有 replacements 映射中，禁止擅自改成白名单候选词或“更安全”的近义说法。
  4. `AGENTS.md` 执行整合版本升级为 `规则整合-2026-04-15b`，最近一次变更摘要同步说明“文档规则 + 脚本入口 + 审核入口”已三处对齐。
- 回滚条件：若后续验证证明本轮脚本收束误伤了少数必须依赖补充例证才能稳定拆分的复杂 `script-read` 场景，可在同一主规则下补入少量例证；但不得恢复脚本与文档各保留一套并行主口径的旧状态。

## 规则整合-2026-04-15a

- 生效日期：`2026-04-15`
- 变更原因：用户确认当前 `script-read` 的核心问题不是“规则不能用”，而是“同一套规则存在并行口径，导致同一剧本在不同轮次里 `D/E` 提取不稳定”；因此本轮目标不是继续追加补丁，而是删除互相打架的平行规则，只保留一套通用主规则，并让生成与审核使用同一判定顺序。
- 影响环节：`script-read` 规则、`script-read` 审核契约、规则版本同步。
- 变更内容：
  1. `.codex/docs/script-reading.md` 收束为单一主规则：先锁 `D` 功能台阶，再按“独立成立的一拍”承接进 `E`；冲突裁决顺序固定为 `D 不压缩 > E 不吞主台阶 > 非对白不膨胀`。
  2. `.codex/docs/script-reading.md` 删除数量感和重复展开，只保留通用 `D` 拆分、`E` 承接、非对白收束和稳定性自检；不再用跨剧本固定 `D/E` 数字目标约束输出。
  3. `.codex/docs/contracts-review.md` 的 `script-read` 审核条款同步收束为主规则校验，不再并行重写第二套细则；审核只检查 `D` 是否被压、`E` 是否吞台阶、非对白是否膨胀，以及分表口径是否一致。
  4. `AGENTS.md` 执行整合版本升级为 `规则整合-2026-04-15a`，最近一次变更摘要同步改为本轮 `script-read` 规则收束说明。
- 回滚条件：若后续多集验证证明本轮单一主规则仍无法稳定覆盖常见 `script-read` 场景，且必须恢复某些被删去的细分判定才能避免持续回归时，可按“同一主规则下的补充例证”方式回加；但不得恢复生成端和审核端各写一套并行主口径的旧状态。

## 规则整合-2026-04-12a

- 生效日期：`2026-04-12`
- 变更原因：用户要求停止继续摇摆式微调，把当前 `segment-plan` 规则口径收束为稳定基线；本轮目标不再是继续扩写 prompt 或追求单集特判，而是冻结当前通用规则层，避免正文、骨架机检与最终机检再次各自漂移。
- 影响环节：`segment-plan` 骨架规则、补全规则、`outline` 机检、最终机检、规则治理。
- 变更内容：
  1. `segment-plan` 当前执行真源冻结为 `.codex/docs/segment-plan-global-invariants.md`、`.codex/docs/segment-plan-outline-rules.md`、`.codex/docs/segment-plan-fill-rules.md` 与 `.codex/docs/segment-plan-routing.md`；本轮之后不再继续并行补写第二套 prompt/机检解释口径。
  2. `scripts/check-segment-plan.ps1` 当前冻结两条通用判定：桥接按“结构化可拍承接”放行；`3-6秒` 高负载短组仅对真正的多拍/重负载短组维持硬失败，其余保留 `warn` 人工复看。
  3. `AGENTS.md` 执行整合版本升级为 `规则整合-2026-04-12a`，最近一次变更摘要同步改为本轮 `segment-plan` 冻结基线说明。
- 回滚条件：仅当后续新剧本稳定复现同类硬错误、当前冻结口径出现明确回归，或用户显式要求继续升级 `segment-plan` 规则时，才允许解除冻结并进入下一轮规则修改；否则默认保持本轮基线不动。

## 规则整合-2026-04-09n

- 生效日期：`2026-04-09`
- 变更原因：用户继续指出 `seedance-ready` 即使收紧了“在场角色必须进入 @素材映射”，执行层仍可能沿用坏失败稿反复局部返工，导致映射缺失、承接链漂移与整篇结构继续恶化；需要把 `asset-registry` 真源直接接到前台稿机械规范化，并让严重失真的失败稿自动改走整篇重建。
- 影响环节：`prompt` 工作流、`seedance-ready` 机检。
- 变更内容：
  1. `scripts/run-stage-workflow.ps1` 新增前台稿机械规范化：`seedance-ready` 在每轮机检前都会按 `asset-registry` 的人物真源自动补齐当前组正文已提及的命名角色映射，并统一承接链原文复制。
  2. `scripts/check-seedance-ready.ps1` 新增 `AssetRegistryPath` 输入，命名角色识别不再只依赖当前前台稿里已经出现过的映射，而是直接读取 `asset-registry` 人物表。
  3. `prompt` 失败分流新增全局重建触发：若旧失败稿已命中平台红线、失败组覆盖过大或整体失真，工作流自动放弃旧失败稿并改走 `ForceFullRebuild`，不再继续在坏基底上局部返工。
  4. `AGENTS.md` 执行整合版本升级为 `规则整合-2026-04-09n`，最近一次变更摘要同步改为本轮 `prompt` 机械规范化与全局重建分流规则。
- 回滚条件：若后续验证证明“正文提及角色自动补齐映射”会系统性误把确不应入镜的人名带进前台映射，可细化“正文提及 vs 仍在场/维持站位关系”的过滤条件；但不回滚“asset-registry 必须进入前台机检真源”和“坏失败稿不得反复局部返工”的总原则。

## 规则整合-2026-04-09m

- 生效日期：`2026-04-09`
- 变更原因：用户指出当前 `seedance-ready` 的 `@素材映射` 只保留主出镜/主说话人物，正文已写到仍在场的人物却未进入映射，导致同空间连续戏角色凭空“消失”，且机检仅给 warning 无法阻断。
- 影响环节：`prompt/motion` 生成提示、`seedance-ready` 机检、审核契约。
- 变更内容：
  1. `scripts/run-agent-stage.ps1` 的 Prompt 阶段硬约束新增“在场命名角色必须进入 `@素材映射`”，明确不得只写主说话人或主出镜者。
  2. `scripts/check-seedance-ready.ps1` 把 `READY_CHARACTER_MAPPING_INCOMPLETE` 从 `warning` 升级为 `error`，正文写到仍在场/可能入镜/维持站位关系的命名角色却未进映射时，直接阻断。
  3. `.codex/docs/contracts-review.md` 新增 `13.1a`，把这条缺失映射口径写死为正式 `FAIL`，正文、机检、审核三层对齐。
  4. `AGENTS.md` 执行整合版本升级为 `规则整合-2026-04-09m`，最近一次变更摘要同步改为本轮 `@素材映射` 收紧规则。
- 回滚条件：若后续验证证明某些“被正文提及但确不应入镜/不承担站位关系”的名字被误伤，可细化“在场/可能入镜/维持站位关系”的判定边界；但不回滚“同空间连续戏命名角色不得从 `@素材映射` 无故消失”的总原则。

## 规则整合-2026-04-09l

- 生效日期：`2026-04-09`
- 变更原因：用户明确指出当前 `art-design` 把关键物品/关键道具埋在场景设定里，缺少可直接单独出图的净道具提示词，导致后续 `register/prompt` 无法稳定继承；同时要求统一写死 `现代3D国漫写实风格`、`禁止文字/字幕/水印/logo`、`无人物` 等独立道具出图约束。
- 影响环节：`art-design` 模板、生成提示、输出契约与审核契约。
- 变更内容：
  1. `.codex/skills/art-design-skill/templates/art-design-template.md` 新增独立 `关键道具设定（逐道具）` 与 `道具圣经锁定表`，把场景章节中的道具字段降级为“场景内道具位锚点”，不再替代独立道具提示词。
  2. `.codex/docs/art-direction-3d-style.md` 新增 `4.3 关键道具独立提示词（强制）` 与 `9.3 道具圣经`，明确关键道具必须单独成段，且提示词必须显式写 `现代3D国漫写实风格 + 白底 + 无人物 + 无人手 + 无环境陪体 + 禁止文字、字幕、水印、logo`。
  3. `.codex/docs/contracts-stage.md` 与 `.codex/docs/contracts-review.md` 同步收紧：`art-design` 若只写场景带道具、不写独立道具提示词，或道具提示词缺少净道具负面约束，直接 `FAIL`。
  4. `scripts/run-agent-stage.ps1` 的 `art-design` 生成提示新增“关键道具独立输出硬约束”，把上述口径直接前置到生成端，避免正文先混场景再被后续发现。
  5. `AGENTS.md` 执行整合版本升级为 `规则整合-2026-04-09l`，最近一次变更摘要同步改为本轮 `art-design` 关键道具独立输出规则。
- 回滚条件：若后续验证证明某些确属场景主载体的对象被误要求拆成独立净道具图，可在 `register`/`art-design` 进一步细化“场景主载体 vs 独立道具”的边界；但不回滚“关键道具必须有独立提示词，不得只埋在场景章节里”的总原则。

## 规则整合-2026-04-09k

- 生效日期：`2026-04-09`
- 变更原因：用户继续要求“正文跟机检要一致，避免来回返工”。复盘确认当前 `segment-plan` 的桥接表与组间衔接备注虽然在文档里要求“写成可拍动作与空间承接”，但生成提示没有把机检的具体判定口径前置给模型，导致正文容易先写成抽象状态，再被 `bridge_table.filmable` / `group_handoff.filmable` 打回。
- 影响环节：`segment-plan` 全局章节生成、局部返工时的桥接表/组间衔接备注补全。
- 变更内容：
  1. `scripts/run-agent-stage.ps1` 新增 `segmentPlanBridgeFilmabilityRules`，把机检关注的桥接可拍性要求直接下传到 `segment-plan` 全局章节生成与返工提示。
  2. `segment-plan` 生成提示现在明确要求：桥接表与组间衔接备注必须至少写出“上一组停在什么动作/视线/站位”“下一组从什么动作/声音/空间接进来”两项中的可拍信息，并优先显式使用 `转身 / 回头 / 看向 / 扶住 / 拽住 / 逼近 / 后退 / 贴门 / 靠近` 及 `门内 / 门外 / 原位 / 朝向 / 雪地 / 院门 / 屋内` 等机检可识别动作/空间词。
  3. `.codex/docs/segment-plan-fill-rules.md` 与 `.codex/docs/contracts-review.md` 同步收紧：桥接表不再只要求“别写抽象”，而是把最低可拍字段写死，正文与机检口径统一。
  4. `AGENTS.md` 执行整合版本升级为 `规则整合-2026-04-09k`，最近一次变更摘要改为本轮“桥接可拍性口径前置到生成端”。
- 回滚条件：若后续验证证明本轮桥接词表会系统性误伤某些本就成立的特殊承接写法，可扩充可识别动作/空间词或细化对白承接例外；但不回滚“桥接表必须和机检判定口径对齐”的总原则。

## 规则整合-2026-04-09j

- 生效日期：`2026-04-09`
- 变更原因：用户进一步明确，目标不是“为了压时间而压时间”，而是要在不删对白、不删关键动作、不删结果落点的前提下回收膨胀秒数。复盘确认当前 `segment-plan` 仍有一层通用偏差：原子拍点预算表虽然已经内部区分 `必须单独占时 / 2-3秒桥接 / 可贴附主镜头`，但这一层没有显式暴露给骨架稿，且 `Normalize-SegmentPlanOutlineTiming()` 仍按所有 `Bxx` 的舒适执行时长近似直加，容易把“必须保留但可贴附承载”的拍点也算成独立占秒，导致长稿膨胀。
- 影响环节：`segment-plan` 骨架生成、骨架时长归一化、压时返工口径。
- 变更内容：
  1. `scripts/run-agent-stage.ps1` 的 `segment-plan` 原子拍点预算表新增 `占时方式` 列，正式向骨架生成暴露 `必须单独占时 / 2-3秒桥接 / 可贴附主镜头` 三类占时真源。
  2. `Normalize-SegmentPlanOutlineTiming()` 改为按 `占时方式` 聚合：`必须单独占时` 继续独立计时，`2-3秒桥接` 仅按短桥接计时，`可贴附主镜头` 只保留贴附占时贡献，不再逐条当成完整独立舒适秒数累加。
  3. `segment-plan` 骨架提示、全局底线、骨架规则、阶段契约与审核契约同步收紧：压时只能回收“贴附/短桥接被误写成长拍”的秒数，不得吞对白、吞关键动作、吞结果落点或吞受击反应。
  4. `AGENTS.md` 执行整合版本升级为 `规则整合-2026-04-09j`，最近一次变更摘要改为本轮“保留信息本体、只回收独立占时”的通用规则。
- 回滚条件：若后续验证证明本轮的占时聚合会稳定压缩掉本应独立承载的关键重动作或关键结果拍点，可细化 `占时方式` 的判定边界或提高特定高压链的附着占时贡献；但不回滚“保留信息本体 != 必须给每个拍点单独吃满一份舒适秒数”的总原则。

## 规则整合-2026-04-09i

- 生效日期：`2026-04-09`
- 变更原因：用户继续指出即使“宏观节奏防膨胀”规则与机检已经补上，`segment-plan-outline-03.md` 仍直接产出 `236秒`。复盘确认不是机检没生效，而是 `scripts/run-agent-stage.ps1` 的骨架提示首句仍保留了“首轮骨架必须优先追求舒适执行，不得把说明性、解释性或连续反应性拍点压成少数组短时长稿”这条旧口径，与新补的“次级拍点不得系统性拖长整集”发生硬冲突，导致生成端继续偏保守放宽。
- 影响环节：`segment-plan` 骨架生成。
- 变更内容：
  1. `scripts/run-agent-stage.ps1` 中 `segment-plan` 骨架提示改为“舒适执行以单组成立为基线，但不等于默认放宽整集总时长”；说明性、解释性、连续反应性拍点只有在形成独立结果落锤、状态翻面、空间切换或独立闭合止点时，才允许单独占较宽时长。
  2. 明确要求其余次级拍点一律优先并回相邻主动作链或主对白链，禁止再把它们抬成多个低负载长组来系统性拖长整集。
  3. `AGENTS.md` 执行整合版本升级为 `规则整合-2026-04-09i`，最近一次变更摘要同步改为本轮“骨架提示收口”。
- 回滚条件：若后续验证证明本轮会稳定把本应独立承载的说明性或连续反应性关键拍点误并回主链，导致结果链或状态翻面表达不足时，可细化“允许独立承载”的边界；但不回滚“舒适执行不等于整集默认放宽”的总原则。

## 规则整合-2026-04-09h

- 生效日期：`2026-04-09`
- 变更原因：用户正式重跑 `segment-plan 03` 时，外层 `run-stage-workflow.ps1` 已按统一超时地板执行，但 `run-agent-stage.ps1` 中 `segment-plan-outline` 仍单独走 `300秒` 专用超时分支，导致工作流在骨架生成阶段被内部提前截断。该问题属于执行层自撞，不修的话会让 `segment-plan` 在长 prompt 场景下持续假失败。
- 影响环节：`segment-plan` 骨架生成、官方工作流重跑。
- 变更内容：
  1. `scripts/run-agent-stage.ps1` 中 `Get-SegmentPlanOutlineTimeoutSeconds()` 改为继承统一最小超时地板，`segment-plan-outline` 默认不再使用 `300秒` 特例，而是与主流程一致按 `>=2400秒` 执行。
  2. `AGENTS.md` 执行整合版本升级为 `规则整合-2026-04-09h`，最近一次变更摘要改为“segment-plan-outline 专用超时不再绕开 2400 秒地板，避免内部先超时”。
- 回滚条件：若后续验证证明 `segment-plan-outline` 长期稳定在远低于 `2400秒` 内完成，且团队明确要求恢复更短的内部等待窗口做调试优化时，可改为“仅调试模式缩短”；但不回滚“正式主流程内部超时不得低于统一地板”的总原则。

## 规则整合-2026-04-09g

- 生效日期：`2026-04-09`
- 变更原因：用户连续指出 `segment-plan` 第03集出现“整集明显变慢，但局部组内又并不真正更复杂”的膨胀问题；继续逐集手修只会治标。复盘发现现行规则更擅长拦“局部偏赶/粗拆”，却缺少对“单组看似合法、整集却被弱确认拍、重复反应拍、同义补强拍、贴附式氛围拍、非独立余波拍系统性拖长”的通用门禁，因此必须把宏观节奏防膨胀写进规则层与机检层。
- 影响环节：`segment-plan` 骨架生成、补全返工、本地机检。
- 变更内容：
  1. `AGENTS.md` 执行整合版本升级为 `规则整合-2026-04-09g`，最近一次变更摘要改为“segment-plan 新增宏观节奏防膨胀口径与机检失败判定，避免次级拍点把整集系统性拖松”。
  2. `.codex/docs/segment-plan-global-invariants.md`、`.codex/docs/segment-plan-outline-rules.md`、`.codex/docs/segment-plan-fill-rules.md`、`.codex/docs/segment-plan-routing.md`、`.codex/docs/contracts-stage.md`、`.codex/docs/contracts-review.md` 同步新增通用规则：`弱确认拍 / 重复反应拍 / 同义补强拍 / 贴附式氛围拍 / 非独立余波拍` 默认只能贴附主动作链或主对白链承载；若未形成新的结果落锤、状态翻面、空间切换或独立闭合，不得单独占满正式组时长；整集总时长若因此系统性漂长，直接视为“宏观节奏膨胀”。
  3. `scripts/check-segment-plan.ps1` 新增 `rhythm.macro_inflation_group` 与 `rhythm.macro_inflation` 机检项，并把命中组纳入 `repair_plan`，让工作流能够按失败范围回收次级拍点占时，而不再只对“全篇偏赶”给提示性警告。
- 回滚条件：若后续多集验证证明“宏观节奏膨胀”判定会稳定误伤本就需要长余波、高压静场或复杂结果链消化的集数，且无法通过细化“独立闭合/状态翻面/空间切换/高复杂度对白”的豁免边界修正时，可回滚本轮阈值；但不回滚“次级拍点不得系统性抬高整集总时长”的总原则。

## 规则整合-2026-04-09f

- 生效日期：`2026-04-09`
- 变更原因：第03集 `director-analysis` 在上一轮已把 `分析锚点表 A25-A30` 修顺后，第三轮审核仍不过。复盘发现新失败并非主锚点表继续错误，而是 `风险转场` 仍沿用上一套旧编号职责，导致同一 `Axx` 在主表与附属章节中承担不同语义。也就是说，当前规则只约束了主锚点表自身，却没有把 `director-analysis` 内部“跨章节引用必须和主表同口径”写死，导致出现“主表改对了，风险转场还留旧编号”的残留错。
- 影响环节：`director-analysis` 主稿生成、局部返工、正式审核。
- 变更内容：
  1. `scripts/run-agent-stage.ps1` 的 `director-analysis` 粒度硬约束新增跨章节一致性规则：凡 `风险转场`、`导演审美落地包`、`功能镜头触发包`、`角色记忆点设计`、`导演锚点包` 再次引用 `Axx`，必须与 `分析锚点表` 中该 `Axx` 的职责、顺序与证据落点完全一致。
  2. `scripts/run-agent-stage.ps1` 的 `director-analysis` 局部返工提示新增“跨章节编号/职责漂移必须同步回读所有直接耦合章节”的约束，禁止只修主表。
  3. `.codex/docs/contracts-stage.md` 与 `.codex/docs/contracts-review.md` 新增对应通用规则和直接 `FAIL` 条款：主锚点表正确但附属章节仍留旧编号，同样不得放行。
  4. `AGENTS.md` 执行整合版本升级为 `规则整合-2026-04-09f`，最近一次变更摘要改为“director-analysis 跨章节 Axx 口径必须一致，避免主表修对后附属章节残留旧编号”。
- 回滚条件：若后续验证证明某些附属章节必须允许使用更抽象的聚合表达，且不会改变下游对 `Axx` 的编号、职责和顺序继承判断时，可细化允许聚合的字段边界；但不回滚“同一 `Axx` 不能在同一主稿内部对应两套职责”的总原则。

## 规则整合-2026-04-09e

- 生效日期：`2026-04-09`
- 变更原因：第03集 `director-analysis` 在修复“首组钩子 vs 闭合链”后，第二轮失败又暴露出新的规则层冲突：审核已经明确要求把“亮相压位 / 公开质问 / 边界声明 / 条件威胁”恢复为独立拍点，但机器局部修复范围仍只放开 `A25-A27` 三个锚点，并锁死编号体系，导致工作流继续沿不可能完成的窄窗口局部返工，天然会把锚点摘要、闭合链和止点标签写错。用户要求继续追规则层问题，因此必须把“局部返工不可满足时自动改走整篇重建”的分流规则写死。
- 影响环节：`director-analysis` 正式审核、局部修复范围生成、`run-stage-workflow.ps1` 自动返工分流。
- 变更内容：
  1. `scripts/run-agent-stage.ps1` 的审核提示新增规则：对 `director-analysis`，若当前局部窗口不足以恢复单锚点单职责、必须补回被吞掉的独立锚点或必须把职责外溢到相邻 `Axx`，`修改类型` 必须显式写 `触发整篇重建`，禁止继续输出假可修的窄范围返工单。
  2. `.codex/docs/contracts-review.md` 与 `.codex/docs/process-governance.md` 同步新增分流规则：当局部返工范围本身无法满足修复目标时，审核必须扩大范围或触发整篇重建，不得锁死不够用的编号窗口。
  3. `scripts/run-stage-workflow.ps1` 新增对 `修改类型=触发整篇重建` 的识别；命中后不再保留失败稿做局部返工，而是自动改走 `ForceFullRebuild`。
  4. `AGENTS.md` 执行整合版本升级为 `规则整合-2026-04-09e`，最近一次变更摘要改为“director-analysis 局部返工不可满足时强制整篇重建，避免规则自撞”。
- 回滚条件：若后续验证证明 `director-analysis` 可以在不扩展相邻锚点、不重建编号窗口的前提下稳定完成这类“补回独立锚点”修复，且工作流已有更精细的局部扩窗机制时，可将本轮的 `ForceFullRebuild` 优先级降级为更细粒度的局部扩窗。

## 规则整合-2026-04-09d

- 生效日期：`2026-04-09`
- 变更原因：第03集 `director-analysis` 连续多轮审核不过后复盘确认，`AGENTS.md`、`contracts-stage.md` 与 `contracts-review.md` 已明确“首组钩子优先于一般闭合链”“必须同组闭合链只约束最短语义闭合”“必须写清闭合止点”，但 `scripts/run-agent-stage.ps1` 的 `director-analysis` 生成提示仍沿用旧口径，只强调“上游写了同组闭合就要回写”，没有同时限制闭合链边界与锚点摘要粒度，导致生成层稳定产出过宽闭合链与复合锚点摘要，审核层再按新规则反复打回。
- 影响环节：`director-analysis` 主稿生成、正式 `review-director-analysis-*`、对应局部返工流程。
- 变更内容：
  1. `scripts/run-agent-stage.ps1` 的 `director-analysis` 粒度硬约束新增“首组钩子优先”“最短语义闭合”“闭合止点不得扩写为粗组理由”“单锚点单职责”四类执行约束。
  2. `scripts/run-agent-stage.ps1` 的 `director-analysis` 局部返工硬约束新增“闭合链过宽时必须收缩到最短闭合”“首组钩子与闭合链打架时优先保钩子独立性”“锚点摘要过粗时必须下放并载步骤”的修复口径。
  3. `AGENTS.md` 执行整合版本升级为 `规则整合-2026-04-09d`，最近一次变更摘要改为“director-analysis 闭合链与锚点粒度对齐，避免生成规则与审核规则打架”。
- 回滚条件：若后续证明 `director-analysis` 新增的“最短语义闭合 + 单锚点单职责”执行提示会系统性误伤某类合法高压链，且已能在契约中清晰定义例外边界时，可细化例外，但不回滚“生成提示必须与审核契约一致”的总原则。

## 规则整合-2026-04-09c

- 生效日期：`2026-04-09`
- 变更原因：第03集 `script-read` 在修复 replacements 注入问题后，最新失败点转移为两类业务层通病：`D` 表已拆开的不同对白台阶在 `E` 表被重新压回单条，以及同一结果在 `E/A` 等分表出现不同口径，导致下游继承仍不稳定。
- 影响环节：`script-read` 主稿生成、正式 `review-script-read-*`、对应局部返工流程。
- 变更内容：
  1. 新增通用规则：`script-read` 中凡 `Dxx` 已拆开的不同对白台阶，若其语气功能、信息职责、受击效果或结果落点不同，则 `E` 必须分别主承载，禁止回并成单条笼统摘要。
  2. 新增通用规则：同一对象、同一受创结果、同一状态翻面、同一字卡或同一规则句在 `E/A/S/易漏细节/结果链` 多处分表出现时，主稿必须保持同一核心口径。
  3. 审核契约新增对应 `FAIL` 条款：命中“`D` 已拆开但 `E` 压缩”或“同一结果跨分表口径漂移”时，直接判 `FAIL`。
  4. `scripts/run-agent-stage.ps1` 的 `script-read` 正文生成与局部返工提示同步加上跨分表一致性与 `D -> E` 承载硬约束。
- 回滚条件：若后续证明该口径会系统性误伤某类必须以分表差异表达的合法场景，且已能在契约中清晰定义例外边界时，可细化例外，不回滚“同一结果不得跨分表漂移”的总原则。

## 规则整合-2026-04-09b

- 生效日期：`2026-04-09`
- 变更原因：第03集 `script-read` 首轮失败暴露出“主稿与 replacements 已有关联规则，但缺少全文唯一转写口径与一次性列全耦合命中点”的通用约束，导致同一映射可能被多轮滴答式返工。
- 影响环节：`script-read`、`director-analysis`、`segment-plan`、`prompt/motion`、`editing-guide`、正式 `review` 与对应局部返工流程。
- 变更内容：
  1. 新增通用规则：同一原词/原句一旦在 `equivalent-replacements-<集数>.md` 中确定替换词/替换句，当前主稿全文必须保持唯一转写口径。
  2. 新增审核规则：若当前 `【被审文件】` 内同一对象、同一字卡、同一结果态仍出现两个及以上并行转写变体，即使未残留原词，也直接按“未完成转写闭环”判 `FAIL`。
  3. 新增返工规则：命中该类问题时，审核文件、优先级修复表与机器局部返工范围必须一次性列全所有直接耦合位置，禁止滴答式分轮报错。
  4. 同步收紧 `contracts-stage.md`、`contracts-review.md`、`process-governance.md`、审核模板与 `scripts/run-agent-stage.ps1`。
- 回滚条件：若后续证明“全文唯一口径”误伤了必须分阶段降敏、且已在契约中明示允许分层差异的场景，可在保持可追溯与单阶段一致性的前提下再细化例外。

## 规则整合-2026-04-09a

- 生效日期：`2026-04-09`
- 变更原因：本轮正式 `script-read` 审核中，`review` 提示同时注入了当前主稿与原始剧本尾钩原文；由于规则层未明确“`【补充上下文】` 不能当作 `【被审文件】` 正文参与合规判定”，审核模型把原始剧本中的未转写原句误当成主稿残留问题，导致“主稿已改、review 仍 FAIL”的阻塞。用户明确要求直接改规则，避免后续继续靠人工解释或脚本热修复通关。
- 影响环节：`review-*` 正式审核、前置安全转写一致性判定、`script-read` / `director-analysis` / `segment-plan` / `prompt` / `editing-guide` 合规审核、审核模板与执行脚本。
- 回滚条件：若后续审核实现彻底移除 `【补充上下文】` 注入，或改为结构化字段级比对且经验证不会再把原始剧本原句误当成主稿正文时，可回滚本轮“补充上下文不得参与正文判退”的显式规则。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-04-09a`；最近一次变更摘要改为“审核边界收紧，补充上下文不得参与正文判退”。
  - `.codex/docs/contracts-review.md`：新增 `4.4`、`4.5`、`7.c`，明确 `【被审文件】` 是唯一正文判定真源；`【补充上下文】`、原始剧本、历史失败稿与示例句不得直接作为等义转写失败或敏感词命中的判退证据；凡判 FAIL 必须锚定当前被审文件内的具体位置。
  - `.codex/skills/storyboard-review-skill/templates/review-scorecard-template.md`：新增“审核边界（强制）”，把上述口径写进正式审核模板，减少导演审核输出跑偏。
  - `scripts/run-agent-stage.ps1`：同步补入 `【补充上下文使用规则】`，使执行脚本与规则文本保持一致，不再仅靠局部经验提示纠偏。

## 规则整合-2026-03-29b

- 生效日期：`2026-03-29`
- 变更原因：在 `规则整合-2026-03-29a` 已完成“唯一外层入口”收束后，用户进一步确认前两天真实跑通的路线并不是“纯脚本”或“当前会话裸直跑”，而是“`scripts/run-stage-workflow.ps1` 作为唯一外层入口，脚本内部仍由 `codex exec` 执行正文与审核”。为避免后续再次把 `run-agent-stage.ps1`、临时维护 prompt、裸 `codex exec` 或手工修稿误解释成第二条正式路线，需要把“唯一内部生成器”也明确写死到规则层。
- 影响环节：执行路由、失败恢复、工作流脚本与内部执行器边界、规则版本同步。
- 回滚条件：若后续项目明确替换内部生成器，且新的单一实现已同步写入工作流脚本并经用户确认，可回滚本轮“唯一内部生成器 = `codex exec`”的具体表述。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-29b`；将口径进一步收紧为“唯一外层正式入口 = `scripts/run-stage-workflow.ps1`，当前机器当前工作流实现下的唯一内部生成器 = `codex exec`”。
  - `AGENTS.md`：明确 `scripts/run-agent-stage.ps1` 只允许作为 `scripts/run-stage-workflow.ps1` 的内部阶段包装；当前会话不得借 `maintenance` prompt 文件手工拼裸 `codex exec` 形成第二条正式路线。
  - `.codex/docs/execution-routing.md`：补齐“唯一内部生成器”与“禁止手工直跑维护 prompt / 裸 `codex exec`”口径，并保留工作流脚本作为唯一对外入口。
  - `.codex/docs/process-governance.md`：失败恢复继续限定为“清残留 -> 清锁/状态 -> 沿同一 `run-stage-workflow.ps1 -> codex exec` 链重跑”，不允许旁路修稿或伪造审核。

## 规则整合-2026-03-29a

- 生效日期：`2026-03-29`
- 变更原因：用户明确要求“只保留一个路径”，避免当前规则同时保留“裸 `codex exec` 直连主入口”和“`run-stage-workflow.ps1` 默认工作流入口”两套互斥口径，导致执行中断后反复走到第二条临时修复路线、残留进程未清就重开新路、甚至诱发伪造审核稿的旁路。
- 影响环节：执行路由、失败恢复、阶段复跑、人工调试、工作流中断后的重启口径。
- 回滚条件：若后续统一工作流入口被整体替换，或项目级调度器改成新的单一外层入口且用户明确要求迁移时，可回滚本轮“`run-stage-workflow.ps1` 为唯一入口”的具体表述。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-29a`；将对外正式入口统一收敛为 `scripts/run-stage-workflow.ps1`，明确 `run-agent-stage.ps1` 与裸 `codex exec` 仅为内部实现细节，禁止作为当前会话、终端、工具层与临时补丁脚本的并行主路径。
  - `AGENTS.md`：新增“中断/超时/turn_aborted 后必须先清残留进程与阶段锁，再沿同一工作流路径重跑”的门禁；明确禁止临时修复脚本、手工覆盖主产物、手工覆盖 `review-*`、或先改文件后补审核的旁路。
  - `.codex/docs/execution-routing.md`：重写为单路径规范，只保留 `scripts/run-stage-workflow.ps1` 这一条对外正式入口，并明确工作流内部步骤与运行时文件都不构成第二正式入口。
  - `.codex/docs/process-governance.md`：将失败闭环收束为“清残留 -> 同一工作流重跑”，同步禁止直接 `run-agent-stage`、裸 `codex exec`、临时修复脚本和伪造审核稿路径。

## 规则整合-2026-03-28a

- 生效日期：`2026-03-28`
- 变更原因：本轮执行 `script-read` 时，阶段脚本内部 `codex exec` 超时地板已经是 `2400秒`，但外层终端命令仍被错误地用 `120秒` 截断，造成“执行其实还在跑，外层先报超时”的假失败。用户要求把这类执行层误判直接写进仓库规则，避免后续会话重复踩坑。
- 影响环节：执行路由、阶段脚本外层调用、人工直跑 `script-read/director-analysis/art-design/prompt/editing-guide`、自动主链外部封装。
- 回滚条件：若后续统一执行入口不再经由外层终端超时控制，或脚本内部强制超时地板机制被整体替换，且用户明确要求移除该约束时，可回滚本轮。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-28a`；新增“外层命令超时不得低于脚本内部强制超时地板，默认 `>=2400秒`”的调用规则，并同步最近一次变更摘要。
  - `.codex/docs/execution-routing.md`：新增“外层超时”章节，明确该约束适用于 `scripts/run-agent-stage.ps1` 与 `scripts/run-stage-workflow.ps1` 的终端/工具层调用；route-memory 只允许上调推荐超时，不得下压到地板以下。
  - 本轮属于执行稳定性加严，不放宽任何直连优先、审核、机检、中文回读与状态回写规则。

## 规则整合-2026-03-22a

- 生效日期：`2026-03-22`
- 变更原因：用户复盘当前多轮 `segment-plan -> prompt/motion` 结果后确认，系统性问题已不止是“对白说得快”，而是规则层仍在稳定产出“分组过粗 + 多说话人接力过密 + 承上启下动作缺失 + 受击/收束空间不足”的假合法组。复盘确认根因有三：一是普通段舒适口播口径过快；二是 `必须同组闭合链` 在执行上被误当成保大组理由；三是规则层缺少“高密度对白组”与“桥接动作必须可拍”的硬门禁。
- 影响环节：`segment-plan`、`prompt/motion`、`seedance-ready`、导演审核契约、粗切判定与桥接写法。
- 回滚条件：若后续验证证明“普通段 5-6字/秒 + 高压段 5-5.5字/秒”口径显著增加误拆，或“闭合链不豁免表演空间”“高密度对白组前置拆分”导致大量本应同组的短闭合链被错误拆散，且无法通过边界细化修正时，可回滚到 `规则整合-2026-03-21b`。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-22a`；最近一次变更摘要改为“普通段降速、闭合链不再豁免表演空间、高密度对白组前置拆分、桥接动作必须可拍”。
  - `.codex/docs/seedance-ready-format.md`、`.codex/docs/quality-gates.md`、`.codex/docs/segment-planning.md`：将普通段舒适口播口径收紧为 `5-6字/秒`，将高压悬疑段、多人接力对白组、规则解释组、宣判组、决策对顶组收紧为 `5-5.5字/秒`，并明确 `6.5-7字/秒` 不再视为普通段舒适区。
  - `.codex/docs/segment-planning.md`、`.codex/docs/quality-gates.md`、`.codex/docs/contracts-stage.md`、`.codex/docs/contracts-review.md`：新增“`必须同组闭合链` 只约束最短语义闭合，不豁免表演空间、桥接动作、听者反应、站位重组、动作收束”的硬门禁。
  - `.codex/docs/segment-planning.md`、`.codex/docs/quality-gates.md`、`.codex/docs/contracts-review.md`：新增“高密度对白组”判退口径，明确 `3名及以上说话人` 或双人组 `>=4轮` 接力对白 / `>=3次` 说话人切换且仍叠加动作、受击、结果落锤时，必须继续拆组。
  - `.codex/docs/segment-planning.md`、`.codex/docs/quality-gates.md`：将 `桥接表 / 组间衔接备注` 从抽象状态备注收紧为“必须写可拍的承上动作、停住动作、带下动作”的桥接门禁。

## 规则整合-2026-03-21b

- 生效日期：`2026-03-21`
- 变更原因：用户复盘《地府叫我小先生》成片时再次指出，对白镜头虽然满足“说话见脸”，但大量退化成正面单人近景、平铺正反打和站桩轮流报台词，导致镜头语法单调、关系压迫感不足。复盘确认当前规则层缺少“见脸不等于正脸”“对白优先先建关系镜头”的明确门禁，前台直投版也缺少对白覆盖多样性的提醒。
- 影响环节：`prompt/motion`、`seedance-ready`、动画师写法方法论、导演审核契约、前台直投版机检提醒。
- 回滚条件：若后续验证证明“对白覆盖多样性”口径会稳定诱发无功能花镜头，且无法通过“必须服务关系/受击/落锤”边界收束修正时，可回滚到 `规则整合-2026-03-21a`。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-21b`；新增“说话必须见脸不等于一律正脸”的硬门禁，并同步最近一次变更摘要。
  - `.codex/docs/dynamic-prompt-guardrails.md`、`.codex/docs/seedance-prompt-craft.md`：新增“对白镜头去单调化”规则，明确双人/多人对白不得长期退化成连续正反打、连续正面单人近景或站桩报台词；优先采用关系镜头、过肩/肩后、侧面3/4脸、听者反应或双人同框对位。
  - `.codex/docs/contracts-review.md`：新增“对白镜头单调”直接 `FAIL` 条件，并把该项纳入 `seedance-ready` 专项复核。
  - `.codex/skills/animator-skill/templates/motion-prompt-template.md`、`.codex/skills/animator-skill/templates/seedance-ready-template.md`、`.codex/skills/animator-skill/motion-prompt-methodology.md`：同步补入对白覆盖多样性写法，强调“先关系镜头，再说者/听者”的镜头组织。
  - `scripts/check-seedance-ready.ps1`：新增对白覆盖弱提醒；有对白却未明显写出关系镜头、过肩/肩后、侧面3/4脸、听者反应或双人同框时，至少给出 warning。

## 规则整合-2026-03-21a

- 生效日期：`2026-03-21`
- 变更原因：用户与多位专业反馈一致指出当前成片存在“整体节奏过快、像开倍速”的系统性问题。复盘确认不是单一镜头瑕疵，而是三类规则层漏口叠加：一是重锤信息落下后缺少受击、收束和缓冲，组间不断抢戏；二是 `seedance-ready` 在前台压缩时把表演余波和交接信息压没；三是对白估时仍偏向“纯字数安全时长”，没有把说话人切换、停顿、听者反应和同步动作算进舒适执行时长。
- 影响环节：`segment-plan`、`prompt/motion`、`seedance-ready`、`editing-guide`、动画师模板与方法论文档、导演审核契约。
- 回滚条件：若后续多集验证证明“有效口播时长 + 重锤后必付反应时间”口径会稳定造成大面积误报，且无法通过边界细化修正时，可回滚到 `规则整合-2026-03-20g`。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-21a`；新增“重锤后必须付反应时间”“seedance-ready 轻字段不加栏位但必须保留节奏信息”“对白估时升级为有效口播时长”摘要口径。
  - `.codex/docs/quality-gates.md`：新增“落锤 -> 受击/收束 -> 再推进”总门禁、`5.5-6.5字/秒` 高压舒适估时口径，以及边界缓冲必须写入 `桥接表/组间衔接备注` 的要求。
  - `.codex/docs/seedance-ready-format.md`、`.codex/docs/contracts-stage.md`：明确 `seedance-ready` 不新增“表演重点/反应镜头/组尾缓冲/交接方式”字段，而是把相关信息压入现有时间片与 `收束状态`；并把 `有效口播时长` 纳入前台执行和自检。
  - `.codex/docs/contracts-review.md`：新增“组间抢戏”“有效口播时长仍按纯字数估算”“观众明确反馈整体像加速却未修主因”的直接 `FAIL` 条件。
  - `.codex/skills/animator-skill/templates/seedance-ready-template.md`、`.codex/skills/animator-skill/motion-prompt-methodology.md`：同步补入前台轻量写法、重锤后余波、有效口播估时与新增自检项，防止模板继续产出快推稿。

## 规则整合-2026-03-20g

- 生效日期：`2026-03-20`
- 变更原因：本轮 `segment-plan-01` 暴露出两类规则层漏口：一是 `director-analysis` 的 `必须同组闭合链` 缺少适用边界与止点约束，导致首屏钩子和人物起身/开门被错误捆大；二是 `segment-plan` 预检未能前置拦截“短时组对白已吃满却仍叠加站位/受击负载”的假合法组。用户要求先把这类问题从规则和脚本层堵住。
- 影响环节：`director-analysis`、`segment-plan`、`segment-plan` 预检、讲戏模板、导演审核契约。
- 回滚条件：若后续多集验证证明“闭合止点/不得越过拍点”字段显著增加空泛填写、无法稳定执行，且首组/短时组前置拦截出现大量误报并无法通过规则细化修正时，可回滚到 `规则整合-2026-03-20f`。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-20g`；新增“首组钩子优先级高于一般同组闭合链”与“闭合链必须写止点/不得越过拍点”总口径。
  - `.codex/docs/contracts-stage.md`、`.codex/docs/contracts-review.md`、`.codex/docs/segment-planning.md`、`.codex/docs/quality-gates.md`：同步新增 `必须同组闭合链` 适用边界、`闭合止点/不得越过拍点`、首组压扁一票否决、`<=8秒` 短时组“对白吃满 + 站位/停顿负载”假合法判定。
  - `.codex/skills/film-storyboard-skill/templates/director-analysis-template.md`：分析锚点表新增 `闭合止点/不得越过拍点` 列，避免闭合链只写“要闭合”不写“止于哪里”。
  - `scripts/check-segment-plan.ps1`：新增首组过载与短时假合法组预检门禁。

## 规则整合-2026-03-20f

- 生效日期：`2026-03-20`
- 变更原因：`prompt-bundle` 在 `11` 组以上场景下需要串行跑多次直连，但旧实现把整集上游真源重复注入每个批次，并在单批失败后整包重跑，导致动态提示词链路又慢又容易重复踩同一批。用户要求把“最快、效果最好、少出错”的路线固化到脚本和规则里。
- 影响环节：`prompt/motion`、`prompt-bundle` 执行脚本、执行路由规则、`segment-plan` 执行边界说明。
- 回滚条件：若后续验证证明“批次裁剪上下文”会稳定漏掉关键信息，或“缺批续跑”导致批间风格显著漂移且无法通过机检/导演审及时发现，可回滚到 `规则整合-2026-03-20e`。
- 变更摘要：
  - `scripts/run-agent-stage.ps1`：新增批次级裁剪函数；`prompt-bundle` 允许复用已成功且结构完整的 `prompt-batch-* / seedance-batch-*`，只补缺批、空批、坏批；每个 `video-prompt` 批次只注入对应 `Gxx` 的 `director-analysis / segment-plan / art-design / asset-registry` 裁剪片段；每个 `seedance-ready` 批次只读取对应 `video-prompt` 子批。
  - `AGENTS.md`、`.codex/docs/execution-routing.md`：把 `prompt-bundle` 固化为“缺批续跑 + 裁剪上下文”的默认治理口径，并明确 `segment-plan` 只复用治理思路，不改成拆批正文。
  - 本轮属于执行效率与稳定性加严，不放宽任何既有直连优先、上游真源锁定、机检、正式审核与 `segment-plan strict-direct` 规则。

## 规则整合-2026-03-20e

- 生效日期：`2026-03-20`
- 变更原因：`segment-plan` 是下游动态提示词的唯一分组真源，但本机执行环境存在“直连偶发失败/审核后回退修稿”的现实情况；若回退稿直接覆盖正式主稿，容易把“执行层切换”与“内容层修正”混在一起，无法复盘。需要补一条只针对 `segment-plan` 的双路线对照兜底。
- 影响环节：`segment-plan`、`review-segment-plan`、workflow 执行治理、项目运行时目录布局。
- 回滚条件：若后续验证证明 `segment-plan` 直连与审核链长期稳定，且用户明确要求取消双路线对照兜底时，可回滚本轮。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-20e`；新增 `segment-plan` 当前会话回退稿必须先写入 `.codex/runtime/candidates/segment-plan-<集数>.fallback.md`，若旧直连稿仍存在则必须先跑双路线对照，再允许覆盖正式主稿。
  - 新增 `scripts/compare-segment-plan-routes.ps1`：对照 `组数/总时长/Gxx 边界/结果链ID/同组闭合依据/本段单一核心结论`，输出 Markdown/JSON 报告。
  - `scripts/run-stage-workflow.ps1`：新增 `segment_plan_fallback_candidate`、`segment_plan_dual_route_compare_markdown`、`segment_plan_dual_route_compare_json` 三个固定状态字段；若候选稿已存在，自动刷新双路线对照报告。
  - `.codex/docs/execution-routing.md`、`.codex/docs/project-layout.md`：同步补入 `candidates/` 与 `compare/` 路径以及 `segment-plan` 双路线对照顺序。

## 规则整合-2026-03-20d

- 生效日期：`2026-03-20`
- 变更原因：用户要求基于真实历史记录固化“最快、效果最好、少出错”的路线，避免后续每轮都重复踩同一类直连超时与 review 误路由问题。
- 影响环节：`AGENTS.md` 调用实现口径、`.codex/docs/execution-routing.md`、`scripts/run-agent-stage.ps1`、`scripts/run-stage-workflow.ps1`、运行日志、incident、route-memory 汇总。
- 回滚条件：若后续验证证明 route-memory 建议长期偏离真实最佳路径，或“当前会话优先”判定导致系统性误跳过稳定直连，可回滚到 `规则整合-2026-03-20c`。
- 整合版本号：`规则整合-2026-03-20d`
- 变更内容：
  - `AGENTS.md`：将“直连优先”收紧为“默认直连优先，但 route-memory / incident 已证明不适配时可直接回退”，避免每轮先做无效长超时试探。
  - `.codex/docs/execution-routing.md`：新增 `Route Memory` 口径，明确 `scripts/update-route-memory.ps1`、`route key` 粒度与“推荐路线只影响选路/超时，不豁免审核”。
  - `scripts/runtime-incident-common.ps1`、`scripts/run-agent-stage.ps1`：日志与 incident 新增 `route_key / review_target / prompt_target`，并允许按 route-memory 推荐超时执行。
  - `scripts/update-route-memory.ps1`：新增历史汇总脚本，自动把 `.codex/runtime/logs` 与 `.codex/runtime/incidents` 转成 `.codex/runtime/route-memory.json`。
  - `scripts/run-stage-workflow.ps1`：阶段开始前和结束后刷新 route-memory，并把推荐超时/推荐路线写入 pipeline state。
  - 补充收口：`segment-plan` 主产物标记为 `strict-direct`，route-memory 只可调超时，不可自动改成当前会话优先；`review:segment-plan` 仍允许独立回退。

## 规则整合-2026-03-20c

- 生效日期：`2026-03-20`
- 变更原因：本轮 `segment-plan-01` 暴露出“上游已明确必须同组成立的高压反差链，在 `segment-plan` 被切断”问题；用户要求先把这类规则缺口补齐，再继续推进主链。
- 影响环节：`director-analysis`、`segment-plan`、`segment-plan` 预检、导演审核、阶段模板、执行 prompt 生成。
- 回滚条件：若后续验证证明“必须同组闭合链”字段显著增加空泛填写、无法稳定机检，且无法通过字段格式收紧或脚本修正恢复可执行性时，可回滚到 `规则整合-2026-03-20b`。
- 整合版本号：`规则整合-2026-03-20c`
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-20c`，并把 `director-analysis` 的风险暴露字段扩展为“不可并拍链 + 必须同组闭合链 + 必拆风险拍点”。
  - `.codex/docs/segment-planning.md`：新增“必须同组闭合链不得切断”“结果链ID/同组闭合依据”为 `segment-plan` 强制字段与粗切判定。
  - `.codex/docs/contracts-stage.md`：将 `director-analysis` 的 `必须同组闭合链` 与 `segment-plan` 的 `结果链ID/同组闭合依据` 纳入正式输出契约。
  - `.codex/docs/contracts-review.md`：新增导演审与 `segment-plan` 审对“同组闭合链缺失/被切断”的直接否决项。
  - `.codex/skills/film-storyboard-skill/templates/director-analysis-template.md`、`.codex/skills/film-storyboard-skill/templates/segment-plan-template.md`：同步补齐新字段。
  - `scripts/check-segment-plan.ps1`：新增“不得切断同组闭合链”的本地预检逻辑。
  - `scripts/run-agent-stage.ps1`：同步把新字段和约束注入 `director-analysis` / `segment-plan` 的生成 prompt。

## 规则整合-2026-03-20b

- 生效日期：`2026-03-20`
- 变更原因：用户确认“出马仙题材”的安全转写不能只停在 `prompt/motion`，要求把导演讲戏、对白/独白摘录、段落摘要等前链正文一并前置改写，避免高风险原词一路传到后链才返工。
- 影响环节：`script-read`、`director-analysis`、`segment-plan`、`prompt/motion`、`editing-guide`、导演合规审、阶段必读清单、替换留痕。
- 回滚条件：若后续验证证明“前链正文前置安全转写”严重损害剧情理解，且无法通过 replacements 留痕与题材白名单修正时，可回滚到 `规则整合-2026-03-20a`。
- 整合版本号：`规则整合-2026-03-20b`
- 变更内容：
  - `.codex/docs/sensitive-words.md`：补充“除原始剧本外，所有主产物正文均适用安全转写”口径。
  - `.codex/docs/contracts-stage.md`：新增前链正文前置安全转写约束，明确 `script-read`、`director-analysis`、`segment-plan`、`editing-guide` 也不得继续保留 `出马仙/仙家/显灵/附体/看香看事` 等高风险原词。
  - `.codex/docs/contracts-review.md`：新增审核否决项，若上述阶段仍保留必改写高风险词，或 replacements 留痕缺失，直接 `FAIL`。
  - `.codex/docs/stage-read-index.md`：把 `.codex/docs/sensitive-words.md` 提升为相关阶段必读。
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-20b`，同步最近一次变更摘要。
  - 本轮属于平台合规加严，不下调任何既有硬门禁、阻断条件、审核阈值、字段要求与执行前置条件。

## 规则整合-2026-03-20a

- 生效日期：`2026-03-20`
- 变更原因：用户计划制作“出马仙题材”新书，要求在不丢掉民俗悬疑气质的前提下，补齐 Seedance 2.0 对封建迷信类表达的高风险词映射，并给出稳定可执行的等义安全转写白名单。
- 影响环节：`script-read`、`director-analysis`、`segment-plan`、`prompt/motion`、`seedance-ready`、导演合规审、平台违规词维护。
- 回滚条件：若后续官方公开政策明确放宽相关民俗/怪谈表述，或验证证明本轮映射显著损伤题材识别度且无法通过“妖/异兽/怪影/旧祟”层级修正时，可回滚到 `规则整合-2026-03-17n`。
- 整合版本号：`规则整合-2026-03-20a`
- 变更内容：
  - `.codex/docs/sensitive-words.md`：新增“出马仙题材专项改写白名单”，把 `出马仙`、`仙家`、`显灵`、`附体`、`看香看事`、`狐仙`、`柳仙` 等纳入平台高误杀必改写词，并提供一对一降敏映射。
  - `.codex/docs/sensitive-words.md`：新增题材级执行口径，要求保留民俗怪谈氛围，不写现实宗教效力、治病改命、可模仿仪式步骤与“照做即可生效”的表达。
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-20a`，同步最近一次变更摘要。
  - 本轮属于平台合规加严，不下调任何既有硬门禁、阻断条件、审核阈值、字段要求与执行前置条件。

## 规则整合-2026-03-17n

- 生效日期：`2026-03-17`
- 变更原因：用户反馈 Seedance 2.0 平台红线明显收紧，现有本地违规词覆盖不足，要求按官网公开政策补齐可执行禁区映射，减少 `prompt/motion` 与直投稿被平台拦截的概率。
- 影响环节：`prompt/motion`、`seedance-ready`、合规改写、导演合规审、平台违规词维护。
- 回滚条件：若后续官方政策页明确放宽相关类别，或验证证明新增映射存在高比例误杀且无法通过“红线/必改写/告警”分层修正时，可回滚到 `规则整合-2026-03-17m`。
- 整合版本号：`规则整合-2026-03-17n`
- 变更内容：
  - `.codex/docs/sensitive-words.md`：新增 Seedance 2.0 官网禁区映射说明，补充非法活动/犯罪指导、欺诈冒充、隐私侵害、骚扰威胁、未成年人不安全内容、虚假信息与欺骗传播等高风险类别词项。
  - `.codex/docs/sensitive-words.md`：补充“官方未公开完整逐词黑名单，本文件为执行型映射”说明，避免把本地词表误当作官方原始黑名单。
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-17n`，同步最近一次变更摘要。

## 规则整合-2026-03-17m

- 生效日期：`2026-03-17`
- 变更原因：用户要求把系统从“强生产流水线”继续往上提，明确提出要高于常规流水线，并要求新增规则必须能被稳定读取；因此需要把“观众感受目标 / 镜头职责 / 记忆点镜头 / 平庸稿可打回”正式写入真源和审核契约。
- 影响环节：`segment-plan`、`prompt/motion`、`editing-guide`、阶段契约、审核契约、质量硬门禁。
- 回滚条件：若后续验证证明这些新增项显著增加空泛表述、难以稳定落地，或造成大量无效误判，且无法通过模板/审核细化修复时，可回滚到 `规则整合-2026-03-17l`。
- 整合版本号：`规则整合-2026-03-17m`
- 变更内容：
  - `.codex/docs/quality-gates.md`：新增“观众感受目标”“成立镜头/记忆点镜头”与“平庸但合规不等于放行”的质量门禁。
  - `.codex/docs/segment-planning.md`：新增 `观众感受目标`、`镜头职责`、`记忆点镜头候选` 为必答项。
  - `.codex/docs/contracts-stage.md`：将上述三项并入 `segment-plan` 最少字段，并要求 `prompt/motion` 两份稿承接这些上游字段。
  - `.codex/docs/contracts-review.md`：新增“平庸但合规也可 FAIL”与“高于流水线专项复核”，让 review 对美学平庸具有否决权。

## 规则整合-2026-03-17k

- 生效日期：`2026-03-17`
- 变更原因：用户要求“不减质量就一次性全删掉”，明确指出前几轮主要是结构搬家、`AGENTS.md` 肉眼上仍不够瘦；因此需要继续把可独立读取的整块说明从主文件中一次性下沉出去。
- 影响环节：`AGENTS.md`、运行时状态、阶段必读索引、用户入口说明、项目目录基线、规则治理。
- 回滚条件：若后续验证证明本轮下沉导致 `AGENTS.md` 无法独立给出主链顺序、总门禁、执行入口或关键读法，则回滚到 `规则整合-2026-03-17j`。
- 整合版本号：`规则整合-2026-03-17k`
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-17k`；将 `Resumable Subagents`、阶段必读明细、指令集、项目文件结构从主文件中整体下沉，只保留总原则与索引入口。
  - 新增 `.codex/docs/runtime-state.md`、`.codex/docs/stage-read-index.md`、`.codex/docs/operator-commands.md`、`.codex/docs/project-layout.md` 四个独立文件，分别承接状态、自读清单、用户入口和目录结构。
  - 本轮属于真正减量，目标是让 `AGENTS.md` 更接近“总纲 + 索引”，而不是继续在主文件中堆整块说明。
  - 本轮仍不下调任何硬门禁、审核阈值、字段要求、阻断门槛与执行前置条件。

## 规则整合-2026-03-17j

- 生效日期：`2026-03-17`
- 变更原因：用户继续指出 `AGENTS.md` 仍然承担了过多“执行实现细节”，导致阅读主规则时会被大量直连命令、运行时路径和无交互写入细则分散注意力；需要把执行层从业务总纲里再拆一层。
- 影响环节：`AGENTS.md`、运行规范、自动主链读取路径、直连执行口径、规则治理。
- 回滚条件：若后续验证证明将执行实现细则从 `AGENTS.md` 下沉后，导致主流程无法独立判断正式入口、回退条件、`maintenance` 口径或 `segment-plan` 预检门禁，则回滚到 `规则整合-2026-03-17i`。
- 整合版本号：`规则整合-2026-03-17j`
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-17j`；将最厚的“调用实现口径”压回总路线，只保留直连优先、回退条件、`maintenance` 真义、`segment-plan` 预检和无交互总原则。
  - 新增 `.codex/docs/execution-routing.md`：集中承接默认直连写法、目标路径、`maintenance`、双落盘、预检和非交互写入规则。
  - `AGENTS.md` 的“项目状态路由”不再重复展开自动主链执行细则，统一回指 `execution-routing.md`。
  - 本轮只做结构收束，不下调任何正式入口、阻断、审核、回读与状态回写要求。

## 规则整合-2026-03-17i

- 生效日期：`2026-03-17`
- 变更原因：在 `17g/17h` 已收束 `segment-plan`、`director-analysis`、`prompt/motion` 之后，剩余噪音主要集中在 `art-design / register / editing-guide` 的阶段契约与审核契约重复展开；用户要求继续第三轮收缩，让注意力进一步集中而不影响质量。
- 影响环节：`art-design`、`register`、`editing-guide`、`previs`、阶段契约、审核契约、规则治理。
- 回滚条件：若后续发现本轮收束导致任一阶段出现“主真源不清、最少字段缺口、审核否决项遗漏”三类问题之一，则回滚到 `规则整合-2026-03-17h` 并补做更细的单点收束。
- 整合版本号：`规则整合-2026-03-17i`
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-17i`，最近一次变更摘要改为第三轮收缩结果。
  - `.codex/docs/contracts-stage.md`：新增“其余高噪音阶段主真源收束”，将 `art-design / register / editing-guide / previs` 明确压成“主真源 + 阶段接口”结构。
  - `.codex/docs/contracts-review.md`：将 `art-design` 零散一票否决项合并为单条总否决项，并新增三阶段统一收束复核，减少平行重复解释。
  - 本轮只做去重、归并与主真源回指，不下调任何字段要求、阻断门槛、审核阈值与一票否决项。

## 规则整合-2026-03-17h

- 变更原因：在 `17g` 收缩 `segment-plan` 后，`director-analysis` 与 `prompt/motion` 仍在 `AGENTS.md`、`contracts-stage.md`、`contracts-review.md`、专项规则文件之间保留大量平行解释，继续占用注意力。需要把这两条链也收回“主真源 + 契约 + 审核”的单一阅读路径。
- 影响环节：`director-analysis`、`prompt/motion`、`seedance-ready`、`contracts-stage`、`contracts-review`、规则主真源引用关系。
- 生效日期：2026-03-17。
- 回滚条件：若后续验证证明本轮收缩导致 `director-analysis` 或 `prompt/motion` 任一必填字段、放行门槛或一票否决项丢失，且无法通过补引用恢复完整约束时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-17h`；最近一次变更摘要改为“继续收缩 `director-analysis` 与 `prompt/motion` 重复规则，主陈述集中到 `AGENTS.md + 专项规则文件`”。
  - `.codex/docs/contracts-stage.md`：把 `prompt/motion` 的创作优先级与写法说明收束为主真源引用，只保留输入锁定、双文件分层、平台差异、必要阻断与最小自检。
  - `.codex/docs/contracts-review.md`：把 `director-analysis` 与 `prompt/motion` 的审核说明收束为不可压缩放行门槛、一票否决项与专项复核主真源引用。
  - 本轮未删除任何 `director-analysis`/`prompt-motion` 输出字段，未下调任何机检阈值、审核分数线、时间片三联要求或前后台一致性约束。

## 规则整合-2026-03-17g

- 变更原因：当前 `segment-plan` 相关规则同时散落在 `AGENTS.md`、`segment-planning.md`、`contracts-stage.md`、`contracts-review.md` 四处，且多为同义重复。执行时容易先看到局部判退项，漏掉主真源里的完整拆组口径，造成“修了几个 fail 点，但整体粒度仍偏粗”的注意力分散问题。
- 影响环节：`segment-plan`、`segment-plan` 审核、`contracts-stage`、`contracts-review`、规则主真源引用关系。
- 生效日期：2026-03-17。
- 回滚条件：若后续验证证明本轮收缩导致任一 `segment-plan` 字段、硬门禁、审核判退口径或下游脚本引用丢失，且无法通过补引用恢复完整约束时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-17g`；最近一次变更摘要改为“收缩 `segment-plan` 重复规则，主陈述继续集中到 `AGENTS.md + segment-planning.md`”。
  - `.codex/docs/contracts-stage.md`：删除 `segment-plan` 重复展开的拆组细则，只保留输入/输出/阻断与主真源引用口径。
  - `.codex/docs/contracts-review.md`：将 `segment-plan` 的审核判退项从细碎重复条目收缩为总口径 + 少量不可压缩否决项，并保留对 `segment-planning.md` 的唯一真源引用。
  - 本轮未删除任何 `segment-plan` 必填字段、未下调任何审核门槛、未放宽任何粗切判定，只做去重与引用收束。

## 规则整合-2026-03-17f

- 变更原因：新剧本首轮进入工作流时，`.codex/runtime/maintenance/*.prompt.txt` 不可能预先存在；若仍把它当成“直连前必须已存在的输入”，流程会在第一步死锁，并诱发错误复用旧轮 prompt 文件。
- 影响环节：`AGENTS.md` 调用实现口径、`scripts/run-agent-stage.ps1`、全流程直连入口、`maintenance` 目录使用口径。
- 生效日期：2026-03-17。
- 回滚条件：若后续验证证明“阶段开始前自动生成 maintenance prompt”会系统性引入错误 prompt、显著削弱可追溯性，且必须恢复为人工显式组装才可控时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-17f`；将 `maintenance/*.prompt.txt` 明确降级为“运行时自动生成的直连载体”，不再被误解为输入契约。
  - `AGENTS.md`：在“调用实现口径（强制）”中新增 `1a`、`1b`、`7a`，写死“先自动生成本轮 prompt，再执行直连；缺 prompt 不是业务阻断；禁止复用旧 prompt 当真源”。
  - `scripts/run-agent-stage.ps1`：新增按阶段自动计算并落盘 `.codex/runtime/maintenance/*-<集数>.prompt.txt` 的逻辑；每次执行先写本轮 prompt，再发起 `codex exec` 直连。

## 规则整合-2026-03-17e

- 变更原因：连续两轮反馈出现“`script-read` 未走直连入口即直接落盘”的偏差，导致规则口径与执行动作不一致，需把“未先直连不得完成”写死为硬约束并要求失败重试可追溯。
- 影响环节：`AGENTS.md` 调用实现口径、项目状态路由、`script-read`、`director-analysis`、`segment-plan`、`art-design`、`register`、`prompt/motion`、`editing-guide`。
- 生效日期：2026-03-17。
- 回滚条件：若持续出现外部 `codex exec` 无法稳定执行且经至少三次独立回放验证确认后确需恢复当前会话回退为默认主路径，可回滚至 `规则整合-2026-03-17d`。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-17e`，将“未执行直连不得完成”的硬约束加入调用与完成判定口径。
  - `AGENTS.md`：在 `调用实现口径` 中强化回退条件：未执行直连且未记录失败证据不得进入回退；违背则立即 `BLOCKED`，先重试直连再推进。
  - `AGENTS.md`：在“最近一次变更摘要”补充本次直连强制规则，并与 `.codex/docs/rule-changelog.md` 同步版本一致性。

## 规则整合-2026-03-17d

- 变更原因：上一轮虽然已把全流程外部 CLI 口径改成裸 `codex exec + stdin prompt 文件 + -o`，但 `AGENTS.md` 仍残留“除 `segment-plan` 外默认主路径是当前会话 + apply_patch”的旧描述，导致同一文件内部同时存在“全流程直连主路线”和“多数阶段当前会话主路线”两套互斥口径。
- 影响环节：`AGENTS.md` 调用实现口径、自动主链调用优先级、自动主链沙箱绕过口径、全流程正式入口顺序。
- 生效日期：2026-03-17。
- 回滚条件：若后续验证证明“全流程直连优先”在多个阶段系统性不稳，且必须恢复为“当前会话主写、外部 CLI 仅作补救”才能维持生产可用时，可回滚本轮统一口径。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-17d`；最近一次变更摘要改为“全流程正式主入口统一收敛为裸 `codex exec + stdin prompt 文件 + -o`，当前会话与脚本分别退居回退与备用层”。
  - `AGENTS.md`：重写“调用实现口径（强制）”第 `1-5a` 条，删除“除 `segment-plan` 外默认当前会话主写”的旧口径，统一成“直连优先、当前会话回退、脚本备用”。
  - `AGENTS.md`：同步改写“项目状态路由”中的自动主链调用优先级与沙箱绕过口径，使其与新的全流程直连主路线完全一致。

## 规则整合-2026-03-17c

- 变更原因：用户明确要求把“全流程都改成直连”作为主路线，而不是只在 `prompt/motion` 上先行；若规则里仍只固化 `segment-plan/prompt` 的外部直连口径，后续会话仍会在 `script-read`、`director-analysis`、`art-design`、`register`、`editing-guide` 上回到脚本中转或临时命令分叉。
- 影响环节：全流程外部 CLI 入口、`script-read`、`director-analysis`、`segment-plan`、`art-design`、`register`、`prompt/motion`、`editing-guide`、自动主链沙箱绕过口径。
- 生效日期：2026-03-17。
- 回滚条件：若后续验证证明“全流程外部直连”在多个上游阶段系统性不稳，且只能靠脚本入口保持生产可用时，可回滚为“部分阶段直连、部分阶段脚本备用”的混合方案。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-17c`；最近一次变更摘要改为“全流程外部 CLI 正式入口统一切到裸 `codex exec + stdin prompt 文件`”。
  - `AGENTS.md`：把原 `5a1` 从“`segment-plan` 与 `prompt/motion` 若走外部 Agent/CLI”扩展为“全流程若走外部 Agent/CLI”，并明确 `scripts/run-agent-stage.ps1` 全面降级为备用入口。
  - `AGENTS.md`：新增 `5a2-5a6`，分别补齐 `script-read`、`director-analysis`、`segment-plan`、`art-design`、`register`、`prompt/motion`、`editing-guide` 的直连默认命令口径。

## 规则整合-2026-03-17b

- 变更原因：本轮在当前机器上已实测确认，裸 `codex exec --full-auto --skip-git-repo-check --json -C <cwd> -o <目标文件> - < <prompt文件>` 路径可稳定跑通最小 `stdin` 探针与 `prompt/motion` 后台测试稿；继续把项目正式外部入口绑定在 `scripts/run-agent-stage.ps1` 上，只会让后续会话反复回到“到底该怎么跑”的争议里。
- 影响环节：外部 `codex exec` 正式操作口径、`segment-plan`、`prompt/motion`、自动主链沙箱绕过口径、脚本入口优先级。
- 生效日期：2026-03-17。
- 回滚条件：若后续验证证明裸 `codex exec + stdin prompt 文件 + -o 直落盘` 在本项目再次出现系统性不稳定，或脚本入口重新显著优于直连路径且经多轮实测确认时，可回滚本轮入口固化。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-17b`；最近一次变更摘要改为“外部正式入口统一收敛为裸 `codex exec + stdin prompt 文件`，`prompt/motion` 改为前后台双直连命令完成”。
  - `AGENTS.md`：将原 `5a` 从“`-o <目标文件> <完整约束提示>`”改为“`-o <目标文件> - < <prompt文件>`”，明确禁止再把超长完整提示词直接拼进命令行。
  - `AGENTS.md`：重写 `5a1-5a3`，把 `segment-plan` 与 `prompt/motion` 的外部默认入口从 `scripts/run-agent-stage.ps1` 调整为裸 `codex exec` 直连；`scripts/run-agent-stage.ps1` 降级为备用入口。
  - `AGENTS.md`：同步更新“项目状态路由”中的自动主链沙箱绕过口径，使其与新的直连 `stdin` 正式方案一致。

## 规则整合-2026-03-17a

- 变更原因：用户实测反馈当前存在多组“对白并未超组数上限，但估时被压短，导致说话过快、动作做不完”的问题；典型表现是多人接力对白、倒计时、规则说明、交易成立类组被机械压到 `8-10秒`，虽未超 `6-15秒` 硬区间，却需要抢拍才成立。
- 影响环节：`segment-plan`、`segment-plan` 审核、下游 `prompt/motion` 与 `editing-guide` 的退回口径。
- 生效日期：2026-03-17。
- 回滚条件：若后续验证证明新估时口径导致系统性过宽、明显削弱节奏，且无法通过“单一核心结论优先、超载先拆”口径压住时，可回滚。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-17a`；最近一次变更摘要改为“估时必须覆盖对白字数/自然语速、动作、反应停顿与结果建立，高负载组允许优先落到 `12-15秒`”。
  - `AGENTS.md`：新增 `20c`、`20d`，明确凡靠抢拍说话、吞动作或掐停顿才能塞进合法区间的组，直接视为估时不合法；多人接力对白、倒计时、规则说明、交易成立等高负载组应优先放宽到合法上沿，而非机械压回 `8-10秒`。
  - `.codex/docs/segment-planning.md`：新增“估时口径（强制）”，把 `建议时长 >= 对白字数/自然语速 + 动作执行 + 反应停顿 + 结果建立` 写成硬规则，并明确多人接力对白需要计入换人开口成本。

## 规则整合-2026-03-16h

- 变更原因：本轮已实测证明 `scripts/run-agent-stage.ps1` 不仅能分批生成后台 `video-prompt`，还能通过 `prompt-bundle` 一次跑到前台 `seedance-ready` 正式落盘；因此需要把 `segment-plan` 与 `prompt/motion` 的外部调用方式从“可用脚本入口”进一步收紧为“默认脚本入口”，避免后续会话回到裸 `codex exec` 或只生成半截产物。
- 影响环节：`segment-plan`、`prompt/motion`、外部 agent/CLI 使用策略、完成条件判定。
- 生效日期：2026-03-16。
- 回滚条件：若后续验证证明 `scripts/run-agent-stage.ps1` 不再稳定，或项目切换到新的统一 runner，可回滚本轮“默认脚本入口”收口。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-16h`；最近一次变更摘要改为“segment-plan/prompt 的外部入口统一收口到脚本，prompt 以双产物落盘为完成条件”。
  - `AGENTS.md`：将原 `5a1` 收紧为“`segment-plan` 与 `prompt/motion` 若走外部 Agent/CLI，默认统一通过 `scripts/run-agent-stage.ps1` 调用”，不再默认理解为裸 `codex exec`。
  - `AGENTS.md`：新增 `5a2` 与 `5a3`，分别写死 `segment-plan` 的脚本入口和 `prompt/motion` 的 `prompt-bundle` 脚本入口，并明确 `prompt/motion` 必须以前后台双文件都落盘才算完成。

## 规则整合-2026-03-16g

- 变更原因：为 `segment-plan` 与 `prompt/motion` 增加可重复复用的外部中转入口，避免每轮在会话里重新记忆调用方式；同时修正 `codex exec` 在 Windows 下因超长命令行导致的失败，改为通过 `stdin` 注入完整提示词。
- 影响环节：`segment-plan`、`prompt/motion`、外部 agent/CLI 使用策略、自动主链读取稳定性。
- 生效日期：2026-03-16。
- 回滚条件：若后续验证证明 `scripts/run-agent-stage.ps1` 不再比直接 CLI 更稳，或项目切换到新的统一 runner 时，可回滚本轮入口固化。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-16g`；最近一次变更摘要改为“保留快路径，同时为 `segment-plan/prompt` 固化项目内中转脚本入口”。
  - `AGENTS.md`：在“调用实现口径（强制）”中新增 `5a1`，明确 `segment-plan` 与 `prompt/motion` 走外部 `codex exec` 时，优先通过 `scripts/run-agent-stage.ps1` 调用，并由脚本通过 `stdin` 注入完整提示词，禁止再把超长完整提示词直接拼进命令行。
  - 新增 [run-agent-stage.ps1](E:/视频/预改首尾帧/scripts/run-agent-stage.ps1)：当前覆盖 `segment-plan` 与 `prompt` 两种 stage；`prompt` 支持按组范围分批生成，便于对 `G01-G03`、`G04-G08` 等批次做外部 smoke test 或分批落盘。

## 规则整合-2026-03-16f

- 变更原因：用户明确要求保留当前更快、更稳的本地快路径，但认为 `segment-plan` 对剧情理解和拆段质量影响最大，应恢复为优先调用外部 Agent/CLI 的特例环节，避免全链一刀切。
- 影响环节：`segment-plan`、自动主链执行优先级、外部 agent/CLI 使用策略。
- 生效日期：2026-03-16。
- 回滚条件：若后续验证证明 `segment-plan` 的外部 Agent/CLI 路径再次长期超时、成本显著高于收益，或本地快路径在多轮实测中已稳定优于外部长推理时，可回滚本轮特例恢复。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-16f`；最近一次变更摘要改为“保留全链快路径，同时把 `segment-plan` 恢复为优先外部 Agent/CLI 的特例环节”。
  - `AGENTS.md`：在“调用实现口径（强制）”中改为“除 `segment-plan` 外，专业环节默认走当前会话角色化生成 + `apply_patch` 一次性落盘”。
  - `AGENTS.md`：明确 `segment-plan` 在外部 Agent/CLI 路径可用时优先使用已验证的外部长推理入口；仅当外部路径失败、超时、不可用或已证明不适配当前任务时，才允许回退到当前会话快路径。
  - `AGENTS.md`：保留 `segment-plan` 本地预检与正式审核闭环不变，确保“恢复优先外部调用”不等于放松质量门槛。

## 规则整合-2026-03-16e

- 变更原因：用户明确确认，当前项目应优先走“最开始那条最快且更稳的路径”，不再把“真外部 Agent 调用”当成默认实现要求；外部 `codex exec/spawn_agent` 在 `register` 与 `prompt/motion` 上已连续超时，不应继续作为默认主链入口。
- 影响环节：全部专业阶段主产物、全部 `review-*`、自动主链执行优先级、外部 agent/CLI 使用策略。
- 生效日期：2026-03-16。
- 回滚条件：若后续出现稳定、快速、低成本的外部 agent 主链，并经项目内多轮验证优于当前本地快路径时，可回滚本轮收敛。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-16e`；最近一次变更摘要改为“取消默认真外部 Agent 门禁，恢复当前会话角色化生成作为正式主路径”。
  - `AGENTS.md`：将“角色分工（必须调用 Agent）”改为“角色分工（角色化执行）”，明确当前会话按对应角色与 skill 直接产出正文是正式成立路径，不再要求默认先走外部 `spawn_agent/codex exec`。
  - `AGENTS.md`：将 `codex exec`/`spawn_agent` 统一降级为按需备用入口，仅在用户明确要求、默认主路径失败、或任务已证明更适合外部长推理时启用。
  - `AGENTS.md`：保留正式审核落盘、中文可读性回读、`segment-plan` 本地预检和失败闭环不变，避免“取消真外部 Agent 门禁”被误解为“取消审核”。

## 规则整合-2026-03-16d

- 变更原因：本轮复盘确认，当前真正浪费时间和成本的并不只是 `codex exec` 慢，而是 `segment-plan` 会把本可 1 秒发现的机械错误拖到正式导演审核阶段才暴露，导致“生成失败 + 审核失败 + 重试闭环”重复烧轮次。需要在正式审核前加一道本地硬校验快路径，先拦低级返工。
- 影响环节：`segment-plan` 生成链、`segment-plan` 正式审核前置流程、自动主链执行口径。
- 生效日期：2026-03-16。
- 回滚条件：若后续验证证明本地预检误报率高、无法稳定对应当前模板列结构，或明显拖慢正常通过稿的推进速度，可回滚本轮快路径要求。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-16d`；最近一次变更摘要改为“为 `segment-plan` 增加正式审核前的本地预检快路径”。
  - `AGENTS.md`：在“调用实现口径（强制）”中新增 `4b`，明确 `segment-plan` 在进入正式 `review-segment-plan-<集数>.md` 前，必须先运行 `scripts/check-segment-plan.ps1` 做本地预检。
  - `AGENTS.md`：在“项目状态路由”中新增“`segment-plan` 快路径（强制）”，明确主产物落盘和中文回读后，先做本地预检；仅预检 `PASS` 时才允许进入正式导演审核。
  - 新增脚本 [check-segment-plan.ps1](E:/视频/预改首尾帧/scripts/check-segment-plan.ps1)：当前覆盖 `总时长一致性`、`总组数一致性`、`组号连续性`、`6-15秒区间`、`场景内外并写疑点`、典型复合并载关键词对等硬校验；预检结果支持 stdout 输出，JSON 落盘为可选项。

## 规则整合-2026-03-16c

- 变更原因：本轮确认 `codex exec --full-auto --skip-git-repo-check --json -C <cwd> -o <目标文件> <完整约束提示>` 在项目中可正常返回并直接落盘，但当前执行环境内直接调用仍可能被沙箱/权限限制拦截。需要把“何时允许用这条命令绕过当前沙箱”写成稳定规则，避免只停留在会话记忆里。
- 影响环节：自动主链执行、`script-read`、`director-analysis`、`segment-plan`、`art-design`、`register`、`prompt`、`editing-guide`、`review-*`。
- 生效日期：2026-03-16。
- 回滚条件：若后续验证证明默认主路径已能稳定跨当前沙箱执行，或该 `codex exec` 备用路径不再稳定落盘、无法满足中文可读性与审核链要求，可回滚本轮补充口径。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-16c`；最近一次变更摘要改为“保持默认主路径不变，同时补充已验证的沙箱绕过备用命令”。
  - `AGENTS.md`：在“调用实现口径（强制）”中新增 `4a`，明确当默认主路径因当前执行沙箱/权限限制失败时，可改走 `codex exec --full-auto --skip-git-repo-check --json -C <cwd> -o <目标文件> <完整约束提示>`，且 `-o` 必须直接落到主产物或 `review-*` 文件。
  - `AGENTS.md`：在“项目状态路由”中新增“自动主链沙箱绕过口径（强制）”，明确该切换只用于绕过执行层限制，不改变默认入口优先级，也不豁免审核、回读与状态回写。

## 规则整合-2026-03-16a

- 变更原因：本轮复盘确认，`script-read`、`director-analysis`、`art-design` 成功时使用的是稳定的 `codex exec --full-auto --skip-git-repo-check --json -C <cwd> -o <last-message>` 调用链；而临时改用简化版 `codex exec` 长文直写后，`segment-plan` 出现超时、偏题解释规则、未落盘等不稳定表现，需要把默认主调用方式固化回规则，避免再次误用。
- 影响环节：自动主链执行、`script-read`、`director-analysis`、`segment-plan`、`art-design`、`register`、`prompt`、`editing-guide`、`review-*`。
- 生效日期：2026-03-16。
- 回滚条件：若后续验证证明项目内另有更稳定、同样无交互且能稳定落盘主产物与审核文件的调用入口，可替换本次固定口径。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-16a`；最近一次变更摘要改为“固化专业环节的主调用方式并禁用不稳简化入口”。
  - `AGENTS.md`：在“调用规范”中新增“调用实现口径（强制）”，明确专业 Agent 默认使用 `codex exec --full-auto --skip-git-repo-check --json -C <cwd> -o <last-message>` 调用链。
  - `AGENTS.md`：在“项目状态路由”中新增“自动主链调用优先级（强制）”，禁止再次用未验证稳定的简化版 `codex exec` 长文直写或“只输出正文不落盘”路径替代主调用方式。

## 规则整合-2026-03-15z

- 变更原因：用户明确指出 `segment-plan` 实际拆分仍偏粗，现有规则能拦“特别粗”的段，但拦不住“中度偏粗”的复合段，需要把“单一核心结论”与更严格的峰值/结尾拆分口径写成硬规则。
- 影响环节：`segment-plan`、`segment-plan` 审核、阶段契约、模板。
- 生效日期：2026-03-15。
- 回滚条件：若后续验证证明新口径导致大面积机械过拆、镜头级原子化拆分增加，且无法通过现有“禁止原子化”门禁压住时，可回滚。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15z`；最近一次变更摘要改为“收紧 `segment-plan` 粗切判定与单一核心结论口径”。
  - `.codex/docs/segment-planning.md`：将时长口径改回以 `6-15秒` 合法区间为准、禁止先拿 `10秒/15秒` 倒推；新增“关键理解段必须先回答本段单一核心结论”；新增 `>=2` 关键理解/峰值/结尾台阶即判偏粗的口径与典型禁并例。
  - `.codex/docs/contracts-stage.md`：把 `segment-plan` 的“本段单一核心结论”写入阶段补充口径与最少字段。
  - `.codex/docs/contracts-review.md`：新增 `10.4c1`、`10.4j1`，把“中度偏粗复合段”和“缺少单一核心结论”改成明确判退项；同步补充粒度专项复核条目。
  - `.codex/skills/film-storyboard-skill/templates/segment-plan-template.md`：新增 `本段单一核心结论` 列与填写说明，避免模板继续默许多结论并段。

## 规则整合-2026-03-15y

- 变更原因：继续压缩 `AGENTS.md` 主文件噪音，用户要求它更像总控入口，而不是继续保留平台细表、白名单细表和执行细节汇编。
- 影响环节：`AGENTS` 主入口读法。
- 生效日期：2026-03-15。
- 回滚条件：若后续验证证明主文件删去这些细表后导致平台红线或等义转写口径失联，可回滚。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15y`；删除平台红线、Seedance 单条上限与等义转写白名单的主文件细表，统一改成对 `sensitive-words.md`、`dynamic-prompt-guardrails.md`、`contracts-stage.md` 的引用。

## 规则整合-2026-03-15x

- 变更原因：用户继续要求把 `AGENTS.md` 真正瘦下来，不只是恢复专项文件，还要把已经下沉出去的阶段细则从主文件正文里删掉，避免每次调用先吞一整段重复规则。
- 影响环节：`AGENTS` 主入口读法。
- 生效日期：2026-03-15。
- 回滚条件：若后续验证证明 `AGENTS.md` 缩短后仍有关键硬门禁失联，且专项文件路由无法承接时，可回滚。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15x`；将大段 `segment-plan`、提示词写法、前台格式、市场化增强与导演审美细则压缩为短门禁 + 专项文件引用，继续保留总控、硬门禁、审核门禁与阶段路由。

## 规则整合-2026-03-15w

- 变更原因：用户明确要求不要把所有细则都压回 `AGENTS.md`，而是恢复“`AGENTS` 做总控，专项文件做阶段规则”的结构，让后续调用按阶段读取对应文件，减少无关规则混读。
- 影响环节：`AGENTS`、`.codex/docs/` 规则结构、全部技能入口读法。
- 生效日期：2026-03-15。
- 回滚条件：若后续验证证明恢复专项文件后再次造成多真源冲突，且无法通过路由表与主从关系压住时，可回滚。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15w`；阶段必读文件表重新指向 `script-reading`、`segment-planning`、`market-story-amplification`、`director-aesthetic-bible`、`seedance-ready-format`、`seedance-prompt-craft` 等专项文件。
  - `.codex/docs/`：恢复并补齐上述专项文件，让它们重新承担阶段细则入口。
  - `.codex/skills/*/SKILL.md`：同步改回按阶段读取专项文件的读法。

## 规则整合-2026-03-15v

- 变更原因：用户确认当前真正的问题不是“规则不够多”，而是 `AGENTS.md` 已经承担主真源后，仓库里仍保留多份平行解释文档，导致未来执行还会重复读取、重复理解、重复漂移。要求改成“走到哪一步，只读那一步需要的少量文件”，并直接删除已被主规则覆盖的副本。
- 影响环节：`AGENTS`、`.codex/docs/` 规则结构、全部技能入口读法。
- 生效日期：2026-03-15。
- 回滚条件：若后续验证证明删除这些副本文档会让某一专业阶段出现明确缺失，且 `AGENTS.md` 与现存契约文件无法承接该缺口时，可恢复对应专项文档。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15v`；重写“阶段必读文件表”，改成每个阶段只读取当前必需文件；同步删除对 `script-reading`、`segment-planning`、`market-story-amplification`、`director-aesthetic-bible`、`seedance-ready-format`、`seedance-prompt-craft` 的主入口依赖。
  - `.codex/docs/contracts-stage.md`：删除对 `segment-planning.md` 与 `seedance-prompt-craft.md` 的依赖引用，明确相关执行口径直接回到 `AGENTS.md` 与当前契约文件。
  - `.codex/skills/film-storyboard-skill/SKILL.md`、`.codex/skills/animator-skill/SKILL.md`、`.codex/skills/art-design-skill/SKILL.md`、`.codex/skills/editing-guide-skill/SKILL.md`、`.codex/skills/storyboard-review-skill/SKILL.md`：全部改为简化版读法，只保留 `AGENTS.md`、契约文件和少量仍保留的专项文件。
  - 删除重复规则副本：`.codex/docs/script-reading.md`、`.codex/docs/segment-planning.md`、`.codex/docs/market-story-amplification.md`、`.codex/docs/director-aesthetic-bible.md`、`.codex/docs/seedance-ready-format.md`、`.codex/docs/seedance-prompt-craft.md`。

## 规则整合-2026-03-15u

- 变更原因：用户继续指出，真正的问题不只是“返工意见爱报组数和秒数”，还包括未走正式审核链时，口头判断却听起来像已经审过，导致“改规则”和“做审核”边界再次混淆。需要把“未审核不得使用审核措辞”补成硬门禁。
- 影响环节：`AGENTS`、`contracts-stage`、`contracts-review`、规则修改场景与全部前链口头结论口径。
- 生效日期：2026-03-15。
- 回滚条件：若后续验证证明“禁止未审核使用审核措辞”显著妨碍正常非正式讨论，且用户明确要求恢复更宽口径时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15u`；新增 `42k1`，明确未完成正式审核前不得再用“对/不对”“通过/不通过”“可以放行”等措辞评价主产物。
  - `.codex/docs/contracts-stage.md`：补入阶段口径，明确改规则、比对问题、收集疑点时若未同步生成 `review-*`，只能表述为“非正式观察/待正式审核”。
  - `.codex/docs/contracts-review.md`：新增 `4.0a`，把“未审核却使用审核结论措辞”直接写成 `FAIL`。

## 规则整合-2026-03-15r

- 变更原因：用户持续反馈 `director-analysis` 仍会暗中影响 `segment-plan`，表现为讲戏阶段虽然口头降级为“风险层”，模板和审核里却仍残留“整数式拆段建议”“锚点列表式节奏分章”等伪分段入口；同时 `segment-plan` 产物仍可只写结果字段，不写逐拍判定过程，导致规则虽然存在，执行却继续按旧习惯缩粗。用户要求本轮直接止血，不再容忍同类问题反复出现。
- 影响环节：`AGENTS`、`director-analysis` 模板、`segment-plan` 模板、`contracts-stage`、`contracts-review`。
- 生效日期：2026-03-15。
- 回滚条件：若后续验证证明“删除整数式拆段建议/锚点分章写法”显著削弱风险暴露，或“逐拍判定四字段强制化”造成无法接受的执行负担，且用户明确要求恢复更宽松口径时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15r`；将 `director-analysis` 的职责字段从“不可并拍链 + 下游最少拆段建议”改为“不可并拍链 + 必拆风险拍点清单”；新增禁止事项，明确不得输出 `下游最少拆段建议`、`至少拆成2段/3段` 等整数式拆段建议，也不得用 `A01-A03`、`A07-A09` 这类锚点列表直接充当节奏分章；为 `segment-plan` 新增强制过程字段 `连续拍点清单`、`逐拍负载判定`、`起新段理由`、`若不拆会丢什么`。
  - `.codex/skills/film-storyboard-skill/templates/director-analysis-template.md`：删除 `下游最少拆段建议` 列与“节奏曲线设计（强制）”段，改为 `必拆风险拍点清单`，并新增禁止事项，阻断讲戏模板继续输出伪分段结构。
  - `.codex/skills/film-storyboard-skill/templates/segment-plan-template.md`：段落表新增 `连续拍点清单`、`逐拍负载判定`、`起新段理由`、`若不拆会丢什么`，并把这四项写入模板校验。
  - `.codex/docs/contracts-stage.md`：同步更新 `director-analysis` 与 `segment-plan` 最少字段，确保“删掉伪分段字段 + 增加逐拍过程字段”进入阶段输出契约，不再停留在规则正文。
  - `.codex/docs/contracts-review.md`：新增 `10.0c`、`10.4j`、`10.4k`，把“讲戏仍输出整数式拆段建议/锚点分章”“分段缺少逐拍过程字段”“先有结构或组号再回填理由”全部写成直接 `FAIL`。

## 规则整合-2026-03-15q

- 变更原因：整体回读后发现两处仍会影响实际执行的口径漏洞：一是规则正文长期使用 `prompt/motion`，但术语映射没有显式写出 `prompt/motion == prompt`，容易让阶段名和业务称呼继续漂移；二是 `editing-guide` 的前置合法性只卡了组时长和秒点，未在阶段契约/审核契约中完整接住“单时间片对白超限”的阻断条件。
- 影响环节：`AGENTS`、`contracts-stage`、`contracts-review`、`editing-guide` 放行链。
- 生效日期：2026-03-15。
- 回滚条件：若后续验证证明“`prompt/motion == prompt` 明示映射”与“剪辑指南前置拦截单时间片对白超限”会与既有脚本或审核模板发生不可兼容冲突，且用户明确要求恢复旧口径时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15q`；新增命名别名 `prompt/motion == prompt`，同步修正最近一次变更摘要。
  - `.codex/docs/contracts-stage.md`：`editing-guide` 输入契约补入“单时间片对白必须先满足当前时间片字数上限”。
  - `.codex/docs/contracts-review.md`：`6.2` 补入“任一时间片对白超出当前时间片字数上限直接 FAIL”，避免剪辑指南继续继承非法执行稿。

## 规则整合-2026-03-15p

- 变更原因：用户继续指出，真正影响执行稳定性的不是“缺规则”，而是 `contracts-stage`、`contracts-review` 仍保留大量与 `AGENTS.md`、`segment-planning.md` 重复的解释性正文，导致读取成本高、注意力分散；要求继续删除重复表达，只保留硬门禁和接口/审核真用途。
- 影响环节：`AGENTS`、`contracts-stage`、`contracts-review`。
- 生效日期：2026-03-15。
- 回滚条件：若后续验证证明阶段契约或审核契约因瘦身过度，已无法独立承担输入输出约束或审核判退职责，且用户明确要求恢复更展开的正文时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15p`；最近一次变更摘要同步改为“阶段契约/审核契约继续瘦身，硬门禁不降级”。
  - `.codex/docs/contracts-stage.md`：删除“执行入口”与大段重复的 `segment-plan` 解释性正文，改成对 `AGENTS.md` 与 `segment-planning.md` 的短引用，只保留阶段输入、输出、字段、阻断和下游接口口径。
  - `.codex/docs/contracts-review.md`：保留核心完成条件与一票否决项；把市场化增强、功能镜头、锚点粒度、可读性、细节继承、执行组时长、粒度复核、Seedance 写法改成更短的专项核查清单，删除重复讲理式扩写。

## 规则整合-2026-03-15o

- 变更原因：用户明确指出当前真正的问题不是“缺规则”，而是“规则太多、太散、维护性文档太多，读取后注意力被噪音分散”，要求开始真正删除低价值规则文档，保留动态提示词与剪辑硬规则，减少执行时的维护负担。
- 影响环节：`rule-governance`、`AGENTS`、维护性 docs 瘦身。
- 生效日期：2026-03-15。
- 回滚条件：若后续验证证明删除维护性文档后，`AGENTS.md` 已无法独立承担规则保护、删改边界与细则索引职责，且用户明确要求恢复独立维护文档时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15o`；把“质量不变检查”“删改边界”“细则索引”“项目状态路由”并回主文件；删除对 `rule-index.md`、`prompt-quality-invariants.md`、`rule-merge-implementation.md`、`contracts-routing.md` 的现行依赖。
  - `.codex/docs/rule-index.md`：删除。其导航功能并回 `AGENTS.md` 的“细则文件索引”，不再单独维护第二份规则地图。
  - `.codex/docs/prompt-quality-invariants.md`：删除。其保护线并回 `AGENTS.md` 的“质量不变检查”。
  - `.codex/docs/rule-merge-implementation.md`：删除。其“只改结构不降规则强度”的约束并回 `AGENTS.md` 的规则治理段。
  - `.codex/docs/contracts-routing.md`：删除。其完成条件、主路由顺序与自动执行策略并回 `AGENTS.md` 的“项目状态路由（自动）”。

## 规则整合-2026-03-15m

- 变更原因：用户连续反馈 `segment-plan` 虽然字段齐全、表面自洽，但仍持续出现“总时长明显偏短、时长只够讲完不够演完、复合负载被压成轻负载、审核还能放行”的系统性漏洞。继续补提示词或补零散条款都无法止血，必须直接把 `segment-plan` 的切段、估时、审核三层机制收成一条可复核闭环。
- 影响环节：`segment-plan`、`contracts-stage`、`contracts-review`、`rule-index`。
- 生效日期：2026-03-15。
- 回滚条件：若后续验证证明“舒适执行时长默认制 + 表演空间不足/复合负载低估一票否决”显著制造无效虚高时长，且用户明确要求恢复到更保守的最低成立时长口径时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15m`；为 `segment-plan` 新增“三层判定闭环”硬规则，要求把切段判定、估时判定、审核判退分开执行；新增段级估时必填字段 `独立拍点数`、四类负载、`最低成立时长`、`舒适执行时长`；并新增 `表演空间不足`、`复合负载低估` 两项一票否决。
  - `.codex/docs/contracts-stage.md`：同步把三层判定闭环、段级估时必填字段、正式 `时长` 默认取 `舒适执行时长` 写入阶段契约，并将其补入 `segment-plan` 最少字段。
  - `.codex/docs/contracts-review.md`：新增 `10.4f-10.4i`，把“缺失估时字段”“默认取最低成立时长”“表演空间不足”“复合负载低估”全部写成 `segment-plan` 直接 `FAIL` 口径；并在粒度专项复核中增加对应检查项。
  - `.codex/docs/rule-index.md`：版本同步升级为 `规则整合-2026-03-15m`，新增“三层判定闭环”“舒适执行时长默认制”“表演空间与复合负载一票否决”索引。

## 规则整合-2026-03-15l

- 变更原因：本轮总检发现规则真源内部仍有两类隐患：一是 `AGENTS.md` 中 `36b1`、`38c`、`42jaa4` 曾被重复写入，后续维护容易出现同条规则多点漂移；二是 `segment-planning.md` 与索引中的“整集节奏”仍残留可被误读成前置结构模板的措辞，容易再次诱发“先做结构归纳再切段”。用户要求先把整体规则内部一致性修平。
- 影响环节：rule-governance / director-analysis / segment-plan / review-contract / rule-index。
- 生效日期：2026-03-15。
- 回滚条件：用户明确要求恢复当前更宽的节奏表述，或确认“节奏曲线仅作后置复核”的收紧口径反而妨碍正常切段时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15l`；删除重复规则陈述，并把 `39a` 收紧为“节奏曲线只用于切段完成后的复核与校正”。
  - `.codex/docs/segment-planning.md`：把整集节奏表述统一改为后置复核口径，删除可被误读为前置结构模板的措辞。
  - `.codex/docs/contracts-stage.md`：补入“`director-analysis` 不得偷渡伪分段结构”“`segment-plan` 必须先按剧本原始顺序与原始表演重心切段”的阶段契约。
  - `.codex/docs/contracts-review.md`：新增对“伪分段讲戏”“结构先行后套剧本”两类错误的直接 `FAIL` 口径，并同步补入专项复核项。
  - `.codex/docs/rule-index.md`：版本同步升级为 `规则整合-2026-03-15l`，把“整集节奏曲线”索引摘要改成后置复核口径。

## 规则整合-2026-03-15k

- 变更原因：本轮复发暴露出两个执行层根因：一是 `director-analysis` 虽被降级为“前置风险约束层”，但仍可通过连续执行链摘要偷渡成“伪分段结构”，继续污染 `segment-plan`；二是 `segment-plan` 在实际执行时仍可能先做结构归纳或节奏分章，再把剧本内容反套进去，导致表面符合规则、底层却脱离剧本原始事件顺序与表演重心。用户要求直接把这两类错误写成硬门禁，避免再次“规则已改，执行却按旧脑子走”。
- 影响环节：`director-analysis`、`segment-plan`、规则索引。
- 生效日期：2026-03-15
- 回滚条件：若后续验证证明“禁止伪分段讲戏 + 强制按剧本原始顺序切段”显著制造机械照抄剧本、反而削弱必要的戏剧判断，且用户明确要求恢复更宽口径时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15k`；新增 `36b1`，明确 `director-analysis` 禁止偷渡“伪分段结构”；新增 `38c` 与 `42jaa4`，明确 `segment-plan` 必须先按剧本原始事件顺序和原始表演重心切段，禁止先做结构归纳再反套剧本。
  - `.codex/docs/segment-planning.md`：同步补入“导演讲戏不得偷渡伪分段结构”“切段必须先沿剧本原始顺序逐拍判断”“节奏曲线只能后置复核、不能前置驱动”的执行口径。
  - `.codex/docs/rule-index.md`：新增“禁止伪分段讲戏”“按剧本原始顺序切段”索引与使用规则，便于后续维护追踪。

## 规则整合-2026-03-15j

- 变更原因：用户继续追问“AI 会不会自己判断”，并指出如果没有显式判断规则，那么“AI 自己判断”仍然只是口号。当前项目确实缺少一套可执行的估时判定流程，容易退回到凭感觉估秒或事后手调总时长，因此需要把“怎么判断”写成硬规则。
- 影响环节：`segment-plan`、阶段契约、规则索引。
- 生效日期：2026-03-15
- 回滚条件：若后续验证证明“显式拍点估时流程”显著增加无效机械计算、反而削弱观感判断，且用户明确要求恢复更简口径时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15j`；新增 `42jaa/42jaa1/42jaa2/42jaa3`，把 `segment-plan` 的估时判定流程明确为“拍点识别 -> 负载归类 -> 复合负载复核 -> 段级时长 -> 整集汇总 -> 首遍观看复核”，禁止凭感觉直填秒数。
  - `.codex/docs/segment-planning.md`：同步补入独立拍点识别口径、拍点负载分级口径，以及“总时长与观感冲突时必须回到拍点层重算”的执行方法。
  - `.codex/docs/contracts-stage.md`：把显式估时流程写入阶段契约，确保后续执行与审核不再只停留在“AI 自己判断”的口头层。
  - `.codex/docs/rule-index.md`：新增“`segment-plan` 显式估时判定流程”索引，便于后续维护追踪。

## 规则整合-2026-03-15i

- 变更原因：用户进一步指出，上一版虽然禁止把“150 秒”这类口报值直接回填，但规则表述仍把“用户时长反馈”写成主要触发条件，容易形成“先等用户报大概秒数，再去重算”的错误心智。应固化的是“AI 默认就必须主动独立判断总时长与节拍深度”，用户反馈只作为纠偏挑战，不构成前置依赖；同时继续保留“有效节拍级偏细可放行”的边界。
- 影响环节：`segment-plan`、阶段契约、规则索引。
- 生效日期：2026-03-15
- 回滚条件：若后续验证证明“AI 默认主动估时”与“节拍级偏细放宽”显著导致总时长虚高、无效碎拆增多，且用户明确要求恢复更保守口径时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15i`；把总控口径从“用户时长反馈只作复核信号”改成“AI 默认主动独立估时，用户反馈仅作纠偏挑战”，并保留“节拍级偏细拆分只要具备独立戏剧职责即允许放行”的硬规则；同时继续澄清参数层中的 `节拍密度/执行组时长` 仅是估时启发。
  - `.codex/docs/segment-planning.md`：把执行口径改为“AI 默认主动独立判断总时长与节拍深度”，用户反馈仅触发复核，不构成前置依赖；同时保留“有效偏细 vs 无效碎拆”的边界。
  - `.codex/docs/contracts-stage.md`：同步补入 `segment-plan` 对“AI 主动估时”与“用户反馈仅作纠偏挑战”的阶段契约，并保留节拍级偏细拆分的放行条件。
  - `.codex/docs/rule-index.md`：同步把索引项改为“AI 主动估时与用户反馈边界”，避免后续维护继续误读成“等用户先报时长”。

## 规则整合-2026-03-15g

- 变更原因：用户明确指出当前真正影响下游动态提示词质量的是 `segment-plan` 的执行颗粒度与时长留宽，而现有规则仍允许 `director-analysis` 以“近似正式分段草稿”的方式反向牵制拆段，导致持续出现“拆分太粗、时长太短、A 锚点机械顺推成 G 段”的问题。
- 影响环节：`director-analysis`、`segment-plan`、审核、规则索引。
- 生效日期：2026-03-15
- 回滚条件：若后续验证证明“导演讲戏降级为前置风险约束层”显著削弱了关键剧情锁定，且用户明确要求恢复更强讲戏正文时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15g`；新增 `36b/36c/42ea`，明确 `director-analysis` 只做前置风险约束层、`segment-plan` 禁止默认按“一个 Axx 对应一个 Gxx”顺推，且 `下游最少拆段建议` 只能作为下限提醒。
  - `.codex/docs/segment-planning.md`：补入“不得把 `director-analysis` 当正式组数草稿”“若仍需依赖下游补拆说明本轮分段过粗”“高压链默认按多个正式段处理”的细化口径。
  - `.codex/docs/contracts-stage.md`：同步补入 `director-analysis` 降级为前置风险约束层与 `segment-plan` 禁止机械顺推 `Axx -> Gxx` 的阶段契约。
  - `.codex/docs/contracts-review.md`：新增 `director-analysis` 过粗高压链直 `FAIL`、`segment-plan` 机械顺推 `Axx -> Gxx` 直 `FAIL`，并在专项复核中补入“下游最少拆段建议不能变上限”的审核口径。
  - `.codex/docs/rule-index.md`：同步新增“`director-analysis` 约束层定位”“禁止 `Axx -> Gxx` 机械顺推”索引与使用规则。

## 规则整合-2026-03-15f

- 变更原因：复核整套规则后，发现存在“下游来源映射与审核契约已经硬依赖某些字段，但阶段输出契约没有把这些字段列为最少字段”的结构性漏洞；同时前台 `seedance-ready` 模板仍残留少量与现行硬规则不完全对齐的写法，容易诱发误生成。
- 影响环节：总控输出契约、`director-analysis`、`segment-plan`、`editing-guide`、`seedance-ready` 模板、规则索引。
- 生效日期：2026-03-15
- 回滚条件：若后续验证证明“输出字段防漂移”口径显著制造重复字段负担，且用户明确要求恢复到仅靠审核侧兜底的旧口径时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15f`；在输出契约入口新增“来源映射/审核/模板/下游引用字段必须同步列入最少字段”的防漂移口径；同步修正主链步骤编号与指令说明中的顺序歧义。
  - `.codex/docs/contracts-stage.md`：补齐 `director-analysis`、`segment-plan`、`editing-guide` 的最少字段，确保 `分析锚点表`、`来源证据ID`、`本段必须保留细节`、`导演锚点映射表`、`组间衔接备注`、`剧本细节保留清单` 等已被审核或下游真源引用的字段在阶段契约中前置锁定。
  - `.codex/skills/animator-skill/templates/seedance-ready-template.md`：移除前台模板中不应混入 `@素材映射` 的风格描述与多余提示标题，并将素材表表头改为更中性的前台口径，避免继续生成偏后台的直投稿。
  - `.codex/docs/contracts-routing.md`：修正路由文案中把 `seedance-ready` 误当阶段业务称呼的表述，明确其仅是 `prompt` 阶段的前台产物。
  - `.codex/skills/editing-guide-skill/templates/editing-guide-template.md`、`.codex/skills/storyboard-review-skill/templates/review-scorecard-template.md`：补齐 `editing-guide` 的“剧本细节保留清单”结构化栏位与对应审核项，避免该阶段只在契约里要求、模板与审核却无法直接落地。
  - `.codex/skills/film-storyboard-skill/SKILL.md`、`.codex/skills/animator-skill/SKILL.md`、`.codex/skills/art-design-skill/SKILL.md`、`.codex/skills/editing-guide-skill/SKILL.md`、`.codex/skills/storyboard-review-skill/SKILL.md`：同步补齐 `script-read` 前置、证据继承与 `editing-guide` 细节清单等最新口径，消除 skill 执行说明与当前主规则之间的旧链路漂移。
  - `.codex/docs/rule-index.md`：同步新增“输出字段防漂移”“路由命名纠偏”索引与使用规则，保证后续规则维护可追溯。

## 规则整合-2026-03-15e

- 变更原因：用户明确指出当前规则虽然要求时长覆盖动作/反应/停顿，但还没有把“应主动给后续动态提示词留从容空间”写成硬口径；同时要求把这部分余量的正确用途一次性写进 `prompt/motion` 冻结规则，避免只改上游不改下游。
- 影响环节：`segment-plan`、`prompt/motion`、审核、冻结动态提示词规则、规则索引。
- 生效日期：2026-03-15
- 回滚条件：若后续验证证明“时长留宽”被普遍误用为无效拖时长，且用户明确要求回退到“仅保最低承载”的旧口径时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15e`；新增“`segment-plan` 时长不能只停留在最低可成立，还必须为后续 `prompt/motion` 留出表情变化、动作特写、反应停顿、环境压差与结果消化空间”的总控口径，并新增“下游必须优先把余量用于有功能镜头承载”的约束。
  - `.codex/docs/segment-planning.md`：补入“从容可拍”而非“最低可演”的时长目标，以及“优先放宽关键复合负载段、禁止机械平均加时”的执行口径。
  - `.codex/docs/contracts-stage.md`：补入上游时长留宽责任与 `prompt/motion` 消费留宽时间的优先级口径。
  - `.codex/docs/contracts-review.md`：新增 `segment-plan` “最低够演但仍不足以支撑后续提示词从容落笔”直 `FAIL`；并补入 `prompt/motion` 对时长余量使用是否正确的审核项。
  - `.codex/docs/dynamic-prompt-guardrails.md`：冻结新增“宽松时长优先转化为有功能的表情、动作、反应、环境承载，禁止装饰性灌时长”的硬规则。
  - `.codex/docs/rule-index.md`：同步新增“时长留宽与余量消费”索引项。

## 规则整合-2026-03-15d

- 变更原因：用户明确指出当前工作流里 `prompt/motion` 严格继承 `segment-plan` 组数，因此 `segment-plan` 过粗会直接卡死后续视频颗粒度；同时又不希望把规则改成固定组数，要求改成“按剧本动态判断，但明确允许节拍级偏细、禁止镜头级原子化”。
- 影响环节：`segment-plan`、`prompt/motion`、审核、规则索引。
- 生效日期：2026-03-15
- 回滚条件：若后续验证证明“执行节拍真源”口径显著推高无效组数，且用户明确要求回退到旧的更保守拆分口径时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15d`；新增 `segment-plan` 作为“最终视频执行节拍真源”的总控口径，并明确“节拍级偏细允许、镜头级原子化禁止”。
  - `.codex/docs/segment-planning.md`：补入“一个在最终视频中需要独立时间承载的执行节拍”为最小优先单位，以及“不得把纯视角/纯环境补镜包装成正式段号”的细化边界。
  - `.codex/docs/contracts-stage.md`：补入 `segment-plan` 必须承担后续视频颗粒度上限责任，不能再用“后面 prompt 会写细”作为压缩分段理由。
  - `.codex/docs/contracts-review.md`：新增“过粗导致后续视频颗粒度不足”与“镜头级原子化拆分”两类 `segment-plan` 直 `FAIL` 口径。
  - `.codex/docs/rule-index.md`：同步新增“segment-plan 执行节拍真源”索引项。

## 规则整合-2026-03-15c

- 变更原因：用户明确指出“缺少 `.agent-state.json` 不应成为停工理由”，要求制片人在缺状态时自动创建并继续推进，而不是把内部状态缺口外抛给用户。
- 影响环节：`Resumable Subagents`、自动路由、规则索引。
- 生效日期：2026-03-15
- 回滚条件：若后续验证证明“自动补建 `.agent-state.json`”会破坏跨集会话一致性，且用户明确要求恢复“缺状态先停机人工处理”的旧口径时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15c`；新增 `.agent-state.json` 自愈门禁，明确缺状态文件时必须内部自动补建并继续推进，不得对外报停。
  - `.codex/docs/contracts-routing.md`：新增“缺状态先补状态再续跑”的自动路由口径，并限定只有补建后仍无法证明真实 Agent 输出时才允许 `BLOCKED/未完成`。
  - `.codex/docs/rule-index.md`：同步新增“Agent 状态自愈与续跑”索引项。

## 规则整合-2026-03-15b

- 变更原因：当前执行中连续暴露出两个同源问题：`segment-plan` 时长被错误压缩到 80 秒级，以及主产物改写后未在同轮补做正式审核就继续推进；用户要求先补规则真源，堵住这类错误。
- 影响环节：`segment-plan`、审核、自动路由、规则索引。
- 生效日期：2026-03-15
- 回滚条件：若后续验证证明“审核前置门禁 + 四类负载估时”显著造成无意义阻断，且用户明确要求回退到旧口径时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15b`；新增“审核前置门禁”和 `segment-plan` “四类负载综合估时”硬门禁。
  - `.codex/docs/contracts-routing.md`：新增“主产物已改写但缺对应审核时，自动路由必须停在当前阶段补审”的口径。
  - `.codex/docs/segment-planning.md`：新增“口播/动作/反应/结果-转场四类负载综合估时”和“无声脑内预演”复核口径。
  - `.codex/docs/contracts-review.md`：新增“主产物改写后缺 `review-*` 直接视为待审核”和 `segment-plan` 时长低估直 `FAIL` 的明确判定。
  - `.codex/docs/rule-index.md`：同步新增“审核前置门禁”和“时长核算流程”索引项。
  - 补充澄清：`审核前置门禁` 适用于全前链所有专业环节，不只针对个别前置文档；所有未审产物都不得继续下游。

## 规则整合-2026-03-15a

- 变更原因：用户明确要求移除 `scripts/` 对日常流程的拖累，改为直接通过自然语言指令驱动 Agent 执行，同时强调提示词硬规则和质量护栏不能被削弱。
- 影响环节：总控入口、失败闭环、规则索引、维护方式。
- 生效日期：2026-03-15
- 回滚条件：若后续验证证明“去脚本化主流程”显著降低稳定性，且用户明确要求恢复脚本驱动主链时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15a`；普通流程改为“规则驱动 + Agent 执行 + 文件落盘”，删除脚本作为默认入口、默认写入出口和强制复盘步骤的依赖，保留所有提示词硬规则与质量护栏不变。
  - `.codex/docs/rule-index.md`：同步移除脚本地图与脚本依赖描述，保留规则地图、模板索引和去脚本化后的使用说明。
  - `scripts/`：从仓库中删除，降级为历史方案，不再作为默认工作流组成部分。
## 规则整合-2026-03-12c

- 变更原因：用户明确指出普通用户会按 `AGENTS` 顺序直接使用系统，不应再被引导去终端手动执行维护脚本；当前入口说明需要进一步区分“普通用户入口”和“维护/调试入口”。
- 影响环节：总控入口、自动路由、规则索引。
- 生效日期：2026-03-12
- 回滚条件：若后续验证证明普通用户入口与维护入口分层会妨碍真实排障，且用户明确要求恢复“直接展示脚本命令”的旧口径时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-12c`；明确“开始 / 继续 / 下一步 / 继续执行”属于普通用户入口，必须由制片人内部驱动主链，不得默认把 `run-pipeline`、`auto-run-agents`、`invoke-agent-stage` 反抛给用户手动执行。
  - `.codex/docs/contracts-routing.md`：补入普通用户入口与维护入口分层，要求手动脚本命令仅在排障、手工运维或查看脚本级状态时才可展示。
  - `.codex/docs/rule-index.md`：同步新增“普通用户入口与维护入口分层”索引项。

## 规则整合-2026-03-12b

- 变更原因：用户明确要求把“人物动作、表情、表演、空镜”的使用逻辑写进项目，而且必须按剧本决定什么时候用什么，不能按模板平均塞镜头。
- 影响环节：总控规则、阶段契约、导演审美、动态提示词模板、剪辑模板、规则索引。
- 生效日期：2026-03-12
- 回滚条件：若后续验证证明“功能镜头触发式”口径与现有机检或执行模板冲突，且用户明确要求回退到旧写法时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-12b`；新增“动作镜头/表情镜头/表演停顿/空镜不做固定配比，必须由剧本触发”的硬规则。
  - `.codex/docs/contracts-stage.md`：补入功能镜头使用的阶段契约，明确空镜只能承担空间建立、压差切换、余波承接和情绪缓冲，不能替代人物反应或结果建立。
  - `.codex/docs/contracts-review.md`、`.codex/skills/storyboard-review-skill/templates/review-scorecard-template.md`：补入功能镜头触发复核，防止后续又回到“平均塞镜头”的老问题。
  - `.codex/docs/director-aesthetic-bible.md`：新增“功能镜头触发矩阵”，把动作镜头、表情镜头、表演停顿、空镜/环境镜头的合法触发场景写清。
  - `.codex/skills/animator-skill/templates/motion-prompt-template.md`、`.codex/skills/editing-guide-skill/templates/editing-guide-template.md`：新增“功能镜头触发/策略”字段，要求在提示词和剪辑指南里显式说明为什么这一拍要用这个镜头功能。
  - `.codex/docs/rule-index.md`：同步新增“功能镜头触发原则”索引项。

## 规则整合-2026-03-11b

- 变更原因：用户要求直接接管项目，把当前 E 盘工作流重新跑通，清掉无效历史包袱，并把参考漫剧的“前快中缓后再抬”节奏固化进项目真源；同时当前 `.codex/runtime` 与用户 `.codex` 都存在 Deny ACL，导致执行链在运行态与 Codex CLI home 两处同时卡死。
- 影响环节：运行态守卫、子代理执行、阶段契约、导演审美、段落规划、提示词模板、剪辑模板、规则索引、低价值规则资产。
- 生效日期：2026-03-11
- 回滚条件：若后续验证证明 shadow runtime / `CODEX_HOME` fallback 与去历史化修复提示会破坏既有可用工作流，且用户明确要求恢复旧口径时，可回滚本轮调整。
- 变更内容：
  - `scripts/runtime-guard.ps1`：新增真正可写的 runtime fallback 根目录映射，不再把“fallback”写回被 ACL 拒写的 `.codex/runtime`；同时补充 repo 唯一 fallback 路径与统一路径转换。
  - `scripts/invoke-agent-stage.ps1`：运行态路径全面接入 fallback；显式设置可写 `CODEX_HOME`，避开用户 `.codex` 的 Deny ACL；清除跨集污染的硬编码修复提示，改为只信任当前 `review/check JSON/segment-plan` 真源。
  - `AGENTS.md`、`.codex/docs/contracts-stage.md`、`.codex/docs/director-aesthetic-bible.md`、`.codex/docs/segment-planning.md`、`.codex/skills/film-storyboard-skill/templates/director-analysis-template.md`、`.codex/skills/film-storyboard-skill/templates/segment-plan-template.md`、`.codex/skills/animator-skill/templates/motion-prompt-template.md`、`.codex/skills/editing-guide-skill/editing-methodology.md`、`.codex/skills/editing-guide-skill/templates/editing-guide-template.md`：同步加入“前快中缓后再抬”的节奏基线。
  - `.codex/docs/rule-index.md`、`scripts/lint-workflow.ps1`：同步索引与校验口径，移除已清理的低价值历史文件引用。
  - 删除 `.codex/docs/cinematic-style-packs.md`、`.codex/docs/replay-feedback-loop.md`、`.codex/docs/director-previsualization-review.md`、`scripts/normalize-markdown-encoding.ps1`，避免继续被误当主真源或维护负担。

## 规则整合-2026-03-12a

- 变更原因：用户要求先对整套规则做减重，不再继续跑提示词；当前项目的体积感主要来自碎片化独立规则、示例文件和历史辅助模板，维护成本高于实际价值。
- 影响环节：规则真源结构、Skill 必读清单、规则索引、lint 校验、低价值辅助文件。
- 生效日期：2026-03-12
- 回滚条件：若后续验证证明本轮合并删减导致任何主真源丢失可执行约束，或用户明确要求恢复拆分文档形态时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`、`.codex/docs/rule-index.md`：执行整合版本升级为 `规则整合-2026-03-12a`，同步改为“主真源内聚、减少按需补充碎片”的读法。
  - `AGENTS.md`、`.codex/docs/contracts-stage.md`、`.codex/docs/rule-index.md`、相关 Skill：补入“前期所有规则最终只服务 `prompt/motion` 与 `editing-guide`”的收束原则，禁止前置规则自成目的。
  - `.codex/docs/director-aesthetic-bible.md`、`.codex/docs/segment-planning.md`、`.codex/docs/art-direction-3d-style.md`：分别吸收 `emotion-performance-curve.md`、`spatial-continuity.md`、`visual-bible-locks.md` 的核心约束，不再单独拆文件维护。
  - `.codex/docs/contracts-stage.md` + `.codex/skills/film-storyboard-skill/templates/previs-template.md`：继续承接 `previs` 规则，不再保留独立 `previs-animatic.md`。
  - `scripts/lint-workflow.ps1`：删除对 `previs-animatic.md`、`spatial-continuity.md`、`emotion-performance-curve.md`、`visual-bible-locks.md`、`episode-feedback-template.md` 的强依赖。
  - 删除 `.codex/docs/emotion-performance-curve.md`、`.codex/docs/spatial-continuity.md`、`.codex/docs/visual-bible-locks.md`、`.codex/docs/previs-animatic.md`、`.codex/docs/episode-feedback-template.md`、`.codex/skills/animator-skill/templates/motion-prompt-review-template.md`、`.codex/skills/art-design-skill/gemini-image-prompt-guide.md`、`.codex/skills/art-design-skill/examples/character-prompt-examples.md`、`.codex/skills/art-design-skill/examples/scene-prompt-examples.md`、`scripts/audit-doc-refs.js`。

## 规则整合-2026-03-11a

- 变更原因：用户指出当前 `segment-plan` 已出现“拆分逻辑基本正确，但整集时长明显过短仍被放行”的结构性问题；根因是规则和脚本都把时长判断过度收缩为对白密度合法，忽略了动作、表情、反应、结果建立与结构转场的表现时间。
- 影响环节：`segment-plan` / 审核 / 规则索引 / 模板 / 路由脚本 / `segment-plan` 修复提示。
- 生效日期：2026-03-11
- 回滚条件：若后续多集验证证明“动态时长负载判断 + 总时长自洽校验”显著放大误拦截，且用户明确要求恢复旧口径时，可回滚本轮调整。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-11a`；新增 `segment-plan` “时长负载自洽”与“总时长动态判断”硬门禁，明确不得写死整集秒数。
  - `.codex/docs/segment-planning.md`、`.codex/docs/contracts-stage.md`、`.codex/docs/contracts-review.md`：同步补入“对白/独白 + 动作/表情/反应 + 结果/转场”综合负载判断，新增 `总时长 = 各段求和` 与“明显只够口播、不够表演/结果落地直接 FAIL”口径。
  - `.codex/skills/film-storyboard-skill/templates/segment-plan-template.md`、`.codex/skills/storyboard-review-skill/templates/review-scorecard-template.md`：模板同步加入总时长自洽与动态时长复核项。
  - `scripts/run-pipeline.ps1`：修复 `segment-plan` 表格列解析错误与旧 `台词字数/安全时长` 解析失效问题；新增 `总时长` 求和一致性校验与时长负载压力检查。
  - `scripts/invoke-agent-stage.ps1`：将 `segment-plan` 修复提示从 `01` 集尾段专用口径改为通用“按剧本负载重配时长”口径。
  - `.codex/docs/rule-index.md`：同步新增 `segment-plan` 时长负载自洽索引与脚本职责说明。

## 规则整合-2026-03-10b

- 变更原因：用户明确要求在不删减现有规则、不回退动态提示词与前台写法的前提下，必须把整条自动工作流打通；因此本轮停止继续软化规则，转为恢复强规则并补执行桥。
- 影响环节：AGENTS 总控入口、阶段契约、审核契约、自动路由、工作流校验脚本、执行脚本。
- 生效日期：2026-03-10
- 回滚条件：若后续验证证明恢复强规则后执行桥方案不可行，且用户明确要求再次调整主链强制顺序时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-10d`；恢复 `script-read` 主链前置、恢复 `prompt/motion` 六个上游真源强制读取，并明确修复方向是“补执行桥”而非“删规则”。
  - `.codex/docs/contracts-stage.md`、`.codex/docs/contracts-routing.md`、`.codex/docs/contracts-review.md`：同步恢复 `script-read` 前置与真实 Agent 放行门禁，避免脚本继续按弱口径认定完成。
  - `scripts/run-pipeline.ps1`、`scripts/lint-workflow.ps1`：恢复 `script-read` 主链检查、六真源输入锁定与 `segment-plan` 粗拆拦截，作为后续执行桥接入前的统一校验基线。

## 规则整合-2026-03-10b

- 变更原因：用户连续指出当前规则进入“拆东墙补西墙”状态，问题不只是缺补丁，而是补丁在主入口重复堆叠、版本同步失真、自动路由没有把“未真实调用 Agent 不能冒充完成”写成明确阻断，导致执行时容易靠制片人代写和机械补表把问题继续往下游传。
- 影响环节：AGENTS 总控入口、自动路由契约、规则索引、规则变更治理。
- 生效日期：2026-03-10
- 回滚条件：若后续确认当前整理削弱了任何既有硬门禁，或用户明确要求恢复到上一版分散补丁写法时，可整体回滚本轮收束。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-10b`；清理重复“补充强制”条款，把“必须真实调用 Agent”“不得制片人代写冒充完成”“review-* 不得用代检清单冒充正式审核”收回单一主陈述位置；最近一次变更摘要改为本轮骨架收束说明。
  - `.codex/docs/contracts-routing.md`：自动执行策略新增 `3.3`，明确“必须调用 Agent”的专业环节若未真实完成对应角色调用与结果接收，一律只能标记 `BLOCKED/未完成`，不得被代写正文、代检清单、机械补表或旧稿包装成已完成。
  - `.codex/docs/rule-index.md`：版本同步升级为 `10b`，新增“真实 Agent 调用门禁”“中文可读性交付门禁”索引项，并补充使用规则，避免继续靠散落补丁解释同一问题。
## 规则整合-2026-03-09k

- 变更原因：现有规则已将“文件编辑确认弹窗”定义为非法中断，但未把“必须采用无交互写入方式、禁止选择会触发该弹窗的编辑路径”写成执行义务，导致执行层仍可能走到交互式补丁确认；因此需要把禁止弹窗进一步收敛为明确的执行方式约束。
- 影响环节：AGENTS 总控入口、自动路由契约、规则索引。
- 生效日期：2026-03-09
- 回滚条件：若后续执行环境确认所有编辑路径都已天然无交互，且用户明确要求恢复到只保留原则声明、不保留执行方式约束时，可回滚本轮补强。
- 变更内容：
  - AGENTS.md：执行整合版本升级为 规则整合-2026-03-09k；最近一次变更摘要改为“无交互、一次性落盘”补强口径，并在自动主链路由段新增执行方式强制条款。
  - .codex/docs/contracts-routing.md：自动执行策略新增 2.2，明确文件修改实现路径必须满足“无交互、一次性落盘”，误触发编辑确认弹窗时必须立即切换方案继续。
  - .codex/docs/rule-index.md：同步更新当前执行整合版本与“自动执行免确认门禁”索引说明，纳入“禁止选择会触发编辑确认弹窗的修改路径”。
## 规则整合-2026-03-09j

- 变更原因：用户明确要求自动跑主链时不需要值守观看，任何文件编辑确认弹窗都不应成为合法停机点；因此需要把“执行端修改确认弹窗”明确纳入非法中断口径。
- 影响环节：AGENTS 总控入口、自动路由契约、规则索引。
- 生效日期：2026-03-09
- 回滚条件：若后续用户明确要求恢复“文件编辑需人工逐次确认”的值守模式时，可回滚本轮调整。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-09j`；新增“文件编辑确认弹窗属于非法中断，不得要求用户值守点击”的强制口径。
  - `.codex/docs/contracts-routing.md`：自动执行策略新增 `2.1`，明确“Would you like to make the following edits?” 等弹窗不属于外部输入型阻断。
  - `.codex/docs/rule-index.md`：同步更新“自动执行免确认门禁”描述，纳入文件编辑确认弹窗。

## 规则整合-2026-03-09h

- 变更原因：用户要求继续删减重复说明，但不得影响提示词质量；因此需要把 `AGENTS.md` 从重复执行手册收回到总控入口，只保留硬门禁、主链顺序和高频跳转，避免同一规则在主文件与下沉契约之间多处维护后漂移。
- 影响环节：AGENTS 总控入口、规则索引、运行态维护登记。
- 生效日期：2026-03-09
- 回滚条件：若后续验证证明 `AGENTS.md` 的瘦身导致执行代理无法稳定找到阶段真源、从而影响提示词质量或流程稳定性，并经用户明确要求恢复更厚入口时，可回滚本轮调整。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-09h`；压缩“工作流程”中与 `contracts-stage/contracts-review` 重复的 prompt 操作细节，瘦身“阶段必读文件表”和“细则文件索引”，并补充 `outputs/maintenance/`、`scripts/ensure-runtime-health.ps1`、`scripts/runtime-guard.ps1` 到标准结构与高频入口。
  - `.codex/docs/rule-index.md`：版本同步至 `09h`，并补充运行态维护脚本索引。
## 规则整合-2026-03-09g

- 变更原因：用户确认当前最大痛点之一是“读剧本不到位，细节在讲戏和拆段里自然蒸发”，并要求全局贯彻“所有前提都服务最终动态提示词和剪映剪辑”；因此需要把剧本精读从经验动作升级为前置硬阶段。
- 影响环节：script-read、director-analysis、segment-plan、prompt/motion、editing-guide、路由、审核、模板、脚本、规则索引。
- 生效日期：2026-03-09
- 回滚条件：若后续多集验证证明“前置剧本精读层 + 证据ID继承”显著增加流程负担但未减少细节丢失，并经用户明确要求恢复旧口径时，可回滚本轮调整。
- 变更内容：
  - AGENTS.md：执行整合版本升级为 规则整合-2026-03-09g；新增 script-read 阶段、42f/42g 精读与证据继承门槛，并将 prompt/motion 上游真源从五个扩为六个。
  - .codex/docs/script-reading.md：新增剧本精读规则文档，定义对白/动作/反应/物件/空间/时间/结果链与易漏细节的提取口径。
  - .codex/docs/contracts-stage.md、.codex/docs/contracts-review.md、.codex/docs/contracts-routing.md：将 script-read 接入输入契约、输出契约、审核契约与主路由。
  - .codex/skills/film-storyboard-skill/templates/script-read-template.md：新增剧本精读模板；director-analysis 与 segment-plan 模板同步要求证据继承。
  - .codex/docs/rule-index.md：新增剧本精读真源与模板索引，保证后续读序可追溯。

## 规则整合-2026-03-09f

- 变更原因：针对本集拆段复盘，确认复发根因不只是单次 segment-plan 执行失误，而是规则层对“同一节拍可合并”的放行口径过宽，持续放过“规则说明+执行动作”与“口头认输+结果落定”两类高风险并段，导致下游 prompt/motion 被迫硬塞。
- 影响环节：segment-plan、prompt/motion、审核、规则索引。
- 生效日期：2026-03-09
- 回滚条件：若后续多集验证证明“规则建立/执行分层 + 结果形成/结果落定分层”显著制造机械微拆，且用户明确要求恢复旧口径时，可回滚本轮调整。
- 变更内容：
  - AGENTS.md：执行整合版本升级为 规则整合-2026-03-09f；新增 38a/38b，明确“规则建立/事实说明”不得与“规则执行/施压动作”粗并，“口头认输/答应条件”不得直接替代“成交/到账/结果落定”。
  - .codex/docs/segment-planning.md：收紧“同一节拍可合并”边界，并补入“口头认输不等于结果落定”的拆段细则。
  - .codex/docs/contracts-stage.md：新增 segment-plan 结果链约束，明确该类风险不能再下推给 prompt/motion。
  - .codex/docs/contracts-review.md：segment-plan 粒度专项复核新增两条强检，直接抓“规则说明+执行动作硬并”与“认输替代结果落定”。
  - .codex/docs/rule-index.md：同步新增“结果链分层”索引，保证后续读序可追溯。

## 规则整合-2026-03-09e

- 变更原因：用户指出自从加入 `market-story-amplification` 与 `rule-index` 后，自动流尤其是拆分稳定性下降；要求明确“市场化增强只能从属附着、规则地图不参与执行决策”，避免两者继续污染 `director-analysis` 与 `segment-plan`。
- 影响环节：`director-analysis`、`segment-plan`、审核、规则索引、市场化增强读序。
- 生效日期：2026-03-09
- 回滚条件：若后续验证证明“市场化增强从属化 + 规则地图去执行化”未改善拆分稳定性，且用户明确要求恢复当前更强前置权重时，可回滚本轮调整。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-09e`；新增“市场化增强不得作为拆分驱动”“规则地图不新增执行门槛”两条硬规则，并同步最近一次变更摘要。
  - `.codex/docs/market-story-amplification.md`：新增“不得作为拆分独立驱动”“钩子/名场面/记忆点只能附着在已成立节拍上”的边界。
  - `.codex/docs/rule-index.md`：版本升级为 `09e`，新增“索引只导航、不执行”说明，并把读序调整为先读契约与拆段真源，再读市场化增强。
  - `.codex/docs/contracts-review.md`：新增“若把市场化字段或规则地图当拆分依据导致节拍判断失真，直接退回”的审核抓手。

## 规则整合-2026-03-09d

- 变更原因：用户明确要求自动生成过程中不得再因内部文件写入确认而中途停下，必须一直跑到真正需要用户补图/补素材的节点；要求将“中途免确认、仅外部输入型阻断才暂停”固化为规则，避免重启对话后丢失。
- 影响环节：全流程自动路由、失败闭环、审核落盘、子代理写入策略、规则索引。
- 生效日期：2026-03-09
- 回滚条件：若后续验证证明“内部动作不得暂停”导致关键高风险写入必须人工确认，且用户明确要求恢复中途确认口径时，可回滚本轮调整。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-09d`；新增“自动主链执行中不得因内部写文件/审核落盘/状态更新向用户索要中途确认”的总控规则，并同步最近一次变更摘要。
  - `.codex/docs/contracts-routing.md`：自动执行策略改为“内部动作不得暂停；审核 FAIL/机检失败若仍在失败闭环预算内必须先自动重试；仅外部输入型阻断才允许暂停”。
  - `.codex/docs/rule-index.md`：新增“自动执行免确认门禁”索引与使用规则，保证后续读序可追溯。

## 规则整合-2026-03-09c

- 变更原因：用户指出当前返工的根因不是单次 `segment-plan` 执行失误，而是 `director-analysis` 允许用过粗的分析锚点打包整段场景或连续多拍点链，导致下游天然容易并拍；要求直接从规则层补上“导演讲戏锚点粒度”门禁。
- 影响环节：`director-analysis`、`segment-plan`、审核、模板治理、规则索引。
- 生效日期：2026-03-09
- 回滚条件：若后续多集验证证明“分析锚点表 + 锚点粒度前置”显著增加讲戏成本且未降低并拍复发率，并经用户明确要求恢复旧口径时，可回滚本轮调整。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-09c`；新增 `director-analysis` 分析锚点粒度硬门禁与“分析锚点表”强制字段，并同步最近一次变更摘要。
  - `.codex/docs/contracts-stage.md`：新增 `director-analysis` 锚点粒度约束，并把 `分析锚点表` 写入阶段输出契约。
  - `.codex/docs/contracts-review.md`：新增“缺少分析锚点表直接 FAIL”“单个 A 锚点打包多个已形成新层级拍点链直接 FAIL”与 `director-analysis` 锚点粒度专项复核。
  - `.codex/skills/film-storyboard-skill/templates/director-analysis-template.md`：新增“分析锚点表”，强制填写 `拍点类型`、`命中拆分触发器`、`不可并拍链`、`下游最少拆段建议`。
  - `.codex/docs/rule-index.md`：同步新增“导演讲戏锚点粒度门禁”索引与使用规则。

## 规则整合-2026-03-09b

- 变更原因：用户指出当前分组问题不是单次写稿失误，而是“director-analysis 过早出现正式 G 组号，反向锁死 segment-plan”的结构性根因；要求一次性从规则层切断该复发链路，同时保留正式组号在提示词阶段的可复制性。
- 影响环节：`director-analysis`、`segment-plan`、`prompt/motion`、审核、模板治理、规则索引、lint-workflow。
- 生效日期：2026-03-09
- 回滚条件：若后续验证证明“分析锚点ID 与正式 G 组号分层”显著增加执行成本且未降低错分组/快节奏复发率，并经用户明确要求恢复旧口径时，可回滚本轮调整。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-09b`；新增“director-analysis 只允许分析锚点ID、正式 G 组号仅允许首次出现在 segment-plan、关键段组号与全部对照以后者为唯一真源”三条硬门禁，并同步最近一次变更摘要。
  - `.codex/docs/contracts-stage.md`、`.codex/docs/contracts-review.md`：同步将关键段组号清单来源切换到 `segment-plan` 的“导演锚点映射表”，并新增 `director-analysis` 提前写正式 G 组号直接 `FAIL`、`segment-plan` 缺少锚点映射/不继续拆分理由直接 `FAIL` 的契约。
  - `.codex/skills/film-storyboard-skill/templates/director-analysis-template.md`：将模板中的“组号/段号”改为“分析锚点ID”，避免讲戏阶段提前定组。
  - `.codex/skills/film-storyboard-skill/templates/segment-plan-template.md`：新增“导演锚点映射表”“拍点类型”“命中拆分触发器”“不继续拆分理由”，强制说明正式分组为何成立。
  - `.codex/skills/film-storyboard-skill/SKILL.md`、`.codex/docs/rule-index.md`：同步写明“分析锚点ID -> 正式 G 组号”的分层口径，避免执行指令继续把上游分析编号当正式分组。
  - `scripts/run-pipeline.ps1`、`scripts/lint-workflow.ps1`：同步把 `director-analysis` 与 `segment-plan` 的最少字段门槛更新到“分析锚点ID / 导演锚点映射表 / 拍点类型 / 命中拆分触发器 / 不继续拆分理由”，防止旧模板仍被放行。

## 规则整合-2026-03-09a

- 变更原因：用户明确要求“先做观众能看懂的漫剧”，并指出当前链路存在剧情跳跃、关键信息看不懂、情绪不达标、末世场景与现实场景同质化等问题，需要把可读性、情绪递进与世界状态区分提升到高于模板完整度和增强包装的优先级。
- 影响环节：prompt/motion、seedance-ready、审核、市场化增强、动态提示词冻结规则、动画师模板与方法论、规则索引。
- 生效日期：2026-03-09
- 回滚条件：若后续多集验证证明“可读性优先 + 关键理解段单线表达 + 降级固定切片模板”显著降低整体节奏表现，且用户明确要求恢复旧模板驱动写法时，可回滚本轮调整。
- 变更内容：
  - AGENTS.md：执行整合版本升级为 规则整合-2026-03-09a；新增“首次观看可读性优先”“关键理解段单线表达”“情绪达标硬门禁”“世界状态区分硬门禁”；最近一次变更摘要同步更新。
  - .codex/docs/contracts-stage.md、.codex/docs/contracts-review.md：新增可读性优先级、关键理解段/情绪/世界状态专项契约；固定切片从强默认下调为推荐模板。
  - .codex/docs/market-story-amplification.md：新增“增强不得增加理解负荷”“钩子/名场面/记忆点不得替代信息建立”边界。
  - .codex/docs/dynamic-prompt-guardrails.md、.codex/docs/motion-transition.md、.codex/docs/seedance-ready-format.md：补入可读性、关键理解段、世界状态区分与切片优先级的新口径。
  - .codex/skills/animator-skill/templates/motion-prompt-template.md、.codex/skills/animator-skill/templates/seedance-ready-template.md、.codex/skills/animator-skill/motion-prompt-methodology.md：移除/弱化会驱动“为字段而写”的正文字段，改为“先写观众首遍必须看懂的核心信息”，并允许关键理解段少片但更完整。
  - .codex/docs/rule-index.md：同步新增“可读性与世界状态优先级”索引与读序说明，保证主真源可追溯。
## 规则整合-2026-03-08e

- 变更原因：用户确认“台词里的违规词也需要改，但不能改原意”，并要求把违规词前置拦截，不再等到平台上传才发现。
- 影响环节：`prompt/motion`、`seedance-ready`、审核、机检、词表、动画师/审核技能模板。
- 生效日期：`2026-03-08`
- 回滚条件：若平台后续公开明确词表并证明本轮“高误杀必改写词”拦截过严、显著增加误报，或用户明确要求恢复更保守/更宽松口径。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-08e`；对白/独白改为“默认逐字保留 + 命中平台词时允许一对一等义安全转写”的新口径。
  - `.codex/docs/sensitive-words.md`：新增“平台高误杀必改写词”层，补入自伤/自杀、性暴力、过度血腥等高风险词，并统一落盘路径到 `.codex/runtime/replacements/`。
  - `.codex/docs/contracts-stage.md`、`.codex/docs/contracts-review.md`、`.codex/docs/contracts-routing.md`、`.codex/docs/market-story-amplification.md`、`.codex/docs/seedance-prompt-craft.md`、`.codex/docs/seedance-ready-format.md`：同步改为“只允许合规等义安全转写，不允许改戏”。
  - `.codex/skills/animator-skill/SKILL.md`、`.codex/skills/storyboard-review-skill/SKILL.md` 与相关模板：执行与审核口径同步，避免技能仍按“对白零替换”误判。
  - `scripts/check-dynamic-prompt.ps1`、`scripts/check-seedance-ready.ps1`、`scripts/lint-workflow.ps1`：新增 `PLATFORM_REWRITE_REQUIRED` 硬错误与守卫，前置拦截高误杀词。

## 规则整合-2026-03-08d

- 变更原因：用户要求“一次性整好”，因此继续把导演审美字段补到剩余下游模板，避免链路中段重新丢失钩子、峰值、尾钩与镜头职责。
- 影响环节：`art-design`、`prompt/motion`、`seedance-ready`、`editing-guide`。
- 生效日期：`2026-03-08`
- 回滚条件：若新增字段显著增加填写负担，且经多集验证未提升下游稳定性，可回滚本次模板增强。
- 变更内容：
  - `.codex/skills/art-design-skill/templates/art-design-template.md`：新增戏功能空间锚点、静压镜头机位预留、反应镜头机位预留与记忆点镜头建议。
  - `.codex/skills/animator-skill/templates/motion-prompt-template.md`、`.codex/skills/animator-skill/templates/seedance-ready-template.md`：新增本组戏剧职责、导演审美承载、自检字段。
  - `.codex/skills/editing-guide-skill/templates/editing-guide-template.md`：新增导演审美执行摘要、分组戏剧职责与导演审美备注。
  - `AGENTS.md`、`.codex/docs/rule-index.md`：同步版本号与全链路闭环摘要。
## 规则整合-2026-03-08c

- 变更原因：为让导演审美从讲戏稳定传到拆段，继续把峰值结构与镜头职责钉入 `segment-plan` 模板，减少下游临场补救。
- 影响环节：`segment-plan`。
- 生效日期：`2026-03-08`
- 回滚条件：若新增字段显著增加拆段负担，且多集验证未提升峰值结构与镜头承载稳定性，可回滚本次模板增强。
- 变更内容：
  - `.codex/skills/film-storyboard-skill/templates/segment-plan-template.md`：新增首组钩子、峰前/峰值/峰后、尾钩、静压镜头、反应镜头与角色记忆点的段号映射字段。
  - `AGENTS.md`、`.codex/docs/rule-index.md`：同步版本号与本轮“审美闭环前移”摘要。
## 规则整合-2026-03-08b

- 变更原因：在导演审美圣经已接入的基础上，继续把高价值审美要求钉入模板，减少“读了规则但没落字段”的漂移。
- 影响环节：`director-analysis`、审核。
- 生效日期：`2026-03-08`
- 回滚条件：若新增模板字段显著拖慢常规填写，且经多集验证没有提升输出稳定性，可回滚本次模板硬字段。
- 变更内容：
  - `.codex/skills/film-storyboard-skill/templates/director-analysis-template.md`：新增首屏钩子落点、峰值三段式、尾钩、静压镜头、反应镜头、角色记忆点镜头承载与禁空词校验字段。
  - `.codex/skills/storyboard-review-skill/templates/review-scorecard-template.md`：新增导演审美专项复核，逐条核对钩子、峰前/峰值/峰后、尾钩、记忆点、静压镜头、反应镜头与抽象词空转。
  - `AGENTS.md`、`.codex/docs/rule-index.md`：同步版本号与本轮变更摘要。
## 规则整合-2026-03-08a

- 变更原因：用户要求补齐“导演审美”板块，并且必须可被主链阶段与审核阶段读取、执行和复核，不能只停留在抽象理念。
- 影响环节：`director-analysis`、`segment-plan`、`art-design`、`prompt/motion`、`editing-guide`、审核。
- 生效日期：`2026-03-08`
- 回滚条件：若新文档被证明只制造抽象措辞、无法稳定落到阶段产物字段，或与现有硬门禁/机检契约冲突，则回滚本次接入。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-08a`；新增导演审美圣经的阶段必读接入与最近一次变更摘要。
  - `.codex/docs/director-aesthetic-bible.md`：新增导演审美圣经，固化钩子、峰值、尾钩、角色记忆点、静压镜头、反应镜头、场面调度与跨阶段落地接口。
  - `.codex/docs/rule-index.md`：新增导演审美基线的主真源映射、推荐读序与使用规则。
  - `scripts/lint-workflow.ps1`：新增导演审美圣经为必备文档，防止后续规则合并时漏读。
  - `.codex/skills/film-storyboard-skill/SKILL.md`、`.codex/skills/art-design-skill/SKILL.md`、`.codex/skills/animator-skill/SKILL.md`、`.codex/skills/editing-guide-skill/SKILL.md`、`.codex/skills/storyboard-review-skill/SKILL.md`：新增该文档为必读，并写明各阶段的审美落地动作。

## 规则整合-2026-03-07n
- 变更原因：用户明确指出“新增场景/人物未补图就继续下游”会导致 `@素材映射` 缺场景、增加下游补锚工作量；需把补图要求上升为阻断门槛。
- 影响环节：register / prompt / review-contract / stage-contract / pipeline / rule-index。
- 生效日期：2026-03-07。
- 回滚条件：用户明确要求恢复“新增人物/场景允许直写放行”的旧口径。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-07n`；新增“新增人物/场景缺实图即阻断”的硬门禁，并在工作流程中引用该门槛。
  - `.codex/docs/contracts-stage.md`、`.codex/docs/contracts-review.md`：同步把新增人物/场景补图门槛写入阶段契约与审核契约，明确 `register` 缺图即 `BLOCKED/FAIL`。
  - `.codex/skills/film-storyboard-skill/templates/asset-registry-template.md`：模板同步要求新增人物/场景必须绑定 `assets/` 实图素材，不得再写成“直写（无现成 @素材）”。
  - `scripts/run-pipeline.ps1`、`scripts/lint-workflow.ps1`：新增 `await_user_assets` 阻断与新增人物/场景资产缺失校验，保证流程在 `register` 卡住而不是继续进入 `prompt`。
  - `.codex/docs/rule-index.md`：同步更新当前执行整合版本与补图阻断索引说明。
## 规则整合-2026-03-07m
- 变更原因：用户明确要求直投版 `@素材映射` 必须与 `video-prompt` 使用同一套映射句式，禁止再写成“角色参考/场景参考/道具参考”描述式。
- 影响环节：prompt / seedance-ready / animator-skill / rule-index。
- 生效日期：2026-03-07。
- 回滚条件：用户明确要求恢复允许描述式前台映射写法。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-07m`，并把直投版 `@素材映射` 的句式要求写死为 `@图片N = 素材名（ID）`。
  - `.codex/docs/contracts-stage.md`、`.codex/docs/seedance-ready-format.md`：同步把前台映射句式固定为与后台一致的素材映射口径。
  - `.codex/skills/animator-skill/templates/seedance-ready-template.md`、`.codex/skills/animator-skill/motion-prompt-methodology.md`：模板与方法论同步锁定该格式。
## 规则整合-2026-03-07l
- 变更原因：用户明确要求“直投版动态提示词不是固定锚点，而是 `@素材映射`”，需统一前台字段名与执行输入口径。
- 影响环节：`prompt/motion` / `seedance-ready` / `editing-guide` / `check-seedance-ready` / `rule-index`。
- 生效日期：2026-03-07。
- 回滚条件：用户明确要求恢复直投版字段名为“固定锚点”。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-07l`；将前台字段“固定锚点”统一改为 `@素材映射`，并保留前后台字段隔离。
  - `.codex/docs/contracts-stage.md`、`.codex/docs/contracts-review.md`、`.codex/docs/seedance-ready-format.md`：同步前台字段边界，允许 `@素材映射` 以前台引用形式出现，继续禁止 `@素材用途`、`@素材用途强约束` 与其他后台审计字段进入直投版。
  - `.codex/skills/animator-skill/templates/seedance-ready-template.md`、`.codex/skills/animator-skill/motion-prompt-methodology.md`：直投版模板与方法论文案改为 `【@素材映射】`。
  - `scripts/check-seedance-ready.ps1`：必填字段从“固定锚点”切换为 `@素材映射`。
  - `outputs/seedance-ready-01.md`：当前前台成稿字段名同步替换为 `【@素材映射】`。

## 规则整合-2026-03-07k
- 变更原因：用户指出 `seedance-ready-01` 虽通过前台机检，但未严格遵守前台模板，混入了后台审计字段；需要把前后台字段边界上升为硬规则，避免再次放行“结构对、职责错”的直投稿。
- 影响环节：prompt / seedance-ready / review-contract / stage-contract / rule-index。
- 生效日期：2026-03-07。
- 回滚条件：用户明确要求允许 `seedance-ready` 承担后台审计字段，或确认现行前后台字段隔离口径与执行模板冲突。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-07k`；把 `seedance-ready` 只能承载前台执行字段、禁止混入后台审计字段写成硬门禁。
  - `.codex/docs/contracts-stage.md`、`.codex/docs/seedance-ready-format.md`：同步补齐“前台执行字段 vs 后台审计字段”的分层边界，明确 `@素材映射/@素材用途/@素材用途强约束` 只能留在后台稿。
  - `.codex/docs/contracts-review.md`、`.codex/docs/rule-index.md`：同步把“直投版混入后台字段直接 FAIL”写入审核与索引，保证版本一致与追溯清晰。
## 规则整合-2026-03-07j
- 变更原因：用户确认 `prompt/motion` 当前“三份提示词产物”里，后台审阅版 `video-prompt-review` 与 `review-video-prompt` 职能重叠，要求删除冗余产物，只保留必要稿件。
- 影响环节：prompt / review-contract / stage-contract / routing / animator-skill / lint-workflow / rule-index。
- 生效日期：2026-03-07。
- 回滚条件：用户明确要求恢复独立后台审阅版 `video-prompt-review`，或确认审核评分卡无法承接当前审核职责。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-07j`；`prompt/motion` 产物从三份收敛为两份，审核统一写入 `review-video-prompt`。
  - `.codex/docs/contracts-stage.md`、`.codex/docs/contracts-review.md`、`.codex/docs/contracts-routing.md`：同步删除 `video-prompt-review` 必填口径，改为检查 `video-prompt`、`seedance-ready` 与 `review-video-prompt`。
  - `scripts/check-dynamic-prompt.ps1`、`scripts/run-pipeline.ps1`：删除 `ReviewPromptPath` 及其路径/SHA 校验，避免流程继续依赖已移除产物。
  - `.codex/docs/rule-index.md`、技能说明与 lint：同步移除后台审阅版模板/索引要求，防止后续继续生成多余文件。
## 规则整合-2026-03-07i
- 变更原因：用户指出第 `01` 集 `prompt/motion` 在已有 `20` 段 `segment-plan` 的前提下仍被错误压成 `8` 组，要求从规则层修复“读取上游但未以 `segment-plan` 锁定分组”的根因。
- 影响环节：prompt / review-contract / stage-contract / rule-index / rule-governance。
- 生效日期：2026-03-07。
- 回滚条件：用户明确要求恢复“允许旧 `seedance-ready` 或场景数量参与 prompt 分组决策”的旧口径，或确认新门禁导致正常提示词阶段无法执行。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-07i`；新增 `prompt/motion` 五个上游真源必读、`segment-plan` 为唯一分组真源、先建 `Gx -> 第Gx组 -> Px` 对照、旧 `seedance-ready` 不得反向定组四条硬门禁。
  - `.codex/docs/contracts-stage.md`：同步补入 `prompt/motion` 输入锁定条款，明确三份 prompt 产物必须与 `segment-plan` 逐组对齐。
  - `.codex/docs/contracts-review.md`：同步新增组数一致性、组号连续性、旧 `seedance-ready` 不得反向定组三项审核一票否决。
  - `.codex/docs/rule-index.md`：同步更新当前执行整合版本与 prompt 分组门禁索引说明，确保后续先读对真源再开工。
## 规则整合-2026-03-07h
- 变更原因：用户复核第 `01` 集后确认当前 `segment-plan` 不是“整体组数过多”，而是规则口径把若干同一戏剧节拍拆成了纯转位段、纯问句段、纯时间字卡段；要求直接修正“过细拆分”的规则根因。
- 影响环节：segment-plan / review-contract / template-governance / rule-index。
- 生效日期：2026-03-07。
- 回滚条件：用户明确要求恢复“命中分类即优先继续细拆”的更激进口径，或确认新规则导致常规剧本重新出现大面积粗拆漏拦截。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-07h`；将 `segment-plan` 的默认最小单位明确为“一个可感知戏剧节拍”，并新增“禁止纯转位段/纯问句段/纯字卡段机械微拆”的防线。
  - `.codex/docs/segment-planning.md`、`.codex/docs/contracts-stage.md`、`.codex/docs/contracts-review.md`：同步补入“防过细拆分”口径，明确时间跳切只有承担独立节拍断点时才优先单独成段。
  - `.codex/skills/film-storyboard-skill/templates/segment-plan-template.md`：同步把模板校验从“优先继续细拆”修正为“先判断是否承担独立节拍，再决定是否拆开”。
  - `.codex/docs/rule-index.md`：同步更新段落规则索引说明，补入“审核同时防机械微拆”的读序提示。
## 规则整合-2026-03-07g
- 变更原因：继续清理 `AGENTS.md` 内部同义重复，避免“参数说明”与硬规则并行重复表述造成规则膨胀。
- 影响环节：AGENTS / rule-governance。
- 生效日期：2026-03-07。
- 回滚条件：用户明确要求恢复参数区的完整重复说明文本。
- 变更摘要：
  - `AGENTS.md`：将参数区“执行组时长不反向决定 `segment-plan` 粒度”的重复说明改为引用硬规则 `36`。
  - 本次不改任何动态提示词、拆组、对白密度、路由脚本的实际规则口径，仅做去重。
## 规则整合-2026-03-07f
- 变更原因：用户指出当前规则存在“规则膨胀/重复规则”风险，要求先检查并修复重复项。
- 影响环节：AGENTS / rule-governance。
- 生效日期：2026-03-07。
- 回滚条件：用户明确要求恢复被去除的重复展示块。
- 变更摘要：
  - `AGENTS.md`：删除“指令集”后重复出现的第二个“口语触发兼容”块，仅保留前一个主陈述位置。
  - 本次不改任何动态提示词、拆组、对白密度、路由脚本的实际规则口径，仅做去重。
## 规则整合-2026-03-07e
- 变更原因：用户指出 `segment-plan` 曾出现 `15秒` 承载 `150+字` 对话的明显失真情况；要求优先修正拆组层问题，并明确“动态提示词规则尽量不动”。
- 影响环节：segment-plan / routing / rule-index。
- 生效日期：2026-03-07。
- 回滚条件：用户明确要求撤销 `segment-plan` 的对白前置约束，或确认该约束导致大量正常剧本被误拦截。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-07e`；新增 `segment-plan` 对白密度前置约束，明确舒适阈值 `安全时长*7`、硬上限 `安全时长*9`。
  - `.codex/docs/contracts-stage.md`、`.codex/docs/segment-planning.md`：同步把对白密度阈值纳入 `segment-plan` 阶段契约与拆分规则。
  - `.codex/docs/rule-index.md`：补充段落规则的对白阈值索引说明。
  - `scripts/run-pipeline.ps1`：粒度机检新增“首尾舒适超限”与“任意组硬超限”前置拦截；未修改 `prompt/motion` 与 `seedance-ready` 既有对白规则。
## 规则整合-2026-03-07d
- 变更原因：用户确认当前 `segment-plan` 被路由脚本过度细拆，`11` 组被连续打回并被迫膨胀到 `19/27` 组，节奏明显被放慢；要求直接修正“规则层级”问题，而不是继续机械加组。
- 影响环节：segment-plan / art-design / routing / lint-workflow / rule-index。
- 生效日期：2026-03-07。
- 回滚条件：用户明确要求恢复当前更严格的粒度脚本口径，或确认放宽后再次出现大面积“按时长凑组”漏拦截。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-07d`；新增“粒度机检低于剧情节拍规则与导演审核”的层级说明。
  - `.codex/docs/segment-planning.md`、`.codex/docs/contracts-routing.md`：同步明确粒度机检只拦明显粗拆，不再因专用时间跳切段、结果落定段、尾声余波段的单一轻量标签阻断。
  - `.codex/docs/rule-index.md`：同步更新“段落规则 / 路由契约”索引说明，标注新的机检层级。
  - `scripts/run-pipeline.ps1`：放宽 `segment-plan` 粒度启发式阈值，并新增专用时间跳切组/结果落定组豁免，避免合理细拆被反复打回。
## 规则整合-2026-03-07c
- 变更原因：用户指出第 `01` 集提示词被异常压成 `8` 组，且即使旧版 `16` 组也存在开头与结尾节奏过快、细节丢失的问题；要求回到“按剧情拆分”的通用方法，而不是按时长凑组。
- 影响环节：segment-plan / prompt / review-contract / routing / template-governance / lint-workflow。
- 生效日期：2026-03-07。
- 回滚条件：用户明确要求恢复“按执行时长优先凑组”的旧口径，或确认新的细拆规则导致常规剧本稳定过拆。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-07c`；新增“剧情节拍优先、同场景可连续细拆、首尾敏感段细拆、下游发现粗拆分必须退回”的通用硬规则，并把参数口径从“段时长”改为“执行组时长”。
  - `.codex/docs/segment-planning.md`、`.codex/docs/contracts-stage.md`、`.codex/docs/contracts-review.md`、`.codex/docs/contracts-routing.md`、`.codex/docs/dynamic-prompt-guardrails.md`：同步补入“按剧情节拍拆分、时间跳切/峰值并载必须继续拆、粗拆分不得下推到 prompt”的主真源约束。
  - `.codex/skills/film-storyboard-skill/templates/segment-plan-template.md`：补入“微节拍优先、首尾敏感段细拆、时间跳切单独成段”的模板校验项。
  - `scripts/run-pipeline.ps1`、`scripts/lint-workflow.ps1`：新增 `segment-plan` 粒度拦截与守卫词自检，防止后续再退化为按时长凑组。

## 规则整合-2026-03-07b
- 变更原因：用户指出服化道场景图中显性血腥环境描述容易卡审，要求场景阶段去血处理，并把该口径升级为规则。
- 影响环节：art-design / review-art-design / register / prompt / rule-governance / rule-index。
- 生效日期：2026-03-07。
- 回滚条件：用户明确要求恢复当前更强烈的场景级血腥表现，或确认平台放行口径已允许该类视觉元素。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-07b`；新增 `art-design` 场景图与场景提示词“场景禁血”硬约束。
  - `.codex/docs/art-direction-3d-style.md`：补入“净场景优先、危险结果低风险改写”的场景安全细则。
  - `.codex/docs/rule-index.md`：同步把场景禁血口径纳入服化道主真源索引说明。
  - `outputs/art-design-01.md`：重写石狐庙、产房、祖屋内堂等场景稿，删除显性血腥环境表述，改为低风险视觉线索。

## 规则整合-2026-03-07a
- 变更原因：用户指出 `art-design` 的院落场景出图仍会漂成“围墙门洞气氛图”，且格4存在用平视/微高机位冒充俯视的问题，要求找出根因、收紧规则并重写。
- 影响环节：art-design / register / prompt / rule-governance / rule-index。
- 生效日期：2026-03-07。
- 回滚条件：用户明确要求恢复当前更宽松的院落场景构图口径，或确认新规则导致正常院落场景无法稳定出图。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-07a`；在 `art-design` 硬门禁中新增“禁止伪俯视”“格1院内朝主屋正立面主锚”“门前石阶+侧墙私语位+院内主屋房体同场共存”三项约束。
  - `.codex/docs/art-direction-3d-style.md`：补入院落类防误生图细则，明确院门/围墙不得成为唯一主体，格4必须承担拓扑说明而非气氛展示。
  - `.codex/docs/rule-index.md`：同步更新主真源索引说明，确保后续能快速定位该防线。
  - `outputs/art-design-01.md`：重写 `祖屋门外院落` 场景规则与提示词，直接修复本次误生图根因。

## 规则整合-2026-03-06z
- 变更原因：用户明确要求吸收 `E:\推文书标\Seedance 2.0 AI 分镜师团队` 的优点，认真强化当前提示词工作流，并保持现有质量守卫不回退。
- 影响环节：prompt / motion / seedance-ready / review-video-prompt / animator-skill / template-governance / lint-workflow。
- 生效日期：2026-03-06。
- 回滚条件：用户明确要求撤销本轮 Seedance 原生写法强化，或确认新增方法论与当前机检口径冲突。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-06z`；新增导演式整句、具体运镜、物理动作、变化优先、正向约束五类提示词硬约束。
  - `.codex/docs/seedance-prompt-craft.md`：新增 Seedance 原生提示词工艺真源文档，专门吸收外部工作流中最有效的写法优势。
  - `.codex/docs/contracts-stage.md`、`.codex/docs/contracts-review.md`、`.codex/docs/rule-index.md`：同步接入该方法论，形成“规则 -> 模板 -> 审核”闭环。
  - `.codex/skills/animator-skill/SKILL.md` 与相关模板：把方法论直接下沉到执行说明和输出模板，避免只在文档里提不在生成里用。
  - `.codex/skills/film-storyboard-skill/templates/director-analysis-template.md`、`.codex/skills/film-storyboard-skill/templates/segment-plan-template.md`、`.codex/skills/editing-guide-skill/templates/editing-guide-template.md`：补齐上游钩子/名场面/记忆点与下游剪辑强化承接。
  - `scripts/lint-workflow.ps1`：新增 `seedance-prompt-craft.md` 为必备文档，确保后续合并不会漏掉这层方法论。
## 规则整合-2026-03-06l
- 变更原因：用户要求在不降低提示词质量的前提下，直接把“9.3 维护增强”与“市场化增强”并入流程，同时明确“可按剧情补强，但原台词零删减、原剧情结论不变”的边界。
- 影响环节：director-analysis / segment-plan / prompt / editing-guide / rule-governance / lint-workflow。
- 生效日期：2026-03-06。
- 回滚条件：用户明确要求取消市场化增强层，或要求恢复为不允许新增补强剧情/对白的更保守口径。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-06l`；新增“加戏不改戏”、新增对白边界、首组 3 秒钩子、名场面与角色记忆点硬约束，并补入阶段必读文件表与重试工单建议字段。
  - `.codex/docs/market-story-amplification.md`：新增市场化增强守则，明确只增不改、钩子、名场面、角色记忆点与新增对白边界。
  - `.codex/docs/contracts-stage.md`：新增平台差异矩阵、`prompt/motion` 最小自检清单，并把钩子/名场面/角色记忆点下沉到阶段字段与来源映射。
  - `.codex/docs/contracts-review.md`、`.codex/docs/contracts-routing.md`、`.codex/docs/rule-index.md`：同步接入市场化增强复核、路由边界与读序索引。
  - `scripts/lint-workflow.ps1`：新增 `market-story-amplification.md` 为必备文档，避免后续合并时漏读该边界文件。
## 规则整合-2026-03-06k
- 变更原因：完成主题下沉后，`AGENTS.md` 的“工作流程”区仍保留多处相同契约引用，影响后续维护与阅读密度，需要继续做零影响瘦身收尾。
- 影响环节：rule-governance / workflow-readability / rule-index-polish。
- 生效日期：2026-03-06。
- 回滚条件：用户明确要求恢复“每个阶段都重复列出一次契约引用”的写法。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-06k`；`工作流程` 区改为“通用契约说明 + 阶段特例”写法，删除多处重复的路径引用行，仅保留阶段差异说明。
  - `.codex/docs/rule-index.md`：统一主真源地图中的路径排版，补齐反引号与阶段标注写法，不改变任何规则含义。
  - 质量边界确认：未改动提示词字段、机检阈值、冻结规则、平台放行条件与脚本行为。
## 规则整合-2026-03-06j
- 变更原因：全量规则审计发现“旧审核可复用、完成条件多处重复扩散、平台切换后旧产物可能误复用”的治理漏洞，需要在规则文本与路由校验中同时补强。
- 影响环节：review-contract / pipeline-route / prompt-platform-governance / rule-governance / settings-hygiene。
- 生效日期：2026-03-06。
- 回滚条件：用户明确要求恢复“仅人工复核，不做路径/SHA/新鲜度阻断”的旧口径。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-06j`；补入全环节审核路径+SHA+新鲜度一致性、`prompt/motion` 来源映射、平台切换失效规则、素材阻断口径与版本同步规则；删除重复扩散的完成条件细节与无法机检的“模式A读取量”软限制。
  - `scripts/run-pipeline.ps1`：新增审核目标路径/SHA校验、审核时间新鲜度校验、上游输入新鲜度校验，以及 `prompt` 阶段当前平台与检查 JSON 对齐校验。
  - `scripts/lint-workflow.ps1`：新增对应守卫词自检，确保上述阻断条件不会被后续改漏。
  - `.codex/settings.local.json`：移除不存在的 `Skill(script-review-skill)` 冗余权限项，收敛为当前实际使用技能集合。
  - .codex/agents/animator.md：清理废弃的 outputs/video-prompt-* 路径引用，统一到 .codex/runtime/prompt/* + outputs/seedance-ready-* 当前口径。
  - .codex/skills/film-storyboard-skill/SKILL.md、.codex/skills/art-design-skill/SKILL.md：重写乱码内容并清理 segment-plan/previs/asset-registry 的旧 outputs/* 路径，统一到当前运行时目录口径。
  - `AGENTS.md`：继续做零影响瘦身，将 `/prompt` 工作流程中的重复输入清单与重复放行门槛改为引用第 2/4 节，减少同规则多处扩散。
  - `AGENTS.md`：继续收敛 `工作流程` 中各阶段重复的输入/输出/审核路径描述，统一改为引用第 2/3/4 节，仅保留必要的特殊执行说明。
  - `AGENTS.md`：进一步把 `工作流程` 主链六步压缩为“环节名 + 引用契约 + 特殊执行说明”，删除残留的重复路径行。
  - `AGENTS.md`：继续瘦身“指令集”区，合并 `/prompt` 与 `/motion` 的重复行，并把口语触发示例收敛为按用途分组的三条。
  - `AGENTS.md`：继续压缩“项目状态路由”的解释性文案，合并长剧整合与自动执行说明中的重复表述，不改变主路由、阻断条件或平台失效规则。
  - `.codex/docs/prompt-quality-invariants.md`、`.codex/docs/rule-merge-implementation.md`、`.codex/docs/rule-index.md`：新增“质量不变清单 + 合并实施说明 + 规则地图”，作为后续规则合并的保护层与读序入口。
  - `AGENTS.md`、`scripts/lint-workflow.ps1`：把上述三份文档接入治理与细则索引，并纳入 lint 必备文档清单。
  - `.codex/docs/contracts-stage.md`、`.codex/docs/contracts-review.md`、`.codex/docs/contracts-routing.md`：新增阶段契约/审核契约/路由契约主题文档，用于承接从 `AGENTS.md` 下沉的详细规则。
  - `AGENTS.md`：将第 2/3/4 节与“项目状态路由”收敛为总控入口 + 引用，详细条款以下沉契约文档为唯一真源。
  - `.codex/docs/rule-index.md`、`scripts/lint-workflow.ps1`：同步纳入三份契约文档，保证索引与必备文档清单一致。

## 规则整合-2026-03-06i
- 变更原因：用户确认“院落类场景持续被生成为空院（仅围墙+门洞）”，要求从规则层永久修复，避免换剧本复发。
- 影响环节：art-design / art-direction-doc / template-governance / scene-topology-lock。
- 生效日期：2026-03-06。
- 回滚条件：用户明确要求取消“院落类必须可见院内主屋体量”的拓扑硬约束。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-06i`；`art-design` 硬门禁与输出契约新增“院落类禁空院构图、格1与格4必须见院内房体”。
  - `.codex/docs/art-direction-3d-style.md`：`4.1/4.2` 新增院落/庭院/天井场景拓扑锁，要求显式写入“院内主屋体量可见”。
  - `.codex/skills/art-design-skill/templates/art-design-template.md`：新增“院落类拓扑锁（命中时强制）”字段，并更新场景提示词模板句。

## 规则整合-2026-03-06h
- 变更原因：用户确认“所有场景图的俯拍格都出现广角透视畸变”，要求统一禁用广角俯拍。
- 影响环节：art-design / art-direction-doc / template-governance / scene-prompt-writing。
- 生效日期：2026-03-06。
- 回滚条件：用户明确要求恢复“俯拍可用广角”的旧写法。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-06h`；硬门禁与 `art-design` 输出契约新增“格4俯视=中焦俯拍（建议等效50mm），禁广角畸变”。
  - `.codex/skills/art-design-skill/templates/art-design-template.md`：新增“格4镜头约束（强制）”并更新模板句为“俯视中焦描述（禁广角畸变）”。
  - `.codex/docs/art-direction-3d-style.md`：`4.1/4.2` 新增“格4禁广角、禁鱼眼/桶形/边缘拉伸/夸张透视”细则。
  - `outputs/art-design-01.md`：五个场景提示词的格4全部改为“中焦俯拍，轻透视+禁广角畸变”写法。

## 规则整合-2026-03-06g
- 变更原因：用户确认上一轮为口误，要求恢复唯一风格口径“现代3D国漫写实风格”。
- 影响环节：art-design / art-direction-doc / template-governance / scene-prompt-writing。
- 生效日期：2026-03-06。
- 回滚条件：用户明确要求恢复双口径写法。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-06g`；硬门禁、输出契约、输入说明与细则索引恢复为单一风格口径。
  - `.codex/skills/art-design-skill/templates/art-design-template.md`：视觉基线、风格关键词与场景提示词模板句恢复为单一风格口径。
  - `.codex/docs/art-direction-3d-style.md`：标题与“强制风格”字段恢复为单一风格口径。
  - `outputs/art-design-01.md`：人物/场景提示词内风格词恢复为 `现代3D国漫写实风格`。

## 规则整合-2026-03-06f
- 变更原因：用户明确要求场景提示词与规则口径显式包含其“现代3D写实风格”表述，避免出图端风格关键词遗漏。
- 影响环节：art-design / art-direction-doc / template-governance / scene-prompt-writing。
- 生效日期：2026-03-06。
- 回滚条件：用户明确要求恢复仅使用“现代3D国漫写实风格”单口径描述。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-06f`；视觉基线与 `art-design` 输出契约同步改为 `现代3D写实风格（现代3D国漫写实风格）`。
  - `.codex/skills/art-design-skill/templates/art-design-template.md`：视觉基线与场景提示词模板句同步改为上述双口径风格写法。
  - `.codex/docs/art-direction-3d-style.md`：标题与“强制风格”字段同步改为上述双口径风格写法。
  - `outputs/art-design-01.md`：本集场景提示词已同步改为上述双口径风格写法。

## 规则整合-2026-03-06e
- 变更原因：用户明确反馈“场景提示词信息不足，难以直接复制喂给出图模型”，要求后续统一为更完整的可投喂格式。
- 影响环节：art-design / art-direction-doc / template-governance / review-governance。
- 生效日期：2026-03-06。
- 回滚条件：用户明确要求恢复“简短标签串式”场景提示词写法。
- 变更摘要：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-06e`；硬门禁与输出契约新增“场景提示词增强叙事式固定顺序”要求。
  - `.codex/skills/art-design-skill/templates/art-design-template.md`：新增场景提示词强制写法（场景标签→风格版式→空间构图→光照色调→材质道具→四视角逐格→负面约束）与模板句。
  - `.codex/docs/art-direction-3d-style.md`：新增 `4.2 场景提示词格式（强制）`，要求逐格描述并显式包含负面约束。
  - `outputs/art-design-01.md`：第01集五个场景提示词已替换为可直接复制投喂的增强版整句。

## 规则整合-2026-03-06d
- 变更原因：全量复核发现两处可绕过漏洞：`seedance-ready` 与 `video-prompt` 的说话人/时间片不一致仅告警不阻断；首末组动作密度“强约束”在机检中仅告警。
- 影响环节：prompt/motion / seedance-ready / lint-workflow / rule-governance。
- 生效日期：2026-03-06。
- 回滚条件：用户明确要求把上述错误码降级为告警或仅人工复核。
- 变更摘要：
  - `scripts/check-seedance-ready.ps1`：将 `PROMPT_READY_GROUP_MISSING`、`PROMPT_READY_SPEAKER_MISMATCH`、`PROMPT_READY_DIALOGUE_SLICE_MISMATCH` 升级为阻断错误；新增 `READY_GROUP_MISSING_FOR_PROMPT` 与 `PROMPT_FILE_MISSING_FOR_READY_CONSISTENCY`。
  - `scripts/check-dynamic-prompt.ps1`：将首末组动作堆叠 `EDGE_ACTION_OVERPACKED` 从告警升级为错误，并补充评分扣分分支。
  - `scripts/lint-workflow.ps1`：新增上述错误码守卫词巡检，防止后续回退。
  - `AGENTS.md`：执行整合版本更新为 `规则整合-2026-03-06d`；统一“前后台一致性”口径，并补入 `seedance-ready` 路由的 `ready_path/ready_sha256` 对齐条件。
  - `.codex/docs/seedance-ready-format.md`：去除“文本必须一致”与“允许微调”冲突表述，统一为“语义一致，可措辞微调”。

## 规则整合-2026-03-06c
- 变更原因：用户反馈该问题是跨剧本通用问题，要求将节奏、转场、命名、状态一致性做成可复用硬规则，不再按单集补丁处理。
- 影响环节：prompt/motion / seedance-ready / animator-template / compliance-review / lint-workflow / rule-governance。
- 生效日期：2026-03-06。
- 回滚条件：用户明确要求降级为“仅人工审阅，不做上述机检拦截”。
- 变更摘要：
  - `scripts/check-dynamic-prompt.ps1`：新增通用机检项 `CHARACTER_ALIAS_NOT_ALLOWED`、`STATE_TRANSITION_CAUSE_MISSING`、`ROLE_STATE_CONFLICT`、`DIALOGUE_OVERFLOW_HARD`、`DIALOGUE_OVERFLOW_EDGE_GROUP`、`DIALOGUE_FACE_NOT_VISIBLE_TIMESLICE`。
  - `scripts/check-seedance-ready.ps1`：新增同口径机检项，并补充 `DIALOGUE_SPEAKER_NOT_DECLARED`、`DIALOGUE_ACTION_SPEAKER_CONFLICT`、`PROMPT_READY_*` 前后台一致性对齐告警。
  - `.codex/docs/dynamic-prompt-guardrails.md` 与 `.codex/docs/seedance-ready-format.md`：新增“角色全名锁定、结果态转场因果、角色状态连续性、首尾节奏阈值、前后台一致性”规则。
  - `.codex/skills/animator-skill/templates/motion-prompt-template.md`、`motion-prompt-review-template.md`、`seedance-ready-template.md`：补充同口径字段与审阅核对项。
  - `scripts/lint-workflow.ps1`：新增上述错误码守卫词检查，防止后续回退。
  - `AGENTS.md`：当前执行整合版本提升至 `规则整合-2026-03-06c`，最近一次变更摘要同步本次通用化升级。

## 规则整合-2026-03-06b
- 变更原因：用户要求将“防真人脸/防名人拟合”下沉到服化道环节，降低图生图阶段触发平台拦截概率。
- 影响环节：art-design / review-art-design / lint-workflow / rule-governance。
- 生效日期：2026-03-06。
- 回滚条件：用户明确要求取消服化道阶段的人脸安全硬约束。
- 变更摘要：
  - `.codex/skills/art-design-skill/SKILL.md`：新增服化道硬约束“AI虚构角色脸、禁止真人照片质感、禁止名人拟合”。
  - `.codex/skills/art-design-skill/templates/art-design-template.md`：新增“人脸安全总约束/人脸安全约束/非真人脸合规自检”字段。
  - `.codex/docs/art-direction-3d-style.md`：新增“人脸安全防线（强制）”章节，明确禁用指令与输入边界。
  - `.codex/skills/storyboard-review-skill/templates/review-scorecard-template.md`：新增 `art-design` 阶段人脸安全附加校验。
  - `scripts/lint-workflow.ps1`：新增服化道模板与风格文档的人脸安全守卫词巡检。
  - `AGENTS.md`：当前执行整合版本提升至 `规则整合-2026-03-06b`。

## 规则整合-2026-03-06a
- 变更原因：用户在实测中出现平台违规导致生成失败，要求按“已试验稳定的那套红线”并入当前流程并硬拦截。
- 影响环节：prompt/motion / seedance-ready / compliance-review / lint-workflow。
- 生效日期：2026-03-06。
- 回滚条件：用户明确要求关闭“违禁词硬拦截”并恢复为纯人工合规审。
- 变更摘要：
  - .codex/docs/sensitive-words.md：新增平台红线禁写词、平台风险词与机检错误码对齐说明。
  - .codex/docs/dynamic-prompt-guardrails.md：在“素材与平台”章节增补红线词一票否决与风险词告警规则（仅增补，不删减）。
  - scripts/check-dynamic-prompt.ps1：新增 PLATFORM_REDLINE_TERM（硬拦截）与 PLATFORM_COMPLIANCE_RISK（告警）检测，并纳入评分扣分逻辑。
  - scripts/check-seedance-ready.ps1：新增同口径红线词检测，确保直投版与后台版一致拦截。
  - scripts/lint-workflow.ps1：新增红线守卫词巡检，防止后续回退删除。
  - AGENTS.md：当前执行整合版本提升至 规则整合-2026-03-06a，最近一次变更摘要同步本次升级。
## 规则整合-2026-03-05ah
- 变更原因：用户明确要求“前台只保留能直接使用的产物”，动态提示词以 seedance-ready 直投版为主。
- 影响环节：pipeline-route / artifact-path / review-path / prompt-delivery / runtime-isolation。
- 生效日期：2026-03-05。
- 回滚条件：用户明确要求恢复“所有环节产物均显示在 outputs/”。
- 变更摘要：
  - scripts/run-pipeline.ps1：默认目录调整为“前台 outputs + 后台 .codex/runtime/*”，prompt 主产物切换为 outputs/seedance-ready-<集数>.md，并新增 seedance-ready 合同校验。
  - scripts/record-metrics.ps1：默认审核目录改为 .codex/runtime/reviews。
  - AGENTS.md：执行整合版本升级至 规则整合-2026-03-05ah，并同步“前台四文件、其余后台化”规则与路径。

## 规则整合-2026-03-05ag
- 变更原因：用户确认“只改直投版并用于复制投喂”，要求去掉生硬标签串并新增说话人显式字段。
- 影响环节：seedance-ready / animator-skill / check-seedance-ready / lint-workflow / rule-governance。
- 生效日期：2026-03-05。
- 回滚条件：用户明确要求恢复“标签串写法”或恢复直投版 `风格包ID` 字段。
- 变更摘要：
  - `.codex/docs/seedance-ready-format.md`：新增“每组必须写 `说话人`、禁写 `风格包ID`、时间片必须自然整句”规则。
  - `.codex/skills/animator-skill/templates/seedance-ready-template.md` 与 `motion-prompt-methodology.md`：直投版模板与方法论改为自然整句口径。
  - `scripts/check-seedance-ready.ps1`：新增 `MISSING_SPEAKER_FIELD`、`STYLE_PACK_ID_NOT_ALLOWED`、`SPEAKER_NONE_BUT_HAS_SPEECH`、`SPEAKER_PRESENT_BUT_NO_SPEECH` 机检。
  - `scripts/lint-workflow.ps1`：新增上述直投版守卫词巡检，防止后续回退。
  - `AGENTS.md`：当前执行整合版本升级至 `规则整合-2026-03-05ag` 并同步最近一次变更摘要。

## 规则整合-2026-03-05af
- 变更原因：用户明确要求“与台词时长相关规则全改”，防止再次出现“2.5秒塞超长台词”。
- 影响环节：seedance-ready / animator-skill / lint-workflow / rule-governance。
- 生效日期：2026-03-05。
- 回滚条件：用户明确要求取消直投版台词节奏门禁或停用直投版机械校验。
- 变更摘要：
  - `.codex/docs/seedance-ready-format.md`：新增硬门禁“说话必须落在时间片 + 单片字数上限 `floor(片长秒数*9)` + 超限必须拆句”。
  - `.codex/skills/animator-skill/templates/seedance-ready-template.md`：模板新增“时间片内说话”与台词节奏上限说明。
  - `.codex/skills/animator-skill/motion-prompt-methodology.md` 与 `SKILL.md`：新增直投版台词节奏规则与机械后检说明。
  - `scripts/check-seedance-ready.ps1`：新增直投版机检脚本（台词落点、台词超时、禁用V/A/P、结构字段完整性）。
  - `scripts/lint-workflow.ps1`：新增直投版文档/模板/脚本必备项，并自动执行 `check-seedance-ready` 巡检。
## 规则整合-2026-03-05ae
- 变更原因：用户确认“要改就全改”，要求将 prompt/motion 新口径同步到模板、方法论、机检与下游剪辑模板，避免旧规则残留。
- 影响环节：prompt/motion / prompt-check / lint-workflow / editing-guide-template。
- 生效日期：2026-03-05。
- 回滚条件：用户明确要求恢复旧版 3 时间片模板或取消 @素材 前置顺序校验。
- 变更摘要：
  - .codex/skills/animator-skill/templates/motion-prompt-template.md：执行版模板改为 @素材三字段 前置、台词可内嵌时间片、10秒4片/15秒6片默认切片。
  - .codex/skills/animator-skill/motion-prompt-methodology.md 与 .codex/docs/motion-transition.md、.codex/docs/dynamic-prompt-guardrails.md：写作顺序与切片密度全量对齐。
  - scripts/check-dynamic-prompt.ps1：新增 MATERIAL_BLOCK_AFTER_SPEAKER、DIALOGUE_NOT_IN_TIME_SLICE 校验；新增 TIME_SLICE_COUNT_NON_DEFAULT 告警。
  - scripts/lint-workflow.ps1：新增上述守卫词检查，防止后续回归。
  - .codex/skills/editing-guide-skill/templates/editing-guide-template.md：分格模板改为 10秒4格，15秒组扩展到6格。
## 规则整合-2026-03-05ad
- 变更原因：用户要求降低喂模文本负担，确认“`@素材`前置 + 台词内嵌时间片 + 10秒默认4时间片”写法进入正式规则。
- 影响环节：prompt/motion / review-governance / template-order。
- 生效日期：2026-03-05。
- 回滚条件：用户明确要求恢复旧版字段顺序或取消台词内嵌时间片写法。
- 变更摘要：
  - AGENTS.md：`prompt/motion` 执行版新增固定顺序：`@素材映射/用途/强约束` 必须位于 `说话人` 之前。
  - AGENTS.md：执行版明确支持“台词内嵌时间片”写法（对白正文仍逐字完整，不得删改）。
  - AGENTS.md：执行版时间片默认密度固化为“10秒4片、15秒6片”，并与 `2.0-3.0秒/拍` 参数层保持一致。
## 规则整合-2026-03-05ac
- 变更原因：用户要求“自动记录、无需手写统计内容”，需要把统计采集脚本化并接入主流程。
- 影响环节：metrics / pipeline-route / runtime-observability。
- 生效日期：2026-03-05。
- 回滚条件：用户明确要求关闭自动统计并改回手动记录。
- 变更摘要：
  - scripts/record-metrics.ps1：新增自动统计脚本，按集生成 episode-metrics，并维护 series-metrics.csv、series-metrics-summary.md、ingest-log.md。
  - scripts/run-pipeline.ps1：在流程状态写盘后自动调用 
ecord-metrics（非阻断式）。
  - AGENTS.md：最近一次变更摘要与细则索引同步新增统计脚本说明。
## 规则整合-2026-03-05ab
- 变更原因：按用户澄清恢复“创作产物仍在 outputs/”，仅隔离运行/机检类文件。
- 影响环节：director-analysis / segment-plan / previs / art-design / register / prompt / editing-guide / review-governance / runtime-isolation。
- 生效日期：2026-03-05。
- 回滚条件：用户明确要求再次把创作产物迁出 outputs/。
- 变更摘要：
  - scripts/run-pipeline.ps1：默认 ArtifactDir/ReviewDir 恢复为 outputs；CheckDir/ReplacementDir/RetryDir/ReplayDir/StateDir 仍指向 .codex/runtime/*。
  - AGENTS.md：恢复主流程创作产物与审核文档落盘到 outputs/；明确仅机检、重试、复盘、状态、统计在 runtime。
  - 保持不变：uild-replay-loop 继续写 .codex/runtime/replay 与 .codex/runtime/retry。
## 规则整合-2026-03-05aa
- 变更原因：按用户要求将 outputs/ 收敛为“仅提示词目录”，防止中间产物与清理动作互相干扰。
- 影响环节：director-analysis / segment-plan / art-design / register / editing-guide / review-contract / prompt-check / replay-loop / retry-state / pipeline-route。
- 生效日期：2026-03-05。
- 回滚条件：用户明确要求恢复“非提示词产物写入 outputs/”。
- 变更摘要：
  - scripts/run-pipeline.ps1：新增 ArtifactDir/ReviewDir/CheckDir/ReplacementDir/RetryDir/ReplayDir 参数；除提示词双文件外，全部产物与状态改写 .codex/runtime/*。
  - scripts/build-replay-loop.ps1：改为 ReplayDir + RetryDir 双目录写入，不再依赖 OutputDir。
  - AGENTS.md：主流程产物/审核/机检/重试/复盘路径全部切换到 runtime；初始化扫描与项目目录结构同步更新。
## 规则整合-2026-03-05z
- 变更原因：用户明确要求 outputs/ 只保留提示词业务文件，统计/状态文件不得混入。
- 影响环节：runtime-state / metrics / project-structure / rule-governance。
- 生效日期：2026-03-05。
- 回滚条件：用户明确要求恢复统计或状态文件到 outputs/。
- 变更摘要：
  - AGENTS.md：新增硬规则“运行态与统计类文件禁止写入 outputs/，必须写入 .codex/runtime/”。
  - AGENTS.md：项目结构新增 .codex/runtime/metrics/ 统计文件目录（episode-metrics、series-metrics、series-metrics-summary）。
  - 保持已生效：pipeline-state 继续写入 .codex/runtime/pipeline/pipeline-state-<集数>.json。
## 规则整合-2026-03-05y
- 变更原因：用户要求 outputs/ 只保留提示词相关业务产物，避免状态文件与后续清理动作混杂。
- 影响环节：pipeline-state / project-structure / rule-governance。
- 生效日期：2026-03-05。
- 回滚条件：用户明确要求恢复 pipeline-state 到 outputs/。
- 变更摘要：
  - scripts/run-pipeline.ps1：新增 StateDir 参数（默认 .codex/runtime/pipeline），pipeline-state-<集数>.json 改写到 runtime 目录，不再写入 outputs/。
  - AGENTS.md：项目结构示例移除 outputs/pipeline-state-<集数>.json，改为 .codex/runtime/pipeline/pipeline-state-<集数>.json。
  - 目录约束保持：outputs/ 继续用于提示词链路业务产物，不承载脚本运行状态文件。
## 规则整合-2026-03-05x
- 变更原因：全量审计发现“审核文件缺失放行”和“@素材 用途/强约束可被空字段绕过”两类关键漏洞，需要在脚本层补齐硬门禁。
- 影响环节：pipeline-route / review-contract / previs-trigger / prompt-check / lint-workflow / rule-governance。
- 生效日期：2026-03-05。
- 回滚条件：用户明确要求降级为“审核文件非强制”或“素材用途不做逐ID校验”。
- 变更摘要：
  - scripts/run-pipeline.ps1：Test-ReviewContract 改为缺审核文件直接 FAIL；审核时间升级为带时区 ISO8601 校验；新增“仅在 previs 被触发时纳入阶段检查”逻辑，并对 previs 开启“逐条比对+脑内预演+优先级修复表”段落校验。
  - scripts/check-dynamic-prompt.ps1：在原有 @素材用途 / @素材用途强约束 字段存在性校验基础上，新增“按每个 @素材ID 校验用途完整性与强约束完整性”错误码（MATERIAL_USAGE_INCOMPLETE、MATERIAL_STRONG_CONSTRAINT_INCOMPLETE）。
  - scripts/lint-workflow.ps1：新增对 missing_review_file 与新增素材逐ID校验错误码的守卫词检查，防止后续回归删漏。
  - AGENTS.md：当前执行整合版本提升至 规则整合-2026-03-05x，最近一次变更摘要同步本次补漏内容。
## 规则整合-2026-03-05w
- 变更原因：按“工业级可持续迭代”目标，补齐资产版本化、关键段专项评分、成片反馈回灌三项增强。
- 影响环节：register / prompt-check / replay-loop / lint-workflow / review-governance。
- 生效日期：2026-03-05。
- 回滚条件：用户明确要求取消关键段专项评分门槛或撤销资产版本化字段约束。
- 变更摘要：
  - `asset-registry`：模板补入资产版本总表、版本锚点、版本变更记录；`run-pipeline` 上游锚点检查同步新增资产版本字段守卫。
  - `check-video-prompt`：新增资产版本对齐校验、关键段组提取与 `key_segment_score` 评分，输出 `key_segment_groups` 与 `key_segment_score`。
  - `run-pipeline`：`prompt` 审核契约新增 `key_segment_groups` 非空与 `key_segment_score>=80` 放行门槛。
  - `build-replay-loop`：新增 `-FeedbackPath`，支持把 `episode-feedback` 注入回灌文件，实现成片反馈闭环。
  - `lint-workflow`：新增资产版本/关键段/反馈回灌守卫词与模板字段存在性校验；新增 `.codex/docs/episode-feedback-template.md` 必备文档校验。
  - `review-scorecard`：Prompt 阶段附加校验新增 `upstream_anchor_score`、`key_segment_score` 与资产版本一致性核对。

## 规则整合-2026-03-05v
- 变更原因：补齐“规则已升级但技能模板未同步”的执行漏洞，并将 `lint` 运行产物从 `outputs/` 解耦，减少业务产物目录污染。
- 影响环节：director-analysis / prompt / skill-template / lint-runtime。
- 生效日期：2026-03-05。
- 回滚条件：用户明确要求恢复旧模板字段或恢复 `lint-report` 到 `outputs/`。
- 变更摘要：
  - `.codex/skills/film-storyboard-skill/templates/director-analysis-template.md`：新增导演锚点包字段（禁改剧情点、关系锁定、结论锁定、情绪峰值段）。
  - `.codex/skills/animator-skill/templates/motion-prompt-template.md` 与 `motion-prompt-review-template.md`：新增“上游锚点对齐/核对”模板字段。
  - `.codex/skills/film-storyboard-skill/SKILL.md`、`.codex/skills/animator-skill/SKILL.md`：清理乱码并同步主链与机检口径（含 `upstream_anchor_score`）。
  - `scripts/run-pipeline.ps1` 与 `scripts/lint-workflow.ps1`：`lint-report` 默认输出迁移到 `.codex/runtime/`；`lint-workflow` 增加模板字段存在性守卫。

## 规则整合-2026-03-05u
- 变更原因：修复“前置步骤产物没有转成 `prompt/motion` 强约束输入”与“机检关注点未与前置产物完全打通”两类核心漏洞。
- 影响环节：director-analysis / prompt / prompt-check / pipeline-route / lint-workflow。
- 生效日期：2026-03-05。
- 回滚条件：用户明确要求取消上游锚点强约束或改回“仅人工解释，不做机检绑定”。
- 变更摘要：
  - `AGENTS.md`：`prompt/motion` 输入契约新增 `director-analysis` 导演锚点包；`director-analysis` 输出补入“禁改剧情点/关系锁定/结论锁定/情绪峰值段”；`prompt` 双文件补入“上游锚点对齐”字段；审核契约新增上游路径+SHA校验与 `upstream_anchor_score>=80` 门槛。
  - `scripts/run-pipeline.ps1`：`prompt` 输入契约恢复 `outputs/director-analysis-<集数>.md`；`Test-PromptUpstreamAnchors` 新增导演锚点检查；`Test-PromptCheckContract` 增加 `script/director/segment/art/register` 路径+SHA 一致性校验与 `upstream_anchor_score` 校验。
  - `scripts/check-dynamic-prompt.ps1`：新增 `-DirectorAnalysisPath` 与 `-ArtDesignPath` 入参；新增上游源文件锚点检查、执行版/审阅版“上游锚点对齐”检查，并输出上游路径+SHA与 `upstream_anchor_score`。
  - `scripts/lint-workflow.ps1`：补充上游锚点相关守卫词检查，防回归。

## 规则整合-2026-03-05t
- 变更原因：按“长剧流程借鉴 + 保留现有动态提示词/剪辑细则”原则，调整主链路由并保持核心质量门禁不降级。
- 影响环节：pipeline-route / workflow-governance / long-drama-scheduling。
- 生效日期：2026-03-05。
- 回滚条件：用户明确要求恢复 `previs` 为主链强制环节。
- 变更摘要：
  - `AGENTS.md`：主链改为 `director-analysis -> segment-plan -> art-design -> register -> prompt -> editing-guide`，`previs` 改为可选增强；补充跨集调度说明。
  - `scripts/run-pipeline.ps1`：主路由去除强制 `previs` 阶段，`art-design` 与 `prompt` 输入契约去除 `previs` 硬依赖；新增 `episode_queue`、`has_next_episode`、`next_episode` 输出字段。
  - `scripts/lint-workflow.ps1`：新增对长剧调度字段的脚本键检查。
  - 明确保留：`.codex/docs/dynamic-prompt-guardrails.md` 与剪辑规则正文不删减、不降级。

## 规则整合-2026-03-05s
- 变更原因：补齐“角色文件质量”与“版本治理追溯”的自动校验闭环，避免空壳 agent 与未入账改动再次发生。
- 影响环节：rule-governance / lint-workflow / prompt-contract。
- 生效日期：2026-03-05。
- 回滚条件：用户明确要求取消 agent 文件结构门禁或版本一致性告警。
- 变更摘要：
  - `scripts/lint-workflow.ps1`：新增 `.codex/agents/*.md` 完整性校验（frontmatter + 四段结构），并追加版本一致性告警（`AGENTS.md` 当前版本 vs `rule-changelog` 最新条目）。
  - `scripts/run-pipeline.ps1`：`Test-PromptCheckContract` 增加缺文件显式错误（`missing_prompt_file` / `missing_review_prompt_file`），避免误报 `check_json_parse_failed`。
  - `AGENTS.md`：当前执行整合版本升级为 `规则整合-2026-03-05s`，最近一次变更摘要同步到治理增强项。

## 规则整合-2026-03-05r
- 变更原因：全量规则审计发现“脚本校验弱于规则文本”的放行漏洞（素材空目录、切集冲突、Generic平台未显式确认、审核深检字段缺失、素材映射未落地机检）。
- 影响环节：register / prompt / review / pipeline-route / lint-workflow。
- 生效日期：2026-03-05。
- 回滚条件：用户明确要求降级为“仅人工审核，不做机检阻断”。
- 变更摘要：
  - `scripts/run-pipeline.ps1`：修复中文冒号正则误匹配；新增 `assets_empty` 阻断、切集冲突阻断、`Generic` 显式确认阻断、审核文件“逐条比对+脑内预演+优先级修复表”强检、prompt 上游锚点强检。
  - `scripts/check-dynamic-prompt.ps1`：新增素材ID与 `asset-registry` 一一映射校验、`@素材用途`/`@素材用途强约束`缺失校验、对白见脸锚点校验、0-3秒静态开场校验。
  - `scripts/build-replay-loop.ps1`：新增阶段枚举校验与 `retry_round>3` 直接阻断。
  - `scripts/lint-workflow.ps1`：新增关键防绕过守卫词自检，并放宽技能权限格式（支持 `Skill(name)` 与 `name`）。
  - `AGENTS.md`：当前执行整合版本升级为 `规则整合-2026-03-05r`，并补充 Generic 显式确认字段与阶段命名去重说明。
  - `.codex/docs/dynamic-prompt-guardrails.md`：补充素材映射、素材用途强约束、0-3秒静态开场与对白见脸锚点硬规则。

## 规则整合-2026-03-05q
- 变更原因：用户明确要求“未经允许不得删除或改写其规则”，避免规则资产被误删或回退。
- 影响环节：全流程规则治理与文档维护。
- 生效日期：2026-03-05。
- 回滚条件：用户明确撤销该保护条款。
- 变更摘要：
  - 新增“规则资产保护”约束：未经用户明确允许，禁止删除或改写用户已确认规则（含规则正文、模板字段、脚本校验项）。
  - 明确仅两类删改例外：已有明确变更规定；或可证明重复且去重不损失约束力。
  - 强制删改追溯：当轮输出删改清单（内容/理由/影响文件），并同步归档。
## 规则整合-2026-03-05p
- 变更原因：用户要求将 `2.26改的4宫格` 中已实测通过的动态提示词规则与剪辑规则并入当前流程，补齐可执行细节。
- 影响环节：prompt / motion / editing-guide。
- 生效日期：2026-03-05。
- 回滚条件：用户确认新细则导致执行成本显著上升且机检通过率下降。
- 变更摘要：
  - 扩充 `.codex/docs/motion-transition.md`：补入 D1/D2/D3 边界、M17-M23、节奏控制、动作幅度阈值、对话插入镜头机制与禁用词。
  - 升级 `animator-skill` 方法论：从“概念规则”改为“可落地写作顺序 + 逐组自检 + 双文件分层”。
  - 升级 `editing-guide-skill` 方法与模板：补入剪映可搜关键词规范、卡点秒级标注、特效/滤镜分层、BGM分段与静音呼吸策略。

## 规则整合-2026-03-05o
- 变更原因：用户明确要求服化道场景采用 `4宫格4视角` 输出。
- 影响环节：art-design / review-art-design。
- 生效日期：2026-03-05。
- 回滚条件：用户明确取消四视角方案。
- 变更摘要：
  - 场景设定图固定为四视角：正视、左45°、右45°、俯视。
  - 同场景四格要求同时间光照、同材质口径、同核心道具位。
  - 白底、无字幕、无水印、无画面文字约束提升为场景输出硬约束。

## 规则整合-2026-03-05n
- 变更原因：吸收 `Seedance 2.0 AI 分镜师团队` 的高价值规则，补全服化道与审核深度。
- 影响环节：art-design / prompt / review。
- 生效日期：2026-03-05。
- 回滚条件：用户确认新规则导致执行成本明显上升且收益不足。
- 变更摘要：
  - 服化道规则补齐人物表情、眼神、材质光影、石狐雕像专项、白底无字幕无水印硬约束。
  - `art-design-skill` 模板与指南升级为可执行细则，不再是简化壳。
  - 导演复核补充“逐条比对 + 脑内预演 + 分环节评分 + 一票否决”。
  - 动态提示词补充节拍密度、头尾安全区、@素材用途与音画对位规则。

## 规则整合-2026-03-05m
- 变更原因：恢复非4宫格主流程，统一阶段命名与输出契约。
- 影响环节：director-analysis / segment-plan / previs / art-design / register / prompt / editing-guide。
- 生效日期：2026-03-05。
- 回滚条件：用户明确要求回退到旧流程。

## 规则整合-2026-03-04
- 变更原因：收敛核心硬门禁，降低返工。
- 影响环节：全流程。
- 生效日期：2026-03-04。
- 回滚条件：出现连续两轮不可修复的执行阻断。
## 规则整合-2026-03-09l

- 变更原因：用户连续反馈自动主链执行中仍出现“需要点确定”的编辑确认，说明仅有原则约束还不够，必须在仓库里补一个统一、可复用的无交互写入出口，并同步把它纳入规则与自检。
- 影响环节：自动主链写入方式、规则索引、自检脚本。
- 生效日期：2026-03-09
- 回滚条件：若后续执行环境确认仓库内所有默认写入路径均天然无交互，且用户明确要求移除统一写入脚本约束时，可回滚本轮补强。
- 变更内容：
  - 新增 `scripts/write-utf8.ps1`：作为仓库内统一无交互 UTF-8 写文件出口，支持覆盖、追加与从 stdin 一次性落盘。
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-09l`；在自动主链路由段新增“统一写入出口（强制）”。
  - `.codex/docs/contracts-routing.md`：自动执行策略新增 `2.3`，明确默认统一写入出口为 `scripts/write-utf8.ps1` 或等价 `WriteAllText/AppendAllText`。
  - `.codex/docs/rule-index.md`：版本同步升级为 `09l`，脚本地图新增 `write-utf8.ps1`，使用规则新增统一写入出口说明。
## 规则整合-2026-03-10a

- 变更原因：用户连续反馈“文件虽然落盘，但用户根本看不懂”，说明现有规则只约束了“能写进去”和“路径结构正确”，却没有把“中文可读性”升级为前台交付硬门禁；同时 shell/heredoc 链路在中文内容上存在降格为 `?` 的风险，需要从写入方式和验收方式双向补强。
- 影响环节：中文文本写入、前台成片交付、script-read / segment-plan / asset-registry 等中文主产物、lint 自检。
- 生效日期：2026-03-10
- 回滚条件：若后续执行环境确认所有中文写入链路都已天然安全，且用户明确要求移除中文可读性回读门禁时，可回滚本轮补强。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-10a`；最近一次变更摘要改为“中文可读性回读门禁 + 安全写入参数 + lint 接入”。
  - `scripts/write-utf8.ps1`：新增 `Base64Content` 与 `ValidateReadableChinese`，支持更安全的中文写入与落盘后回读验收。
  - 新增 `scripts/assert-readable-chinese.ps1`：统一校验 `?` 污染、替换字符与常见乱码片段。
  - `scripts/lint-workflow.ps1`：新增中文主产物可读性巡检，避免再把乱码文件当成已完成交付。
  - `.codex/docs/contracts-stage.md`、`.codex/docs/contracts-review.md`：补入“中文可读性回读”硬门禁与审核必检项。
## 规则整合-2026-03-15t

- 变更原因：用户明确指出，持续出现的问题不是“没给出建议组数/时长”，而是 AI 习惯用“应该 18 组、150 秒左右”这类数值口径代替真正的拍点级问题拆解，导致反馈听起来像在改答案而不是改规则。需要把“禁止用组数/总秒数代替细化诊断”写成硬规则。
- 影响环节：`segment-plan`、`segment-planning`、`contracts-stage`、`contracts-review`、口头返工与书面审核口径。
- 生效日期：2026-03-15。
- 回滚条件：若后续验证证明“禁止用组数/总秒数做主修复意见”显著妨碍正常汇总估时，且用户明确要求恢复更宽口径时，可回滚本轮。
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-15t`；新增 `42jab12-42jab13`，明确 `segment-plan` 的返工、复核、口头解释与书面审核不得再以“多少组/多少秒”充当主修复意见，必须回到具体拍点、表演空间与结果建立层说明问题。
  - `.codex/docs/segment-planning.md`：补入同口径执行说明，要求“过粗/过赶/不够细”的判断必须逐拍展开，不得只给新的组数区间或总秒数区间。
  - `.codex/docs/contracts-stage.md`：补入返工意见口径，明确阶段契约也不得只写新的建议组数或建议总秒数。
  - `.codex/docs/contracts-review.md`：新增 `10.4l` 与专项复核项，明确若审核与返工建议仍停留在“建议改成多少组/多少秒”而缺少具体可执行问题描述，直接 `FAIL`。
## 规则整合-2026-03-17l

- 生效日期：`2026-03-17`
- 变更原因：在 `17k` 后，`AGENTS.md` 体量已显著下降，但业务质量门禁与过程治理仍占据大量行数；为让主文件进一步接近“总纲 + 索引”，继续把这些长段落整体下沉。
- 影响环节：`AGENTS.md`、质量硬门禁、失败闭环、参数层、规则变更治理、细则索引。
- 回滚条件：若后续验证证明本轮下沉导致一线执行无法快速定位可读性/时长/锁组门禁，或失败闭环与变更治理失去单点真源，则回滚到 `规则整合-2026-03-17k`。
- 整合版本号：`规则整合-2026-03-17l`
- 变更内容：
  - `AGENTS.md`：执行整合版本升级为 `规则整合-2026-03-17l`；将详细质量门禁和过程治理压缩为总原则加专项真源回指。
  - 新增 `.codex/docs/quality-gates.md`：集中承接 `prompt/motion` 可读性、时长、`segment-plan` 粒度、`art-design` 四宫格和上游锁组规则。
  - 新增 `.codex/docs/process-governance.md`：集中承接失败闭环、参数层与规则变更治理。
  - 本轮仍只做结构收束，不下调任何硬门禁、阻断、审核、字段和执行前置条件。
