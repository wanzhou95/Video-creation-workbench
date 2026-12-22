"""内置阶段引擎：SKILL.md 作系统提示 + 受限工具循环 + 校验脚本（方案 §15.2）。

一个阶段的运行：
  系统提示 = 技能 SKILL.md + 指定 references + 运行环境说明
  用户消息 = 业务简报（卖点/画幅/时长/出镜档…）+ 本阶段任务 + 可读输入清单
  工具     = read_file（白名单）/ write_file（只能写本阶段目标文档）/ run_check
  结束条件 = 目标文档已写 且 校验 ERROR = 0；失败把 ERROR 原文回喂重试，仍失败转「待人工」

引擎本身不调用任何媒体 API，只产出/校验 md——计费调用统一在媒体适配层（M1-1.8）。
"""
from __future__ import annotations

import fnmatch
import json
import re
import time
from dataclasses import dataclass, field
from pathlib import Path

from .checker import run_check, run_stage_check
from .config import settings
from .llm import LLMClient, Reply
from . import styles
from .project import Project, scene_registry_brief, sync_scene_registry
from .skills import ORDER, STAGES, Stage  # noqa: F401 —— ORDER 在此转出，供 CLI/测试引用

# 三件工具的 OpenAI function-calling 描述；read_file/write_file 的白名单强制在 _Toolkit 里执行
TOOLS = [
    {"type": "function", "function": {
        "name": "read_file",
        "description": "读取文本文件（UTF-8）。path 相对项目根目录；以 references/ 开头表示本技能的参考文档目录。",
        "parameters": {"type": "object", "properties": {"path": {"type": "string"}}, "required": ["path"]}}},
    {"type": "function", "function": {
        "name": "write_file",
        "description": "写入本阶段目标文档。mode=overwrite 覆盖写入；mode=append 追加（长文档分多次写）；mode=replace_scene 只替换②剧本指定一场（content 恰含一个场标题，其余场原样保留，时长超支打回时用）。",
        "parameters": {"type": "object", "properties": {
            "path": {"type": "string", "description": "目标文档路径，相对项目根目录"},
            "content": {"type": "string"},
            "mode": {"type": "string",
                     "enum": ["overwrite", "append", "replace_scene"]}},
            "required": ["path", "content"]}}},
    {"type": "function", "function": {
        "name": "run_check",
        "description": "运行跨文档校验脚本，返回脚本原文输出。ERROR 行必须修到 0。",
        "parameters": {"type": "object", "properties": {}}}},
]

# 商业宣传片（民宿/实体门店）分支的真实简报：随 marketing=True 注入 write/assets/storyboard 三个阶段
# 结构（四幕式固定）：钩子 → 兑现 → 情绪高点 → CTA，每幕台词/时长/出镜方式硬性约束
MARKETING_BRIEF = """本集类型：**民宿/实体门店商业宣传片**（非叙事短剧）。以下四幕式结构、出镜三档、台词预算都是硬约束——写剧本时必须逐字套用。

## 四幕结构（固定 4 场次，覆盖 EP001 全部镜头）
| 场次 | 四幕位置 | 钩子/兑现/高点/CTA | 台词预算 | 出镜档 | 建议秒数 |
|---|---|---|---|---|---|
| SC001 | 钩子（问题/欲望） | 一句话戳痛点 → 用【场景登记】里最震撼的首帧图片接 | 8–12 字 | B 旁白 / A 空镜+字幕 | 4–5s |
| SC002 + SC003 | 兑现（全景 + 细节） | 先给「一整个场所」的全景 → 再给「一个吸引人的角落」的细节 | 15–22 字 | B 旁白 / C 主理人一句 | 8–10s |
| SC004 | 情绪高点（氛围感） | 没有对白，只用画面和音乐撑情绪（日落洒进阳台 / 咖啡冒着热气） | 0–6 字 | A 空镜（主选） | 3–4s |
| SC005 | CTA（行动召唤） | 一句话地址/方式 → 主理人出镜（如果选 C 档）或字幕条（A/B 档） | 10–15 字 | C 主理人出镜口播（推荐）| 4–5s |

**台词总量 ≤ 60 字**（钩子 + 兑现 + CTA 三部分，情绪高点基本无对白），按约 4.5 字/秒折算，留 0.3s 呼吸时间。

## 出镜方式三档（本项目按场景登记.md 里的「出镜」字段选一档，统一用）
- **A 档：空镜**（无人物对白）——只有画面 + 字幕条 + 配乐（适合无主理人出镜场景）
- **B 档：旁白**（空镜 + [VO] 画外音）——成本最低（TTS 合成即可）
- **C 档：主理人出镜口播**（主理人本人对着镜头说话）——CTA 场次必用 C 档，其余场次可 B 或 A（根据场景登记.md 里的「主理人出镜意愿」字段）

## 硬约束（写剧本.md 时逐字照抄）
- 场景名 **必须** 从【输入/场景登记.md】登记的地点里选，地点名必须用登记里的原话，**不得虚构任何地点**；每场的空间/陈设/光线描写必须贴合登记里该地点的描述与锚点（即实景照片里的真实样子），描述未填的地点不要按想象补细节
- 钩子用「问题/欲望」句式（例："每晚听着火车声入睡？" / "想有一扇能晒一整天太阳的窗？"）
- 兑现用「全景 + 细节」组合（例：先给海景全景 → 再给白色矮墙摆着一杯咖啡的特写）
- CTA 必须有**具体行动指令**（例："搜「厦门环岛海景民宿」订房" / "收藏这条视频，下周末就来"）
- **不出现** 品牌名以外的精确价格、电话、地址数字（除非简报明确给出）
- 分镜每镜整数秒 4–15s（校验硬报错），全集合计尽量贴近 short-drama.json 的 target_seconds_per_episode

## 参考案例（民宿宣传片 20s 样片结构）
SC001 钩子："想有一扇能晒一整天太阳的窗？" · 4s · B 旁白
SC002 兑现全景：推轨过全海景阳台 · 5s · A 空镜
SC003 兑现细节：白色矮墙摆着咖啡杯，海风掀动桌布 · 4s · A 空镜
SC004 情绪高点：日落把整个阳台染成金色 · 3s · A 空镜（无对白）
SC005 CTA：主理人对着镜头："搜「厦门环岛海景民宿」订房" · 4s · C 出镜
  → 合计 20s，台词约 40 字，出镜 A+B+C 混合（C 仅一场）"""

# 图片提示词 / 视频提示词 / novel-analyze / develop / product-analyze — 这五个阶段不开放 run_check；
# 分镜必须开放：生成后自检本阶段 ERROR 并自动修正，不把格式报错留给用户确认时。
_NO_CHECK_STAGES = {"image-prompts", "video-prompts", "novel-analyze", "develop", "product-analyze",
                    "script-source", "product-implant", "segment-prompts", "manju-adapt",
                    "manju-segments"}
_NO_CHECK_TOOLS = [t for t in TOOLS if t["function"]["name"] != "run_check"]

# 上下文防护（2026-12-18 羊年垃圾袋③超 1M token 事故）：
# 输入清单含商品图 PNG，模型 read_file 把 1.6MB 图片当文本读进历史，
# 下一轮 prompt 直接超 DeepSeek 1,048,568 上限；且每批重读剧本
# （约 10k token/次）旧结果从不清理，历史滚雪球。
_BINARY_SUFFIXES = {".png", ".jpg", ".jpeg", ".webp", ".gif", ".bmp",
                    ".mp4", ".mov", ".webm", ".mp3", ".wav", ".m4a",
                    ".zip", ".pdf", ".db", ".sqlite"}
_READ_CHAR_CAP = 120_000          # 单次 read_file 返回上限（字）
CONTEXT_SOFT_LIMIT = 180_000      # 历史预估 token 软上限：超了先剪旧工具结果
CONTEXT_HARD_LIMIT = 950_000      # 剪完仍超：调用前拦截明示，不发付费请求


def estimate_tokens(messages: list[dict]) -> int:
    """粗估对话 token：CJK 每字约 1，其余每 4 字约 1；图片 part 按
    detail=low 约 300/张估。只用于剪枝/拦截，不作计费口径。"""
    total = 0
    for m in messages:
        c = m.get("content")
        texts = []
        if isinstance(c, str):
            texts.append(c)
        elif isinstance(c, list):
            for part in c:
                if isinstance(part, dict):
                    if part.get("type") == "image_url":
                        total += 300
                    elif isinstance(part.get("text"), str):
                        texts.append(part["text"])
        for tc in m.get("tool_calls") or []:
            texts.append(str((tc.get("function") or {}).get("arguments") or ""))
        for t in texts:
            cjk = sum(1 for ch in t if "\u4e00" <= ch <= "\u9fff")
            total += cjk + (len(t) - cjk) // 4
    return total


def prune_history(messages: list[dict],
                  limit: int = CONTEXT_SOFT_LIMIT) -> int:
    """历史超软上限时，从最旧的工具结果开始换成短指针（正文已落盘/
    可重读），再不够剪旧 assistant 正文。system/首轮 user 不动。
    返回剪掉的条数。"""
    pruned = 0
    # 已落盘文档的 read 结果更早换指针：单条工具结果超2万字先剪，
    # 不等总量到软上限；含台词清单/缺失清单的消息永不剪（防丢台词）
    for i, m in enumerate(messages):
        c = m.get("content")
        if m.get("role") == "tool" and isinstance(c, str) \
                and len(c) > 20000 and "台词清单" not in c \
                and "缺失台词" not in c:
            messages[i] = {**m, "content":
                           f"[已落盘文档结果已省略 {len(c)} 字，"
                           "不要重新 read_file；按已读内容与完整性"
                           "缺失清单继续 write_file，台词以结构化清单为准]"}
            pruned += 1
    while estimate_tokens(messages) > limit:
        target = None
        for i, m in enumerate(messages):
            if m.get("role") == "tool" and isinstance(m.get("content"), str) \
                    and len(m["content"]) > 500 \
                    and "台词清单" not in m["content"] \
                    and "缺失台词" not in m["content"]:
                target = i
                break
        if target is None:
            for i, m in enumerate(messages):
                if m.get("role") == "assistant" \
                        and isinstance(m.get("content"), str) \
                        and len(m["content"]) > 500:
                    target = i
                    break
        if target is None:
            break
        old = messages[target]["content"]
        messages[target] = {**messages[target],
                            "content": f"[早期结果已省略 {len(old)} 字，"
                                       "不要重新 read_file，按缺失清单继续写入]"}
        pruned += 1
    return pruned

# 分镜「输入参考图」硬规则——无实景照片分支（当前默认；0.4 实测踩坑后固化下来的版本）
STORYBOARD_SYNTAX_NO_PHOTO = """# 开工前（只做一次）
先用 read_file 读 `references/format-spec.md`（只读这一份，一次即可，不要反复读；stage-contract 不需要读）。
这份是字段与语法规范；下面的要点是硬约束。

# 输入参考图语法（逐字照抄，校验会硬报错）
- 每镜必须标注连贯性：与上一镜同场景连续动作写 `- continuous_with_prev: true`（或 `- 连续：SHOT-<上一镜>`），生成时首帧用上一段选定版尾帧接力；换场景/非连贯写 `- continuous_with_prev: false`。
- 本项目 `输入/实景/` 目前没有真实照片：涉及实景场景的镜头写 `无（待补参考图：<场景名>实景照片）`；未涉及实景场景的镜头不要强行套场景图。
  这一行里**绝对不能出现任何 REF- / PLAN- 编号**（一出现就报「必须使用完整 REF 语法」）。
- 有真实照片时才用：`REF-SCENE-01（顺序：1）· 输入/实景/balcony_01.jpg《三层海景阳台（东向）》（用途：起始帧；控制：白色矮墙、海平线高度）`
- 外部挂图才用：`PLAN-1（顺序：1）· SHOT-EP001-01《晨光醒来》（用途：起始帧；控制：构图）`（PLAN- 后只能是 IMG-*/SHOT-*）
- 字段用中点 `·` 分隔，槽位之间只用全角分号 `；`；不要用 `/` 当分隔符。
- 分镜必须覆盖《剧本.md》的**每一个场次**；不拍的场次写进「未拍场次」并给理由。
- **每镜时长必须是 4–15 的整数秒**（写 `4s` / `5s`，不要 `3.5s` / `4.5s`）；各镜相加尽量贴近项目 target_seconds。
- 写入方式：**一次性 write_file 写完 5 镜正文**；确实过长时再 append，且每次 append 写 2–3 镜，**不要一镜一次**。
  **不要在中途 overwrite 整份文档**，否则前面的镜头会被覆盖丢失。
"""

# 分镜「输入参考图」硬规则——已有实景照片分支：真实照片存在时禁止再写「待补参考图」
STORYBOARD_SYNTAX_WITH_PHOTO = """# 开工前（只做一次）
先用 read_file 读 `references/format-spec.md`（只读这一份，一次即可，不要反复读；stage-contract 不需要读）。
这份是字段与语法规范；下面的要点是硬约束。

# 输入参考图语法（逐字照抄，校验会硬报错）
- 本项目 `输入/实景/` 已上传真实照片：{photos}。
- 先用 read_file 读 `输入/场景登记.md`，拿到每张照片的 REF-SCENE-* 编号、「文件」路径、地点名与锚点。
- 不是所有分镜都要用场景登记图：只有脚本/分镜明确涉及已登记地点的镜头才绑定 REF-SCENE-*；未涉及已登记场景的镜头不要强行套登记图，输入参考图只写实际需要的人物/道具参考，没有就写无。
- 每镜必须标注连贯性：与上一镜同场景连续动作写 `- continuous_with_prev: true`（或 `- 连续：SHOT-<上一镜>`），生成时首帧用上一段选定版尾帧接力、优先于场景登记图；换场景/非连贯写 `- continuous_with_prev: false`。
- 涉及已登记地点的实景镜头「输入参考图」**必须绑定登记里的 REF-SCENE-***，格式（逐字照抄）：
  `REF-SCENE-01（顺序：1）· 输入/实景/{example_photo}《<场景登记里的地点名>》（用途：起始帧；控制：<场景登记里的锚点关键词>）`
  文件路径、《地点名》、「控制」段全从场景登记.md 里抄，**禁止写假名字**（如 balcony_01.jpg / 房间_01.jpg 都算假名字，会被校验硬报错）。
- 只有登记里没有任何可用照片的场景才写 `无（待补参考图：<场景名>实景照片）`，
  这一行里**绝对不能出现任何 REF- / PLAN- 编号**（一出现就报「必须使用完整 REF 语法」）。
- 外部挂图才用：`PLAN-1（顺序：1）· SHOT-EP001-01《晨光醒来》（用途：起始帧；控制：构图）`（PLAN- 后只能是 IMG-*/SHOT-*）
- 字段用中点 `·` 分隔，槽位之间只用全角分号 `；`；不要用 `/` 当分隔符。
- 分镜必须覆盖《剧本.md》的**每一个场次**；不拍的场次写进「未拍场次」并给理由。
- **每镜时长必须是 4–15 的整数秒**（写 `4s` / `5s`，不要 `3.5s` / `4.5s`）；各镜相加尽量贴近项目 target_seconds。
- 写入方式：**一次性 write_file 写完正文**；确实过长时再 append，且每次 append 写 2–3 镜，**不要一镜一次**。
  **不要在中途 overwrite 整份文档**，否则前面的镜头会被覆盖丢失。
"""


def _storyboard_syntax(photos: list[str]) -> str:
    """按实景目录有无照片选择参考图硬规则：有照片走 REF-SCENE 绑定分支，无照片维持「待补参考图」分支。"""
    if photos:
        return STORYBOARD_SYNTAX_WITH_PHOTO.format(
            photos="、".join(photos),
            example_photo=photos[0],   # 示例用真实文件名，杜绝 LLM 写假名字
        )
    return STORYBOARD_SYNTAX_NO_PHOTO


def _scene_photos(project: Project) -> list[str]:
    """实景目录里已上传的照片文件名——决定分镜参考图规则走哪个分支。"""
    d = project.input_dir() / "实景"
    if not d.exists():
        return []
    return sorted(p.name for p in d.iterdir() if p.is_file())


@dataclass
class StageResult:
    """一次阶段运行的完整结果：ok=校验通过；否则转「待人工」。"""
    stage: str
    ok: bool
    turns: int
    target: str
    check_output: str = ""
    log: list[str] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    final_text: str = ""
    cancelled: bool = False   # 用户取消：结果不回写（调用方恢复运行前快照）
    incomplete_reason: str = ""  # 未完成原因（轮次上限/续写轮次用尽等），页面明示


class _Toolkit:
    """把工具调用落到文件系统 / 校验脚本上，并强制白名单（读：输入类文档；写：仅本阶段目标文档）。"""

    def __init__(self, project: Project, ep: str, stage: Stage, duration_range: tuple[int, int] | None = None,
                 cancel_event=None, require_overwrite_first: bool = False,
                 continue_mode: bool = False,
                 segment_plan: dict | None = None,
                 implant_plan: dict | None = None,
                 enforce_plan: bool = True):
        self.project, self.ep, self.stage = project, ep, stage
        self.duration_range = duration_range
        # 重新生成①②③：第一批必须 overwrite，禁止 append 到旧文档
        # （2026-12-16 实测：模型 append 旧③续写，完整性打回又反复
        # append 段36–41，条数涨到 81）。续写补齐模式才允许直接 append。
        self.require_overwrite_first = require_overwrite_first
        # 续写补齐：后端强制只 append 缺失段号，禁止 overwrite 整篇
        # （2026-12-18 羊年垃圾袋③：续写三轮整篇重写，42段一度写小到12段）
        self.continue_mode = continue_mode
        # 规划式生成：系统分段/逐场规划，批落盘前校验（见
        # product_drama.plan_segment_dialogues/implant_scene_plan）
        self.segment_plan = segment_plan
        self.implant_plan = implant_plan
        self.enforce_plan = enforce_plan
        self.wrote_overwrite = False
        self.cancel_event = cancel_event   # threading.Event：置位后 write_file 一律拒绝
        self.ep_dir = project.ep_dir(ep)
        # target_scope="root" → 目标在项目根（novel-analyze/develop）；否则相对剧集/<EP>/
        if getattr(stage, "target_scope", "ep") == "root":
            self.target = (project.root / stage.target).resolve()
        else:
            self.target = (self.ep_dir / stage.target).resolve()
        self.refs_dir = stage.skill.references_dir.resolve()
        self.wrote = False

    def _resolve_read(self, path: str) -> Path:
        """读取白名单：技能 references/、目标文档自身、同集其它文档、输入/、项目文档/、项目开发/、short-drama.json。"""
        if path.startswith("references/"):
            p = (self.refs_dir / path[len("references/"):]).resolve()
            if self.refs_dir not in p.parents:
                raise PermissionError("路径越界")
            return p
        p = self.project.resolve(path)
        if p == self.target:
            return p
        if p == (self.project.root / "人物表.md").resolve():
            return p  # 项目级跨集共享人物表（漫剧②读入沿用）
        if self.ep_dir == p.parent:          # 同集的其它文档（剧本/视觉设定…）
            return p
        dev_dir = (self.project.root / "项目开发").resolve()
        if (self.project.input_dir().resolve() in p.parents) or ((self.project.root / "项目文档").resolve() in p.parents) \
                or ((self.project.root / "素材库").resolve() in p.parents) \
                or (dev_dir in p.parents) or p == self.project.config_path:
            return p
        raise PermissionError(f"不在读取白名单内: {path}")

    def read_file(self, path: str) -> str:
        """read_file 工具实现：目录返回成员清单，缺失文件明确回「不存在」。"""
        p = self._resolve_read(path)
        if not p.exists():
            return f"[不存在] {path}"
        if p.is_dir():
            return "[目录] " + ", ".join(sorted(x.name for x in p.iterdir()))
        if p.suffix.lower() in _BINARY_SUFFIXES:
            return (f"[二进制文件] {path}（{p.stat().st_size} 字节）是图片/"
                    "视频/音频，不能用 read_file 读文本（会把二进制灌进"
                    "上下文超限）。商品图信息以简报为准，图片由系统挂载，"
                    "不要再读此文件。")
        raw = p.read_bytes()
        if b"\x00" in raw[:65536]:
            return (f"[二进制文件] {path}（{len(raw)} 字节）含二进制内容，"
                    "已拒绝按文本读取，不要再读此文件。")
        text = raw.decode("utf-8", errors="replace")
        if len(text) > _READ_CHAR_CAP:
            return (text[:_READ_CHAR_CAP]
                    + f"\n[已截断：全文 {len(text)} 字，只返回前 "
                      f"{_READ_CHAR_CAP} 字]")
        return text

    def write_file(self, path: str, content: str, mode: str = "overwrite") -> str:
        """write_file 工具实现：只允许写本阶段目标文档；append 追加、overwrite 覆盖。"""
        if self.cancel_event is not None and self.cancel_event.is_set():
            return "[已取消] 用户已取消本次生成，禁止回写"
        p = (self.project.root / path).resolve() if not Path(path).is_absolute() else Path(path).resolve()
        ep_path = (self.ep_dir / path).resolve()
        project_path = (self.project.root / path).resolve()
        if p != self.target and ep_path != self.target and project_path != self.target:
            return f"[拒绝] 本阶段只能写 {self.target}，收到: {path}"
        from . import pd_segments  # 拆分7a直引（原经product_drama转发）
        content, _stripped = pd_segments.strip_placeholder_lines(content or "")
        if not content.strip():
            return ("[拒绝] 本批 content 只有历史省略占位行、没有正文，"
                    "已拒绝写入。请写出本批真实完整内容"
                    "（长文档每批最多 6 段/1 场，append 续写）")
        if mode == "append" and self.require_overwrite_first \
                and not self.wrote_overwrite:
            return ("[拒绝] 本次是重新生成，第一批必须用 mode=overwrite "
                    "覆盖旧文档，禁止 append 到旧文档后面（旧版有运行前快照/"
                    "历史备份）。请用 overwrite 写第一批，再 append 后续批次")
        if mode == "replace_scene":
            # ②时长超支只改超支场：系统确定性替换同号场整块，
            # 达标场/页眉/人物表原样保留，不整篇重写烧 token
            if self.stage.id not in ("script-source", "product-implant", "manju-adapt"):
                return "[拒绝] replace_scene 只用于①②剧本逐场替换"
            if not self.target.is_file():
                return "[拒绝] 目标文档不存在，replace_scene 无可替换场次"
            from . import pd_script  # 拆分7a直引（原经product_drama转发）
            if self.enforce_plan and self.implant_plan:
                _perrs = pd_script.validate_implant_batch_plan(
                    content, self.implant_plan)
                if _perrs:
                    return ("[拒绝] 本场不符合逐场规划、未落盘："
                            + "；".join(_perrs))
            try:
                new_text, scene_no = pd_script.replace_script_scene(
                    self.target.read_text(encoding="utf-8",
                                          errors="replace"), content)
            except ValueError as e:
                return f"[拒绝] {e}"
            self.target.write_text(new_text, encoding="utf-8")
            self.wrote = True
            return (f"[已写入 replace_scene] {self.target.name} 场{scene_no} "
                    "已替换，其余场原样保留")
        if self.continue_mode and self.stage.id in (
                "script-source", "product-implant", "segment-prompts",
                "manju-adapt", "manju-segments") \
                and mode != "append":
            return ("[拒绝] 续写补齐模式禁止 overwrite 整篇，只能用 "
                    "mode=append 只补缺失场次/段落/段号，或 "
                    "mode=replace_scene 只替换时长超支场"
                    "（每批最多 1 场/6 段）；已有内容原样保留，不要重写")
        shrink_err = self._overwrite_shrink_error(content or "", mode)
        if shrink_err:
            return shrink_err
        dup_err = self._duplicate_append_error(content or "", mode)
        if dup_err:
            return dup_err
        num_err = self._segment_numbering_error(content or "", mode)
        if num_err:
            return num_err
        # 规划批校验：③本批段台词逐字齐全/不串段/正文非空，
        # ②本批场字数上限/广告铺垫标记——不合格当场打回只重写
        # 本批，不落盘等整篇写完才发现（山珍海味缺74句根因）
        if self.enforce_plan and self.stage.id in (
                "segment-prompts", "manju-segments") \
                and self.segment_plan:
            from . import pd_segments  # 拆分7a直引（原经product_drama转发）
            _perrs = pd_segments.validate_segment_batch_plan(
                content or "", self.segment_plan)
            if _perrs:
                return ("[拒绝] 本批不符合系统分段规划、未落盘："
                        + "；".join(_perrs[:8])
                        + ("；……" if len(_perrs) > 8 else ""))
        if self.enforce_plan and self.stage.id == "product-implant" \
                and self.implant_plan and mode != "replace_scene":
            from . import pd_script  # 拆分7a直引（原经product_drama转发）
            _perrs = pd_script.validate_implant_batch_plan(
                content or "", self.implant_plan)
            if _perrs:
                return ("[拒绝] 本批不符合系统逐场规划、未落盘："
                        + "；".join(_perrs[:8]))
        # ③生成落盘前确定性修复（不靠模型自检）：超28s段按分镜
        # 边界拆上/下、乱序按段号排序、上传同名去重；拆不了的
        # 本批段（单镜>28s/整段<5s）拒绝落盘打回模型拆镜重写，
        # 禁止静默接受超限段（2026-12-19 山珍海味42s/32s段）
        repair_note = ""
        if self.stage.id in ("segment-prompts", "manju-segments"):
            from . import pd_script, pd_segments  # 拆分7a直引（原经product_drama转发）
            existing = self.target.read_text(
                encoding="utf-8", errors="replace") \
                if mode == "append" and self.target.is_file() else ""
            candidate = existing + (content if content.endswith("\n")
                                    else content + "\n") \
                if existing else content
            if candidate.count("```") % 2 == 1:
                # 半段未写完（代码块未闭合，后续 append 补齐）：
                # 不做确定性修复/时长拦截，收尾完整性恒 strict 兜底
                fixed, plan = candidate, {"blocked": [], "changed": False,
                                          "splits": [], "order_sorted": False,
                                          "deduped_uploads": [],
                                          "renumbered": False}
            else:
                _batch_labels = {
                    s.get("label") for s in
                    pd_segments.parse_segment_prompts(content)["segments"]}
                if self.stage.id == "manju-segments":
                    from . import manju_segments as _ms
                    _src_text = _ms.adapt_text(self.project, self.ep)
                    _chars = _ms.characters(self.project, self.ep)
                else:
                    _src_text = pd_segments.load_script_text(
                        self.project.root, self.ep)
                    _chars = pd_script.load_character_table(
                        self.project.root, self.ep)["characters"]
                fixed, plan = pd_segments.repair_segment_format_text(
                    candidate, renumber=False,
                    script_text=_src_text,
                    drop_duplicate_dialogue=True,
                    characters=_chars,
                    # append 只修本批，已有段逐字保留
                    only_labels=_batch_labels if existing else None)
            batch_labels = {
                s.get("label") for s in
                pd_segments.parse_segment_prompts(content)["segments"]}
            blocked_batch = [b for b in plan["blocked"]
                             if any(lbl and b.startswith(lbl)
                                    for lbl in batch_labels)]
            if blocked_batch:
                return ("[拒绝] 本批段格式不合格、未落盘："
                        + "；".join(blocked_batch)
                        + "。请只重写本批这些段（单段5–28s、"
                        "台词逐字保留、段号不变）后重新 write_file")
            if plan["changed"] and (plan["splits"]
                                    or plan["order_sorted"]
                                    or plan["deduped_uploads"]
                                    or plan["renumbered"]
                                    or plan.get("negatives_filled")
                                    or plan.get("speech_timing_fixed")
                                    or plan.get("header_synced")
                                    or plan.get("mounts_fixed")
                                    or plan.get("referenced_unreferenced")
                                    or plan.get("dropped_duplicate_dialogue")):
                content = fixed
                mode = "overwrite"
                bits = []
                for sp in plan["splits"]:
                    bits.append(
                        f"{sp['label']} {sp['from_seconds']:g}s 已按"
                        f"分镜边界拆为"
                        + "+".join(f"{x:g}s" for x in sp["to_seconds"])
                        + "（台词逐字保留）")
                if plan["order_sorted"]:
                    bits.append("段块已按段号排序")
                if plan["deduped_uploads"]:
                    bits.append("上传素材重复文件名已去重："
                                + "、".join(
                                    x["label"] for x in
                                    plan["deduped_uploads"]))
                if plan.get("negatives_filled"):
                    bits.append("缺负向已系统补齐："
                                + "、".join(plan["negatives_filled"]))
                if plan.get("speech_timing_fixed"):
                    bits.append("拖延/压缩镜已缩扩镜重排："
                                + "、".join(x["label"] for x in
                                            plan["speech_timing_fixed"]))
                if plan.get("header_synced"):
                    bits.append("段头起止已按分镜累计同步："
                                + "、".join(x["label"] for x in
                                            plan["header_synced"]))
                if plan.get("mounts_fixed"):
                    bits.append("出镜漏挂已补挂："
                                + "、".join(
                                    f"{x['label']}{x['name']}"
                                    for x in plan["mounts_fixed"]))
                if plan["renumbered"]:
                    bits.append("段号已顺序重排："
                                + "、".join(
                                    f"{x['from']}→{x['to']}"
                                    for x in plan["declared_mapping"][:8]))
                _parsed = pd_segments.parse_segment_prompts(fixed)
                _declared = [s.get("declared_index") or s["index"]
                             for s in _parsed["segments"]]
                _next = (max(_declared) + 1) if _declared else 1
                repair_note = ("；系统确定性修复：" + "；".join(bits)
                               + f"。下一批段号从段{_next}连续写")
        self.target.parent.mkdir(parents=True, exist_ok=True)
        if mode == "append" and self.target.exists():
            with self.target.open("a", encoding="utf-8") as f:
                f.write(content if content.endswith("\n") else content + "\n")
        else:
            self.target.write_text(content if content.endswith("\n") else content + "\n", encoding="utf-8")
        self.wrote = True
        if mode != "append":
            self.wrote_overwrite = True
        note = f"，已自动剔除占位行 {_stripped} 行" if _stripped else ""
        return f"[已写入 {mode}] {self.target.name}，当前 {self.target.stat().st_size} 字节，{len(self.target.read_text(encoding='utf-8').splitlines())} 行{note}{repair_note}"

    def _overwrite_shrink_error(self, content: str, mode: str) -> str:
        """overwrite 后段数比现有文档少 → 拦截不落盘（旧版原样保留，
        等同恢复旧版）。首次重新生成的第一批 overwrite 不拦（旧版有
        运行前历史备份）；续写模式或本轮已 overwrite 过再覆盖才拦。"""
        if mode == "append" or self.stage.id not in (
                "script-source", "product-implant", "segment-prompts",
                "manju-adapt", "manju-segments") \
                or not self.target.is_file():
            return ""
        if not (self.continue_mode or self.wrote_overwrite):
            return ""
        from . import pd_script, pd_segments  # 拆分7a直引（原经product_drama转发）
        if self.stage.id in ("script-source", "product-implant", "manju-adapt"):
            old_n = len(pd_script.script_scene_numbers(
                self.target.read_text(encoding="utf-8", errors="replace")))
            new_n = len(pd_script.script_scene_numbers(content))
            if old_n and new_n < old_n:
                return (f"[拒绝] 本次 overwrite 只有 {new_n} 场，少于现有 "
                        f"{old_n} 场，已拦截不落盘、旧版原样保留。"
                        "续写只 append 缺失场次，不要整篇重写")
            return ""
        def _count(text):
            return len({(x.get("declared_index") or x["index"],
                         x.get("part") or "")
                        for x in pd_segments.parse_segment_prompts(text)["segments"]})
        old_n = _count(self.target.read_text(encoding="utf-8",
                                             errors="replace"))
        new_n = _count(content)
        if old_n and new_n < old_n:
            return (f"[拒绝] 本次 overwrite 只有 {new_n} 段，少于现有 "
                    f"{old_n} 段，已拦截不落盘、旧版原样保留。"
                    "续写只 append 缺失段号，不要整篇重写")
        return ""

    def _segment_numbering_error(self, content: str, mode: str) -> str:
        """③段号由系统分配校验：批内连续、append 紧接已有最大段号
        或先补最小缺口，跳号/乱序批次拒绝落盘并明示应写段号。
        防模型先写段37–42再补段30–36 造成乱序+重复尾段膨胀
        （2026-12-19 山珍海味：43段920s、台词重复段37=34）。"""
        if self.stage.id not in ("segment-prompts", "manju-segments"):
            return ""
        from . import pd_segments  # 拆分7a直引（原经product_drama转发）
        segs = pd_segments.parse_segment_prompts(content)["segments"]
        if not segs:
            return ""
        keys = [(s.get("declared_index") or s["index"],
                 s.get("part") or "") for s in segs]
        for (a, pa), (b, pb) in zip(keys, keys[1:]):
            if b == a and pa == "上" and pb == "下":
                continue
            if b != a + 1:
                return (f"[拒绝] 本批段号不连续：段{a}{pa}之后是"
                        f"段{b}{pb}，应写段{a + 1}。段号由系统校验"
                        "唯一连续，请按顺序重写本批（每批最多6段）")
        if mode == "append" and self.target.is_file():
            existing = {(s.get("declared_index") or s["index"],
                         s.get("part") or "")
                        for s in pd_segments.parse_segment_prompts(
                            self.target.read_text(
                                encoding="utf-8",
                                errors="replace"))["segments"]}
            if existing:
                declared = {n for n, _ in existing}
                gaps = [n for n in range(1, max(declared) + 1)
                        if n not in declared]
                first = keys[0][0]
                if gaps and first not in gaps and first > gaps[0]:
                    return (f"[拒绝] 文档还缺段{gaps[0]}"
                            + (f"–{gaps[-1]}" if len(gaps) > 1 else "")
                            + f"，本批从段{first}写会造成乱序、未落盘。"
                            f"请先 append 缺失的段{gaps[0]}起连续批次，"
                            "不要先写后面的段")
                if not gaps and first != max(declared) + 1 \
                        and (first, keys[0][1]) not in existing:
                    return (f"[拒绝] 本批段号应从段{max(declared) + 1}"
                            f"连续写，收到段{first}，跳号会造成段号"
                            "缺口/乱序、未落盘。请改段号后重新 "
                            "write_file 本批")
        if mode != "append" and self.require_overwrite_first \
                and not self.wrote_overwrite and keys[0][0] != 1:
            return (f"[拒绝] 重新生成第一批段号应从段1连续写，"
                    f"收到段{keys[0][0]}，未落盘。请改段号后重试")
        return ""

    def _duplicate_append_error(self, content: str, mode: str) -> str:
        """append/overwrite 批次段号（或场号）与已有文档/本批内重复时拒绝，
        只许写缺失编号——防完整性打回时反复 append 同一批段。"""
        from . import pd_segments  # 拆分7a直引（原经product_drama转发）
        if self.stage.id in ("segment-prompts", "manju-segments"):
            def keys(text):
                return [(s.get("declared_index") or s["index"],
                         s.get("part") or "")
                        for s in pd_segments.parse_segment_prompts(text)["segments"]]
            new_keys = keys(content)
            if not new_keys:
                return ""
            seen, self_dup = set(), []
            for k in new_keys:
                if k in seen and k not in self_dup:
                    self_dup.append(k)
                seen.add(k)
            existing = set()
            if mode == "append" and self.target.is_file():
                existing = set(keys(self.target.read_text(
                    encoding="utf-8", errors="replace")))
            dup = sorted(set(new_keys) & existing) or self_dup
            if dup:
                names = "、".join(f"段{n}{part}" for n, part in dup)
                return (f"[拒绝] 本批含已存在的段号：{names}，禁止重复追加。"
                        "只写文档里还没有的缺失段号，每批最多 6 段；"
                        "已写段不要重写")
            return ""
        if self.stage.id in ("script-source", "product-implant", "manju-adapt") \
                and mode == "append" and self.target.is_file():
            from . import pd_script  # 拆分7a直引（原经product_drama转发）
            new_scenes = pd_script.script_scene_numbers(content)
            old_scenes = set(pd_script.script_scene_numbers(
                self.target.read_text(encoding="utf-8", errors="replace")))
            dup = sorted(set(new_scenes) & old_scenes)
            if dup:
                names = "、".join(f"场{n}" for n in dup)
                return (f"[拒绝] 本批含已存在的场号：{names}，禁止重复追加。"
                        "只写后续缺失场次")
        return ""

    def check(self):
        """run_check 工具实现 / 引擎自动校验：只校验本阶段文档相关 ERROR。

        全量 checker 会报旧下游文档的跨文档错误（如分镜改时长后旧视频提示词
        时长不一致），那属下游阶段重生对齐，不应拦本阶段自检/确认。
        """
        return run_stage_check(self.stage.id, self.ep_dir, self.project.root,
                               duration_range=self.duration_range)

    def input_listing(self) -> str:
        """把本阶段 inputs 白名单展开成「可读文件清单」，嵌进用户消息让模型知道有什么可读。"""
        lines = []
        for pattern in self.stage.inputs:
            if "*" in pattern:
                for p in sorted(self.project.root.glob(pattern)):
                    if self.stage.id.startswith("manju-"):
                        _rel = p.relative_to(self.project.root).as_posix() \
                            if p.is_file() else ""
                        if _rel.startswith("剧集/") and not _rel.startswith(
                                f"剧集/{self.ep}/"):
                            continue  # 漫剧逐集独立：不列其它集文档
                    if p.is_file():
                        # 图片只进素材库、不进文本模型：清单只列文件名/路径，
                        # ③资产清单出来后系统按同名/词干自动关联④
                        note = ("（素材库图片：只列文件名/路径，勿用 read_file "
                                "读内容、不进文本模型；③清单出来后系统自动关联④）"
                                if p.suffix.lower() in _BINARY_SUFFIXES else "")
                        lines.append(f"- {p.relative_to(self.project.root).as_posix()}  ({p.stat().st_size} 字节){note}")
            elif (self.project.root / pattern).exists():
                lines.append(f"- {pattern}")
        return "\n".join(dict.fromkeys(lines)) or "（无）"


# 阶段任务卡：告诉模型「本阶段写什么、按什么规则写」
_STAGE_TASKS = {
    # --- 商品短剧前置（民宿跳过 / 漫剧跳过）---
    "product-analyze": "任务：读取输入/商品图/（至少 1 张）+ 输入/卖点（至少 3 条），写出《product-brief.md》：商品信息卡（品类/卖点/目标用户/价格带）、剧情核心钩子（2 秒抓住信息流里的目标用户）、四幕式商品短片结构（钩子→冲突/痛点→解决方案→效果+CTA）、情绪曲线、风格关键词、角色建议、可用元素清单、待确认清单。卖点必须逐字来自商品图/卖点文本，钩子必须能在 2 秒内让目标用户停下来。",
    # --- M2 漫剧前置（民宿跳过 / 商品短剧可跳过或复用 develop）---
    "script-source": "任务：按简报的剧本来源写出《原剧本.md》：有参考视频解析（输入/参考视频/解析.md）时按解析材料还原完整剧本，目标时长以简报为准；无参考视频时根据灵感原创。约 10 分钟故事性短剧：文件头（剧名/目标时长/人物表/场景表/梗概）+ 场次正文（动作+台词），开场 30 秒立冲突。人物表（硬要求，Markdown 表格五列：人物 | 年龄 | 身份 | 造型 | 性格/功能）：每个出场人物一行。身份写清关系+职业+隐藏信息（如继承人隐瞒身份做普工、丈夫爱赌博、之子农村小学生），决定气质与服装档次；造型写到可直接生成人物图且带生活质感——服装款式颜色材质与状态（起球卫衣/洗得发白的校服/脏球鞋/袖口常卷起）、发型（低马尾/头发盘起）、妆容（几乎素颜/唇色转正红）、鞋、配饰标志物（粗金链/手机壳发黄/黑框眼镜+公文包/挂工牌+围裙袖套/脸蛋冻得通红），禁止「普通服装/日常打扮」空话；多造型分阶段标注场景（如前期（工厂/家里）…；后期（公司）…）每套写完整不混写；性格/功能先性格词再用「；」隔开剧情功能（如唯唯诺诺、老实本分；产品的制作人）。造型只写基础造型常态，场景临时状态不进造型列（淋雨打湿/沾雨渍/头发散乱/唇色苍白/哭花妆/临时披外套等单场状态留给正文与段提示词，否则人物图生成湿漉漉的样子）。人物表是④人物图生成依据，缺造型列视为不合格。简报含商品信息时只做剧情铺垫不写硬广。写完停下即可。",
    "product-implant": "任务：读《原剧本.md》与产品输入，写出植入版《剧本.md》：广告段落全片 60%–70%，前面至少 2 处铺垫，产品是剧情解法；原产品整体替换、介绍台词改写，卖点/价格逐字来自输入不编造；简报的剧本修改意见是最高优先级硬约束（改名全局一致）。文件头必须完整保留原剧本人物表（人物/年龄/身份/造型/性格功能五列，身份含关系与隐藏信息，造型含服装状态/发型/妆容/配饰标志物等生活质感细节，多造型分前期/后期标注场景，性格与剧情功能用「；」分开），不得删除或删减造型列、不得把造型改写成「普通服装」空话，造型只写基础造型常态、场景临时状态不进造型列（淋雨打湿/沾雨渍/头发散乱/唇色苍白等单场状态不写进人物表）；商品植入涉及人物（改名/换造型/新增人物）时同步更新人物表对应行。正文必须用简报【③可识别格式】：幕/场标题带起止时间码、每场**场景**/**人物**两行、段落或镜头标时长且注明③把<5s短镜头合并成5–28s段、对白「**人物名**：（语气）台词」、广告段标【广告植入】铺垫标【铺垫】，③能直接拆段不丢结构。文件头后加植入说明（广告位置/铺垫点/卖点落点/意见落实/关键剧情点逐条去向）。时长按简报【时长预算】逐场预算改写压缩到目标时长：原剧本比目标长时在②就合并场次/精简重复台词/砍支线空镜，禁止保留原时长正文只在页眉自报目标、禁止「同比例压缩交付」、禁止加速语速；系统按正文实测校验，偏差>10%打回只改超支场（replace_scene），页眉由系统实测生成。写完停下即可。",
    "segment-prompts": "任务：读植入版《剧本.md》，按简报注入的目标模型【硬格式·段提示词】写出《视频提示词.md》：文件头英文通用负向词 + 逐段（段头标本段秒数与起止时间码、上传素材清单图N=文件名 + 代码块整体描述/引用/六分镜时间戳台词/音效/风格/每段负向行）。单段时长由台词量+情绪语速决定、严格 5–28 秒内自由拉长/缩短（禁止默认12s锚定：密集段拉长18–28s、稀疏段5–8s），段数与总时长是台词自然结果。台词逐句全覆盖不删不改，语速按情绪分档（平静5.6/喜悦6.2/急促怒斥6.0/口播6.0/悲伤哽咽4.6/迟疑4.8字/秒），禁止为凑总时长拖慢或压缩语速、禁止复制已有段凑数；每镜标注情绪与台词原文。出镜必挂：每段分镜出镜具名人物（含反应/背景/段尾入场）必须挂对应造型阶段设定图，台词仅提及不挂、无名群演不挂，场景/关键道具实物出镜同理；单段参考图≤10 张（视频≤5 条/音频≤5 条）生成时就限制，冲突时优先主出镜人物+场景+产品、反应/小道具取舍或拆段。台词逐字取自剧本，素材文件名全片一致，写完按硬格式自检清单逐段核对出镜名单与挂载再结束。输入清单里的素材库图片只列文件名、不要读内容；上传素材清单的文件名/资产名尽量与素材库已有图片同名或同词干（如素材库有「医院缴费窗口.jpg」就写 s4b_医院缴费窗口.jpg），系统会在④按同名/词干自动关联那张图，匹配不上才需要生成。",
    "manju-adapt": "任务：按简报【漫剧②改编剧本】把本集原文切片改编为《改编剧本.md》：台词逐句保留原文原句（顺序不变、不删不改不合并），叙述改动作/画面描写，不新增剧情/人物/台词，无商品植入。文件头含五列人物表（人物|年龄|身份|造型|性格/功能，身份含关系+职业+隐藏信息，造型含服装状态/发型/妆容/标志物常态细节、多造型分阶段，禁止普通服装空话）；已有共享人物表同名沿用不改写。正文③可识别格式：场标题带连续时间码、每场**场景**/**人物**两行、段落标【段落N｜Xs｜景别】、对白「**人物名**：（语气）台词」。简报的修改意见是最高优先级硬约束。写完停下即可，系统自动校验台词覆盖与人物表，缺句打回只补缺失。",
    "manju-segments": "任务：按简报【漫剧③段提示词】与系统分段规划，把本集②改编剧本拆成《视频提示词.md》：文件头英文通用负向词 + 逐段（段头标本段秒数与起止时间码、上传素材清单图片N=文件名 + 代码块整体描述/引用/分镜时间戳台词/音效/风格/每段负向行）。段号/秒数/台词分配/上传清单由系统规划定（按②台词量+情绪语速，单段严格 5–28 秒、总时长是台词自然结果不是配额，禁止默认12s锚定），模型只填画面与分镜，不增删段、不跨段挪句。台词逐句全覆盖②对白不删不改，语速按情绪分档（平静5.6/喜悦6.2/急促怒斥6.0/悲伤哽咽4.6/迟疑4.8字/秒），禁止为凑总时长拖慢或压缩语速、禁止复制已有段凑数；每镜标注情绪与台词原文。漫剧资产只有人物/场景/道具：无产品图、无广告段、无铺垫段。出镜必挂：每段分镜出镜具名人物（含反应/背景/段尾入场）必须挂对应造型阶段设定图，台词仅提及不挂、无名群演不挂，场景首帧必挂、关键道具实物出镜同理；单段参考图≤10 张（视频≤5 条/音频≤5 条）生成时就限制，冲突时优先主出镜人物+场景、反应/小道具取舍或拆段。人物造型以共享人物表为准、画风按定版全片统一；素材文件名全片一致，写完逐段核对出镜名单与挂载再结束。简报的修改意见是最高优先级硬约束。写完停下即可，系统自动校验台词覆盖/重复/语速/挂载，缺句打回只补缺失段。",
    "novel-analyze": "任务：分析小说/原著的改编可行性（triage.md）：给出核心看点、爽点梳理、主要改编难点、建议拆解区间。短篇直接快评，长篇先读前几章再给建议拆解范围。只读输入/ 下的原著文件，不要改写原文。",
    "develop": "任务：根据原著分析（若有）或创意点子，写出《creative-brief.md》：项目定位、核心看点、题材落位、核心冲突引擎、人物关系网、分集创意（每集一句话梗概）。轻量项目可合一简纲直接给方向，长篇连载建议写 episode-map.jsonl。写完停下即可。",
    # --- M1 民宿已有 / M2 漫剧共用 ---
    "write": "任务：根据简报与输入材料，写出本集《剧本.md》（完整一集）。写完运行 run_check 自检。",
    "assets": "任务：根据《剧本.md》与输入材料，写出《视觉设定.md》：人物（含造型/声线）、场景（含机位朝向）、道具状态，并为跨镜不能变的外观写连戏锁（LOCK-*）与锁定词。写完运行 run_check 自检。",
    "storyboard": "任务：根据《剧本.md》与《视觉设定.md》，写出《分镜.md》：逐镜 SHOT-*（时长/景别/运镜/起点/终点/声音）、出场设定、输入参考图槽位、首帧提示词（按 short-drama.json 的 prompt_language 写）。实景镜头的输入参考图按下方「输入参考图语法」写。每镜出场设定/输入参考图/首帧提示词逐字套用系统提示的【硬格式·分镜 checker】示例。写完必须 run_check 自检本阶段 ERROR，逐条修正复检到 0 再结束。",
    # --- M2 新增 / M1 可选用 ---
    "image-prompts": "任务：根据《视觉设定.md》与《分镜.md》，写出《图片提示词.md》：为视觉设定里的每个角色/场景/道具写可直接复制的静态图提示词（IMG-* 槽位语法，含参考图绑定和控制范围）。写完停下即可。",
    "video-prompts": "任务：根据《分镜.md》与《图片提示词.md》，写出《视频提示词.md》：逐镜可直接复制的视频提示词（含动作、表演、运镜、环境动态、声音，承接 REF-/LOCK- 连戏锁）。写完停下即可。",
}


def build_messages(stage: Stage, brief: str, listing: str, marketing: bool,
                   photos: list[str] | None = None, scene_brief: str = "",
                   style_brief: str = "", user_instruction: str = "") -> list[dict]:
    """拼一个阶段的初始对话：系统提示（SKILL.md + references）+ 用户消息（简报/清单/任务/硬规则）。

    photos 只在 storyboard 阶段用：非 None 时按实景目录实际照片选择参考图语法分支。
    """
    task = _STAGE_TASKS[stage.id]
    head = (MARKETING_BRIEF + "\n\n") if marketing else ""
    if stage.id == "storyboard":
        syntax = (_storyboard_syntax(photos or []) + "\n")
    else:
        syntax = ""
    if stage.id in _NO_CHECK_STAGES:
        tail = ("要求：长文档分批写，每次 write_file 最多 6 段或 1 场，"
                "mode=overwrite 写第一批、再用 mode=append 续写到完整；"
                "禁止把历史省略说明当正文写入。**本阶段没有 run_check 工具**，"
                "系统会自动校验完整性，不足会打回续写。\n")
    else:
        tail = ("要求：一次写不完整份文档时，用 write_file mode=overwrite 写第一段、再用 mode=append 续写；"
                "最后必须 run_check，ERROR 清零后再结束。")
    # 目标文件路径按 target_scope 显示（root scope → 项目根；ep scope → 剧集/<EP>/）
    scope_label = f"项目根/{stage.target}" if getattr(stage, "target_scope", "ep") == "root" else f"剧集/<EP>/{stage.target}"
    scene = (scene_brief.strip() + "\n\n") if scene_brief.strip() else ""
    style = (style_brief.strip() + "\n\n") if style_brief.strip() else ""
    from .checker import instruction_hard_block
    user = (
        instruction_hard_block(user_instruction)
        + f"{head}# 业务简报\n{brief.strip()}\n\n"
        f"{style}{scene}"
        f"# 可读取的输入文件（用 read_file 读取，先读完再动笔）\n{listing}\n\n"
        f"{syntax}"
        f"# 本阶段\n{task}\n"
        f"目标文件：{scope_label}（本阶段只能写这一份）\n"
        f"{tail}"
    )
    return [{"role": "system", "content": stage.skill.system_prompt()}, {"role": "user", "content": user}]


def _history_args(tc) -> dict:
    """写文件的历史只留结构化指针：正文已落盘，若每轮重发全文，
    上下文会随轮次滚雪球。省略标记用非文本字段（布尔+字符数），
    不放任何可抄的说明句进模型上下文——2026-12-16 实测模型把
    「（历史参数已省略…禁止抄入文件）」整批抄回③文档 14 行。"""
    args = dict(tc.arguments)
    if tc.name == "write_file":
        # 历史形状必须带 content 字段：只留 path/mode 时模型照抄
        # 成缺 content 空调用（山珍海味②③两阶段都连发空调用到
        # 无进展早停）。占位串带系统标记，模型抄回会被占位剔除+
        # 空正文拒绝，且与真实正文形态完全不同。
        content = str(args.get("content") or "")
        args = {"path": args.get("path", ""),
                "mode": args.get("mode", "overwrite"),
                "content": f"〈系统占位·本批{len(content)}字正文已落盘"
                           "不重发，下一批必须写真实正文全文〉"}
    return args


def _stage_completeness(project: Project, ep: str, stage_id: str,
*, strict_duration: bool = False) -> list[str]:
    """①②③完整性校验：占位行/段数时长/场次覆盖不足返回错误打回续写。"""
    from . import pd_common as _pd  # 拆分7b直引 IO 助手
    from . import pd_duration, pd_script, pd_segments  # 拆分7a直引（原经product_drama转发）
    if stage_id == "manju-adapt":
        from . import manju_adapt as _ma
        ep_dir = project.ep_dir(ep)
        doc = ep_dir / _ma.ADAPT_NAME
        if not doc.is_file():
            return [f"目标文档 {_ma.ADAPT_NAME} 不存在"]
        pd_segments.cleanup_placeholder_doc(project, ep, _ma.ADAPT_NAME)
        slice_f = ep_dir / _ma.SLICE_NAME
        source = slice_f.read_text(encoding="utf-8", errors="replace") \
            if slice_f.is_file() else ""
        # 切片文件头是系统标注，不算原文台词
        source = source.split("\n---\n", 1)[-1] if "\n---\n" in source else source
        text = doc.read_text(encoding="utf-8", errors="replace")
        return _ma.validate_adapted(source, text)["errors"]
    if stage_id == "manju-segments":
        from . import manju_segments as _ms
        # 与商品③同闸门：确定性修复落盘后校验（台词覆盖/重复/
        # 语速/段头一致/出镜必挂/参考上限），strict=新生成
        return _ms.completeness_errors(
            project, ep, strict=strict_duration)
    cfg = project.product_drama() or {}
    if not cfg:
        return []
    # 目标时长走统一口径（手动>修改意见>参考/剧本标注>默认600）：
    # 手动留空时 cfg 无 target_seconds，旧口径直接默认600，
    # 与意见要求的660s不一致、完整性误判（山珍海味）
    ep_dir = project.ep_dir(ep)
    _orig_for_target = ep_dir / "原剧本.md"
    target = float(pd_duration.effective_target_seconds(
        cfg, (_orig_for_target.read_text(encoding="utf-8",
                                         errors="replace")
              if stage_id == "product-implant"
              and _orig_for_target.is_file()
              else pd_segments.load_script_text(project.root, ep)))["seconds"])
    if stage_id == "segment-prompts":
        model = "seedance-2.5"  # 商品短剧固定，旧 target 回退

        parsed = _pd.load_segments(project.root, ep)
        _chars = pd_script.load_character_table(project.root, ep)["characters"]
        _script = pd_segments.load_script_text(project.root, ep)
        comp = pd_segments.segment_completeness(parsed, target, model,
                                        characters=_chars,
                                        script_text=_script)
        if comp["duplicate_count"] or comp["placeholder_count"]:
            # 重复段/占位行是确定性垃圾：系统直接清理（旧版备份到 历史/，
            # 每段号保留最新版），不打回模型 append——打回只会越追加越多
            try:
                pd_segments.cleanup_duplicate_segments(project, ep)
                parsed = _pd.load_segments(project.root, ep)
                comp = pd_segments.segment_completeness(parsed, target, model,
                                                characters=_chars,
                                                script_text=_script)
            except ValueError:
                pass
        # 落盘文档先确定性修复再校验（存量乱序/超限/重复上传名
        # 在生成收尾闭环，不等⑤才报）；修复后台词不变才写回
        _f = ep_dir / "视频提示词.md"
        if _f.is_file():
            _text = _f.read_text(encoding="utf-8", errors="replace")
            _fixed, _plan = pd_segments.repair_segment_format_text(
                _text, renumber=False, characters=_chars)
            if _plan["changed"] and not _plan["blocked"]:
                _pd._backup_doc_version(project, _f)
                _f.write_text(_fixed, encoding="utf-8")
                parsed = _pd.load_segments(project.root, ep)
                comp = pd_segments.segment_completeness(
                    parsed, target, model, characters=_chars,
                    script_text=_script)
        # 单段5–28s恒严格（含续写：旧口径续写关strict只查API
        # 4–30，29/30s段被接受）；漏挂/负向仍只新生成严格打回，
        # 续写旧文档只进横幅提示不阻断
        errs = pd_segments.validate_segments(
            parsed, model, strict_duration_range=True,
            require_segment_negative=strict_duration,
            require_mounts=strict_duration, characters=_chars,
            script_text=_script)
        if not comp["complete"] and comp["missing_count"]:
            missing = comp["missing_segments"]
            miss_txt = (f"段{missing[0]}–{missing[-1]}" if len(missing) > 1
                        else (f"段{missing[0]}" if missing else "无"))
            cov = comp["dialogue_coverage"]
            errs.append(
                f"台词/场次未覆盖完整：唯一段号已有 {comp['actual_count']} 段、"
                f"总时长 {comp['total_seconds']}s（目标参考 "
                f"{comp['target_seconds']}s，偏差不凑数），"
                f"台词覆盖 {cov['covered_lines']}/{cov['total_lines']} 句"
                f"、缺失场次 {comp['missing_scenes'] or '无'}，"
                f"只续写缺失台词/场次约 {comp['missing_count']} 段（{miss_txt}，单段 "
                f"{comp['duration_min']:g}–{comp['duration_max']:g}s 由台词量+情绪语速决定、禁止默认12s锚定，段头标秒数+起止时间码，每段代码块末尾带负向行）。只用 append 每批最多 6 段续写这些缺失段号；已存在的段号禁止重复追加、禁止复制已有段正文凑时长，"
                "重复 append 会被系统拒绝")
        return errs
    if stage_id in ("script-source", "product-implant"):
        name = "原剧本.md" if stage_id == "script-source" else "剧本.md"
        f = ep_dir / name
        if not f.is_file():
            return [f"目标文档 {name} 不存在"]
        # 占位行是确定性垃圾：系统直接清理（备份 历史/，正文原样
        # 保留），不打回模型——打回只会让模型再抄一遍占位说明
        pd_segments.cleanup_placeholder_doc(project, ep, name)
        text = f.read_text(encoding="utf-8", errors="replace")
        # ③可识别结构校验 + ②时长预算闸门：正文实测偏差>10%/
        # 页眉自报不一致/关键剧情点缺失不标完成（山珍海味888s
        # 页眉自报660曾照样完成）；①不启用时长闸门（还原原片）
        orig_f = ep_dir / "原剧本.md"
        orig_text = orig_f.read_text(encoding="utf-8", errors="replace") \
            if stage_id == "product-implant" and orig_f.is_file() else None
        if stage_id == "product-implant" and orig_text:
            # 段落秒数/场起止系统按逐场预算标注（字数超上限场
            # 不标注、不掩盖超支），模型自报秒数不再判达标
            _plan = pd_script.implant_scene_plan(cfg, orig_text, target)
            _norm, _ninfo = pd_script.normalize_script_paragraph_seconds(
                text, _plan)
            if _norm != text:
                _pd._backup_doc_version(project, f)
                f.write_text(_norm, encoding="utf-8")
                text = _norm
        errs = pd_script.script_structure_errors(
            text, target, orig_text=orig_text,
            enforce_duration=(stage_id == "product-implant"))
        if stage_id == "product-implant" and any(
                "覆盖不足" in e for e in errs):
            if orig_text:
                orig_scenes = pd_script.script_scene_numbers(orig_text)
                have = pd_script.script_scene_numbers(text)
                missing = [n for n in orig_scenes if n not in have]
                if missing:
                    errs.append(
                        f"场次未覆盖完整：②已有场{have}，①原剧本共"
                        f"{len(orig_scenes)}场，缺场"
                        + "、".join(str(n) for n in missing)
                        + "；续写只 append 缺失场次（保留已有场/段落，"
                        "如场5段落1–6已落盘就从下一场补），禁止整篇重写")
        if stage_id == "product-implant" and not errs:
            # 达标后页眉由系统按正文实测生成，模型自报行被替换，
            # 页眉数字从此是系统校验结果而非模型宣称
            new_text, _rep = pd_script.apply_system_duration_header(
                text, target, orig_text)
            if new_text != text:
                f.write_text(new_text, encoding="utf-8")
        return errs
    return []


def _scaled_turns(project: Project, ep: str, stage_id: str,
                  base: int) -> int:
    """①②③轮次按目标规模放大（统一口径，手动留空也生效）。

    旧口径只有③且 cfg.target_seconds 有值才放大：手动时长默认空后
    ③恒30轮、①②恒30轮，长剧本读文件+分批写必然到顶断掉
    （2026-12-19 山珍海味：②③多次30轮只读不写/写一半）。
    批数估算：③段数/6，①②场数（1场/批）；每批给4轮
    （写+读+校验打回+缺参重试）+18轮固定开销，上限150。
    """
    if stage_id not in ("script-source", "product-implant",
                        "segment-prompts", "manju-adapt",
                        "manju-segments"):
        return base
    if stage_id == "manju-segments":
        import math as _math
        from . import manju_segments as _ms
        _plan = _ms.segment_plan(project, ep)
        batches = _math.ceil(max(1, _plan["segment_count"]) / 6)
        return max(base, min(150, batches * 4 + 18))
    from . import pd_duration, pd_script, pd_segments  # 拆分7a直引（原经product_drama转发）
    import math as _math
    cfg = project.product_drama() or {}
    script = pd_segments.load_script_text(project.root, ep)
    target = float(pd_duration.effective_target_seconds(cfg, script)["seconds"])
    if stage_id == "segment-prompts":
        batches = _math.ceil(max(1, _math.ceil(target / 16)) / 6)
    else:
        src = script
        if stage_id == "manju-adapt":
            from . import manju_adapt as _ma
            _sf = project.ep_dir(ep) / _ma.SLICE_NAME
            src = _sf.read_text(encoding="utf-8", errors="replace") \
                if _sf.is_file() else ""
            scenes = max(1, len(src) // 2500)
            dlg = len(_ma.source_dialogues(src))
            batches = max(scenes, _math.ceil(dlg / 18), 1)
            return max(base, min(150, batches * 4 + 18))
        if stage_id == "product-implant":
            orig = project.ep_dir(ep) / "原剧本.md"
            if orig.is_file():
                src = orig.read_text(encoding="utf-8", errors="replace")
        scenes = len(pd_script.script_scene_numbers(src))
        dlg = len(pd_segments.extract_script_dialogues(src))
        batches = max(scenes, _math.ceil(target / 75),
                      _math.ceil(dlg / 18), 1)
    return max(base, min(150, batches * 4 + 18))


# ------------------------------------------------------------ ②③直调批生成
# 旧工具循环每轮重发全历史（系统提示+简报+读文件结果+工具往返），
# 山珍海味②46轮 prompt 约122万 token、③25轮——大头是历史重发与
# 读文件探路，不是写正文本身。直调：系统规划后固定前缀（系统指令
# +全局约束简报+源剧本全文）在前、批任务卡变量在后，每批一次调用
# 返回本批正文，系统落盘校验；固定前缀逐批逐字相同，吃方舟隐式
# 前缀缓存（命中输入高峰¥0.04/空闲¥0.02 每百万，未命中2/1）。
# 质量闸门全保留：规划分配、批校验打回只重跑该批、完整性/语速/
# 时长预算口径与工具循环一致（复用 _Toolkit.write_file 落盘校验
# 与 _stage_completeness 收尾）。Muse 套不走此路（任务清单不变）。

def _direct_batches(stage_id: str, segment_plan, implant_plan,
                    continue_mode: bool, existing_scenes: set,
                    existing_segments: set) -> list[dict]:
    """把规划切成直调批：③每批≤6段，②文件头批+每批1场。

    续写只含缺失场/段；重新生成含全部。返回 [{kind, items, label}]，
    items 为规划卡 dict 列表（文件头批 items 空）。"""
    from . import pd_script, pd_segments  # 拆分7a直引（原经product_drama转发）
    batches: list[dict] = []
    if stage_id in ("segment-prompts", "manju-segments") and segment_plan:
        segs = [s for s in segment_plan.get("segments") or []
                if not continue_mode
                or s["index"] not in existing_segments]
        for i in range(0, len(segs), 6):
            chunk = segs[i:i + 6]
            batches.append({
                "kind": "segments", "items": chunk,
                "label": f"段{chunk[0]['index']}–{chunk[-1]['index']}",
                "card": pd_segments.segment_plan_brief(
                    {**segment_plan, "segments": chunk})})
    elif stage_id == "product-implant" and implant_plan:
        scenes = [s for s in implant_plan.get("scenes") or []
                  if not continue_mode
                  or s["scene"] not in existing_scenes]
        if not continue_mode:
            batches.append({"kind": "header", "items": [],
                            "label": "文件头/人物表/植入说明",
                            "card": ""})
        for s in scenes:
            batches.append({
                "kind": "scene", "items": [s],
                "label": f"场{s['scene']}",
                "card": pd_script.implant_plan_brief(
                    {**implant_plan, "scenes": [s]})})
    return batches


def estimate_direct_stage(project: Project, ep: str,
                          stage_id: str) -> dict | None:
    """确认框预计调用次数/token（测算口径，非账单）。

    按规划批数×固定前缀估算 token；缓存命中不确定，费用给
    全未命中上限与前缀全命中下限两档明示。无规划返回 None。"""
    from . import pd_duration, pd_script, pd_segments  # 拆分7a直引（原经product_drama转发）
    cfg = project.product_drama() or {}
    if stage_id not in ("product-implant", "segment-prompts",
                        "manju-segments") or (
            stage_id != "manju-segments" and not cfg):
        return None
    try:
        if stage_id == "manju-segments":
            from . import manju_segments as _ms
            source = _ms.adapt_text(project, ep)
            if not source.strip():
                return None
            plan = _ms.segment_plan(project, ep)
            batches = _direct_batches(stage_id, plan, None,
                                      False, set(), set())
            units = f"{plan['segment_count']}段"
        elif stage_id == "segment-prompts":
            script = pd_segments.load_script_text(project.root, ep)
            target = float(pd_duration.effective_target_seconds(
                cfg, script)["seconds"])
            plan = pd_segments.plan_segment_dialogues(script, target)
            batches = _direct_batches(stage_id, plan, None,
                                      False, set(), set())
            source = script
            units = f"{plan['segment_count']}段"
        else:
            orig_f = project.ep_dir(ep) / "原剧本.md"
            if not orig_f.is_file():
                return None
            orig = orig_f.read_text(encoding="utf-8", errors="replace")
            target = float(pd_duration.effective_target_seconds(
                cfg, orig)["seconds"])
            plan = pd_script.implant_scene_plan(cfg, orig, target)
            batches = _direct_batches(stage_id, None, plan,
                                      False, set(), set())
            source = orig
            units = f"{len(plan.get('scenes') or [])}场"
        if stage_id == "manju-segments":
            from . import manju_segments as _ms
            brief = _ms.build_brief(project, ep)
        else:
            brief = pd_script.product_brief(
                cfg, stage_id,
                pd_segments.load_script_text(project.root, ep),
                orig_text=source if stage_id == "product-implant"
                else None)
        prefix_tokens = estimate_tokens(
            [{"role": "user", "content": brief + source}]) + 1500
        calls = len(batches)
        prompt_tokens = calls * (prefix_tokens + 600)
        # 输出粗估：②约源剧本字数×压缩比，③每段约900字
        completion = (int(len(source) * 0.8)
                      if stage_id == "product-implant"
                      else calls * 6 * 900)
        # 费用两档（空闲价）：全未命中上限 / 前缀全命中下限
        cost_max = prompt_tokens / 1e6 + completion * 4 / 1e6
        cost_min = (calls * 600 / 1e6
                    + calls * prefix_tokens * 0.02 / 1e6
                    + completion * 4 / 1e6)
        return {"calls": calls, "units": units,
                "prompt_tokens": prompt_tokens,
                "completion_tokens": completion,
                "cost_min_yuan": round(cost_min, 2),
                "cost_max_yuan": round(cost_max, 2),
                "note": "直调批生成测算：固定前缀吃隐式缓存命中"
                        "（空闲¥0.02/百万）时接近下限，全未命中"
                        "接近上限；批校验打回重跑另计，平台流水为准"}
    except Exception:  # noqa: BLE001 估算失败不阻塞确认框
        return None


def _run_direct_batches(project: Project, ep: str, stage_id: str,
                        brief: str, client, kit: _Toolkit,
                        segment_plan, implant_plan,
                        continue_mode: bool, enforce_plan: bool,
                        user_instruction: str, on_turn,
                        cancel_event, deadline: float,
                        res: StageResult) -> StageResult | None:
    """②③直调批生成主路。返回 StageResult=已处理（含失败明示），
    None=不适用直调（无规划/无源剧本），调用方回落工具循环。"""
    from concurrent.futures import ThreadPoolExecutor
    from . import pd_script, pd_segments, pd_video  # 拆分7a直引（原经product_drama转发）
    stage = STAGES[stage_id]
    # 源剧本全文注入固定前缀，模型不再 read_file 探路
    if stage_id == "product-implant":
        src_f = project.ep_dir(ep) / "原剧本.md"
        if not src_f.is_file() or not implant_plan:
            return None
        source = src_f.read_text(encoding="utf-8", errors="replace")
        source_label = "①原剧本全文"
    else:
        if not segment_plan:
            return None
        if stage_id == "manju-segments":
            from . import manju_segments as _ms
            source = _ms.adapt_text(project, ep)
            source_label = "②改编剧本全文"
        else:
            source = pd_segments.load_script_text(project.root, ep)
            source_label = "②植入版剧本全文"
        if not source.strip():
            return None
    existing_scenes: set = set()
    existing_segments: set = set()
    if continue_mode and kit.target.is_file():
        _old = kit.target.read_text(encoding="utf-8", errors="replace")
        existing_scenes = set(pd_script.script_scene_numbers(_old))
        existing_segments = {
            (s.get("declared_index") or s["index"])
            for s in pd_segments.parse_segment_prompts(_old)["segments"]}
    batches = _direct_batches(stage_id, segment_plan, implant_plan,
                              continue_mode, existing_scenes,
                              existing_segments)
    if not batches:
        return None
    # 固定前缀：系统指令 + 全局约束简报 + 阶段任务 + 源剧本。
    # 逐批逐字相同（变量只在最后一条批任务卡），最大化前缀缓存。
    from .checker import instruction_hard_block
    fixed_user = (
        instruction_hard_block(user_instruction
                               if not continue_mode else "")
        + f"# 业务简报（全局约束）\n{brief.strip()}\n\n"
        + f"# 本阶段任务\n{_STAGE_TASKS[stage_id]}\n\n"
        + "# 直调批生成硬约束\n"
          "系统已规划分批，你每次只写本批任务卡指定的场/段正文，"
          "直接输出 Markdown 正文，不要调用任何工具、不要解释、"
          "不要输出其它场/段、不要重复文件头（文件头批除外）。"
          "源剧本已在下方全文给出，不要要求读文件。\n\n"
        + f"# {source_label}（固定前缀，逐批相同）\n{source}\n")
    prefix_messages = [
        {"role": "system", "content": stage.skill.system_prompt()},
        {"role": "user", "content": fixed_user}]
    _prefix_est = estimate_tokens(prefix_messages)
    if _prefix_est > 200_000:
        res.incomplete_reason = (
            f"费用熔断暂停：单批输入预估{_prefix_est} tokens 超20万"
            "上限，未发送付费请求；请缩短剧本或分集生成")
        res.log.append(res.incomplete_reason)
        return res
    concurrency = max(1, int(getattr(
        settings, "direct_batch_concurrency", 3) or 3))
    fuse_yuan = float(getattr(settings, "stage_cost_fuse_yuan", 5)
                      or 5)
    res.log.append(
        f"直调批生成：共{len(batches)}批（并行{concurrency}），"
        f"固定前缀约{_prefix_est} tokens/批（吃隐式前缀缓存），"
        "无工具循环、无读文件轮次")
    _call_lock = __import__("threading").Lock()
    _calls = [0]

    def _est_cost() -> float:
        # 含缓存命中价估算（空闲口径）：命中0.02/未命中1/输出4
        prompt = res.usage.get("prompt", 0)
        cached = min(res.usage.get("cached", 0), prompt)
        return ((prompt - cached) / 1e6 + cached * 0.02 / 1e6
                + res.usage.get("completion", 0) * 4 / 1e6)

    def _one_batch(batch: dict) -> tuple[dict, str, str]:
        """单批调用+批校验，失败只重跑本批（最多3次）。
        返回 (batch, 正文, 错误)。"""
        card = batch["card"]
        if batch["kind"] == "header":
            card = ("# 本批任务卡：只写文件头\n"
                    "写剧名标题、目标时长行、五列人物表（逐人保留"
                    "①名册五列，植入涉及人物同步更新）、场景表、"
                    "梗概、植入说明（广告位置/铺垫点/卖点落点/"
                    "修改意见落实/关键剧情点逐条去向）。"
                    "不要写任何场次正文。")
        elif batch["kind"] == "scene":
            card += ("\n# 本批只写这一场正文（场标题带起止时间码、"
                     "**场景**/**人物**两行、段落标【段落N｜Xs｜"
                     "景别】、对白逐句），不要写文件头/其它场。")
        else:
            card += ("\n# 本批只写以上段（段头/上传素材清单/代码块"
                     "六分镜/音效/风格/负向行），不要写文件头/"
                     "其它段。")
        last_err = ""
        for attempt in range(3):
            if cancel_event is not None and cancel_event.is_set():
                return batch, "", "用户取消"
            if time.monotonic() > deadline:
                return batch, "", "超过单阶段时限"
            with _call_lock:
                if _est_cost() > fuse_yuan:
                    return batch, "", (
                        f"费用熔断暂停：估算已花¥{_est_cost():.2f}"
                        f"（阈值¥{fuse_yuan:.0f}，含缓存命中估算，"
                        "平台流水为准），已落盘批次保留，确认继续"
                        "请点续写补齐只补缺失")
                _calls[0] += 1
                call_no = _calls[0]
            msgs = prefix_messages + [{
                "role": "user",
                "content": card + (f"\n\n# 上次本批不合格原因（只改"
                                   f"本批）：{last_err}"
                                   if last_err else "")}]
            try:
                reply = client.chat(msgs, [])
            except Exception as e:  # noqa: BLE001 单批失败不拖垮全批
                last_err = f"调用失败：{type(e).__name__}: {e}"
                continue
            with _call_lock:
                for k in ("prompt", "completion", "cached"):
                    res.usage[k] = res.usage.get(k, 0) + int(
                        (reply.usage or {}).get(k) or 0)
                res.turns = _calls[0]
            if on_turn:
                try:
                    on_turn(call_no, "batch",
                            f"直调{batch['label']}第{attempt + 1}次"
                            f" · prompt={res.usage.get('prompt', 0)}"
                            f"（缓存命中{res.usage.get('cached', 0)}）"
                            f" · completion="
                            f"{res.usage.get('completion', 0)}",
                            dict(res.usage))
                except Exception:  # noqa: BLE001
                    pass
            text = (reply.text or "").strip()
            # 输出截断/空正文/工具调用冒充正文：只续本批
            if getattr(reply, "finish_reason", "") == "length":
                last_err = "输出被截断（finish_reason=length），请压缩本批描写密度完整写完本批"
                continue
            if not text:
                last_err = "返回空正文，请直接输出本批 Markdown 正文全文"
                continue
            text = re.sub(r"^```(?:markdown|md)?\s*\n|\n```\s*$", "",
                          text)
            # 批校验（与工具循环落盘前同口径）
            errs: list[str] = []
            if enforce_plan and batch["kind"] == "segments":
                errs = pd_segments.validate_segment_batch_plan(
                    text, segment_plan)
                declared = {(s.get("declared_index") or s["index"])
                            for s in pd_segments.parse_segment_prompts(
                                text)["segments"]}
                want = {s["index"] for s in batch["items"]}
                if declared != want:
                    errs.append(
                        f"本批段号应为{sorted(want)}，收到"
                        f"{sorted(declared)}，只写本批段号")
            elif enforce_plan and batch["kind"] == "scene":
                errs = pd_script.validate_implant_batch_plan(
                    text, implant_plan)
                have = set(pd_script.script_scene_numbers(text))
                want = {batch["items"][0]["scene"]}
                if have != want:
                    errs.append(
                        f"本批只写场{sorted(want)}，收到场"
                        f"{sorted(have)}，不要写其它场")
            elif batch["kind"] == "header":
                if pd_script.script_scene_numbers(text):
                    errs.append("文件头批不要写场次正文")
                if "人物表" not in text:
                    errs.append("文件头缺五列人物表")
            if errs:
                last_err = "；".join(errs[:6])
                continue
            return batch, text, ""
        return batch, "", last_err or "本批3次未合格"

    # 并行调用、顺序组装落盘（失败批不落盘，其余批保留）
    results: dict[int, tuple[str, str]] = {}
    with ThreadPoolExecutor(max_workers=concurrency) as pool:
        futs = {pool.submit(_one_batch, b): i
                for i, b in enumerate(batches)}
        for fut, i in futs.items():
            _b, text, err = fut.result()
            results[i] = (text, err)
    if cancel_event is not None and cancel_event.is_set():
        res.cancelled = True
        res.log.append("用户取消：直调批次结果不回写")
        return res
    failed = [(batches[i]["label"], results[i][1])
              for i in range(len(batches)) if results[i][1]]
    ok_texts = [results[i][0] for i in range(len(batches))
                if not results[i][1]]
    if ok_texts:
        if continue_mode:
            # 续写 append 缺失批（_Toolkit 校验重复/段号连续）
            for i, b in enumerate(batches):
                if results[i][1]:
                    continue
                out = kit.write_file(stage.target, results[i][0],
                                     mode="append")
                res.log.append(f"直调{b['label']}落盘：{out[:120]}")
                if out.startswith("[拒绝]"):
                    failed.append((b["label"], out))
        else:
            body = "\n\n".join(t.strip() for t in ok_texts) + "\n"
            if stage_id in ("segment-prompts", "manju-segments"):
                # 文件头系统拼（通用负向），模型不默写
                head = (f"# 视频提示词（Seedance 2.5 / Ciyuan）\n\n"
                        "## 通用负向词（每段都带）\n```\n"
                        f"{pd_video.UNIVERSAL_NEGATIVE}\n```\n\n")
                body = head + body
            out = kit.write_file(stage.target, body, mode="overwrite")
            res.log.append(f"直调组装落盘：{out[:160]}")
            if out.startswith("[拒绝]"):
                # 组装被拒（如确定性修复 blocked）：逐批 append
                # 落盘合格批，失败批明示，不整篇丢失
                kit.wrote_overwrite = False
                for i, b in enumerate(batches):
                    if results[i][1]:
                        continue
                    mode = "overwrite" if not kit.wrote else "append"
                    o2 = kit.write_file(stage.target, results[i][0],
                                        mode=mode)
                    if o2.startswith("[拒绝]"):
                        failed.append((b["label"], o2))
    res.turns = _calls[0]
    if failed:
        res.incomplete_reason = (
            "未完成：直调批失败 "
            + "；".join(f"{lb}：{e[:160]}" for lb, e in failed[:4])
            + f"；已落盘批次保留，本阶段调用{_calls[0]}次，"
              f"估算已花¥{_est_cost():.2f}（含缓存命中估算，"
              "平台流水为准），点续写补齐只补缺失批")
        res.log.append(res.incomplete_reason)
        return res
    # 收尾完整性与工具循环同口径
    comp_errs = _stage_completeness(
        project, ep, stage_id, strict_duration=not continue_mode)
    if comp_errs:
        res.check_output = "\n".join(comp_errs)
        res.incomplete_reason = (
            "未完成：直调批全部落盘但完整性未通过："
            + "；".join(comp_errs[:3])
            + f"；调用{_calls[0]}次，估算已花¥{_est_cost():.2f}"
              "（含缓存命中估算，平台流水为准），点续写补齐")
        res.log.append(res.incomplete_reason)
        return res
    from .checker import instruction_errors as _instr_errs
    _ie = _instr_errs(stage_id, project.ep_dir(ep), user_instruction)
    if _ie:
        res.check_output = "\n".join(_ie)
        res.incomplete_reason = ("未完成：用户指令未落实："
                                 + "；".join(_ie[:3]))
        return res
    res.ok = True
    res.final_text = (f"直调批生成完成：{len(batches)}批/"
                      f"{_calls[0]}次调用")
    res.log.append(res.final_text)
    return res


def run_stage(project: Project, ep: str, stage_id: str, brief: str, client: LLMClient | None = None,
              *, marketing: bool = False, max_turns: int | None = None, max_fix_rounds: int = 2,
              duration_range: tuple[int, int] | None = None,
              max_seconds: float | None = None,
              on_turn=None, user_instruction: str = "", cancel_event=None) -> StageResult:
    """跑一个阶段直到「目标文档写入 + 校验通过」，或触发早停转「待人工」。

    on_turn(turn, action, chunk, usage) 每轮结束被调用一次（可选），用于 SSE 推给前端或落日志。
    chunk 是「本轮做了什么」的简短描述（≤200 字），不是完整回复——避免 SSE 爆流量。
    """
    stage = STAGES[stage_id]
    if stage_id in ("manju-adapt", "manju-segments"):
        marketing = False  # 民宿四幕简报不进漫剧改编/段提示词
    from . import pd_common as _pd  # 拆分7b直引 IO 助手
    from . import pd_duration, pd_script, pd_segments  # 拆分7a直引（原经product_drama转发）
    _orig_f = project.ep_dir(ep) / "原剧本.md"
    _pb = pd_script.product_brief(
        project.product_drama() or {}, stage_id,
        pd_segments.load_script_text(project.root, ep),
        orig_text=(_orig_f.read_text(encoding="utf-8", errors="replace")
                   if _orig_f.is_file() else None))
    if _pb:
        brief = (brief.rstrip() + "\n\n" + _pb) if brief.strip() else _pb
    if stage_id == "manju-adapt":
        from . import manju_adapt as _ma
        _mb = _ma.build_brief(project, ep)
        if _mb:
            brief = (brief.rstrip() + "\n\n" + _mb) if brief.strip() else _mb
    if stage_id == "manju-segments":
        from . import manju_segments as _ms
        _mb = _ms.build_brief(project, ep)
        if _mb:
            brief = (brief.rstrip() + "\n\n" + _mb) if brief.strip() else _mb
    # 每个阶段启动前都把实景目录 hash 文件名回填到场景登记.md —— 引擎运行看到的永远是最新场景
    sync_scene_registry(project)
    _continue_mode = (user_instruction or "").lstrip().startswith("续写补齐")
    # 规划式生成：启动先算系统规划（③分段/②逐场），批落盘校验
    # 与任务卡下发都以规划为准。用户自定义修改意见（非续写）时
    # 规划只作参考不硬拦（意见可能要求改台词/结构，最高优先级）。
    _cfg = project.product_drama() or {}
    _enforce_plan = _continue_mode or not (user_instruction or "").strip()
    _segment_plan = _implant_plan = None
    _plan_brief_extra = ""
    if _cfg and stage_id == "segment-prompts":
        _script = pd_segments.load_script_text(project.root, ep)
        _target = float(pd_duration.effective_target_seconds(
            _cfg, _script)["seconds"])
        if _continue_mode:
            _parsed = _pd.load_segments(project.root, ep)
            _comp = pd_segments.segment_completeness(
                _parsed, _target, "seedance-2.5",
                characters=pd_script.load_character_table(
                    project.root, ep)["characters"],
                script_text=_script)
            _declared = [x.get("declared_index") or x["index"]
                         for x in _parsed.get("segments") or []]
            _segment_plan = pd_segments.plan_segment_dialogues(
                _script, _target,
                start_index=(max(_declared) + 1) if _declared else 1,
                only_lines=_comp["dialogue_coverage"]["missing"])
            _plan_brief_extra = (
                "【续写规划覆盖全片规划】简报里的全片分段规划段号"
                "仅供参考，本次只按下面续写任务卡 append 缺失段，"
                "已有段禁止重写：\n"
                + pd_segments.segment_plan_brief(_segment_plan))
        else:
            _segment_plan = pd_segments.plan_segment_dialogues(
                _script, _target)
    if stage_id == "manju-segments":
        from . import manju_segments as _ms
        _script = _ms.adapt_text(project, ep)
        if _continue_mode:
            _parsed = _pd.load_segments(project.root, ep)
            _cov = pd_segments.dialogue_coverage(_script, _parsed)
            _declared = [x.get("declared_index") or x["index"]
                         for x in _parsed.get("segments") or []]
            _segment_plan = pd_segments.plan_segment_dialogues(
                _script, 0,
                start_index=(max(_declared) + 1) if _declared else 1,
                only_lines=_cov["missing"])
            _plan_brief_extra = (
                "【续写规划覆盖全片规划】简报里的全片分段规划段号"
                "仅供参考，本次只按下面续写任务卡 append 缺失段，"
                "已有段禁止重写：\n"
                + pd_segments.segment_plan_brief(_segment_plan))
        else:
            _segment_plan = _ms.segment_plan(project, ep)
    if _cfg and stage_id == "product-implant" and _orig_f.is_file():
        _orig_text = _orig_f.read_text(encoding="utf-8",
                                       errors="replace")
        _target2 = float(pd_duration.effective_target_seconds(
            _cfg, _orig_text)["seconds"])
        _implant_plan = pd_script.implant_scene_plan(
            _cfg, _orig_text, _target2)
    kit = _Toolkit(project, ep, stage, duration_range=duration_range,
                   cancel_event=cancel_event,
                   require_overwrite_first=(
                       stage_id in ("script-source", "product-implant",
                                    "segment-prompts", "manju-adapt",
                                    "manju-segments")
                       and not _continue_mode),
                   continue_mode=_continue_mode,
                   segment_plan=_segment_plan,
                   implant_plan=_implant_plan,
                   enforce_plan=_enforce_plan)
    # 分镜阶段：按实景目录当前照片选参考图语法分支；其余阶段 photos 不参与
    messages = build_messages(
        stage, brief, kit.input_listing(), marketing,
        photos=_scene_photos(project) if stage_id == "storyboard" else None,
        # 剧本/视觉/分镜/提示词都以登记的实景照片为准；无登记条目时为空串不注入
        scene_brief=(scene_registry_brief(project)
                     if stage_id in ("write", "assets", "storyboard",
                                     "image-prompts", "video-prompts") else ""),
        # 画风定版注入视觉设定/分镜/图片·视频提示词（原配置套与 Muse 套同口径）
        style_brief=(styles.style_brief(styles.project_style(project, ep))
                     if stage_id in styles.STYLE_STAGES else ""),
        user_instruction=user_instruction)
    if kit.require_overwrite_first:
        messages.append({"role": "user", "content":
                         "【写入方式硬约束】本次是重新生成：第一批必须用 "
                         "write_file mode=overwrite 覆盖旧文档（旧版已快照备份），"
                         "禁止 append 到旧文档后面；之后每批 append 最多 6 段/1 场，"
                         "段号/场号不得与已写重复。"})
    elif _continue_mode and stage_id in ("script-source",
                                         "product-implant", "manju-adapt"):
        messages.append({"role": "user", "content":
                         "【续写补齐硬约束】只 append 文档里缺失的场次/"
                         "段落，已存在的场号/段落禁止重写/重复追加"
                         "（系统会拒绝 overwrite 与重复场号）；每批最多"
                         "1 场，场标题带起止时间码、每场**场景**/**人物**"
                         "两行、段落标【段落N｜Xs｜景别】、对白逐句保留，"
                         "写到目标时长/原剧本场次全覆盖即停。"})
    elif _continue_mode and stage_id in ("segment-prompts",
                                         "manju-segments"):
        messages.append({"role": "user", "content":
                         "【续写补齐硬约束】只 append 文档里缺失的段号，"
                         "已存在的段号禁止重写/重复追加（系统会拒绝）；"
                         "每批最多 6 段，只补缺失台词/缺失场次（不按总时长凑数、禁止复制已有段），单段 5–28 秒由台词量+情绪语速决定（禁止默认12s锚定，密集拉长稀疏缩短），段头标秒数+起止时间码，每段代码块末尾带负向行，出镜具名人物（含反应镜头）必须挂对应造型设定图、单段参考图≤10 张（视频/音频≤5），台词逐句全覆盖即停。"})
    if _plan_brief_extra:
        messages.append({"role": "user", "content": _plan_brief_extra})
    res = StageResult(stage=stage_id, ok=False, turns=0, target=stage.target)
    _read_msg_index: dict[str, int] = {}   # read_file 路径 -> 历史消息下标
    if stage_id == "script-source" and (project.product_drama() or {}):
        # 付费套真参考：全部关键帧 + 本地转写台词一起附进对话（每轮随
        # 历史重发，token 计入 prompt 用量与文本成本账本）。超限/读图失败
        # 明确抛错中止，不静默降级纯文本。
        _cfg = project.product_drama() or {}
        _parts, _plan = pd_script.reference_frame_content(
            project.root,
            target_seconds=float(_cfg.get("target_seconds") or 0) or None)
        if _parts:
            messages.append({"role": "user", "content": _parts})
            res.log.append(
                f"已附参考视频关键帧 {_plan['count']} 张全发（detail=low）"
                + (f" + 台词 {_plan['transcript_chars']} 字"
                   f"（{_plan['transcript_source']}）"
                   if _plan["has_transcript"] else "，无台词转写（台词推断）")
                + f"，估算输入 token 约 "
                  f"{_plan['est_image_tokens'] + _plan['est_text_tokens']}/轮，"
                  "供 DeepSeek 还原原剧本")
    if client is None:
        from .config import settings as s
        client = LLMClient.from_settings(s, account=project.owner())
    try:
        client.cost_context = (project.root.name, ep, stage_id)
    except Exception:  # noqa: BLE001 mock client 无此属性也不阻塞
        pass
    turns = max_turns or settings.max_turns_per_stage
    if max_turns is None:
        turns = _scaled_turns(project, ep, stage_id, turns)
    budget = float(max_seconds or settings.max_stage_seconds)
    deadline = time.monotonic() + budget
    # ②③直调批生成主路（质量闸门不变，轮次/token 大幅减少）；
    # 不适用（无规划/无源剧本）回落下方工具循环。max_turns 显式
    # 传入的测试/调用方仍走工具循环口径。
    if (((_cfg and stage_id in ("product-implant", "segment-prompts"))
            or stage_id == "manju-segments")
            and max_turns is None and not marketing):
        _direct = _run_direct_batches(
            project, ep, stage_id, brief, client, kit,
            _segment_plan, _implant_plan, _continue_mode,
            _enforce_plan, user_instruction, on_turn,
            cancel_event, deadline, res)
        if _direct is not None:
            return _direct
    fix_rounds = 0
    last_error_sig: str | None = None
    same_error_hits = 0
    # _NO_CHECK_STAGES 里的阶段不暴露 run_check 工具，也不自动跑引擎校验
    has_check_tool = stage_id not in _NO_CHECK_STAGES
    stop_hint = "重新写入后停下，系统会自动校验" if not has_check_tool else "重新写入，并再次 run_check"

    def _cancelled() -> bool:
        return cancel_event is not None and cancel_event.is_set()

    turn = 0
    _malformed_extensions = 0
    _read_seen: dict[str, tuple] = {}  # path -> (文件签名, 上次读轮次)
    _no_progress = 0        # 连续只有重复读/缺参空调用的轮数
    _last_write_turn = -99
    _auto_extensions = 0    # 到顶自动续跑次数（只补缺失，不整篇重写）
    _stall_recoveries = 0   # 无进展自动续跑次数（重下发任务卡）
    _best_progress = None   # (覆盖句数, 段/场数) 进度单调判定
    _fix_budget = max_fix_rounds + 12
    if _segment_plan:
        _fix_budget = max(_fix_budget, min(
            40, _segment_plan["segment_count"] // 6 * 2 + 14))
    if _implant_plan:
        _fix_budget = max(_fix_budget, min(
            40, len(_implant_plan.get("scenes") or []) * 2 + 12))

    def _est_cost_yuan() -> float:
        _p = res.usage.get("prompt", 0)
        _c = min(res.usage.get("cached", 0), _p)
        return ((_p - _c) / 1e6 + _c * 0.02 / 1e6
                + res.usage.get("completion", 0) * 4 / 1e6)

    def _progress_snapshot():
        """当前落盘进度 (覆盖句数, 段/场数, 说明, 下一任务卡)。"""
        try:
            if stage_id == "manju-adapt":
                from . import manju_adapt as _ma
                _doc = project.ep_dir(ep) / _ma.ADAPT_NAME
                _text = _doc.read_text(encoding="utf-8",
                                       errors="replace") \
                    if _doc.is_file() else ""
                _sf = project.ep_dir(ep) / _ma.SLICE_NAME
                _src = _sf.read_text(encoding="utf-8",
                                     errors="replace") \
                    if _sf.is_file() else ""
                _src = _src.split("\n---\n", 1)[-1] \
                    if "\n---\n" in _src else _src
                _cov = _ma.dialogue_coverage(_src, _text)
                _scenes = pd_script.script_scene_numbers(_text)
                return (_cov["covered_lines"], len(_scenes),
                        f"已落盘{len(_scenes)}场、台词覆盖"
                        f"{_cov['covered_lines']}/{_cov['total_lines']}句",
                        "")
            if stage_id == "manju-segments":
                from . import manju_segments as _ms
                _script = _ms.adapt_text(project, ep)
                _parsed = _pd.load_segments(project.root, ep)
                _cov = pd_segments.dialogue_coverage(_script, _parsed)
                _declared = {x.get("declared_index") or x["index"]
                             for x in _parsed.get("segments") or []}
                _next = ""
                if _segment_plan:
                    _todo = [x for x in _segment_plan["segments"]
                             if x["index"] not in _declared][:6]
                    if _todo:
                        _next = pd_segments.segment_plan_brief(
                            {**_segment_plan, "segments": _todo})
                return (_cov["covered_lines"], len(_declared),
                        f"已落盘{len(_declared)}段/"
                        f"{_parsed.get('total_seconds') or 0:g}s，台词覆盖"
                        f"{_cov['covered_lines']}/{_cov['total_lines']}句",
                        _next)
            if stage_id == "segment-prompts" and _cfg:
                _script = pd_segments.load_script_text(project.root, ep)
                _parsed = _pd.load_segments(project.root, ep)
                _comp = pd_segments.segment_completeness(
                    _parsed, float(pd_duration.effective_target_seconds(
                        _cfg, _script)["seconds"]), "seedance-2.5",
                    characters=pd_script.load_character_table(
                        project.root, ep)["characters"],
                    script_text=_script)
                _cov = _comp["dialogue_coverage"]
                _declared = {x.get("declared_index") or x["index"]
                             for x in _parsed.get("segments") or []}
                _next = ""
                if _segment_plan:
                    _todo = [x for x in _segment_plan["segments"]
                             if x["index"] not in _declared][:6]
                    if _todo:
                        _next = pd_segments.segment_plan_brief(
                            {**_segment_plan, "segments": _todo})
                return (_cov["covered_lines"], _comp["actual_count"],
                        f"已落盘{_comp['actual_count']}段/"
                        f"{_comp['total_seconds']:g}s，台词覆盖"
                        f"{_cov['covered_lines']}/{_cov['total_lines']}句"
                        f"，缺失场次{_comp['missing_scenes'] or '无'}",
                        _next)
            if stage_id == "product-implant" and _cfg:
                _f = project.ep_dir(ep) / "剧本.md"
                _text = _f.read_text(encoding="utf-8",
                                     errors="replace") \
                    if _f.is_file() else ""
                _blocks = pd_duration.script_scene_blocks(_text)
                _chars = sum(b["dialogue_chars"] for b in _blocks)
                _have = {b["scene"] for b in _blocks}
                _next = ""
                if _implant_plan:
                    _todo = [x for x in _implant_plan["scenes"]
                             if x["scene"] not in _have][:1]
                    if _todo:
                        _next = pd_script.implant_plan_brief(
                            {**_implant_plan, "scenes": _todo})
                return (_chars, len(_blocks),
                        f"已落盘{len(_blocks)}场、台词{_chars}字",
                        _next)
        except Exception:  # noqa: BLE001 进度反馈失败不阻塞生成
            pass
        return (0, 0, "", "")

    def _incomplete_with_summary(reason: str) -> str:
        _cov_n, _n, _note, _next = _progress_snapshot()
        return (reason + (f"；当前{_note}" if _note else "")
                + f"；本阶段估算已花¥{_est_cost_yuan():.2f}"
                  "（估算口径，平台流水为准）")
    while True:
        if turn >= turns:
            # 到顶未完成但最近仍在落盘推进：自动续跑+15轮只补缺失
            # （最多2次），不静默结束等用户发现缺段；无推进则停
            _comp = _stage_completeness(
                project, ep, stage_id,
                strict_duration=not _continue_mode) \
                if stage_id in ("script-source", "product-implant",
                                "segment-prompts", "manju-adapt",
                                "manju-segments") else []
            if (_comp and _auto_extensions < 2
                    and _last_write_turn >= turn - 12
                    and not _cancelled()):
                _auto_extensions += 1
                turns += 15
                res.log.append(
                    f"已达轮次上限但完整性不足且仍在推进，自动续跑"
                    f"第{_auto_extensions}次（+15轮，上限{turns}轮），"
                    "只补缺失、已落盘保留")
                messages.append({"role": "user", "content":
                                 "完整性校验未通过，不要停下，请续写补齐"
                                 "（保留已有内容，append 分批）：\n"
                                 + "\n".join(_comp)})
            else:
                break
        turn += 1
        if _cancelled():
            res.cancelled = True
            res.log.append("用户取消：停止后续模型调用，结果不回写")
            return res
        res.turns = turn
        # 每轮开头推一条 SSE：轮次 + 总 token 累计（供前端画进度条）
        if on_turn:
            try:
                on_turn(turn, "start", f"第 {turn} 轮 · prompt={res.usage.get('prompt', 0)} · completion={res.usage.get('completion', 0)}", res.usage.copy())
            except Exception:  # noqa: BLE001 —— emit 失败不阻塞引擎
                pass
        if time.monotonic() > deadline:
            res.incomplete_reason = _incomplete_with_summary(
                f"未完成：超过单阶段时限 {int(budget)}s 已早停，"
                "已落盘内容保留，可续写补齐")
            res.log.append(f"超过单阶段时限 {int(budget)}s，早停转「待人工」（已产生费用不再继续）")
            return res
        _pruned = prune_history(messages)
        if _pruned:
            res.log.append(f"上下文剪枝：省略 {_pruned} 条早期工具结果，"
                           f"预估 token 降至约 {estimate_tokens(messages)}")
        _est = estimate_tokens(messages)
        if _est > CONTEXT_HARD_LIMIT:
            raise ValueError(
                f"输入预估约 {_est} token，超过模型上下文上限"
                "（约 104 万），已在调用前拦截、未发送付费请求。"
                "请缩短剧本/输入文档，或分批生成。")
        # 费用熔断：累计估算超阈值（默认¥5）或单次输入超20万token
        # 暂停明示，已落盘保留，用户确认后点续写只补缺失（估算口径，
        # 输入约¥1/百万、输出约¥4/百万闲时价，平台流水为准）
        _fuse_yuan = float(getattr(settings, "stage_cost_fuse_yuan", 5) or 5)
        _est_cost = _est_cost_yuan()
        if _est > 200_000 or _est_cost > _fuse_yuan:
            res.incomplete_reason = (
                f"费用熔断暂停：已调用{turn - 1}轮，累计输入"
                f"{res.usage.get('prompt', 0)} tokens，估算已花"
                f"¥{_est_cost:.2f}（阈值¥{_fuse_yuan:.0f}，估算口径"
                "平台流水为准），本次输入预估"
                f"{_est} tokens。已落盘内容保留，确认继续请点续写补齐，"
                "只补缺失不重写")
            res.log.append(res.incomplete_reason)
            return res
        reply: Reply = client.chat(messages, _NO_CHECK_TOOLS if stage_id in _NO_CHECK_STAGES else TOOLS)
        if _cancelled():
            # 当前模型调用无法强杀（该轮 token 已产生），但其工具调用/写文件一律不执行
            res.cancelled = True
            for _k in ("prompt", "completion", "cached"):
                res.usage[_k] = res.usage.get(_k, 0) + reply.usage.get(_k, 0)
            res.log.append("用户取消：当前模型调用已结束，其结果不回写")
            return res
        if getattr(client, "used_degraded_vision", False) \
                and not any("降级纯文本" in x for x in res.log):
            res.log.append("⚠ 主通道失败已切兜底文本通道：兜底不支持看图，"
                           "关键帧图片未发送，本次为纯文本降级生成")
        print(f"[{stage_id}] 第 {turn} 轮：工具调用 {len(reply.tool_calls)} 个"
              f"{'（已切换到兜底模型）' if getattr(client, 'used_fallback', False) else ''} "
              f"tokens={reply.usage.get('prompt', 0)}/{reply.usage.get('completion', 0)}", flush=True)
        for _k in ("prompt", "completion", "cached"):
            res.usage[_k] = res.usage.get(_k, 0) + reply.usage.get(_k, 0)
        # 本轮 assistant 消息进历史：正文 + 工具调用（写文件参数替换成指针，控制上下文膨胀）
        msgs: list[dict] = [{"role": "assistant", "content": reply.text or None}]
        if reply.tool_calls:
            msgs[0]["tool_calls"] = [{"id": tc.id, "type": "function",
                                     "function": {"name": tc.name, "arguments": json.dumps(_history_args(tc), ensure_ascii=False)}}
                                    for tc in reply.tool_calls]
        messages.extend(msgs)
        _turn_progress = False
        for tc in reply.tool_calls:
            try:
                if tc.name == "read_file":
                    if not tc.arguments.get("path"):
                        out = ("[参数错误] read_file 缺 path 参数，本次未执行、"
                               "不计轮次。请带 path 重新调用")
                        if _malformed_extensions < 10:
                            _malformed_extensions += 1
                            turns += 1
                    else:
                        _rp2 = str(tc.arguments["path"])
                        try:
                            _f2 = kit._resolve_read(_rp2)
                            _sig2 = (_f2.stat().st_size,
                                     int(_f2.stat().st_mtime)) \
                                if _f2.is_file() else None
                        except Exception:  # noqa: BLE001 白名单外走原路径报错
                            _sig2 = "?"
                        _prev = _read_seen.get(_rp2)
                        if (_prev and _prev[0] == _sig2
                                and turn - _prev[1] < 8):
                            # 重复读同一未变文件：不回全文烧 token，
                            # 明示直接写下一批（山珍海味②③30轮只读不写）
                            out = (f"[已读过] {_rp2} 内容未变，不要再读；"
                                   "请直接用 write_file 写下一批"
                                   "（每批最多1场/6段，append 续写），"
                                   "缺失清单以完整性校验为准")
                        else:
                            out = kit.read_file(_rp2)
                            _read_seen[_rp2] = (_sig2, turn)
                            _turn_progress = True
                elif tc.name == "write_file":
                    if not tc.arguments.get("path") or not isinstance(
                            tc.arguments.get("content"), str) \
                            or not tc.arguments.get("content", "").strip():
                        out = ("[参数错误] write_file 缺 content（或 path）参数，"
                               "本次未写入、不计轮次。content 必须是本批"
                               "真实正文全文，不要模仿历史里的省略格式、"
                               "不要只发空调用；请带完整 content 重新调用"
                               "（每批最多6段/1场）")
                        if _malformed_extensions < 10:
                            _malformed_extensions += 1
                            turns += 1
                    else:
                        out = kit.write_file(tc.arguments["path"], tc.arguments["content"], tc.arguments.get("mode", "overwrite"))
                        if out.startswith("[已写入"):
                            _turn_progress = True
                            _last_write_turn = turn
                            # 批后进度反馈+下一任务卡：模型每批都
                            # 知道已覆盖多少、下一批写什么，不靠
                            # 自己记账（跳场/重复/空调用源头）
                            if (stage_id in ("segment-prompts",
                                             "product-implant") and _cfg) \
                                    or stage_id == "manju-segments":
                                _pn, _cnt, _note, _next = \
                                    _progress_snapshot()
                                if _note:
                                    out += f"；系统进度：{_note}"
                                if _next:
                                    out += ("\n下一批任务卡（照卡写，"
                                            "write_file 必须带真实"
                                            "content 正文全文）：\n"
                                            + _next)
                elif tc.name == "run_check":
                    c = kit.check()
                    out = (f"exit={'0' if c.ok else '1'}\n" + (c.output or "(无输出)"))
                    res.check_output = c.output
                else:
                    out = f"[未知工具] {tc.name}"
            except PermissionError as e:
                out = f"[拒绝] {e}"
            except Exception as e:  # noqa: BLE001 —— 工具错误要回喂给模型，不能让流程崩
                out = f"[工具出错] {type(e).__name__}: {e}"
            res.log.append(f"T{turn} {tc.name}({list(tc.arguments)[:2]}) -> {out[:120]!r}")
            if tc.name == "read_file":
                _rp = str(tc.arguments.get("path") or "")
                _old_i = _read_msg_index.get(_rp)
                if _old_i is not None and _old_i < len(messages) \
                        and messages[_old_i].get("role") == "tool":
                    messages[_old_i] = {
                        **messages[_old_i],
                        "content": "[同文件已重新读取，旧结果省略]"}
                _read_msg_index[_rp] = len(messages)
            messages.append({"role": "tool", "tool_call_id": tc.id, "content": out})
        if reply.tool_calls:
            _no_progress = 0 if _turn_progress else _no_progress + 1
            if _no_progress >= 6:
                # 无进展先自动续跑：重下发完整性缺失+下一任务卡
                # （模型空调用多因丢任务上下文，系统重给任务而非
                # 直接停半成品等手动续写）；连续恢复2次仍无进展
                # 才停并明示缺失+已花费用。费用熔断在轮首拦截。
                _comp = _stage_completeness(
                    project, ep, stage_id,
                    strict_duration=not _continue_mode) \
                    if (stage_id in ("script-source",
                                     "product-implant",
                                     "segment-prompts") and _cfg) \
                    or stage_id in ("manju-adapt",
                                    "manju-segments") else []
                if _comp and _stall_recoveries < 2 \
                        and not _cancelled():
                    _stall_recoveries += 1
                    _no_progress = 0
                    turns += 10
                    _pn, _cnt, _note, _next = _progress_snapshot()
                    res.log.append(
                        f"模型连续6轮无进展，自动续跑第"
                        f"{_stall_recoveries}次：重下发缺失清单+"
                        "下一任务卡，只补缺失")
                    messages.append({"role": "user", "content":
                        "你连续多轮没有写入新内容（空调用/重复读/"
                        "重复追加都会被拒绝）。不要停下，不要重读"
                        "已读文件，不要重复已写段/场。当前进度："
                        + (_note or "见缺失清单")
                        + "\n完整性缺失：\n" + "\n".join(_comp[:12])
                        + ("\n下一批任务卡：\n" + _next if _next else "")
                        + "\n现在用 write_file 带真实 content 正文"
                          "全文写下一批（每批最多6段/1场）。"})
                    continue
                res.incomplete_reason = _incomplete_with_summary(
                    f"未完成：模型连续{_no_progress}轮重复读同一文件/"
                    "缺参空调用，自动续跑重下发任务仍无进展已早停"
                    "（防烧 token），已落盘内容保留；请点续写补齐"
                    "只补缺失，或换文本模型重试")
                res.check_output = "\n".join(_comp)
                res.log.append(res.incomplete_reason)
                return res
            continue

        # 模型停止调用工具：判断是否达标
        if not kit.wrote:
            messages.append({"role": "user", "content":
                             "目标文档还没有写入。请现在用 write_file 写出完整文档" +
                             ("，然后 run_check。" if has_check_tool else "。写完停下即可，系统会自动校验。")})
            continue
        # _NO_CHECK_STAGES 里的阶段（novel-analyze/develop/image-prompts/video-prompts/storyboard）
        # 不自动跑 run_check — 只要目标文档写了就视为成功
        from .checker import instruction_errors as _instr_errs
        _ie = _instr_errs(stage_id, project.ep_dir(ep), user_instruction)
        if _ie:
            res.check_output = "\n".join(_ie)
            if fix_rounds < max_fix_rounds:
                fix_rounds += 1
                messages.append({"role": "user", "content":
                                 "用户指令未落实，请只修正以下问题后重新写入：\n" + res.check_output})
                continue
            res.final_text = reply.text
            res.log.append("用户指令未落实，转「待人工」")
            return res
        if not has_check_tool:
            comp_errs = _stage_completeness(project, ep, stage_id, strict_duration=not _continue_mode)
            if comp_errs:
                res.check_output = "\n".join(comp_errs)
                # 无进展按真实进度判定（覆盖句数/段场数单调），
                # 不按错误文本签名：错误清单前2000字不变但台词
                # 覆盖在涨时旧口径误判无进展早停半成品
                _prog = _progress_snapshot()[:2]
                if _best_progress is None or _prog > _best_progress:
                    _best_progress = _prog
                    same_error_hits = 0
                else:
                    same_error_hits += 1
                if same_error_hits >= 3:
                    res.final_text = reply.text
                    res.incomplete_reason = _incomplete_with_summary(
                        "未完成：完整性缺口连续三轮无真实进展"
                        "（覆盖/段场数未涨）已早停，已落盘内容保留，"
                        "可续写补齐或手动处理")
                    res.log.append("完整性缺口连续三轮无真实进展，"
                                   "早停转「待人工」")
                    return res
                if fix_rounds < _fix_budget:
                    fix_rounds += 1
                    _mount_fix = ("漏挂" in res.check_output
                                  or "超上限" in res.check_output
                                  or "③可识别格式" in res.check_output
                                  or "段时长" in res.check_output
                                  or "段号不连续" in res.check_output
                                  or "段号重复" in res.check_output
                                  or "上传素材文件名重复"
                                  in res.check_output)
                    _dur_fix = ("时长预算" in res.check_output
                                or "页眉时长" in res.check_output
                                or "关键剧情点" in res.check_output)
                    messages.append({"role": "user", "content":
                                     ("校验未通过：②时长/页眉/剧情点问题只改"
                                      "超支场——write_file mode=replace_scene "
                                      "逐场替换超支场（达标场原样保留），"
                                      "禁止 overwrite 整篇、禁止 append "
                                      "重复场次、禁止只改页眉数字宣称达标。错误如下：\n"
                                      if _dur_fix else
                                      "校验未通过：已有段的问题不要 overwrite "
                                      "整篇（续写模式系统会拒绝），本轮只 append "
                                      "缺失段号；漏挂可用页面一键补挂、超限/"
                                      "乱序/重复文件名段回③点「拆分超限段/"
                                      "重排段号」确定性修复（系统已自动修复"
                                      "可拆段，仍报错的是单镜超限等需重写段）。"
                                      "错误如下：\n"
                                      if _mount_fix and _continue_mode else
                                      "校验未通过：按下面错误修正"
                                      "（漏挂/超限改上传素材清单与引用；"
                                      "③可识别格式补场标题/场景人物行/人物表/时间码），"
                                      "整份文档分批 overwrite 重写、"
                                      "其余内容原样保留：\n"
                                      if _mount_fix else
                                      "完整性校验未通过，不要停下，请续写补齐"
                                      "（保留已有内容，append 分批）：\n")
                                     + res.check_output})
                    continue
                res.final_text = reply.text
                res.incomplete_reason = _incomplete_with_summary(
                    "未完成：完整性不足且自动续写轮次用尽，"
                    "已落盘内容保留，请点续写补齐继续")
                res.log.append("完整性不足且续写轮次用尽，转「待人工」，不标完成")
                return res
            res.ok = True
            res.final_text = reply.text
            return res
        c = kit.check()
        res.check_output = c.output
        if c.ok:
            res.ok = True
            res.final_text = reply.text
            return res
        if fix_rounds < max_fix_rounds:
            # 同样的 ERROR 反复出现 = 没有进展，早停，别继续烧 token
            sig = (c.output or "").strip()[:2000]
            if sig == last_error_sig:
                same_error_hits += 1
            else:
                last_error_sig, same_error_hits = sig, 1
            if same_error_hits >= 2:
                res.log.append("同样的校验错误连续出现，判定无进展，早停转「待人工」")
                res.final_text = reply.text
                return res
            fix_rounds += 1
            messages.append({"role": "user", "content": f"校验未通过，请只修正以下问题后{stop_hint}：\n{c.output}"})
            continue
        res.final_text = reply.text
        res.log.append(f"转「待人工」：校验连续 {max_fix_rounds} 轮未通过")
        return res

    # 轮数刚好用尽但最后一次已通过：按通过收尾，不要误判「待人工」
    if not has_check_tool:
        comp_errs = _stage_completeness(project, ep, stage_id, strict_duration=not _continue_mode)
        if kit.wrote and not comp_errs:
            res.ok = True
        elif comp_errs:
            res.check_output = "\n".join(comp_errs)
            res.incomplete_reason = _incomplete_with_summary(
                f"未完成：已达轮次上限 {turns} 轮且完整性不足，"
                "已落盘内容保留，请点续写补齐继续（只补缺失段）")
            res.log.append("达到最大轮数且完整性不足，不标完成")
        return res
    c = kit.check()
    res.check_output = c.output
    if kit.wrote and c.ok:
        res.ok = True
        return res

    res.incomplete_reason = f"未完成：已达轮次上限 {turns} 轮，已落盘内容保留，可续写补齐"
    res.log.append("达到最大轮数，转「待人工」")
    return res
