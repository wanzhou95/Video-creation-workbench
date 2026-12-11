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
            "muse_tasks": list_muse_tasks(p, ep),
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
             category: str = "character", name: str = "", character: str = "", look: str = "") -> dict:
    suite = effective_suite(p, ep, suite)
    prompt = _assemble_prompt(prompt, fragments)
    if not prompt.strip():
        raise NodeError("prompt 不能为空")
    if suite == "muse":
        return _create_muse_task(p, ep=ep, kind=kind, mode=mode, prompt=prompt,
                                 node_type=node_type, node_id=node_id, label=label,
                                 params=params or {}, references=references or [],
                                 category=category, name=name, character=character, look=look)
    # A 套：第一期接通参考图/节点文生图；视频/文本单点入口在第二期
    if kind != "image":
        raise NodeError("A 套该节点生成入口在第二期接通；第一期可用 Muse 套建任务，或图片节点文生图")
    if not confirm:
        raise NodeError("A 套生成需 confirm=true（计费闸门）")
    d = asset_dir(p, category, name or node_id or "image", character, look) if name else None
    res = media.run_image(prompt, pid=p.root.name, ep=ep,
                          aspect_ratio=(params or {}).get("aspect_ratio", "9:16"),
                          anchor_label=node_id or None, out_dir=d, node_type=node_type)
    entry = None
    if name and res.get("output_path"):
        entry = register_asset(p, category=category, name=name, file_path=Path(res["output_path"]),
                               version=res.get("version", 1), character=character, look=look, source="api")
    return {"suite": "api", "job": res, "asset": entry}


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
