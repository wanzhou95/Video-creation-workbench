# 清影动画创作 · execution-routing
# 源文件: _internal\backend\resources\comic_studio_skills\film_storyboard\docs\execution-routing.md
# 字符数: 2348
==========================================================================

# 统一执行规范

> 本文件只保留当前有效的单路径执行口径，不再保留并行主路线、临时修复旁路或多入口说明。

## 1. 唯一入口

- 全流程对外唯一正式入口：`scripts/run-stage-workflow.ps1`
- 标准调用写法：
  - `powershell -ExecutionPolicy Bypass -File scripts/run-stage-workflow.ps1 -Stage <阶段> -Episode <集数> -Platform <平台>`
- 允许直接指定任一阶段，但仍必须通过同一个工作流脚本进入；不存在“单阶段改走别的正式入口”的例外。
- `scripts/run-agent-stage.ps1` 仅为工作流内部阶段执行器，不得在当前会话、终端、工具层或外部封装中直接充当正式入口。
- 裸 `codex exec` 仅为脚本内部实现细节，不得作为人工直跑、补丁修稿、或审核复跑的正式路径。

## 2. 工作流范围

- 默认主链只包含 7 步：
  - `script-read` -> `.codex/runtime/artifacts/script-read-<集数>.md`
  - `director-analysis` -> `outputs/director-analysis-<集数>.md`
  - `segment-plan` -> `.codex/runtime/artifacts/segment-plan-<集数>.md`
  - `art-design` -> `outputs/art-design-<集数>.md`
  - `register` -> `.codex/runtime/artifacts/asset-registry-<集数>.md`
  - `prompt` -> `outputs/seedance-ready-<集数>.md`
  - `editing-guide` -> `outputs/editing-guide-<集数>.md`
- 默认主链会在 `script-read`、`director-analysis`、`art-design` 完成后自动补跑同轮正式 `review`；其余环节不默认进入 `review`。
- `previs` 为可选增强环节，仅在用户明确要求或导演判断复杂调度风险高时启用。
- 当 `script-read`、`director-analysis`、`art-design` 的正式 `review-*` 已经落盘且结论为 `FAIL` 时，下一次沿同一阶段重跑，默认进入“局部返工模式”：脚本会把上一轮主稿与失败审核摘录一起注入 prompt，只修审核命中项；除非显式启用 `ForceFullRebuild`，否则不得直接整稿重生成。

## 3. 内部实现边界

- `_runtime-host/maintenance` 与 `.codex/runtime/maintenance` 中的 prompt 文件仅供工作流脚本内部生成与消费，不是业务真源，也不是可手工复用的外部入口。
- `_runtime-host/logs`、`.codex/runtime/pipeline/`、`.codex/runtime/incidents/` 仅用于追溯与恢复，不构成第二正式入口。
- `prompt-bundle`、`segment-plan outline/core`、本地机检、自动 review 都属于唯一工作流入口下的内部步骤，不构成额外主路径。

## 4. 中断与恢复

- 若执行被中断、超时、`turn_aborted`、输出为空、锁未释放、或怀疑残留进程仍在运行，下一次只允许执行以下恢复顺序：
  1. 清理当前阶段残留 `codex` / `codex-command-runner` 进程
  2. 清理当前阶段锁与必要的 incident / retry 状态
  3. 继续使用 `scripts/run-stage-workflow.ps1` 原阶段原集数重跑
- 若当前阶段已经有非空主稿且失败原因来自已落盘的正式审核，步骤 3 的“重跑”默认指工作流内部的局部返工重跑，而不是整稿重生成。
- 禁止在恢复时切换到以下旁路：
  - 直接调用 `scripts/run-agent-stage.ps1`
  - 手工拼 `codex exec`
  - 临时修复脚本直接覆盖主产物或 `review-*`
  - 先手改文件、后补审核

## 5. 外层超时

- 通过终端、工具层或外部封装调用唯一入口 `scripts/run-stage-workflow.ps1` 时，外层命令超时不得低于脚本内部强制超时地板。
- 当前统一超时地板为 `2400秒`。
- 若 route-memory 给出更长推荐超时，只允许上调，不允许下压到地板以下。
- 禁止先用 `60-120秒` 级短超时试探，再把外层截断误判成阶段失败；短超时仅用于用户明确要求的调试场景，且不得拿该结果充当正式失败结论。

## 6. 写入与验收

- 正式真源仍以 `.codex/runtime/artifacts/`、`.codex/runtime/checks/`、`.codex/runtime/reviews/`、`outputs/` 为准。
- 任何主产物或审核文件的写入、覆盖、复跑、复审，都必须由唯一工作流入口触发。
- 成功跑完后，允许按阶段清理对应的运行期临时文件；但清理动作不得改变“唯一入口”规则。
