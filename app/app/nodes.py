"""2.0 节点层：节点聚合 / 文本·分镜节点保存 / 三层参考图资产 / 双套生成入口。

数据源不变（md + 项目目录即数据库），节点只是可视化操作层。
三层资产（方案调整二）：人物（身份）→ 造型（同人不同服装/状态）→ 道具（可绑造型）。
B 套只建 .muse-tasks/ 任务清单并落 media_jobs，不调任何生成 API（队列闭环在第二期）。
"""
from __future__ import annotations

import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import media
from .config import settings
from .project import Project
from .skills import NODE_TEMPLATE_FRAGMENTS

TEXT_DOCS = ("剧本.md", "视觉设定.md", "分镜.md", "图片提示词.md", "视频提示词.md", "剪辑单.md")
SHOT_FIELDS = ("标题", "时长", "运镜", "起点", "动作", "终点", "台词", "输入参考图", "备注")
ASSET_CATEGORIES = ("character", "scene", "prop", "product")
_REF_PREFIX = {"character": "REF-CHAR", "scene": "REF-SCENE", "prop": "REF-PROP", "product": "REF-PROD"}
_IMG_EXT = {".jpg", ".jpeg", ".png", ".webp"}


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


def set_project_suite(p: Project, suite: str) -> str:
    if suite not in ("api", "muse"):
        raise NodeError("suite 只能是 api / muse")
    cfg = json.loads(p.config_path.read_text(encoding="utf-8"))
    cfg["generation_suite"] = suite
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


# ---- 节点聚合 ----

def _field(body: str, key: str) -> str:
    m = re.search(rf"^-\s*\**{re.escape(key)}\**\s*[：:]\s*(.*)$", body, re.M)
    return m.group(1).strip() if m else ""


def aggregate(p: Project, ep: str = "EP001") -> dict:
    ep_dir = p.ep_dir(ep)
    texts = []
    for name in TEXT_DOCS:
        f = ep_dir / name
        texts.append({"type": "text", "id": name, "name": name, "exists": f.exists(),
                      "mtime": int(f.stat().st_mtime) if f.exists() else 0,
                      "content": f.read_text(encoding="utf-8") if f.exists() else ""})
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
            "suite": effective_suite(p, ep), "project_suite": project_suite(p),
            "texts": texts, "shots": shots, "assets": list_assets(p),
            "muse_tasks": sync_muse_tasks(p, ep),
            "capabilities": media.capabilities(),
            "fragments": NODE_TEMPLATE_FRAGMENTS}


# ---- 文本 / 分镜节点保存（白名单 + expected_mtime 乐观锁）----

def _check_mtime(f: Path, expected: int | None) -> None:
    if f.exists() and expected is not None and int(f.stat().st_mtime) != expected:
        raise ConflictError(f"文档已被修改（你看到 {expected}，磁盘 {int(f.stat().st_mtime)}），请刷新后合并")


def save_text(p: Project, ep: str, name: str, content: str, expected_mtime: int | None = None) -> dict:
    if name not in TEXT_DOCS:
        raise NodeError(f"未知文本节点: {name}")
    f = p.ep_dir(ep) / name
    _check_mtime(f, expected_mtime)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(content, encoding="utf-8")
    return {"ok": True, "name": name, "mtime": int(f.stat().st_mtime)}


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
                        f"# {name} · 人物圣经\n\n- 不变特征（脸型/标志痣/发型发色/体型/年龄段/肤色）：\n- 正向提示词块：\n- 负向提示词块：\n- 固定音色（A套）：\n- 固定音色（B套）：\n"))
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
                   character: str = "", look: str = "", source: str = "upload", locked: bool = False) -> dict:
    if category not in ASSET_CATEGORIES:
        raise NodeError(f"未知资产类别: {category}")
    assets = list_assets(p)
    key = (category, name, character, look)
    existing = next((a for a in assets if (a["category"], a["name"], a.get("character", ""), a.get("look", "")) == key), None)
    if existing:
        existing.update(path=file_path.relative_to(p.root).as_posix(), version=version,
                        source=source, locked=locked or existing.get("locked", False),
                        updated_at=time.time())
        entry = existing
    else:
        n = sum(1 for a in assets if a["category"] == category) + 1
        entry = {"ref": f"{_REF_PREFIX[category]}-{n:02d}", "category": category, "name": name,
                 "character": character, "look": look,
                 "path": file_path.relative_to(p.root).as_posix(), "version": version,
                 "source": source, "locked": locked, "updated_at": time.time()}
        assets.append(entry)
    _save_registry(p, assets)
    _skeleton(p, category, name, character, look)
    return entry


def upload_asset(p: Project, data: bytes, filename: str, *, category: str, name: str,
                 character: str = "", look: str = "") -> dict:
    ext = Path(filename or "").suffix.lower()
    if ext not in _IMG_EXT:
        raise NodeError(f"不支持的图片格式: {filename}")
    if len(data) > 30 * 1024 * 1024:
        raise NodeError("文件过大（单张上限 30MB）")
    d = asset_dir(p, category, name, character, look)
    assets = list_assets(p)
    existing = next((a for a in assets if a["category"] == category and a["name"] == name
                     and a.get("character", "") == character and a.get("look", "") == look), None)
    node_id = existing["ref"] if existing else f"{_REF_PREFIX[category]}-{sum(1 for a in assets if a['category'] == category) + 1:02d}"
    path, version = media.versioned_output_path(d, node_id, ext)
    path.write_bytes(data)
    return register_asset(p, category=category, name=name, file_path=path, version=version,
                          character=character, look=look, source="upload")


# ---- 双套节点生成入口 ----

def _assemble_prompt(prompt: str, fragments: list[str] | None) -> str:
    extra = [NODE_TEMPLATE_FRAGMENTS[f] for f in (fragments or []) if f in NODE_TEMPLATE_FRAGMENTS]
    return "。".join([prompt.strip().rstrip("。")] + extra) + ("。" if extra else "")


def generate(p: Project, *, ep: str, suite: str | None, kind: str, mode: str, prompt: str,
             node_type: str = "shot", node_id: str = "", label: str = "",
             params: dict | None = None, references: list[dict] | None = None,
             fragments: list[str] | None = None, confirm: bool = False,
             category: str = "character", name: str = "", character: str = "", look: str = "",
             preview: bool = False) -> dict:
    """节点生成统一入口（第二期）：image/video/voice/text × api/muse，preview 不计费。

    params: provider/model 覆盖、duration/ratio/resolution、first_frame/last_frame、
    dialogue_voice 台词声音开关、chain_prev 尾帧接力上一镜、voice_id。
    """
    suite = effective_suite(p, ep, suite)
    params = dict(params or {})
    dialogue_voice = params.get("dialogue_voice", True)
    if kind == "video" and not dialogue_voice and "no_dialogue_voice" not in (fragments or []):
        fragments = list(fragments or []) + ["no_dialogue_voice"]
    prompt = _assemble_prompt(prompt, fragments)
    if not prompt.strip():
        raise NodeError("prompt 不能为空")
    if preview:
        return _preview(p, ep=ep, suite=suite, kind=kind, mode=mode, prompt=prompt,
                        node_id=node_id, params=params, references=references or [])
    if suite == "muse":
        return _create_muse_task(p, ep=ep, kind=kind, mode=mode, prompt=prompt,
                                 node_type=node_type, node_id=node_id, label=label,
                                 params=params, references=references or [],
                                 category=category, name=name, character=character, look=look)
    if not confirm:
        raise NodeError("A 套生成需 confirm=true（计费闸门）；先 preview 看估价")
    if kind == "image":
        d = asset_dir(p, category, name or node_id or "image", character, look) if name else None
        res = media.run_image(prompt, pid=p.root.name, ep=ep,
                              aspect_ratio=params.get("aspect_ratio", "9:16"),
                              image_model=params.get("model"), provider=params.get("provider"),
                              anchor_label=node_id or None, out_dir=d, node_type=node_type)
        entry = None
        if name and res.get("output_path"):
            entry = register_asset(p, category=category, name=name, file_path=Path(res["output_path"]),
                                   version=res.get("version", 1), character=character, look=look, source="api")
        return {"suite": "api", "job": res, "asset": entry}
    if kind == "voice":
        res = media.run_voice(prompt, pid=p.root.name, ep=ep,
                              voice_id=params.get("voice_id", "male-qn-qingse"),
                              shot=node_id or None, provider=params.get("provider"),
                              model=params.get("model"))
        return {"suite": "api", "job": res}
    if kind == "video":
        first = params.get("first_frame")
        if params.get("chain_prev") and not first:
            first = _chain_first_frame(p, ep, params["chain_prev"])
        spec = media.VideoJobSpec(
            prompt=prompt, duration=int(params.get("duration", 5)),
            ratio=params.get("ratio", "9:16"), resolution=params.get("resolution"),
            provider=params.get("provider"), mode=mode, first_frame=first,
            last_frame=params.get("last_frame"), references=references or [],
            dialogue_voice=bool(dialogue_voice), node_id=node_id or "video")
        return {"suite": "api", "job": media.run_video_spec(p, spec, ep=ep)}
    if kind == "text":
        return {"suite": "api", "text": _run_text(prompt, params)}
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
        model = params.get("model") or (settings.siliconflow_image_model
                                        if (params.get("provider") or settings.image_provider) == "siliconflow"
                                        else settings.minimax_image_model)
        return {"suite": "api", "preview": True, "model": model,
                "provider": params.get("provider") or settings.image_provider,
                "estimated_cost": media.IMAGE_PRICE.get(model, 0)}
    if kind == "voice":
        model = params.get("model") or (settings.siliconflow_speech_model
                                        if (params.get("provider") or settings.speech_provider) == "siliconflow"
                                        else settings.minimax_speech_model)
        price = media.SPEECH_PRICE_PER_1K.get(model, 0)
        return {"suite": "api", "preview": True, "model": model,
                "provider": params.get("provider") or settings.speech_provider,
                "estimated_cost": round(price * len(prompt) / 1000, 6)}
    return {"suite": "api", "preview": True, "model": settings.llm_model, "estimated_cost": None,
            "note": "文本按 token 计费，preview 不估价"}


def _run_text(prompt: str, params: dict) -> str:
    from .llm import LLMClient
    client = LLMClient(settings.llm_api_key, settings.llm_base_url,
                       params.get("model") or settings.llm_model,
                       fallback_api_key=settings.llm_fallback_api_key,
                       fallback_base_url=settings.llm_fallback_base_url,
                       fallback_model=settings.llm_fallback_model)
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


def _create_muse_task(p: Project, *, ep: str, kind: str, mode: str, prompt: str, node_type: str,
                      node_id: str, label: str, params: dict, references: list[dict],
                      category: str, name: str, character: str, look: str) -> dict:
    task_id = f"MT-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:6]}"
    ext = {"video": ".mp4", "image": ".png", "voice": ".mp3", "text": ".md"}.get(kind, ".bin")
    if kind == "image" and name:
        d = asset_dir(p, category, name, character, look)
        assets = list_assets(p)
        existing = next((a for a in assets if a["category"] == category and a["name"] == name
                         and a.get("character", "") == character and a.get("look", "") == look), None)
        nid = existing["ref"] if existing else f"{_REF_PREFIX[category]}-{sum(1 for a in assets if a['category'] == category) + 1:02d}"
        target, version = media.versioned_output_path(d, nid, ext)
        # versioned_output_path 只算号不落文件；任务未回写前不占位，清单里记录目标
        target_rel, node_id = target.relative_to(p.root).as_posix(), node_id or nid
    else:
        sub = {"video": "制作成果/视频", "image": "制作成果/图片", "voice": "制作成果/语音"}.get(kind, "制作成果")
        d = p.ep_dir(ep) / sub
        target, version = media.versioned_output_path(d, node_id or task_id, ext)
        target_rel = target.relative_to(p.root).as_posix()
    task_dir = p.ep_dir(ep) / ".muse-tasks"
    task_dir.mkdir(parents=True, exist_ok=True)
    manifest = {
        "task_id": task_id, "suite": "muse", "kind": kind, "mode": mode,
        "project": p.root.name, "episode": ep,
        "node": {"type": node_type, "id": node_id, "label": label or name},
        "asset": {"category": category, "name": name, "character": character, "look": look} if name else None,
        "prompt": prompt, "negative_prompt": params.pop("negative_prompt", ""),
        "params": params, "references": references,
        "dialogue_voice": params.get("dialogue_voice", True),
        "chain_prev": params.get("chain_prev", ""),
        "blocked_by": _blocked_by(p, ep, params.get("chain_prev", "")),
        "stale": False, "history": [],
        "target": {"path": target_rel, "version": version},
        "status": "pending",
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "result": None,
    }
    task_file = task_dir / f"{task_id}.json"
    task_file.write_text(json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    media._record_job(id=task_id, pid=p.root.name, ep=ep, shot=node_id or task_id,
                      provider="muse", model=f"muse-{kind}", seconds=0, price=0, cost=0,
                      status="pending", suite="muse", version=version, node_type=node_type,
                      node_id=node_id, task_file=task_file.relative_to(p.root).as_posix(),
                      params_json=json.dumps(params, ensure_ascii=False),
                      output_path=str(p.root / target_rel), created_at=time.time())
    return {"suite": "muse", "task": manifest}


def list_muse_tasks(p: Project, ep: str = "EP001") -> list[dict]:
    d = p.ep_dir(ep) / ".muse-tasks"
    if not d.exists():
        return []
    out = []
    for f in sorted(d.glob("*.json")):
        try:
            out.append(json.loads(f.read_text(encoding="utf-8")))
        except (ValueError, OSError):
            continue
    return out


def select_version(p: Project, ref: str, version: int) -> dict:
    assets = list_assets(p)
    entry = next((a for a in assets if a["ref"] == ref), None)
    if not entry:
        raise NodeError(f"资产不存在: {ref}")
    entry["selected_version"] = version
    entry["locked"] = True
    _save_registry(p, assets)
    return entry


# ---- Muse 队列闭环（第二期）：状态机 + 链依赖 + 回写同步 + 选定 ----

TASK_STATES = ("pending", "claimed", "generating", "written_back",
               "awaiting_confirm", "done", "failed", "cancelled")


def _task_file(p: Project, ep: str, task_id: str) -> Path:
    return p.ep_dir(ep) / ".muse-tasks" / f"{task_id}.json"


def _save_task(p: Project, ep: str, task: dict) -> dict:
    f = _task_file(p, ep, task["task_id"])
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(task, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return task


def _blocked_by(p: Project, ep: str, chain_prev: str) -> str:
    """链依赖：上一镜有未 done 的 Muse 任务时，本任务 blocked_by 它（串行）。"""
    if not chain_prev:
        return ""
    for t in list_muse_tasks(p, ep):
        if (t.get("node") or {}).get("id") == chain_prev and t.get("status") not in ("done", "cancelled"):
            return t["task_id"]
    return ""


def sync_muse_tasks(p: Project, ep: str = "EP001") -> list[dict]:
    """扫描任务清单同步状态：目标文件已回写 → awaiting_confirm（视频抽尾帧）。

    claimable 计算：pending 且 blocked_by 任务已 done（或无依赖）。
    """
    tasks = list_muse_tasks(p, ep)
    by_id = {t["task_id"]: t for t in tasks}
    for t in tasks:
        target = (t.get("target") or {}).get("path", "")
        if t.get("status") in ("pending", "claimed", "generating", "written_back") \
                and target and (p.root / target).is_file():
            t["status"] = "awaiting_confirm"
            t["result"] = {"path": target, "version": (t.get("target") or {}).get("version")}
            if t.get("kind") == "video":
                tail = media.extract_tail_frame(p.root / target)
                if tail:
                    t["result"]["tail_frame"] = tail.relative_to(p.root).as_posix()
            _save_task(p, ep, t)
            try:
                media._update_job(t["task_id"], status="awaiting_confirm",
                                  output_path=str(p.root / target))
            except Exception:  # noqa: BLE001 任务行缺失不阻断同步
                pass
        dep = by_id.get(t.get("blocked_by") or "")
        t["claimable"] = t.get("status") == "pending" and (dep is None or dep.get("status") == "done")
    return tasks


def muse_task_action(p: Project, ep: str, task_id: str, action: str) -> dict:
    """队列动作：claim/release/retry/cancel/fail/confirm（选定版本+下游 stale）。"""
    tasks = {t["task_id"]: t for t in sync_muse_tasks(p, ep)}
    t = tasks.get(task_id)
    if not t:
        raise NodeError(f"Muse 任务不存在: {task_id}")
    st = t.get("status")
    def move(new):
        t.setdefault("history", []).append(
            {"from": st, "to": new, "at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds")})
        t["status"] = new
        return _save_task(p, ep, t)
    if action == "claim":
        if st != "pending":
            raise NodeError(f"任务状态 {st} 不可认领")
        if not t.get("claimable"):
            raise NodeError(f"任务被 {t.get('blocked_by')} 阻塞（尾帧接力链串行），等上一镜完成")
        return move("claimed")
    if action == "generating":
        if st != "claimed":
            raise NodeError(f"任务状态 {st} 不可转 generating")
        return move("generating")
    if action == "release":
        if st not in ("claimed", "generating"):
            raise NodeError(f"任务状态 {st} 不可释放")
        return move("pending")
    if action == "retry":
        if st not in ("failed", "cancelled"):
            raise NodeError(f"任务状态 {st} 不可重试")
        return move("pending")
    if action == "cancel":
        if st in ("done",):
            raise NodeError("已完成任务不可取消")
        return move("cancelled")
    if action == "fail":
        return move("failed")
    if action == "confirm":
        if st not in ("awaiting_confirm", "written_back"):
            raise NodeError(f"任务状态 {st} 不可确认选定（需先回写产物）")
        move("done")
        try:
            media._update_job(task_id, status="succeeded", selected=1)
        except Exception:  # noqa: BLE001
            pass
        asset = t.get("asset")
        if asset and t.get("kind") == "image":
            register_asset(p, category=asset["category"], name=asset["name"],
                           file_path=p.root / t["target"]["path"],
                           version=t["target"].get("version", 1),
                           character=asset.get("character", ""), look=asset.get("look", ""),
                           source="muse")
        # 版本联动：下游链任务首帧过期标记（不自动连锁重生）
        node_id = (t.get("node") or {}).get("id")
        for other in tasks.values():
            if other.get("chain_prev") == node_id and other.get("status") not in ("done", "cancelled"):
                other["stale"] = True
                _save_task(p, ep, other)
        return t
    raise NodeError(f"未知队列动作: {action}")


def next_muse_batch(p: Project, ep: str = "EP001", limit: int = 6) -> list[dict]:
    """下一批可认领任务（链内串行由 blocked_by 保证，链间并行凑满一批）。"""
    return [t for t in sync_muse_tasks(p, ep) if t.get("claimable")][:limit]
