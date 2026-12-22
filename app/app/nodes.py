"""2.0 节点层：节点聚合 / 文本·分镜节点保存 / 三层参考图资产 / 双套生成入口。

数据源不变（md + 项目目录即数据库），节点只是可视化操作层。
三层资产（方案调整二）：人物（身份）→ 造型（同人不同服装/状态）→ 道具（可绑造型）。
B 套只建 .muse-tasks/ 任务清单并落 media_jobs，不调任何生成 API（队列闭环在第二期）。
"""
from __future__ import annotations

import hashlib
import json
import re
import shutil
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import key_pool, media
from .config import settings
from . import styles
from .project import Project, parse_scene_registry, scene_registry_brief
from .skills import MANJU_CHECKLIST, MANJU_STAGE_RULES, NODE_TEMPLATE_FRAGMENTS, STAGES

TEXT_DOCS = ("原剧本.md", "剧本.md", "视觉设定.md", "分镜.md", "图片提示词.md", "视频提示词.md", "剪辑单.md")
# 项目根阶段产物也进项目文本：显示名 -> (相对路径, 产出阶段)
ROOT_TEXT_DOCS = {
    "原著分析.md": ("项目开发/source-analysis/triage.md", "novel-analyze"),
    "分集大纲.md": ("项目开发/creative-brief.md", "develop"),
    "商品分析.md": ("项目开发/product-brief.md", "product-analyze"),
}
# 文本文档 -> 产出阶段（空状态说明/建任务按钮用）
TEXT_DOC_STAGE = {"剧本.md": "write", "视觉设定.md": "assets", "分镜.md": "storyboard",
                  "图片提示词.md": "image-prompts", "视频提示词.md": "video-prompts",
                  "剪辑单.md": ""}
# ---- 工作室流程档案：节点工作台与各工作室步骤对齐（文档集/步号/阶段/左侧分类同源）----
# step 与工作室步骤条一致：民宿 M_STEPS / 漫剧 J_STEPS / 商品旧 P_STEPS / drama10 PD_STEPS。
# docs: (显示名, 相对路径模板, 产出阶段, 步号, 步骤名)；路径含 {ep} 为剧集内文档。
FLOW_PROFILES = {
    "minsu": {
        "studio": "minsu", "studio_label": "民宿工作室", "flow_label": "实拍宣传片流程",
        "docs": (
            ("剧本.md", "剧集/{ep}/剧本.md", "write", 3, "剧本"),
            ("视觉设定.md", "剧集/{ep}/视觉设定.md", "assets", 4, "视觉设定"),
            ("分镜.md", "剧集/{ep}/分镜.md", "storyboard", 5, "分镜"),
            ("图片提示词.md", "剧集/{ep}/图片提示词.md", "image-prompts", 6, "提示词"),
            ("视频提示词.md", "剧集/{ep}/视频提示词.md", "video-prompts", 6, "提示词"),
            ("剪辑单.md", "剧集/{ep}/剪辑单.md", "", 7, "生产剪辑"),
        ),
        "views": (("texts", "项目文本"), ("characters", "人物保存区"), ("assets", "图片创作"),
                  ("shots", "分镜创作"), ("video", "视频创作"), ("materials", "素材库"),
                  ("audio", "音频"), ("drafts", "草稿箱"), ("queue", "🤖 Muse 队列")),
    },
    "manju": {
        "studio": "manju", "studio_label": "漫剧工作室", "flow_label": "小说改漫剧流程",
        "docs": (
            ("原著分析.md", "项目开发/source-analysis/triage.md", "novel-analyze", 2, "分析分集"),
            ("分集大纲.md", "项目开发/creative-brief.md", "develop", 2, "分析分集"),
            ("剧本.md", "剧集/{ep}/剧本.md", "write", 3, "剧本"),
            ("视觉设定.md", "剧集/{ep}/视觉设定.md", "assets", 4, "视觉设定"),
            ("分镜.md", "剧集/{ep}/分镜.md", "storyboard", 5, "分镜"),
            ("图片提示词.md", "剧集/{ep}/图片提示词.md", "image-prompts", 6, "提示词"),
            ("视频提示词.md", "剧集/{ep}/视频提示词.md", "video-prompts", 6, "提示词"),
            ("剪辑单.md", "剧集/{ep}/剪辑单.md", "", 7, "生产剪辑"),
        ),
        "views": (("texts", "项目文本"), ("characters", "人物保存区"), ("assets", "图片创作"),
                  ("shots", "分镜创作"), ("video", "视频创作"), ("materials", "素材库"),
                  ("audio", "音频"), ("drafts", "草稿箱"), ("queue", "🤖 Muse 队列")),
    },
    "product": {
        "studio": "product", "studio_label": "商品短剧工作室", "flow_label": "带货短片旧流程",
        "docs": (
            ("商品分析.md", "项目开发/product-brief.md", "product-analyze", 1, "商品图+卖点"),
            ("分集大纲.md", "项目开发/creative-brief.md", "develop", 2, "分析分集"),
            ("剧本.md", "剧集/{ep}/剧本.md", "write", 3, "剧本"),
            ("视觉设定.md", "剧集/{ep}/视觉设定.md", "assets", 4, "视觉设定"),
            ("分镜.md", "剧集/{ep}/分镜.md", "storyboard", 5, "分镜"),
            ("图片提示词.md", "剧集/{ep}/图片提示词.md", "image-prompts", 6, "提示词"),
            ("视频提示词.md", "剧集/{ep}/视频提示词.md", "video-prompts", 6, "提示词"),
            ("剪辑单.md", "剧集/{ep}/剪辑单.md", "", 7, "生产剪辑"),
        ),
        "views": (("texts", "项目文本"), ("characters", "人物保存区"), ("assets", "图片创作"),
                  ("shots", "分镜创作"), ("video", "视频创作"), ("materials", "素材库"),
                  ("audio", "音频"), ("drafts", "草稿箱"), ("queue", "🤖 Muse 队列")),
    },
    # 漫剧新流程（manju10）五步文档：①原著/②逐集改编+共享人物表/
    # ③逐集段提示词；④⑤后续步接入再补（不放空文档占位）
    "manju10": {
        "studio": "manju", "studio_label": "漫剧工作室",
        "flow_label": "漫剧五步",
        "docs": (
            ("原著.md", "输入/原著.md", "", 1, "原著来源"),
            ("改编剧本.md", "剧集/{ep}/改编剧本.md", "manju-adapt", 2,
             "改编剧本"),
            ("人物表.md", "人物表.md", "", 2, "改编剧本"),
            ("视频提示词.md", "剧集/{ep}/视频提示词.md", "manju-segments",
             3, "段提示词"),
        ),
        "views": (("texts", "项目文本 ①②③"), ("characters", "人物保存区"),
                  ("materials", "素材库"), ("audio", "音频"),
                  ("drafts", "草稿箱"), ("queue", "🤖 Muse 队列")),
    },
    "product_drama": {
        "studio": "product", "studio_label": "商品短剧工作室", "flow_label": "10分钟植入五步",
        "docs": (
            ("原剧本.md", "剧集/{ep}/原剧本.md", "script-source", 1, "剧本来源"),
            ("剧本.md", "剧集/{ep}/剧本.md", "product-implant", 2, "商品植入"),
            ("视频提示词.md", "剧集/{ep}/视频提示词.md", "segment-prompts", 3, "段提示词"),
        ),
        "views": (("texts", "项目文本 ①②③"), ("characters", "人物保存区"),
                  ("assets", "④ 设定图"), ("shots", "③⑤ 段卡片"),
                  ("materials", "素材库"), ("audio", "音频"), ("drafts", "草稿箱"),
                  ("queue", "🤖 Muse 队列")),
    },
}
# 已知文档全集（流程外但真实存在时进「其他文档」，不冒充流程步骤）
_KNOWN_DOCS = (
    ("原剧本.md", "剧集/{ep}/原剧本.md", "script-source"),
    ("剧本.md", "剧集/{ep}/剧本.md", "write"),
    ("视觉设定.md", "剧集/{ep}/视觉设定.md", "assets"),
    ("分镜.md", "剧集/{ep}/分镜.md", "storyboard"),
    ("图片提示词.md", "剧集/{ep}/图片提示词.md", "image-prompts"),
    ("视频提示词.md", "剧集/{ep}/视频提示词.md", "video-prompts"),
    ("剪辑单.md", "剧集/{ep}/剪辑单.md", ""),
    ("原著分析.md", "项目开发/source-analysis/triage.md", "novel-analyze"),
    ("分集大纲.md", "项目开发/creative-brief.md", "develop"),
    ("商品分析.md", "项目开发/product-brief.md", "product-analyze"),
)
_CIRCLED = "①②③④⑤⑥⑦⑧⑨"


def flow_key(p: Project) -> str:
    """项目所属工作室流程键：与 _stage_chain 同一判定口径。"""
    try:
        if (p.manju_drama() or {}).get("flow") == "manju10":
            return "manju10"
    except Exception:  # noqa: BLE001 配置异常走 form 判定
        pass
    form = ""
    try:
        form = p.form()
    except Exception:  # noqa: BLE001 配置异常按民宿兜底
        pass
    if any(k in form for k in ("商品", "电商", "product", "ad_short")):
        try:
            if (p.product_drama() or {}).get("flow") == "drama10":
                return "product_drama"
        except Exception:  # noqa: BLE001
            pass
        return "product"
    if any(k in form for k in ("漫", "comic", "guoman", "anime", "chibi", "ink")):
        return "manju"
    return "minsu"


def flow_profile(p: Project) -> dict:
    key = flow_key(p)
    prof = FLOW_PROFILES[key]
    return {"key": key, "studio": prof["studio"], "studio_label": prof["studio_label"],
            "flow_label": prof["flow_label"],
            "views": [{"id": v, "label": label} for v, label in prof["views"]]}


SHOT_FIELDS = ("标题", "时长", "运镜", "起点", "动作", "终点", "台词", "输入参考图", "备注")
ASSET_CATEGORIES = ("character", "scene", "prop", "product")
_REF_PREFIX = {"character": "REF-CHAR", "scene": "REF-SCENE", "prop": "REF-PROP", "product": "REF-PROD"}
_IMG_EXT = {".jpg", ".jpeg", ".png", ".webp"}
# 人物设定图槽位（人物保存区）：主设定图统一「三视图+4表情」一张图；
# expression 槽保留兼容旧登记/上传补充，锚点出图默认合并进主设定图不再单独出图。
CHARACTER_SLOTS = {"turnaround": "三视图+4表情", "expression": "表情（补充）", "closeup": "特写",
                   "identity": "身份图", "look": "造型图"}
CHARACTER_SHEET_PROMPT = (
    "人物设定图统一模式：横版宽幅 3:2（不跟视频画幅），一张图上排正面/侧面/背面三视图"
    "（全身、同一姿态基准），下排 4个表情特写（喜/怒/哀/惊，或按角色性格等价替换并注明）；"
    "同一人物、同一服装、同一发型、同一画风，识别标记（痣/眼镜/配饰等）每格一致；"
    "干净纯色背景、格与格清晰分隔、无文字无标签无水印；"
    "与上文布局描述冲突时以本模式为准。")
CHARACTER_SHEET_PROMPT_PHOTOREAL = (
    "真人演员定妆照：竖幅 3:4，一位真实中国演员的单人正面半身肖像，"
    "photorealistic portrait of a real Chinese performer, single person "
    "only, head-and-shoulders, looking at camera；照片级皮肤质感、真实"
    "发型与服装，识别标记（痣/眼镜/配饰等）清晰；画面中只有一个人、"
    "一个头像，不要多角度并排、不要拼图版式；影棚干净纯色背景、"
    "无文字无标签无水印；照片级写实，严禁动漫/二次元/卡通/插画/"
    "3D渲染风格。")


def _character_sheet_prompt(p, ep: str = "EP001") -> str:
    """人物定妆模板按画风选措辞：真人画风不用「三视图设定图」动漫惯用词。"""
    style = styles.project_style(p, ep)
    if style and style.get("style_id") in ("photoreal", "photoreal_drama"):
        return CHARACTER_SHEET_PROMPT_PHOTOREAL
    return CHARACTER_SHEET_PROMPT


CHARACTER_FIELDS = ("不变特征", "识别标记", "正向提示词块", "负向提示词块", "固定音色（A套）", "固定音色（B套）")


class NodeError(ValueError):
    pass


class ConflictError(NodeError):
    """expected_mtime 不匹配：文档已被他人修改。"""


def _safe_name(name: str) -> str:
    name = re.sub(r'[\\/:*?"<>|]', "_", (name or "").strip())
    if not name or name in (".", ".."):
        raise NodeError("名称不能为空")
    return name


# ---- 双套选择：节点 > 剧集 > 项目 > 全局默认 ----

def project_suite(p: Project) -> str:
    cfg = json.loads(p.config_path.read_text(encoding="utf-8"))
    return cfg.get("generation_suite") or settings.default_suite or "api"


def project_provider(p: Project) -> str:
    """项目级视频 provider（旧工作室顶部选择器写入）；空 = 跟随全局 .env。"""
    cfg = json.loads(p.config_path.read_text(encoding="utf-8"))
    v = cfg.get("video_provider") or ""
    return v if v in ("wan3", "minimax-h3") else ""


def set_project_suite(p: Project, suite: str, provider: str | None = None) -> str:
    if suite not in ("api", "muse"):
        raise NodeError("suite 只能是 api / muse")
    if provider is not None and provider not in ("wan3", "minimax-h3"):
        raise NodeError("provider 只能是 wan3 / minimax-h3")
    cfg = json.loads(p.config_path.read_text(encoding="utf-8"))
    cfg["generation_suite"] = suite
    if provider is not None:
        cfg["video_provider"] = provider
    p.config_path.write_text(json.dumps(cfg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return suite


def effective_suite(p: Project, ep: str, node_suite: str | None = None) -> str:
    if node_suite in ("api", "muse"):
        return node_suite
    ep_meta = p.ep_dir(ep) / "episode.json"
    if ep_meta.exists():
        s = json.loads(ep_meta.read_text(encoding="utf-8")).get("generation_suite")
        if s in ("api", "muse"):
            return s
    return project_suite(p)


def project_aspect(p: Project) -> str:
    """项目画幅（short-drama.json format.aspect_ratio），缺省 9:16。"""
    try:
        cfg = json.loads(p.config_path.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return "9:16"
    return (cfg.get("format") or {}).get("aspect_ratio") or "9:16"


# ---- 节点聚合 ----

def _field(body: str, key: str) -> str:
    m = re.search(rf"^-\s*\**{re.escape(key)}\**\s*[：:]\s*(.*)$", body, re.M)
    return m.group(1).strip() if m else ""


def _doc_entry(p: Project, ep: str, name: str, rel_tmpl: str, stage: str,
               step: int, step_label: str, tasks: list) -> dict:
    rel = rel_tmpl.format(ep=ep)
    f = p.root / rel
    if not f.exists() and stage == "develop" and (p.root / "分集地图.md").exists():
        f = p.root / "分集地图.md"
        rel = "分集地图.md"
    exists = f.exists() and f.stat().st_size > 0
    # 状态与工作室同源：Muse 任务状态优先（待确认/生成中），否则按文件存在性
    status, status_label = ("done", "已生成") if exists else ("missing", "未生成")
    for t in tasks:
        if t.get("kind") == "text" and (t.get("params") or {}).get("stage") == stage and stage:
            st = t.get("status") or ""
            if st in ("written_back", "awaiting_confirm"):
                status, status_label = "awaiting_confirm", "待确认"
            elif st in ("pending", "claimed", "generating"):
                status, status_label = "generating", "生成中"
            elif st == "done" and exists:
                status, status_label = "done", "已确认"
            break
    return {"type": "text", "id": name, "name": name, "path": rel, "stage": stage,
            "stage_label": STAGE_LABELS.get(stage, stage) if stage else "",
            "step": step, "step_label": step_label,
            "step_mark": _CIRCLED[step - 1] if 1 <= step <= len(_CIRCLED) else str(step),
            "status": status, "status_label": status_label,
            "exists": exists,
            "mtime": int(f.stat().st_mtime) if f.exists() else 0,
            "content": f.read_text(encoding="utf-8") if f.exists() else ""}


def aggregate(p: Project, ep: str = "EP001") -> dict:
    ep_dir = p.ep_dir(ep)
    tasks = sync_muse_tasks(p, ep)
    prof = FLOW_PROFILES[flow_key(p)]
    texts = [_doc_entry(p, ep, name, rel, stage, step, step_label, tasks)
             for name, rel, stage, step, step_label in prof["docs"]]
    in_flow = {t["name"] for t in texts}
    other_texts = []
    for name, rel, stage in _KNOWN_DOCS:
        if name in in_flow:
            continue
        entry = _doc_entry(p, ep, name, rel, stage, 0, "其他文档", tasks)
        if entry["exists"]:
            other_texts.append(entry)
    shots = []
    board = ep_dir / "分镜.md"
    if board.exists():
        try:
            plans = media.parse_shots(ep_dir)
        except media.MediaError:
            plans = []
        raw = board.read_text(encoding="utf-8")
        blocks = {m.group(1): m.group(0) for m in re.finditer(r"^## (SHOT-[\w-]+).*?(?=^## |\Z)", raw, re.M | re.S)}
        for pl in plans:
            block = blocks.get(pl.shot, "")
            shots.append({"type": "shot", "id": pl.shot, "title": pl.title, "duration": pl.duration,
                          "move": pl.move, "start": pl.start, "action": pl.action, "end": pl.end,
                          "dialogue": _field(block, "台词"), "reference": _field(block, "输入参考图"),
                          "ref_path": pl.ref_path, "first_frame_prompt": pl.first_frame_prompt})
    eps = sorted(d.name for d in (p.root / "剧集").iterdir() if d.is_dir()) if (p.root / "剧集").exists() else [ep]
    return {"pid": p.root.name, "episode": ep, "episodes": eps,
            "suite": effective_suite(p, ep), "project_suite": project_suite(p), "video_provider": project_provider(p),
            "flow": flow_profile(p), "texts": texts, "other_texts": other_texts, "shots": shots, "assets": list_assets(p),
            "muse_tasks": tasks,
            "materials": list_materials(p), "audio": list_audio(p),
            "trash": list_trash(p),
            "characters": list_characters(p),
            "style": styles.style_payload(p, ep),
            "manju_checklist": MANJU_CHECKLIST,
            "capabilities": media.capabilities(
                key_pool.account_for_pid(p.root.name)),
            "fragments": NODE_TEMPLATE_FRAGMENTS}


# ---- 文本 / 分镜节点保存（白名单 + expected_mtime 乐观锁）----

def _check_mtime(f: Path, expected: int | None) -> None:
    if f.exists() and expected is not None and int(f.stat().st_mtime) != expected:
        raise ConflictError(f"文档已被修改（你看到 {expected}，磁盘 {int(f.stat().st_mtime)}），请刷新后合并")


def save_text(p: Project, ep: str, name: str, content: str, expected_mtime: int | None = None) -> dict:
    if name in ROOT_TEXT_DOCS:
        f = p.root / ROOT_TEXT_DOCS[name][0]
    elif name in TEXT_DOCS:
        f = p.ep_dir(ep) / name
    else:
        raise NodeError(f"未知文本节点: {name}")
    from . import pd_duration, pd_segments  # 拆分7a直引（原经product_drama转发）
    content, placeholder_removed = pd_segments.strip_placeholder_lines(content or "")
    if not content.strip():
        raise NodeError(f"内容为空，已拦截：不要存空文档覆盖 {name}，粘贴正文后再保存")
    _check_mtime(f, expected_mtime)
    from . import doc_guard, pd_common
    try:
        doc_guard.check_episode(ep)
        doc_guard.check_save(
            p, name,
            f.read_text(encoding="utf-8", errors="replace") if f.exists() else "",
            content)
    except doc_guard.DocGuardError as e:
        raise NodeError(str(e))
    f.parent.mkdir(parents=True, exist_ok=True)
    _backup = pd_common._backup_doc_version(p, f) if f.exists() else ""
    f.write_text(content, encoding="utf-8")
    out = {"ok": True, "name": name, "mtime": int(f.stat().st_mtime),
           "backup": _backup,
           "placeholder_removed": placeholder_removed}
    if name == "视频提示词.md":
        # ③保存即明示段头/分镜时长不一致（段号+段头秒数+分镜
        # 最大秒数），前端提示后横幅有一键同步入口，⑤生成硬拦
        out["duration_mismatches"] = pd_duration.duration_mismatch_report(
            pd_segments.parse_segment_prompts(content))
    return out


def save_shot(p: Project, ep: str, shot: str, fields: dict, expected_mtime: int | None = None) -> dict:
    f = p.ep_dir(ep) / "分镜.md"
    if not f.exists():
        raise NodeError("分镜.md 不存在")
    _check_mtime(f, expected_mtime)
    bad = set(fields) - set(SHOT_FIELDS)
    if bad:
        raise NodeError(f"分镜节点不可改字段: {sorted(bad)}")
    text = f.read_text(encoding="utf-8")
    m = re.search(rf"^## {re.escape(shot)}\b.*?(?=^## |\Z)", text, re.M | re.S)
    if not m:
        raise NodeError(f"分镜不存在: {shot}")
    block = m.group(0)
    for key, value in fields.items():
        value = str(value).replace("\n", " ")
        if key == "标题":
            block = re.sub(rf"^(## {re.escape(shot)}\s*[·・:：]?\s*).*$", rf"\g<1>{value}", block, count=1, flags=re.M)
            continue
        pat = re.compile(rf"^(-\s*\**{re.escape(key)}\**\s*[：:]).*$", re.M)
        if pat.search(block):
            block = pat.sub(rf"\g<1>{value}", block, count=1)
        else:
            block = block.rstrip("\n") + f"\n- {key}：{value}\n"
    f.write_text(text[:m.start()] + block + text[m.end():], encoding="utf-8")
    return {"ok": True, "shot": shot, "mtime": int(f.stat().st_mtime)}


# ---- 三层参考图资产：设定集/assets.json 登记 ----

def _registry_path(p: Project) -> Path:
    return p.root / "设定集" / "assets.json"


def list_assets(p: Project) -> list[dict]:
    f = _registry_path(p)
    if not f.exists():
        return []
    return json.loads(f.read_text(encoding="utf-8")).get("assets", [])


def _save_registry(p: Project, assets: list[dict]) -> None:
    f = _registry_path(p)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"assets": assets}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def asset_dir(p: Project, category: str, name: str, character: str = "", look: str = "") -> Path:
    name, character, look = _safe_name(name), _safe_name(character) if character else "", _safe_name(look) if look else ""
    base = p.root / "设定集"
    if category == "character":
        d = base / "人物" / name / "造型" / look if look else base / "人物" / name / "身份"
    elif category == "prop" and character:
        d = base / "人物" / character / "道具" / name
    elif category == "prop":
        d = base / "道具" / name
    elif category == "scene":
        d = base / "场景" / name
    else:
        d = base / "商品" / name
    return d


def _skeleton(p: Project, category: str, name: str, character: str, look: str) -> None:
    """三层资产 md 骨架（人物圣经/造型/道具），只建不覆盖。"""
    base = p.root / "设定集"
    targets = []
    if category == "character":
        targets.append((base / "人物" / name / "人物.md",
                        f"# {name} · 人物圣经\n\n- 不变特征（脸型/标志痣/发型发色/体型/年龄段/肤色）：\n- 识别标记：\n- 正向提示词块：\n- 负向提示词块：\n- 固定音色（A套）：\n- 固定音色（B套）：\n"))
        if look:
            targets.append((base / "人物" / name / "造型" / look / "造型.md",
                            f"# {name} · {look}\n\n- 适用集/场：\n- 服装分层（领口/袖口/腰带/鞋/配饰/材质/颜色+色值）：\n- 发型：\n- 状态备注：\n- 锁定版本：\n"))
    elif category == "prop":
        d = asset_dir(p, category, name, character)
        targets.append((d / "道具.md", f"# {name} · 道具\n\n- 绑定人物/造型：{character}\n- 尺寸参照：\n- 持握方式：\n- 锁定版本：\n"))
    elif category == "scene":
        targets.append((base / "场景" / name / "场景.md", f"# {name} · 场景\n\n- 色板（2-3 个色值）：\n- 机位变体：\n"))
    for path, content in targets:
        if not path.exists():
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(content, encoding="utf-8")


def register_asset(p: Project, *, category: str, name: str, file_path: Path, version: int,
                   character: str = "", look: str = "", source: str = "upload", locked: bool = False,
                   slot: str = "") -> dict:
    if category not in ASSET_CATEGORIES:
        raise NodeError(f"未知资产类别: {category}")
    assets = list_assets(p)
    key = (category, name, character, look, slot)
    existing = next((a for a in assets if (a["category"], a["name"], a.get("character", ""),
                     a.get("look", ""), a.get("slot", "")) == key), None)
    if existing:
        hist = existing.setdefault("versions", [])
        if existing.get("path") and not any(v.get("path") == existing["path"] for v in hist):
            hist.append({"version": existing.get("version", 1), "path": existing["path"],
                         "source": existing.get("source", "")})
        existing.update(path=file_path.relative_to(p.root).as_posix(), version=version,
                        source=source, locked=locked or existing.get("locked", False), slot=slot,
                        updated_at=time.time())
        if not any(v.get("path") == existing["path"] for v in hist):
            hist.append({"version": version, "path": existing["path"], "source": source})
        entry = existing
    else:
        n = sum(1 for a in assets if a["category"] == category) + 1
        entry = {"ref": f"{_REF_PREFIX[category]}-{n:02d}", "category": category, "name": name,
                 "character": character, "look": look, "slot": slot,
                 "path": file_path.relative_to(p.root).as_posix(), "version": version,
                 "source": source, "locked": locked, "updated_at": time.time(),
                 "versions": [{"version": version,
                               "path": file_path.relative_to(p.root).as_posix(),
                               "source": source}]}
        assets.append(entry)
    _save_registry(p, assets)
    _skeleton(p, category, name, character, look)
    return entry


def upload_asset(p: Project, data: bytes, filename: str, *, category: str, name: str,
                 character: str = "", look: str = "", slot: str = "") -> dict:
    ext = Path(filename or "").suffix.lower()
    if ext not in _IMG_EXT:
        raise NodeError(f"不支持的图片格式: {filename}")
    if len(data) > 30 * 1024 * 1024:
        raise NodeError("文件过大（单张上限 30MB）")
    d = asset_dir(p, category, name, character, look)
    assets = list_assets(p)
    existing = next((a for a in assets if a["category"] == category and a["name"] == name
                     and a.get("character", "") == character and a.get("look", "") == look
                     and a.get("slot", "") == slot), None)
    node_id = existing["ref"] if existing else f"{_REF_PREFIX[category]}-{sum(1 for a in assets if a['category'] == category) + 1:02d}"
    path, version = media.versioned_output_path(d, node_id, ext)
    path.write_bytes(data)
    return register_asset(p, category=category, name=name, file_path=path, version=version,
                          character=character, look=look, source="upload", slot=slot)


# ---- 人物保存区：设定集/人物/<角色>/（人物圣经 + 设定图槽位 + 锁定） ----

def list_characters(p: Project) -> list[dict]:
    """人物列表：登记表 character 资产 + 设定集/人物/ 目录 + 人物.md 圣经字段聚合。"""
    assets = [a for a in list_assets(p) if a.get("category") == "character"]
    names = {a["name"] for a in assets}
    base = p.root / "设定集" / "人物"
    if base.exists():
        names.update(d.name for d in base.iterdir() if d.is_dir())
    out = []
    for name in sorted(names):
        bible = base / name / "人物.md"
        text = bible.read_text(encoding="utf-8") if bible.exists() else ""
        fields = {}
        for k in CHARACTER_FIELDS:
            m = re.search(rf"^-\s*{re.escape(k)}[^：:]*[：:]\s*(.*)$", text, re.M)
            fields[k] = m.group(1).strip() if m else ""
        mine = [a for a in assets if a["name"] == name]
        out.append({"name": name, "fields": fields, "bible_path": f"设定集/人物/{name}/人物.md",
                    "images": mine,
                    "slots": {s: [a for a in mine if a.get("slot") == s] for s in CHARACTER_SLOTS},
                    "looks": sorted({a.get("look") for a in mine if a.get("look")}),
                    "locked": [a for a in mine if a.get("locked")]})
    return out


def save_character(p: Project, name: str, fields: dict) -> dict:
    """保存人物圣经字段到 设定集/人物/<角色>/人物.md（新建人物也走这里）。"""
    name = _safe_name(name)
    _skeleton(p, "character", name, "", "")
    f = p.root / "设定集" / "人物" / name / "人物.md"
    lines = [f"# {name} · 人物圣经", ""]
    hints = {"不变特征": "（脸型/标志痣/发型发色/体型/年龄段/肤色）"}
    for k in CHARACTER_FIELDS:
        lines.append(f"- {k}{hints.get(k, '')}：{str(fields.get(k, '')).strip()}")
    f.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return next(c for c in list_characters(p) if c["name"] == name)


def lock_asset(p: Project, ref: str, locked: bool = True) -> dict:
    """选定锁定/解锁资产（人物设定图锁定后被分镜/视频生成自动引用）。"""
    assets = list_assets(p)
    entry = next((a for a in assets if a["ref"] == ref), None)
    if not entry:
        raise NodeError(f"资产不存在: {ref}")
    entry["locked"] = bool(locked)
    _save_registry(p, assets)
    return entry


def character_references(p: Project, names: list[str] | None = None,
                         prompt: str = "") -> list[dict]:
    """已锁定人物设定图 -> 参考图列表（指定人名或 prompt 提及人名时自动挂）。"""
    wanted = set(names or [])
    out, seen = [], set()
    for a in list_assets(p):
        if a.get("category") != "character" or not a.get("locked"):
            continue
        if wanted and a["name"] not in wanted:
            continue
        if not wanted and a["name"] not in (prompt or ""):
            continue
        if a["path"] in seen:
            continue
        seen.add(a["path"])
        out.append({"path": a["path"], "role": "character", "name": a["name"],
                    "ref": a["ref"], "slot": a.get("slot", "")})
    return out



# ---- 生产页出图锚点：图片提示词 IMG-* 条目 → 按套件建 Muse 任务 / 原配置出图 ----

_ANCHOR_HEAD = re.compile(r"^## (IMG-[A-Z0-9][A-Z0-9-]*)\s*·\s*(.+)$", re.M)


def _anchor_prompt(block: str) -> str:
    m = re.search(r"### 可复制提示词\s*\n([\s\S]*?)(?=\n### |\n## |\Z)", block)
    if not m:
        return ""
    lines = [ln.lstrip("> ").rstrip() for ln in m.group(1).splitlines()]
    return "\n".join(ln for ln in lines if ln.strip()).strip()


def parse_image_anchors(p: Project, ep: str = "EP001") -> list[dict]:
    """解析 图片提示词.md 的 IMG-* 锚点：类别/登记名/槽位/提示词/REF 槽位提示。

    登记归属：人物→人物保存区（设定集/人物/<名>/身份|造型），场景→设定集/场景，
    道具→设定集/道具；回写确认时由 muse_task_action 的 asset 登记落 assets.json。
    """
    doc = p.ep_dir(ep) / "图片提示词.md"
    if not doc.exists():
        return []
    text = doc.read_text(encoding="utf-8")
    heads = list(_ANCHOR_HEAD.finditer(text))
    anchors = []
    for i, m in enumerate(heads):
        label, title = m.group(1), m.group(2).strip()
        block = text[m.end():(heads[i + 1].start() if i + 1 < len(heads) else len(text))]
        setting = _field(block, "对应设定")
        ref_m = re.search(r"REF-(?:CHAR|SCENE|PROP|PROD)-\d+", setting)
        def _named(kind):
            mm = re.search(rf"{kind}「([^」]+)」", setting)
            return mm.group(1).strip() if mm else ""
        category, name, character, look, slot = "prop", "", "", "", ""
        if "-CHAR-" in label or "SHEET" in label or "EXPRESSIONS" in label or "CLOSEUP" in label:
            category = "character"
            name = _named("人物") or re.sub(r"(三视图设定图|表情组|面部特写|设定图)$", "", title)
            slot = ("turnaround" if "SHEET" in label or "三视图" in title else
                    "expression" if "EXPRESSIONS" in label or "表情" in title else
                    "closeup" if "CLOSEUP" in label or "特写" in title else "identity")
        elif "OUTFIT" in label or "造型" in title:
            category = "character"
            look = _named("造型") or re.sub(r"造型图$", "", title)
            name = _named("人物")
            slot = "look"
        elif "-SCENE-" in label:
            category = "scene"
            name = _named("地点") or _named("场景") or re.sub(r"(场景)?锚点图$", "", title)
        elif "-PROP-" in label:
            category = "prop"
            name = _named("道具") or re.sub(r"(道具)?(设定图|图)$", "", title)
        else:
            name = title
        anchors.append({"label": label, "title": title, "category": category,
                        "name": name, "character": character, "look": look, "slot": slot,
                        "ref_hint": ref_m.group(0) if ref_m else "",
                        "prompt": _anchor_prompt(block) or title})
    # 造型条目常只写造型名：同集只有一个已识别人物时归到该人物名下
    chars = {a["name"] for a in anchors if a["category"] == "character" and a["name"]}
    for a in anchors:
        if a["category"] == "character" and not a["name"] and len(chars) == 1:
            a["name"] = next(iter(chars))
        if a["category"] == "character" and not a["name"]:
            a["name"] = a["look"] or a["title"]
    # 三视图+4表情合并：同人物已有 SHEET 主设定图时，EXPRESSIONS 不再单独建任务，
    # 表情并入主设定图 prompt（兼容旧图片提示词，避免重复出图）；只有表情条目时
    # 升级为主设定图槽位，按合并模式出图。特写/造型仍可单独出。
    sheets = {a["name"]: a for a in anchors
              if a["category"] == "character" and a["slot"] == "turnaround"}
    merged = []
    for a in anchors:
        if a["category"] == "character" and a["slot"] == "expression":
            sheet = sheets.get(a["name"])
            if sheet is not None:
                sheet.setdefault("merged_labels", []).append(a["label"])
                continue
            a["slot"] = "turnaround"
            a["title"] = re.sub(r"表情组$", "三视图+4表情设定图", a["title"])
        merged.append(a)
    return merged


def anchor_aspect(a: dict, video_aspect: str,
                  style: dict | None = None) -> str:
    """锚点画幅按类别，不统一跟视频：主设定图横版宽幅、表情/道具方图、
    特写竖幅、场景锚点跟视频画幅（作首帧/场景参考）。
    真人画风人物主图是单人定妆照竖幅 3:4，不用三视图横版 3:2。"""
    if a["category"] == "character":
        if styles.is_photoreal(style) and a.get("slot") in (
                "turnaround", "identity", "look", ""):
            return "3:4"
        return {"turnaround": "3:2", "expression": "1:1", "closeup": "4:5",
                "look": "3:4"}.get(a.get("slot", ""), "1:1")
    if a["category"] == "scene":
        return video_aspect
    return "1:1"  # prop / product


def _anchor_place_key(name: str) -> str:
    """锚点名/地点名归一：去掉「场景空镜/锚点图」等后缀后比对真实地点。"""
    s = (name or "").strip()
    for _ in range(3):
        s2 = re.sub(r"(场景空镜|场景锚点图|锚点图|空镜|设定图)$", "", s).strip()
        if s2 == s:
            break
        s = s2
    return s


def _scene_anchor_covered(p: Project, ep: str, a: dict, plans=None, registry=None):
    """场景锚点是否已被实景登记图覆盖：分镜已把该地点 REF-SCENE 绑定到
    输入/实景/ 真实照片作首帧时，AI 出图锚点不会被视频生成挂载，属多余。
    判定基于真实绑定（分镜 REF→实景路径 / 场景登记地点名），不写死项目。
    分镜仍有「待补参考图《该锚点》」时不算覆盖（锚点图仍是缺图解法）。"""
    if a.get("category") != "scene":
        return None
    if plans is None:
        try:
            plans = media.parse_shots(p.ep_dir(ep))
        except media.MediaError:
            plans = []
    if registry is None:
        try:
            registry = parse_scene_registry(p)
        except Exception:  # noqa: BLE001 登记文档异常不阻断锚点状态
            registry = []
    place_key = _anchor_place_key(a.get("name") or a.get("title") or "")
    cand_refs = {a.get("ref_hint") or ""}
    m = re.search(r"IMG-SCENE-(\d+)", a.get("label") or "")
    if m:
        cand_refs.add(f"REF-SCENE-{m.group(1)}")
    cand_refs.discard("")
    for pl in plans:  # 仍待补该锚点 → 需要出图，不算覆盖
        if pl.ref_pending and place_key and place_key in (pl.ref_line or ""):
            return None
    def _real(path: str) -> bool:
        return bool(path) and path.startswith("输入/实景/") and (p.root / path).is_file()
    for entry in registry:
        ref, place, file = entry.get("ref", ""), entry.get("place", ""), entry.get("file", "")
        place_hit = bool(place_key) and (place_key == _anchor_place_key(place)
                                         or place_key in place or _anchor_place_key(place) in place_key)
        if ref not in cand_refs and not place_hit:
            continue
        photo = file if _real(file) else (f"输入/实景/{Path(file).name}" if file else "")
        if not _real(photo):
            continue
        bound = any((ref and ref in (pl.ref_line or ""))
                    and (_real(pl.ref_path or "")
                         or any(_real(r.get("path", "")) for r in (pl.refs or [])))
                    for pl in plans)
        if bound:
            return {"covered": True, "covered_ref": ref, "covered_place": place,
                    "covered_path": photo}
    for pl in plans:  # 无登记条目时：分镜直接绑定候选 REF→实景照片也算覆盖
        for r in (pl.refs or []):
            if r.get("ref") in cand_refs and _real(r.get("path", "")):
                return {"covered": True, "covered_ref": r.get("ref", ""),
                        "covered_place": place_key, "covered_path": r.get("path", "")}
    return None


def _product_anchor_covered(p: Project, a: dict):
    """商品包装锚点是否已被用户上传的商品原图覆盖。

    商品图在「商品图+卖点」步上传（输入/商品图/），带货视频必须原样挂载
    作参考图；AI 重画包装会漂移文字/版式，故此类锚点无需出图。
    单片等内容物锚点不算覆盖，仍正常出图。
    """
    if a.get("category") != "prop":
        return None
    if not media.is_product_packaging_anchor(a.get("name") or a.get("title") or ""):
        return None
    imgs = media.product_images(p.root)
    if not imgs:
        return None
    return {"covered": True, "covered_ref": "REF-PROD-01",
            "covered_place": a.get("name") or a.get("title") or "商品包装",
            "covered_path": imgs[0], "covered_reason": "已有商品原图·无需出图"}


def anchor_status(p: Project, ep: str = "EP001") -> dict:
    """锚点清单 + 登记/任务状态 + 当前套件与画幅（生产页按钮唯一数据源）。"""
    assets = list_assets(p)
    tasks = sync_muse_tasks(p, ep)
    try:
        _plans = media.parse_shots(p.ep_dir(ep))
    except media.MediaError:
        _plans = []
    try:
        _registry = parse_scene_registry(p)
    except Exception:  # noqa: BLE001
        _registry = []
    out = []
    for a in parse_image_anchors(p, ep):
        entry = next((x for x in assets
                      if x.get("category") == a["category"] and x.get("name") == a["name"]
                      and x.get("look", "") == a["look"] and x.get("slot", "") == a["slot"]
                      and (p.root / x.get("path", "")).is_file()), None)
        task = next((t for t in reversed(tasks)
                     if (t.get("node") or {}).get("id") == a["label"]
                     and t.get("status") not in ("cancelled", "failed")), None)
        cov = None if entry else (_scene_anchor_covered(p, ep, a, _plans, _registry)
                                  or _product_anchor_covered(p, a))
        out.append({**{k: a[k] for k in ("label", "title", "category", "name", "look", "slot", "ref_hint")},
                    "covered": bool(cov), "covered_ref": (cov or {}).get("covered_ref", ""),
                    "covered_place": (cov or {}).get("covered_place", ""),
                    "covered_path": (cov or {}).get("covered_path", ""),
                    "covered_reason": (cov or {}).get("covered_reason", "已有实景图·无需出图"),
                    "merged_labels": a.get("merged_labels", []), "prompt": a["prompt"],
                    "aspect": anchor_aspect(a, project_aspect(p), styles.project_style(p, ep)),
                    "registered": bool(entry), "asset_ref": (entry or {}).get("ref", ""),
                    "asset_path": (entry or {}).get("path", ""),
                    "asset_version": (entry or {}).get("version", 0),
                    "versions": (entry or {}).get("versions", []),
                    "task_id": (task or {}).get("task_id", ""),
                    "task_status": (task or {}).get("status", "")})
    return {"suite": effective_suite(p, ep), "aspect": project_aspect(p),
            "episode": ep, "anchors": out,
            "image_provider": media.default_image_provider()}


def create_anchor_image_tasks(p: Project, ep: str = "EP001", labels: list[str] | None = None,
                              *, confirm: bool = False, provider: str | None = None,
                              model: str | None = None, regenerate: bool = False,
                              prompt_override: str = "", note: str = "") -> dict:
    """锚点出图按项目套件分流。

    Muse 套：逐锚点建图片队列任务（巡检生成回写、页面确认登记 REF），去重已登记/已建任务。
    原配置套：confirm=true 才调生图供应商出图并登记资产（默认火山 Seedream，计费闸门不绕）。
    regenerate=True（单张）：已登记也建新版本任务（v2/v3 不覆盖旧版，旧图保留可回退），
    prompt_override 替换原提示词，note 作为修改意见追加；一键全部只建未登记的。
    """
    if regenerate and (not labels or len(labels) != 1):
        raise NodeError("重新生成需指定单个锚点")
    anchors = parse_image_anchors(p, ep)
    if not anchors:
        raise NodeError("图片提示词.md 里没有 IMG-* 锚点条目，先跑完图片提示词阶段")
    if labels:
        # 旧 EXPRESSIONS 标签已合并进同人物 SHEET：映射过去，不报未知、不重复出图
        alias = {m: a["label"] for a in anchors for m in a.get("merged_labels", [])}
        labels = [alias.get(x, x) for x in labels]
        known = {a["label"] for a in anchors}
        unknown = [x for x in labels if x not in known]
        if unknown:
            raise NodeError(f"未知锚点: {'、'.join(unknown)}")
        anchors = [a for a in anchors if a["label"] in set(labels)]
    suite = effective_suite(p, ep)
    aspect = project_aspect(p)
    status = {a["label"]: a for a in anchor_status(p, ep)["anchors"]}
    # 全部被实景图覆盖/已登记时不生成，不触发计费确认闸门
    will_generate = any(not status.get(a["label"], {}).get("covered")
                        and (regenerate or not status.get(a["label"], {}).get("registered"))
                        for a in anchors)
    if suite != "muse" and not confirm and will_generate:
        raise NodeError("原配置套出图需 confirm=true（计费闸门）；Muse 套请在项目设置切换套件")
    created, skipped, failures = [], [], []
    for a in anchors:
        st = status.get(a["label"], {})
        if st.get("covered") and not regenerate:
            skipped.append({"label": a["label"],
                            "reason": st.get("covered_reason") or "已有实景图·无需出图",
                            "covered_ref": st.get("covered_ref", ""),
                            "covered_path": st.get("covered_path", "")})
            continue
        if st.get("registered") and not regenerate:
            skipped.append({"label": a["label"], "reason": "已登记", "asset_ref": st.get("asset_ref", "")})
            continue
        if suite == "muse" and st.get("task_status") in (
                "pending", "claimed", "generating", "written_back", "awaiting_confirm"):
            skipped.append({"label": a["label"], "reason": "任务进行中", "task_id": st.get("task_id", ""),
                            "task_status": st.get("task_status", "")})
            continue
        prompt = (prompt_override or "").strip() or a["prompt"]
        if note.strip():
            prompt += "\n修改意见：" + note.strip()
        a_aspect = anchor_aspect(a, aspect, styles.project_style(p, ep))
        if a["category"] == "character" and a["slot"] == "turnaround" \
                and "三视图+4表情" not in prompt and "4个表情" not in prompt \
                and "单人正面半身肖像" not in prompt:
            prompt += "\n" + _character_sheet_prompt(p, ep)
        if suite == "muse":
            prompt += (f"\n画幅 {a_aspect}；锚点 {a['label']}《{a['title']}》；"
                       f"登记归属 {a['category']}/{a['name']}"
                       + (f" 造型 {a['look']}" if a["look"] else "")
                       + (f" 槽位 {a['slot']}" if a["slot"] else "")
                       + (f" REF 槽位 {a['ref_hint']}" if a["ref_hint"] else "")
                       + "；画风跟随图片提示词与视觉设定；画面文字后期叠加，图内不生成可读文字/水印。")
        try:
            r = generate(p, ep=ep, suite=suite, kind="image", mode="text_to_image",
                         prompt=prompt, node_type="anchor", node_id=a["label"], label=a["title"],
                         params={"aspect_ratio": a_aspect, "anchor_label": a["label"],
                                 "ref_hint": a["ref_hint"], "provider": provider, "model": model,
                                 "regenerate": regenerate, "note": note.strip(),
                                 "previous_version": st.get("asset_version", 0),
                                 "previous_path": st.get("asset_path", "")},
                         confirm=confirm, category=a["category"], name=a["name"],
                         character=a["character"], look=a["look"], slot=a["slot"])
        except (NodeError, media.MediaError) as e:
            failures.append({"label": a["label"], "error": str(e) or type(e).__name__})
            continue
        if suite == "muse":
            created.append({"label": a["label"], "task_id": r["task"]["task_id"],
                            "target": r["task"]["target"]["path"],
                            "version": r["task"]["target"].get("version", 1)})
        else:
            created.append({"label": a["label"], "asset": r.get("asset"),
                            "output_path": (r.get("job") or {}).get("output_path", "")})
    if failures and not created and not skipped:
        raise NodeError("；".join(f"{f['label']} 出图失败：{f['error']}" for f in failures))
    return {"suite": suite, "aspect": aspect, "created": created,
            "skipped": skipped, "failures": failures}


def shot_reference_status(p: Project, plan) -> dict:
    """单镜参考图就绪：待补锚点全部已登记 → ready（缺图计数随登记减少）。"""
    satisfied, missing = media.registered_anchor_refs(p.root, plan)
    return {"satisfied": satisfied, "missing": missing,
            "ref_pending": bool(missing) if plan.ref_pending else False}

def _scene_ref_maps(p: Project) -> tuple[dict, dict]:
    """场景登记索引：{REF: 条目} 与 {照片路径/文件名: 条目}，供分镜 REF 补地点名/照片。"""
    by_ref, by_file = {}, {}
    try:
        entries = parse_scene_registry(p)
    except Exception:  # noqa: BLE001 登记文档异常不阻断建任务
        entries = []
    for e in entries:
        if e.get("ref"):
            by_ref[e["ref"]] = e
        if e.get("file"):
            by_file[e["file"]] = e
            by_file[Path(e["file"]).name] = e
    return by_ref, by_file


def _registry_photo_path(p: Project, entry: dict | None) -> str:
    """登记条目 → 项目内真实存在的照片相对路径（文件字段可能是全路径或纯文件名）。"""
    f = ((entry or {}).get("file") or "").strip()
    for cand in ([f, f"输入/实景/{Path(f).name}"] if f else []):
        if cand and (p.root / cand).is_file():
            return cand
    return ""


def _shot_plan_references(p: Project, plan, scene_by_ref: dict, scene_by_file: dict,
                          continuous: bool = False) -> list[dict]:
    """单镜 Muse 视频 references：只带分镜明确绑定的参考图，不强行套场景登记图。

    仅当镜头明确绑定 REF-SCENE/登记地点（或待补锚点已登记）时才带场景图；
    未涉及已登记场景的镜头不带场景图（可文生或只带人物/道具参考）。
    非连贯镜头：第一张场景登记图 role=first_frame；连贯镜头（continuous）：
    场景图一律 scene_reference，首帧留给上一段选定版尾帧接力。
    分镜只写 REF 编号没写照片路径时，按场景登记补照片。文件不存在不进清单。
    """
    refs: list[dict] = []
    seen: set[str] = set()
    covered_refs: set[str] = set()
    first_assigned = False

    def add(path: str, role: str, ref: str = "", name: str = "") -> None:
        nonlocal first_assigned
        if not path or path in seen or not (p.root / path).is_file():
            return
        seen.add(path)
        if ref:
            covered_refs.add(ref)
        if role == "first_frame":
            first_assigned = True
        refs.append({"path": path, "role": role, "ref": ref, "name": name or ref})

    def is_scene(ref: str, role: str, usage: str, path: str) -> bool:
        return (ref.startswith("REF-SCENE") or role in ("scene", "scene_reference", "first_frame")
                or usage == "first_frame" or path.startswith("输入/实景/"))

    plan_refs = list(getattr(plan, "refs", None) or [])
    ordered = [r for _, r in sorted(
        enumerate(plan_refs),
        key=lambda x: (0 if is_scene(x[1].get("ref", ""), x[1].get("role", ""),
                                     x[1].get("usage", ""), x[1].get("path", "")) else 1, x[0]))]
    for r in ordered:
        ref, path = r.get("ref", ""), r.get("path", "")
        entry = scene_by_ref.get(ref) or scene_by_file.get(path) or scene_by_file.get(Path(path).name)
        if not (path and (p.root / path).is_file()):
            path = _registry_photo_path(p, entry) or path
        scene = is_scene(ref, r.get("role", ""), r.get("usage", ""), path)
        role = ("first_frame" if scene and not continuous and not first_assigned else
                "scene_reference" if scene else
                r.get("role") or "reference_image")
        add(path, role, ref, (entry or {}).get("place") or r.get("name") or ref)
    # 分镜只写 REF-SCENE 编号（照片路径被解析漏掉/没写）→ 按场景登记补图
    for ref in re.findall(r"(?<![\w/.-])REF-SCENE-[A-Z0-9-]+", getattr(plan, "ref_line", "") or ""):
        if ref in covered_refs:
            continue
        entry = scene_by_ref.get(ref)
        add(_registry_photo_path(p, entry),
            "first_frame" if not continuous and not first_assigned else "scene_reference",
            ref, (entry or {}).get("place") or ref)
    # 待补锚点已登记图合并（与分镜绑定同路径去重；场景类无首帧时升级为首帧）
    for s in shot_reference_status(p, plan)["satisfied"]:
        if s["path"] in seen:
            hit = next(r for r in refs if r["path"] == s["path"])
            hit["ref"] = hit["ref"] or s.get("ref", "")
            hit["name"] = hit["name"] or s.get("name", "")
            if s.get("category") == "scene" and not continuous and not first_assigned:
                hit["role"] = "first_frame"
                first_assigned = True
            continue
        role = ("first_frame" if s.get("category") == "scene" and not continuous
                and not first_assigned
                else "scene_reference" if s.get("category") == "scene"
                else s.get("category") or "reference_image")
        add(s["path"], role, s.get("ref", ""), s.get("name", ""))
    refs.sort(key=lambda r: 0 if r["role"] == "first_frame" else 1)  # 首帧排第一（稳定排序）
    return refs


def _video_reference_instruction(references: list[dict], chain_prev: str = "",
                                 first_frame_source: str = "") -> str:
    """视频任务首帧来源硬指令：尾帧接力 / 场景登记 / 无，三类都写明。"""
    first = next((r for r in references if r.get("role") == "first_frame"), None)
    scenes = [r for r in references
              if r.get("role") in ("scene", "scene_reference", "scene_photo")
              or str(r.get("ref", "")).startswith("REF-SCENE")]

    def desc(r: dict) -> str:
        return " ".join(x for x in (r.get("ref", ""), r.get("name", ""), r.get("path", "")) if x)

    keep = ("保持场景构图、建筑/陈设、朝向与光线不变，只按 prompt 推进动作与运镜；"
            "禁止纯文生视频，禁止忽略登记图另造场景。")
    if chain_prev and first_frame_source == "tail_frame" and first:
        scene_txt = "、".join(desc(r) for r in scenes)
        extra = (f"references 中的场景登记图（{scene_txt}）只作场景参考核对，"
                 "不得替代尾帧作首帧。" if scene_txt else "")
        return (f"【首帧来源：尾帧接力】本镜与上一段 {chain_prev} 连贯：必须先读取 "
                f"references 中 role=first_frame 的上一段选定版尾帧（{desc(first)}），"
                f"以该尾帧为视频首帧做图生视频，第一帧画面须与尾帧一致。{extra}{keep}")
    if chain_prev:
        scene_txt = "、".join(desc(r) for r in scenes)
        extra = (f"场景登记图（{scene_txt}）只能作场景参考，禁止冒充首帧。"
                 if scene_txt else "禁止用场景登记图冒充首帧。")
        return (f"【首帧来源：尾帧接力·等待上一段选定版尾帧】本镜与上一段 {chain_prev} 连贯，"
                f"但上一段尚未选定或尾帧未生成，本任务 blocked_by 等待；{extra}"
                "尾帧注入 references（role=first_frame）后再生成，不得纯文生、不得先行生成。")
    if first and (first_frame_source == "scene_registry" or scenes):
        return (f"【首帧来源：场景登记】本镜涉及已登记场景：必须先读取/下载 references 中 "
                f"role=first_frame 的场景登记图（{desc(first)}），以该图为视频首帧做图生视频"
                f"（first_frame），第一帧画面须与该图一致。{keep}"
                "references 中其它参考图（如人物/道具）一并读取，保持其一致性。")
    if first:
        return (f"【首帧来源：指定首帧图】必须先读取 references 中 role=first_frame 的图片"
                f"（{desc(first)}），以该图为视频首帧做图生视频，第一帧画面须与该图一致。")
    return ("【首帧来源：无】本镜未涉及已登记场景且非连贯镜头，不强行套场景登记图；"
            "可文生视频，或只按 references 里的人物/道具参考保持一致性。")


def _selected_tail_frame(p: Project, ep: str, prev_node: str) -> str:
    """上一段选定版尾帧相对路径；未选定/尾帧缺失返回空（不拿未选定版冒充）。"""
    if not prev_node:
        return ""
    try:
        segs = _load_segments(p, ep)
    except Exception:  # noqa: BLE001
        return ""
    entry = next((x for x in segs if x.get("seg") == prev_node
                  or prev_node in x.get("shots", [])), None)
    if not entry or not entry.get("selected_version"):
        return ""
    for v in _scan_versions(p, ep, entry):
        if v["version"] != entry["selected_version"] or not v.get("exists"):
            continue
        if v.get("tail_frame") and (p.root / v["tail_frame"]).is_file():
            return v["tail_frame"]
        tail = media.extract_tail_frame(p.root / v["path"])
        if tail and Path(tail).is_file():
            return Path(tail).relative_to(p.root).as_posix()
        return ""
    return ""


def _apply_first_frame_policy(p: Project, ep: str, references: list[dict],
                              params: dict, mode: str) -> tuple[list[dict], str, str, str]:
    """首帧策略：连贯→尾帧接力优先（未选定则 blocked）；涉及登记场景→场景图；
    未涉及→无首帧。返回 (references, first_frame_source, blocked_by, mode)。"""
    refs = [dict(r) for r in references]
    chain_prev = str(params.get("chain_prev") or "")
    first_path = str(params.get("first_frame") or "")
    blocked_by = ""
    if chain_prev:
        for r in refs:  # 场景图降为参考，首帧只留尾帧
            if r.get("role") == "first_frame" and r.get("source") != "tail_frame":
                r["role"] = "scene_reference"
        tail = ""
        if first_path and (params.get("first_frame_source") == "tail_frame"
                           or "尾帧" in first_path) and (p.root / first_path).is_file():
            tail = first_path
        if not tail:
            tail = _selected_tail_frame(p, ep, chain_prev)
        refs = [r for r in refs if r.get("path") != tail] if tail else refs
        if tail:
            refs.insert(0, {"path": tail, "role": "first_frame", "ref": "",
                            "name": f"{chain_prev} 选定版尾帧", "source": "tail_frame"})
            return refs, "tail_frame", "", "first_frame"
        blocked_by = _blocked_by(p, ep, chain_prev) or f"chain:{chain_prev}"
        return refs, "tail_frame_pending", blocked_by, "first_frame"
    if first_path and first_path not in {r.get("path") for r in refs}:
        src = str(params.get("first_frame_source") or "manual_first_frame")
        refs.insert(0, {"path": first_path, "role": "first_frame", "ref": "",
                        "name": "首帧", "source": src})
    if not any(r.get("role") == "first_frame" for r in refs) \
            and mode not in ("reference_image", "first_last_frame"):
        for r in refs:  # 明确绑定的场景登记图未标首帧时提升（非连贯才走这里）
            if r.get("role") in ("scene", "scene_reference", "scene_photo") \
                    or str(r.get("ref", "")).startswith("REF-SCENE"):
                r["role"] = "first_frame"
                break
    refs.sort(key=lambda r: 0 if r.get("role") == "first_frame" else 1)
    first = next((r for r in refs if r.get("role") == "first_frame"), None)
    if not first:
        return refs, "none", "", mode
    if mode == "text_to_video":
        mode = "first_frame"
    is_scene = (str(first.get("ref", "")).startswith("REF-SCENE")
                or first.get("path", "").startswith("输入/实景/")
                or first.get("source") == "scene_registry")
    source = "scene_registry" if is_scene else str(
        first.get("source") or params.get("first_frame_source") or "manual_first_frame")
    first["source"] = source
    return refs, source, "", mode


# ---- 双套节点生成入口 ----

def _assemble_prompt(prompt: str, fragments: list[str] | None) -> str:
    extra = [NODE_TEMPLATE_FRAGMENTS[f] for f in (fragments or []) if f in NODE_TEMPLATE_FRAGMENTS]
    return "。".join([prompt.strip().rstrip("。")] + extra) + ("。" if extra else "")


def generate(p: Project, *, ep: str, suite: str | None, kind: str, mode: str, prompt: str,
             node_type: str = "shot", node_id: str = "", label: str = "",
             params: dict | None = None, references: list[dict] | None = None,
             fragments: list[str] | None = None, confirm: bool = False,
             category: str = "character", name: str = "", character: str = "", look: str = "",
             preview: bool = False, slot: str = "", unit_dir=None) -> dict:
    """节点生成统一入口（第二期）：image/video/voice/text × api/muse，preview 不计费。

    params: provider/model 覆盖、duration/ratio/resolution、first_frame/last_frame、
    dialogue_voice 台词声音开关、chain_prev 尾帧接力上一镜、voice_id。
    """
    suite = effective_suite(p, ep, suite)
    params = dict(params or {})
    dialogue_voice = params.get("dialogue_voice", True)
    if kind == "video" and not dialogue_voice and "no_dialogue_voice" not in (fragments or []):
        fragments = list(fragments or []) + ["no_dialogue_voice"]
    if not (params.get("style_already_applied") and not fragments):
        # 双框拼接全文原样进任务（连尾句号都不剥），预览=提交
        prompt = _assemble_prompt(prompt, fragments)
    if kind in ("image", "video"):
        # 画风定版注入：生成提示词自动带风格块/负面词，清单带 style
        _style = styles.project_style(p, ep)
        if _style:
            # ④双框拼接全文已含画风硬约束头：不再二次注入/剥词，
            # 保证确认框预览与 Muse 任务提示词逐字一致
            if not params.get("style_already_applied"):
                prompt = styles.apply_style_to_prompt(prompt, _style)
            params.setdefault("style", _style)
            if _style.get("negative"):
                params.setdefault("negative_prompt", _style["negative"])
            if _style.get("ref"):
                refs_have = {r.get("path") for r in (references or [])}
                if _style["ref"] not in refs_have and (p.root / _style["ref"]).is_file():
                    references = list(references or []) + [
                        {"path": _style["ref"], "role": "style_reference",
                         "label": "画风参考图（只控画风，勿照搬人物/构图）"}]
    if kind == "image" and category == "character" and slot == "turnaround" \
            and "4个表情" not in prompt and "单人正面半身肖像" not in prompt:
        prompt += "\n" + _character_sheet_prompt(p, ep)
    if kind == "image" and category in ("character", "prop", "product") \
            and not params.get("aspect_ratio"):
        # 人物/道具图画幅按槽位/类别，不默认跟视频画幅
        params["aspect_ratio"] = anchor_aspect(
            {"category": category, "slot": slot}, project_aspect(p),
            styles.project_style(p, ep))
    if kind in ("image", "video"):
        # 人物保存区：已锁定设定图自动挂参考（params.characters 指定或 prompt 提及人名）
        have = {r.get("path") for r in (references or [])}
        auto = [r for r in character_references(p, params.get("characters"), prompt)
                if r["path"] not in have]
        if auto:
            references = list(references or []) + auto
    # 用户修改意见（单镜/整集重生对话框）：params 留痕 + prompt 顶部硬约束，
    # Muse 套进任务清单 prompt、原配置套进视频 spec prompt，两套同口径。
    _instr = str(params.get("user_instruction") or "").strip()
    if _instr:
        from .checker import split_user_instructions, video_instruction_block
        params["user_instruction"] = _instr
        params["user_instructions"] = split_user_instructions(_instr)
        _block = video_instruction_block(_instr)
        if _block and _block.strip() not in prompt:
            prompt = _block + "\n" + prompt
    else:
        params.pop("user_instruction", None)
        params.pop("user_instructions", None)
    if not prompt.strip():
        raise NodeError("prompt 不能为空")
    if preview:
        return _preview(p, ep=ep, suite=suite, kind=kind, mode=mode, prompt=prompt,
                        node_id=node_id, params=params, references=references or [])
    if suite == "muse":
        return _create_muse_task(p, ep=ep, kind=kind, mode=mode, prompt=prompt,
                                 node_type=node_type, node_id=node_id, label=label,
                                 params=params, references=references or [],
                                 category=category, name=name, character=character, look=look, slot=slot,
                                 unit_dir=unit_dir)
    if not confirm:
        raise NodeError("A 套生成需 confirm=true（计费闸门）；先 preview 看估价")
    if kind == "image":
        d = asset_dir(p, category, name or node_id or "image", character, look) if name else None
        ref_img = None
        if mode == "image_to_image":
            refs = references or []
            ref_img = params.get("reference_image") or (refs[0].get("path") if refs else None)
            if not ref_img:
                raise NodeError("参考图生图需提供 references 或 params.reference_image")
        res = media.run_image(prompt, pid=p.root.name, ep=ep,
                              aspect_ratio=params.get("aspect_ratio") or project_aspect(p),
                              image_model=params.get("model"), provider=params.get("provider"),
                              anchor_label=node_id or None, out_dir=d, node_type=node_type,
                              reference_image=ref_img)
        entry = None
        if name and res.get("output_path"):
            entry = register_asset(p, category=category, name=name, file_path=Path(res["output_path"]),
                                   version=res.get("version", 1), character=character, look=look,
                                   source="api", slot=slot)
        return {"suite": "api", "job": res, "asset": entry}
    if kind == "voice":
        res = media.run_voice(prompt, pid=p.root.name, ep=ep,
                              voice_id=params.get("voice_id", "male-qn-qingse"),
                              shot=node_id or None, provider=params.get("provider"),
                              model=params.get("model"))
        return {"suite": "api", "job": res}
    if kind == "video":
        first = params.get("first_frame")
        if params.get("chain_prev"):
            # 连贯镜头首帧只用上一段选定版尾帧，优先于场景登记图/手填首帧
            first = _selected_tail_frame(p, ep, params["chain_prev"]) or _chain_first_frame(
                p, ep, params["chain_prev"])
        ratio = str(params.get("ratio") or project_aspect(p))
        # A 套无扩图能力：默认 pad_blur 兜底；outpaint 只在 Muse 套两步流程生效，
        # 这里收到 outpaint 也降级 pad_blur，不假装扩图、不擅自接计费图片通道。
        fit_mode = str(params.get("first_frame_aspect_fit") or "pad_blur")
        if fit_mode not in ("pad_blur", "crop"):
            fit_mode = "pad_blur"
        if first:
            first = media.fitted_first_frame(p, ep, first, ratio,
                                             node_id or "first", fit_mode) or first
        refs_api = [dict(r) if isinstance(r, dict) else r for r in (references or [])]
        for ref in refs_api:
            if isinstance(ref, dict) and ref.get("role") == "first_frame" and ref.get("path"):
                fitted = media.fitted_first_frame(p, ep, ref["path"], ratio,
                                                  node_id or "first", fit_mode)
                if fitted:
                    ref["source_path"] = ref["path"]
                    ref["path"] = fitted
                    ref["aspect_fit"] = fit_mode
        spec = media.VideoJobSpec(
            prompt=prompt, duration=int(params.get("duration", 5)),
            ratio=ratio, resolution=params.get("resolution"),
            provider=params.get("provider"), mode=mode, first_frame=first,
            last_frame=params.get("last_frame"), references=refs_api,
            dialogue_voice=bool(dialogue_voice), node_id=node_id or "video")
        return {"suite": "api", "job": media.run_video_spec(p, spec, ep=ep)}
    if kind == "text":
        return {"suite": "api", "text": _run_text(prompt, params, p, ep)}
    raise NodeError(f"未知生成类型: {kind}")


def _preview(p: Project, *, ep, suite, kind, mode, prompt, node_id, params, references) -> dict:
    if suite == "muse":
        return {"suite": "muse", "preview": True, "estimated_cost": 0,
                "note": "Muse 套不产生 API 费用，确认后建任务清单"}
    if kind == "video":
        spec = media.VideoJobSpec(
            prompt=prompt, duration=int(params.get("duration", 5)),
            ratio=params.get("ratio", "9:16"), resolution=params.get("resolution"),
            provider=params.get("provider"), mode=mode,
            first_frame=params.get("first_frame"), last_frame=params.get("last_frame"),
            references=references, dialogue_voice=bool(params.get("dialogue_voice", True)),
            node_id=node_id or "video")
        return {"suite": "api", "preview": True, **media.preview_video_spec(p, spec, ep=ep)}
    if kind == "image":
        if mode == "image_to_image":
            prov = media.default_image_provider(params.get("provider"))
            cap = media.IMAGE_PROVIDERS.get(prov, {})
            model0 = params.get("model") or ""
            if not cap.get("reference_image") or (model0 and model0 not in cap.get("reference_models", [])):
                raise NodeError("该供应商/模型不支持参考图生图，已灰化；请选火山 Seedream、硅基流动 FLUX.1-Kontext-dev，或走 Muse 套")
            if not (references or params.get("reference_image")):
                raise NodeError("参考图生图需提供参考图")
        _prov = media.default_image_provider(params.get("provider"))
        model = params.get("model") or media.image_model_for(_prov)
        return {"suite": "api", "preview": True, "model": model,
                "provider": _prov,
                "estimated_cost": media.IMAGE_PRICE.get(model, 0)}
    if kind == "voice":
        model = params.get("model") or (settings.siliconflow_speech_model
                                        if (params.get("provider") or settings.speech_provider) == "siliconflow"
                                        else settings.minimax_speech_model)
        price = media.SPEECH_PRICE_PER_1K.get(model, 0)
        return {"suite": "api", "preview": True, "model": model,
                "provider": params.get("provider") or settings.speech_provider,
                "estimated_cost": round(price * len(prompt) / 1000, 6)}
    return {"suite": "api", "preview": True, "model": settings.text_model_label(), "estimated_cost": None,
            "note": "文本按 token 计费（方舟 DeepSeek 空闲时段约输入¥1/输出¥4 每百万 tokens，高峰更高，估算），preview 不估价"}


def _run_text(prompt: str, params: dict, p=None, ep: str = "EP001") -> str:
    from .llm import LLMClient
    client = LLMClient.from_settings(
        settings, params.get("model"),
        account=p.owner() if p is not None else None)
    if p is not None:
        client.cost_context = (p.root.name, ep, "node-text")
    return client.chat([{"role": "user", "content": prompt}], []).text


def _chain_first_frame(p: Project, ep: str, prev_node: str) -> str:
    """尾帧接力：取上一镜选定/最新成功视频的尾帧（无则抽帧）；没有产物则报错等待。"""
    jobs = [j for j in media.list_jobs(p.root.name)
            if j["ep"] == ep and (j.get("node_id") == prev_node or j["shot"] == prev_node)
            and j["status"] in ("succeeded", "collected") and j.get("output_path")]
    if not jobs:
        raise NodeError(f"尾帧接力：上一镜 {prev_node} 还没有成功产物，先生成上一镜")
    jobs.sort(key=lambda j: (j.get("selected") or 0, j["created_at"]), reverse=True)
    video = Path(jobs[0]["output_path"])
    tail = video.with_name(video.stem + "_尾帧.png")
    if not tail.is_file():
        tail = media.extract_tail_frame(video)
    if not tail:
        raise NodeError(f"尾帧接力：无法从 {video.name} 抽尾帧（ffmpeg 不可用？）")
    return tail.relative_to(p.root).as_posix()


# ---- 第三期：视频工作树 项目→集→段→镜头→版本 ----

def _ep_num(ep: str) -> int:
    m = re.search(r"(\d+)", ep or "")
    return int(m.group(1)) if m else 1


def _seg_registry_path(p: Project, ep: str) -> Path:
    return p.ep_dir(ep) / "视频" / "segments.json"


def _load_segments(p: Project, ep: str) -> list[dict]:
    f = _seg_registry_path(p, ep)
    if f.exists():
        try:
            return json.loads(f.read_text(encoding="utf-8")).get("segments", [])
        except ValueError:
            return []
    return []


def _save_segments(p: Project, ep: str, segs: list[dict]) -> None:
    f = _seg_registry_path(p, ep)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"episode": ep, "segments": segs}, ensure_ascii=False, indent=2) + "\n",
                 encoding="utf-8")


def _seg_sort_key(seg: str):
    return tuple(int(x) if x.isdigit() else 0 for x in str(seg).split("-"))


def _register_legacy_videos(p: Project, ep: str, segs: list[dict]) -> bool:
    """旧流水线产物自动登记：制作成果/视频/<SHOT>.mp4 按镜头号挂到对应段作版本。

    复制进段目录 v<n>.mp4（源文件保留），无选定版时自动选定并抽尾帧；
    按 source_path 判重幂等，已有选定版不覆盖。整集文件（EP001.mp4）不挂段。
    返回登记表是否有变化。
    """
    src_dir = p.ep_dir(ep) / "制作成果" / "视频"
    if not src_dir.exists() or not segs:
        return False
    shot_seg = {shot: s for s in segs for shot in s.get("shots", [])}
    changed = False
    for f in sorted(src_dir.iterdir()):
        if not f.is_file() or f.suffix.lower() not in (".mp4", ".mov", ".webm"):
            continue
        m = re.fullmatch(r"(SHOT-[A-Za-z0-9-]+?)(?:_v\d+)?", f.stem)
        seg = shot_seg.get(m.group(1)) if m else None
        if seg is None:
            continue
        rel = f.relative_to(p.root).as_posix()
        known = next((v for v in seg.get("versions", [])
                      if v.get("source_path") == rel or v.get("path") == rel), None)
        if known is not None:
            target = p.root / known["path"]
            if not target.is_file() and known["path"] != rel:  # 版本文件丢失则从源恢复
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copyfile(f, target)
                media.extract_tail_frame(target)
                changed = True
            continue
        version = max([v["version"] for v in _scan_versions(p, ep, seg)], default=0) + 1
        d = p.ep_dir(ep) / "视频" / seg["seg"]
        d.mkdir(parents=True, exist_ok=True)
        target = d / f"v{version}.mp4"
        shutil.copyfile(f, target)
        tail = media.extract_tail_frame(target)
        seg.setdefault("versions", []).append(
            {"version": version, "path": target.relative_to(p.root).as_posix(),
             "source": "legacy", "suite": "api", "source_path": rel,
             "tail_frame": tail.relative_to(p.root).as_posix() if tail else ""})
        if not seg.get("selected_version"):
            seg["selected_version"] = version
            seg["stale"] = False
        changed = True
    return changed


def _ensure_segments(p: Project, ep: str) -> list[dict]:
    """无登记时按分镜自动建段（一镜一段，段号 集-序）；已有登记原样返回。"""
    segs = _load_segments(p, ep)
    if segs:
        changed = _register_legacy_videos(p, ep, segs)
        try:  # 分镜连贯标注更新后同步段 chain_prev（旧登记不锁死旧链）
            plans = media.parse_shots(p.ep_dir(ep))
        except media.MediaError:
            plans = []
        shot_seg = {shot: s["seg"] for s in segs for shot in s.get("shots", [])}
        plan_by_shot = {pl.shot: pl for pl in plans}
        for s in segs:
            chain = ""
            for shot in s.get("shots", []):
                pl = plan_by_shot.get(shot)
                if pl and pl.continuous_with_prev and pl.chain_prev in shot_seg:
                    chain = shot_seg[pl.chain_prev]
                    break
            if plans and s.get("chain_prev", "") != chain:
                s["chain_prev"] = chain
                changed = True
        if changed:
            _save_segments(p, ep, segs)
        return segs
    try:
        plans = media.parse_shots(p.ep_dir(ep))
    except media.MediaError:
        plans = []
    segs = [{"seg": f"{_ep_num(ep)}-{i}", "shots": [pl.shot], "prompt": pl.video_prompt,
             "duration": pl.duration, "chain_prev": "", "selected_version": None,
             "stale": False, "keyframe": None, "versions": []}
            for i, pl in enumerate(plans, 1)]
    # 链：分镜「连续」映射到段
    shot_seg = {s["shots"][0]: s["seg"] for s in segs if s["shots"]}
    for pl, s in zip(plans, segs):
        if pl.chain_prev in shot_seg:
            s["chain_prev"] = shot_seg[pl.chain_prev]
    if segs:
        _register_legacy_videos(p, ep, segs)
        _save_segments(p, ep, segs)
    return segs


def _scan_versions(p: Project, ep: str, seg: dict) -> list[dict]:
    """合并登记版本与磁盘 v<n>.mp4 / 旧产物，标注来源套。"""
    known = {v["version"]: dict(v) for v in seg.get("versions", [])}
    d = p.ep_dir(ep) / "视频" / seg["seg"]
    if d.exists():
        for f in sorted(d.glob("v*.mp4")):
            m = re.match(r"v(\d+)\.mp4$", f.name)
            if m and int(m.group(1)) not in known:
                known[int(m.group(1))] = {"version": int(m.group(1)),
                    "path": f.relative_to(p.root).as_posix(), "source": "import", "suite": "import"}
    for v in known.values():
        f = p.root / v["path"]
        v["exists"] = f.is_file()
        v["size"] = f.stat().st_size if f.is_file() else 0
        tail = f.with_name(f.stem + "_尾帧.png")
        v["tail_frame"] = tail.relative_to(p.root).as_posix() if tail.is_file() else ""
        v["selected"] = seg.get("selected_version") == v["version"]
    return [known[k] for k in sorted(known)]


def _seg_status(p: Project, ep: str, seg: dict, versions: list[dict], tasks: list[dict]) -> str:
    if seg.get("stale"):
        return "首帧过期"
    node_ids = {seg["seg"], *seg.get("shots", [])}
    rel = [t for t in tasks if (t.get("node") or {}).get("id") in node_ids]
    if any(t["status"] == "awaiting_confirm" for t in rel):
        return "待确认"
    if any(t["status"] in ("pending", "claimed", "generating") for t in rel):
        return "生成中"
    if seg.get("selected_version") and any(v["exists"] for v in versions):
        return "已选定"
    if any(v["exists"] for v in versions):
        return "待确认"
    return "未生成"


def video_tree(p: Project) -> dict:
    eps = sorted(d.name for d in (p.root / "剧集").iterdir() if d.is_dir()) \
        if (p.root / "剧集").exists() else ["EP001"]
    out = []
    for ep in eps:
        tasks = sync_muse_tasks(p, ep)
        segs = []
        for seg in sorted(_ensure_segments(p, ep), key=lambda s: _seg_sort_key(s["seg"])):
            versions = _scan_versions(p, ep, seg)
            sel = next((v for v in versions if v["selected"] and v["exists"]), None)
            segs.append({**seg, "versions": versions, "version_count": len(versions),
                         "status": _seg_status(p, ep, seg, versions, tasks),
                         "thumbnail": (sel or {}).get("tail_frame", ""),
                         "dialogue": get_dialogue(p, ep, seg["seg"])})
        out.append({"episode": ep, "suite": effective_suite(p, ep), "segments": segs,
                    "playable": [next(v["path"] for v in s["versions"] if v["selected"] and v["exists"])
                                 for s in segs if any(v["selected"] and v["exists"] for v in s["versions"])]})
    return {"pid": p.root.name, "episodes": out}


def create_segment(p: Project, ep: str, seg: str, shots: list[str] | None = None,
                   prompt: str = "", duration: int = 5, insert: bool = False) -> dict:
    """新建段；insert 时同集该段号及之后自动后移一位（目录同步改名）。"""
    if not re.fullmatch(r"\d+-\d+", seg or ""):
        raise NodeError("段号格式应为 集-段，如 1-2")
    segs = _ensure_segments(p, ep)
    if any(s["seg"] == seg for s in segs):
        if not insert:
            raise NodeError(f"段 {seg} 已存在（插入请传 insert=true 自动重排）")
        head, num = seg.split("-"); num = int(num)
        for s in sorted([s for s in segs if s["seg"].startswith(head + "-")
                         and int(s["seg"].split("-")[1]) >= num],
                        key=lambda s: -int(s["seg"].split("-")[1])):
            old = s["seg"]; new = f"{head}-{int(old.split('-')[1]) + 1}"
            od, nd = p.ep_dir(ep) / "视频" / old, p.ep_dir(ep) / "视频" / new
            if od.exists() and not nd.exists():
                od.rename(nd)
            s["seg"] = new
            for v in s.get("versions", []):
                v["path"] = v["path"].replace(f"视频/{old}/", f"视频/{new}/")
            if s.get("chain_prev") == old:
                s["chain_prev"] = new
            s["stale"] = True
    entry = {"seg": seg, "shots": shots or [], "prompt": prompt, "duration": int(duration),
             "chain_prev": "", "selected_version": None, "stale": False,
             "keyframe": None, "versions": []}
    segs.append(entry)
    segs.sort(key=lambda s: _seg_sort_key(s["seg"]))
    _save_segments(p, ep, segs)
    return entry


def _find_seg(p: Project, ep: str, seg: str) -> tuple[list[dict], dict]:
    segs = _ensure_segments(p, ep)
    entry = next((s for s in segs if s["seg"] == seg), None)
    if not entry:
        raise NodeError(f"段不存在: {ep}/{seg}")
    return segs, entry


def import_video(p: Project, ep: str, seg: str, data: bytes, filename: str = "import.mp4") -> dict:
    """导入外部视频挂到集/段作新版本，抽尾帧，可选定参与剪辑/接力。"""
    if Path(filename).suffix.lower() not in (".mp4", ".mov", ".webm"):
        raise NodeError("只支持 mp4/mov/webm 导入")
    segs, entry = _find_seg(p, ep, seg)
    versions = _scan_versions(p, ep, entry)
    version = max([v["version"] for v in versions], default=0) + 1
    d = p.ep_dir(ep) / "视频" / seg
    d.mkdir(parents=True, exist_ok=True)
    target = d / f"v{version}.mp4"
    target.write_bytes(data)
    tail = media.extract_tail_frame(target)
    rec = {"version": version, "path": target.relative_to(p.root).as_posix(),
           "source": "import", "suite": "import",
           "tail_frame": tail.relative_to(p.root).as_posix() if tail else ""}
    entry.setdefault("versions", []).append(rec)
    _save_segments(p, ep, segs)
    return {**rec, "seg": seg, "episode": ep}


def select_video_version(p: Project, ep: str, seg: str, version: int) -> dict:
    segs, entry = _find_seg(p, ep, seg)
    versions = _scan_versions(p, ep, entry)
    if not any(v["version"] == version and v["exists"] for v in versions):
        raise NodeError(f"版本不存在: {seg} v{version}")
    entry["selected_version"] = version
    entry["stale"] = False
    for s in segs:  # 下游链首帧过期
        if s.get("chain_prev") == seg:
            s["stale"] = True
    _save_segments(p, ep, segs)
    return {"episode": ep, "seg": seg, "selected_version": version}


def set_episode_suite(p: Project, ep: str, suite: str) -> dict:
    if suite not in ("api", "muse"):
        raise NodeError("suite 只能是 api / muse")
    f = p.ep_dir(ep) / "episode.json"
    meta = json.loads(f.read_text(encoding="utf-8")) if f.exists() else {}
    meta["generation_suite"] = suite
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return {"episode": ep, "suite": suite}


def _segment_stale_for_rebuild(p: Project, ep: str, seg: dict, doc_mtime: float) -> bool:
    """已选定段是否过期需重生：段 stale 标记，或分镜/视频提示词比选定版文件新。"""
    if not seg.get("selected_version"):
        return False
    if seg.get("stale"):
        return True
    for v in _scan_versions(p, ep, seg):
        if v.get("selected") and v.get("exists"):
            return doc_mtime > (p.root / v["path"]).stat().st_mtime + 1
    return False


def export_episode_muse(p: Project, ep: str, *, regenerate: bool = False,
                        shots: list[str] | None = None,
                        user_instruction: str = "") -> dict:
    """整集导出 Muse 任务：默认建未选定段 + 已选定但分镜/提示词已更新的过期段
    （新版本不覆盖旧版）；regenerate/shots 时全部已出片段也建新版本任务。

    新版本目标文件递增不覆盖旧片，确认后登记选定、旧版保留；进行中任务去重跳过。
    提示词每次从当前分镜/视频提示词解析（pl.video_prompt），重跑提示词后重生用新词。
    """
    segs = sorted(_ensure_segments(p, ep), key=lambda s: _seg_sort_key(s["seg"]))
    try:
        plans = {pl.shot: pl for pl in media.parse_shots(p.ep_dir(ep))}
    except media.MediaError:
        plans = {}
    user_instruction = (user_instruction or "").strip()
    active = {}
    for t in sync_muse_tasks(p, ep):
        if t.get("kind") == "video" and t.get("status") in (
                "pending", "claimed", "generating", "written_back", "awaiting_confirm"):
            active.setdefault((t.get("node") or {}).get("id", ""), t)
    scene_by_ref, scene_by_file = _scene_ref_maps(p)
    doc_mtime = 0.0
    for _doc in ("分镜.md", "视频提示词.md"):
        _f = p.ep_dir(ep) / _doc
        if _f.is_file():
            doc_mtime = max(doc_mtime, _f.stat().st_mtime)
    created, skipped, superseded = [], [], []
    for seg in segs:
        if shots and not (set(seg.get("shots", [])) & set(shots)):
            continue
        if plans and not shots and not (set(seg.get("shots", [])) & set(plans)):
            skipped.append({"seg": seg["seg"],
                            "reason": "分镜已无此段镜头（历史段），不建任务"})
            continue
        stale_rebuild = _segment_stale_for_rebuild(p, ep, seg, doc_mtime)
        if seg.get("selected_version") and not regenerate and not shots \
                and not stale_rebuild:
            skipped.append({"seg": seg["seg"],
                            "reason": "已选定且分镜/提示词未更新"})
            continue
        if seg["seg"] in active:
            old = active[seg["seg"]]
            old_instr = str((old.get("params") or {}).get("user_instruction") or "").strip()
            if not user_instruction or user_instruction == old_instr:
                skipped.append({"seg": seg["seg"], "task_id": old["task_id"],
                                "reason": "已有进行中的生成任务"})
                continue
            # 带新修改意见重生：旧任务作废重建（同剧本一句话指令口径），
            # 否则去重把意见吞掉、巡检仍按旧任务生成。旧文件不删。
            old.setdefault("history", []).append(
                {"from": old["status"], "to": "cancelled",
                 "at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
                 "note": f"被带新修改意见的重生任务取代：{user_instruction}"})
            old["status"] = "cancelled"
            _save_task(p, ep, old)
            superseded.append(old["task_id"])
        chain_prev = seg.get("chain_prev", "")
        if not chain_prev:  # 段登记缺链时按分镜连贯标注推导
            shot_seg = {shot: x["seg"] for x in segs for shot in x.get("shots", [])}
            for shot in seg.get("shots", []):
                pl = plans.get(shot)
                if pl and pl.continuous_with_prev and pl.chain_prev in shot_seg:
                    chain_prev = shot_seg[pl.chain_prev]
                    break
        refs, seen_paths = [], set()
        for shot in seg.get("shots", []):
            if shot not in plans:
                continue
            for r in _shot_plan_references(p, plans[shot], scene_by_ref, scene_by_file,
                                           continuous=bool(chain_prev)):
                if r["path"] in seen_paths:
                    continue
                seen_paths.add(r["path"])
                if r["role"] == "first_frame" and any(x["role"] == "first_frame" for x in refs):
                    r = {**r, "role": "scene_reference"}  # 一段只留一张首帧，其余场景图作参考
                refs.append(r)
        refs.sort(key=lambda r: 0 if r["role"] == "first_frame" else 1)
        fresh = "\n".join(plans[s].video_prompt for s in seg.get("shots", [])
                           if s in plans and plans[s].video_prompt)
        r = generate(p, ep=ep, suite="muse", kind="video",
                     mode="first_frame" if (chain_prev
                                            or any(r["role"] == "first_frame" for r in refs))
                          else ("reference_image" if refs else "text_to_video"),
                     prompt=fresh or seg.get("prompt") or f"段 {seg['seg']}",
                     node_type="segment",
                     node_id=seg["seg"], label=f"{ep} {seg['seg']}",
                     params={"duration": seg.get("duration", 5), "ratio": project_aspect(p),
                             "chain_prev": chain_prev,
                             "continuous_with_prev": bool(chain_prev),
                             "regenerate": bool(regenerate or shots or stale_rebuild),
                             "stale_rebuild": bool(stale_rebuild),
                             "previous_version": seg.get("selected_version"),
                             **({"user_instruction": user_instruction}
                                if user_instruction else {})},
                     references=refs)
        created.append(r["task"]["task_id"])
    batches = [created[i:i + 6] for i in range(0, len(created), 6)]
    return {"episode": ep, "created": created, "skipped": skipped,
            "superseded": superseded, "batches": batches,
            "regenerate": bool(regenerate or shots),
            "next_batch": [t["task_id"] for t in next_muse_batch(p, ep)]}


def keyframe_action(p: Project, ep: str, seg: str, action: str, *,
                    prompt: str = "", suite: str | None = None, confirm: bool = False) -> dict:
    """关键帧→确认→视频：generate 出关键帧图 / confirm 锁定 / video 以关键帧为首帧生成。"""
    segs, entry = _find_seg(p, ep, seg)
    if action == "generate":
        r = generate(p, ep=ep, suite=suite, kind="image", mode="text_to_image",
                     prompt=prompt or entry.get("prompt") or f"段 {seg} 关键帧",
                     node_type="keyframe", node_id=f"{seg}-keyframe", confirm=confirm)
        path = ((r.get("job") or {}).get("output_path") or
                (p.root / (r.get("task") or {}).get("target", {}).get("path", "")).as_posix())
        entry["keyframe"] = {"path": str(Path(path).relative_to(p.root)) if path and Path(path).is_absolute() else path,
                             "status": "awaiting_confirm", "suite": r.get("suite")}
        _save_segments(p, ep, segs)
        return {"seg": seg, "keyframe": entry["keyframe"], "result": r}
    if action == "confirm":
        if not entry.get("keyframe"):
            raise NodeError("尚无关键帧，先 generate")
        entry["keyframe"]["status"] = "confirmed"
        _save_segments(p, ep, segs)
        return {"seg": seg, "keyframe": entry["keyframe"]}
    if action == "video":
        kf = entry.get("keyframe") or {}
        if kf.get("status") != "confirmed":
            raise NodeError("关键帧未确认，先审图 confirm 再生成视频")
        return generate(p, ep=ep, suite=suite, kind="video", mode="first_frame",
                        prompt=prompt or entry.get("prompt") or f"段 {seg}",
                        node_type="segment", node_id=seg,
                        params={"duration": entry.get("duration", 5), "first_frame": kf["path"]},
                        confirm=confirm)
    raise NodeError(f"未知关键帧动作: {action}")


# ---- 台词轨（调整六）：段目录 台词.json ----

def _dialogue_path(p: Project, ep: str, seg: str) -> Path:
    return p.ep_dir(ep) / "视频" / seg / "台词.json"


def get_dialogue(p: Project, ep: str, seg: str) -> dict:
    f = _dialogue_path(p, ep, seg)
    lines = []
    if f.exists():
        try:
            lines = json.loads(f.read_text(encoding="utf-8")).get("lines", [])
        except ValueError:
            lines = []
    segs = _load_segments(p, ep)
    entry = next((s for s in segs if s["seg"] == seg), {})
    total = round(sum(float(l.get("end", 0)) - float(l.get("start", 0)) for l in lines), 2)
    dur = float(entry.get("duration", 0) or 0)
    return {"episode": ep, "seg": seg, "lines": lines, "total_seconds": total,
            "segment_duration": dur, "overflow": bool(dur and total > dur)}


def save_dialogue(p: Project, ep: str, seg: str, lines: list[dict]) -> dict:
    _find_seg(p, ep, seg)
    clean = []
    for i, l in enumerate(lines, 1):
        clean.append({"index": i, "speaker": str(l.get("speaker", "")),
                      "text": str(l.get("text", "")), "start": float(l.get("start", 0)),
                      "end": float(l.get("end", 0)), "emotion": str(l.get("emotion", "")),
                      "note": str(l.get("note", "")), "voiceover": bool(l.get("voiceover"))})
    f = _dialogue_path(p, ep, seg)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"episode": ep, "seg": seg, "lines": clean},
                            ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return get_dialogue(p, ep, seg)


def export_dubbing(p: Project, ep: str, seg: str, suite: str | None = None) -> dict:
    """逐句配音任务导出：每句一个 voice 节点任务（固定音色按说话人绑定名），带起止/情绪对齐信息。"""
    track = get_dialogue(p, ep, seg)
    tasks = []
    for l in track["lines"]:
        r = generate(p, ep=ep, suite=suite or "muse", kind="voice", mode="tts",
                     prompt=l["text"], node_type="dialogue",
                     node_id=f"{seg}-line{l['index']}", label=f"{l['speaker']} 第{l['index']}句",
                     params={"speaker": l["speaker"], "start": l["start"], "end": l["end"],
                             "emotion": l["emotion"], "voiceover": l["voiceover"],
                             "align": "按 start 对齐混入保留的环境音轨"})
        tasks.append({"index": l["index"], "speaker": l["speaker"],
                      "task_id": (r.get("task") or {}).get("task_id"), "suite": r.get("suite")})
    return {"episode": ep, "seg": seg, "tasks": tasks, "overflow": track["overflow"]}


def selected_clip_path(p: Project, ep: str, shot: str) -> Path | None:
    """剪辑取选定版本：段含该镜且有选定版 → 该版路径；否则 None 走旧产物。"""
    for seg in _load_segments(p, ep):
        if shot in seg.get("shots", []) and seg.get("selected_version"):
            for v in _scan_versions(p, ep, seg):
                if v["selected"] and v["exists"]:
                    return p.root / v["path"]
    return None


_ACTIVE_VIDEO_TASK = ("pending", "claimed", "generating", "written_back", "awaiting_confirm")


def produce_shot_status(p: Project, ep: str, shot: str, prompt_mtime: float = 0.0) -> dict:
    """生产页单镜状态：以段版本登记（selected_version）为准，不只看旧产物文件名。

    队列确认选定新版后 segments.json 的 selected_version 即更新，生产页据此显示
    「已出片 v<n>」；选定旧版且分镜/视频提示词更新 → 「已出片·旧版待重生」；
    有新版任务待确认 → 「新版待确认」；任务待认领/生成中 → 「待认领/生成中」；
    都没有才「待生产」。进行中的镜不再计入待建（needs_build=False），
    避免主按钮把已排队的镜重复算进去。
    """
    seg = next((s for s in _load_segments(p, ep) if shot in s.get("shots", [])), None)
    sel = None
    if seg and seg.get("selected_version"):
        sel = next((v for v in _scan_versions(p, ep, seg)
                    if v["selected"] and v["exists"]), None)
    legacy = p.ep_dir(ep) / "制作成果" / "视频" / f"{shot}.mp4"
    out_path = sel["path"] if sel else (
        legacy.relative_to(p.root).as_posix() if legacy.is_file() else "")
    has_output = bool(out_path)
    prompt_newer = bool(has_output and (
        (seg or {}).get("stale")
        or prompt_mtime > (p.root / out_path).stat().st_mtime + 1))
    node_ids = {shot, (seg or {}).get("seg", "")}
    active = [t for t in list_muse_tasks(p, ep)
              if t.get("kind") == "video"
              and (t.get("node") or {}).get("id") in node_ids
              and t.get("status") in _ACTIVE_VIDEO_TASK]
    _prio = {"awaiting_confirm": 0, "written_back": 0,
             "claimed": 1, "generating": 1, "pending": 2}
    active.sort(key=lambda t: _prio.get(t.get("status"), 3))  # 同级保持新→旧
    task = active[0] if active else None
    tstatus = (task or {}).get("status", "")
    pending_path = ""
    if task and tstatus in ("written_back", "awaiting_confirm"):
        tp = (task.get("target") or {}).get("path", "")
        if tp and (p.root / tp).is_file():
            pending_path = tp
    if tstatus in ("written_back", "awaiting_confirm"):
        status, key = "新版待确认", "awaiting"
    elif tstatus == "pending":
        status, key = "待认领", "generating"
    elif tstatus in ("claimed", "generating"):
        status, key = "生成中", "generating"
    elif has_output and prompt_newer:
        status, key = "已出片·旧版待重生", "stale"
    elif has_output:
        status, key = "已出片", "produced"
    else:
        status, key = "待生产", "pending"
    return {
        "seg": (seg or {}).get("seg", ""),
        "selected_version": sel["version"] if sel else None,
        "selected_path": out_path,
        "tail_frame": (sel or {}).get("tail_frame", ""),
        "has_output": has_output,
        "prompt_newer": prompt_newer,
        "in_progress": bool(task),
        "task_id": (task or {}).get("task_id", ""),
        "task_status": tstatus,
        "pending_version": (task.get("target") or {}).get("version") if task else None,
        "pending_path": pending_path,
        "status": status,
        "status_key": key,
        "needs_build": (not has_output or prompt_newer) and not task,
        "build_reason": ("新版待确认，确认后选定" if key == "awaiting"
                         else "任务已在队列生成中" if task
                         else "未出片" if not has_output
                         else "分镜/提示词已更新，旧版待重生" if prompt_newer
                         else "已出片且未过期"),
    }

# ---- 架构拆分第5d步：素材库尾段搬入 node_materials，转发层保留16名 ----
# MATERIAL_UPLOAD_LIMITS 为同一 dict 对象（monkeypatch setitem 有效）。
from .node_materials import (  # noqa: E402,F401
    MATERIAL_UPLOAD_LIMITS,
    MATERIAL_UPLOAD_MAX_FILES,
    _MEDIA_EXT,
    _reference_appears_in,
    _register_muse_video,
    _save_trash,
    _trash_registry,
    infer_material_reference,
    list_audio,
    list_materials,
    list_trash,
    preview_material_reference,
    reference_material,
    trash_delete,
    trash_restore,
    upload_materials,
)

# ---- 架构拆分第5e步：Muse 队列+阶段任务搬入 node_queue，转发层保留38名 ----
from .node_queue import (  # noqa: E402,F401
    _create_muse_task,
    _is_scene_autofill,
    _is_style_detect,
    _is_autofill_like,
    list_muse_tasks,
    _scene_autofill_result_path,
    _parse_scene_autofill,
    scene_autofill_status,
    create_scene_autofill,
    _style_detect_result_path,
    _parse_style_detect,
    style_detect_status,
    create_style_detect,
    regenerate_asset,
    select_version,
    TASK_STATES,
    _task_file,
    _save_task,
    _blocked_by,
    sync_muse_tasks,
    _restore_missing_media_target,
    muse_task_action,
    next_muse_batch,
    STAGE_LABELS,
    _STAGE_CHAINS,
    _stage_chain,
    _next_stage_id,
    downstream_stages,
    stage_stale_map,
    regen_downstream,
    stage_target_rel,
    _target_baseline,
    _stage_target_changed,
    _stage_inputs,
    _product_drama_brief,
    create_stage_task,
    _confirm_stage_task,
    stage_task_status,
)
