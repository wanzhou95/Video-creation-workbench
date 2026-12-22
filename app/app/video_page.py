"""/video 项目化视频生成页（2026-12-16 用户要求）：独立路由、独立存储。

页面只有三块：项目列表、项目图片管理、逐段视频生成。提示词里写
「图1=C01」或直接写图片名/编码，生成时自动挂项目图片作参考图。

存储（不污染现有工作室 projects/）：app/data/video_projects/<id>/
  project.json   项目元数据（owner 账号隔离）
  segments.json  段记录（提示词/模型/状态/平台任务 id/成片登记）
  images/        项目参考图片（文件名即资产名）
  videos/        生成成片 <段id>_vN.mp4
  .muse-tasks/  Muse ¥0 队列任务（巡检按目录名全树扫描回写）
软删项目移入 video_projects/.trash/，可恢复、不真删。

计费纪律与全站一致：preview 只估价不扣费；generate 必须 confirm，
付费权限闸门在 main 层；提交成功立即持久化平台任务 id，重启后
只轮询恢复（绝不重提）；状态不明（已提交无平台 id）拦截重生，
须人工核对后解除。Muse 走队列巡检回写，¥0。
密钥只从 settings 读，绝不落盘。
"""
from __future__ import annotations

import json
import re
import shutil
import threading
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from . import create_video, pd_segments, pd_video, provider_errors, video_concurrency  # 拆分7a直引
from .config import settings

_LOCK = threading.Lock()
IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
ASPECTS = create_video.ASPECTS
ACTIVE = ("queued", "generating")
MODEL = "seedance-2.5"   # /video 只用 Seedance 2.5（Ciyuan），用户 2026-12-16 定版
MODEL_LABEL = "Seedance 2.5（Ciyuan）"


class NotFoundError(ValueError):
    """项目/段不存在或无权访问（统一口径防枚举）。"""


class ConflictError(ValueError):
    """生成中/状态不明重复提交（防二次扣费）。"""


# ------------------------------------------------------------------ 存储
def root_dir() -> Path:
    return settings.app_data_dir / "video_projects"


def _proj_dir(pid: str) -> Path:
    if not re.fullmatch(r"[A-Za-z0-9][A-Za-z0-9_-]{0,63}", pid or ""):
        raise NotFoundError("项目不存在")
    return root_dir() / pid


def _read_json(f: Path, default):
    try:
        return json.loads(f.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return default


def _write_json(f: Path, data) -> None:
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(f.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    tmp.replace(f)


def _meta(pid: str) -> dict | None:
    f = _proj_dir(pid) / "project.json"
    if not f.is_file():
        return None
    meta = _read_json(f, None)
    return meta if isinstance(meta, dict) else None


def _can(user: dict, meta: dict) -> bool:
    return user.get("role") == "admin" or \
        bool(meta.get("owner")) and meta.get("owner") == user.get("username")


def get_project(user: dict, pid: str) -> dict:
    meta = _meta(pid)
    if not meta or not _can(user, meta):
        raise NotFoundError("项目不存在")
    return meta


def _segments(pid: str) -> list[dict]:
    data = _read_json(_proj_dir(pid) / "segments.json", [])
    return data if isinstance(data, list) else []


def _save_segments(pid: str, segs: list[dict]) -> None:
    _write_json(_proj_dir(pid) / "segments.json", segs)


def _update_segment(pid: str, sid: str, **fields) -> dict:
    with _LOCK:
        segs = _segments(pid)
        for s in segs:
            if s["id"] == sid:
                s.update(fields)
                s["updated_at"] = time.time()
                _save_segments(pid, segs)
                return dict(s)
    raise NotFoundError("段不存在")


def _image_files(pid: str) -> list[Path]:
    d = _proj_dir(pid) / "images"
    if not d.is_dir():
        return []
    return sorted((f for f in d.iterdir()
                   if f.is_file() and f.suffix.lower() in IMAGE_EXTS),
                  key=lambda f: f.name.lower())


def list_projects(user: dict) -> list[dict]:
    base = root_dir()
    out = []
    if base.is_dir():
        for d in sorted(base.iterdir(), key=lambda x: x.name):
            if not d.is_dir() or d.name.startswith("."):
                continue
            meta = _meta(d.name)
            if not meta or not _can(user, meta):
                continue
            segs = _segments(d.name)
            out.append({**meta,
                        "image_count": len(_image_files(d.name)),
                        "segment_count": len(segs),
                        "done_count": sum(1 for s in segs
                                          if s.get("status") == "succeeded")})
    return sorted(out, key=lambda m: m.get("updated_at", 0), reverse=True)


def create_project(user: dict, title: str, aspect: str = "9:16") -> dict:
    title = (title or "").strip()
    if not title:
        raise ValueError("先填项目名称")
    if aspect not in ASPECTS:
        raise ValueError(f"不支持的比例: {aspect}")
    pid = "vp-" + uuid.uuid4().hex[:10]
    meta = {"id": pid, "title": title[:80], "aspect": aspect,
            "owner": user.get("username") or "",
            "created_at": time.time(), "updated_at": time.time()}
    d = _proj_dir(pid)
    (d / "images").mkdir(parents=True, exist_ok=True)
    (d / "videos").mkdir(parents=True, exist_ok=True)
    _write_json(d / "project.json", meta)
    _save_segments(pid, [])
    return meta


def update_project(user: dict, pid: str, *, title: str | None = None,
                   aspect: str | None = None) -> dict:
    meta = get_project(user, pid)
    if title is not None:
        if not title.strip():
            raise ValueError("项目名称不能为空")
        meta["title"] = title.strip()[:80]
    if aspect is not None:
        if aspect not in ASPECTS:
            raise ValueError(f"不支持的比例: {aspect}")
        meta["aspect"] = aspect
    meta["updated_at"] = time.time()
    _write_json(_proj_dir(pid) / "project.json", meta)
    return meta


def delete_project(user: dict, pid: str) -> dict:
    """软删：整目录移入 .trash（可恢复），不真删文件。"""
    get_project(user, pid)
    trash = root_dir() / ".trash"
    trash.mkdir(parents=True, exist_ok=True)
    dest = trash / f"{pid}_{datetime.now():%Y%m%d-%H%M%S}"
    shutil.move(str(_proj_dir(pid)), str(dest))
    return {"ok": True, "id": pid, "trash": dest.name, "recoverable": True}


# ------------------------------------------------------------------ 图片
def _safe_image_name(name: str) -> str:
    name = Path(name or "").name.strip()
    name = "".join(c for c in name if c not in '<>:"/\\|?*' and ord(c) >= 32)
    if not name or Path(name).suffix.lower() not in IMAGE_EXTS:
        raise ValueError(f"不支持的图片文件名: {name or '(空)'}"
                         "（jpg/jpeg/png/webp）")
    return name


def list_images(user: dict, pid: str) -> list[dict]:
    get_project(user, pid)
    return [{"name": f.name, "size": f.stat().st_size,
             "mtime": int(f.stat().st_mtime)} for f in _image_files(pid)]


def upload_images(user: dict, pid: str, files: list[tuple[str, bytes]],
                  overwrite: bool = False) -> dict:
    get_project(user, pid)
    if not files:
        raise ValueError("先选择要上传的图片")
    d = _proj_dir(pid) / "images"
    d.mkdir(parents=True, exist_ok=True)
    saved, conflicts = [], []
    for name, data in files:
        safe = _safe_image_name(name)
        if not data:
            raise ValueError(f"图片为空文件: {safe}")
        if (d / safe).exists() and not overwrite:
            conflicts.append(safe)
            continue
        (d / safe).write_bytes(data)
        saved.append(safe)
    if conflicts and not saved:
        raise ConflictError(f"同名图片已存在: {'、'.join(conflicts)}"
                            "（确认覆盖后重新上传）")
    return {"saved": saved, "conflicts": conflicts,
            "images": list_images(user, pid)}


def rename_image(user: dict, pid: str, name: str, new_name: str) -> dict:
    get_project(user, pid)
    src = _proj_dir(pid) / "images" / _safe_image_name(name)
    if not src.is_file():
        raise NotFoundError("图片不存在")
    dst_name = _safe_image_name(new_name)
    dst = src.parent / dst_name
    if dst.exists() and dst.resolve() != src.resolve():
        raise ConflictError(f"同名图片已存在: {dst_name}")
    src.rename(dst)
    # 段里已挂载的引用同步改名，避免挂图失效
    with _LOCK:
        segs = _segments(pid)
        changed = False
        for s in segs:
            refs = [dst_name if r == src.name else r
                    for r in s.get("refs") or []]
            if refs != (s.get("refs") or []):
                s["refs"] = refs
                changed = True
        if changed:
            _save_segments(pid, segs)
    return {"ok": True, "name": dst_name, "images": list_images(user, pid)}


def delete_image(user: dict, pid: str, name: str) -> dict:
    """删图移入项目 .trash（可找回），段引用保留并在预览时报缺图。"""
    get_project(user, pid)
    src = _proj_dir(pid) / "images" / _safe_image_name(name)
    if not src.is_file():
        raise NotFoundError("图片不存在")
    trash = _proj_dir(pid) / ".trash"
    trash.mkdir(parents=True, exist_ok=True)
    shutil.move(str(src), str(trash / f"{datetime.now():%H%M%S}_{src.name}"))
    return {"ok": True, "images": list_images(user, pid)}


def image_path(user: dict, pid: str, name: str) -> Path:
    get_project(user, pid)
    f = _proj_dir(pid) / "images" / _safe_image_name(name)
    if not f.is_file():
        raise NotFoundError("图片不存在")
    return f


# ------------------------------------------------------------------ 挂图匹配
_UPLOAD_ITEM = re.compile(
    r"(?:图|图片)\s*(\d+)\s*=\s*`?([^\s`、，,（(]+)`?"
    r"\s*(?:[（(]([^）)]*)[）)])?")
_CODE = re.compile(r"\b([A-Za-z]{1,3}\d{1,3})\b")


def _resolve_token(token: str, images: list[str]) -> str | None:
    """token（文件名/主名/编码 C01/名字）→ 项目图片文件名。"""
    token = (token or "").strip().strip("`")
    if not token:
        return None
    low = token.lower()
    for img in images:                       # 完整文件名
        if img.lower() == low:
            return img
    for img in images:                       # 主名（C01_张佳琳 / C01）
        if Path(img).stem.lower() == low:
            return img
    for img in images:                       # 编码前缀（C01 → C01_张佳琳.jpg）
        stem = Path(img).stem
        if stem.lower().startswith(low + "_") or stem.lower() == low:
            return img
    for img in images:                       # 名字部分（张佳琳 → C01_张佳琳.jpg）
        stem = Path(img).stem
        name_part = stem.split("_", 1)[1] if "_" in stem else stem
        if name_part == token or stem.endswith("_" + token):
            return img
    return None


def match_refs(prompt: str, images: list[str]) -> dict:
    """提示词 → 将挂载的项目图片 + 缺图警告。

    规则：①「上传素材：图1=C01、图2=S01」声明按图号顺序挂；
    ②提示词直接写图片文件名/主名/编码（C01）/名字（张佳琳）自动挂；
    ③声明了但项目里没有的图报缺图；④正文引用图N但无声明也无
    任何挂图时警告图号无对应图片。
    """
    prompt = prompt or ""
    refs: list[str] = []
    missing: list[str] = []
    declared: dict[int, str] = {}
    for n, token, _name in _UPLOAD_ITEM.findall(prompt):
        declared[int(n)] = token
    for n in sorted(declared):
        hit = _resolve_token(declared[n], images)
        if hit:
            if hit not in refs:
                refs.append(hit)
        elif declared[n] not in missing:
            missing.append(declared[n])
    # 直接提及：按图片在提示词中出现位置排序补挂
    hits = []
    for img in images:
        if img in refs:
            continue
        stem = Path(img).stem
        name_part = stem.split("_", 1)[1] if "_" in stem else ""
        code = stem.split("_", 1)[0] if "_" in stem else stem
        pos = -1
        for needle in (img, stem, name_part):
            if needle and len(needle) >= 2:
                p = prompt.find(needle)
                if p >= 0:
                    pos = p if pos < 0 else min(pos, p)
        if pos < 0 and re.fullmatch(r"[A-Za-z]{1,3}\d{1,3}", code or ""):
            m = re.search(r"(?<![A-Za-z0-9])" + re.escape(code) +
                          r"(?![A-Za-z0-9])", prompt)
            if m:
                pos = m.start()
        if pos >= 0:
            hits.append((pos, img))
    for _pos, img in sorted(hits):
        refs.append(img)
    warnings = []
    if missing:
        warnings.append("缺图（项目图片里没有）: " + "、".join(missing) +
                        "，先在上方上传同名/同编码图片，或改提示词")
    cited = {int(n) for n in re.findall(r"(?:图|图片)\s*(\d+)", prompt)}
    undeclared = sorted(cited - set(declared))
    if undeclared and not refs:
        warnings.append("提示词引用了" +
                        "、".join(f"图{n}" for n in undeclared) +
                        "但没声明对应图片：在提示词里加一行"
                        "「上传素材：图1=C01」或直接写图片名/编码")
    return {"refs": refs, "missing": missing, "warnings": warnings,
            "declared": {str(k): v for k, v in declared.items()}}


# ------------------------------------------------------------------ 预览/校验
def _model_key(model: str) -> str:
    key = (model or MODEL).strip().lower()
    if key != MODEL:
        raise ValueError(
            f"/video 只支持 {MODEL_LABEL}，不支持模型 {key}；"
            "旧模型草稿段请点「编辑」保存或生成时确认迁移到 "
            f"{MODEL_LABEL}，不会静默换模型扣费")
    return MODEL


def preview(user: dict, pid: str, *, prompt: str, model: str,
            duration: float, resolution: str, aspect: str = "") -> dict:
    meta = get_project(user, pid)
    model = _model_key(model)
    spec = create_video.CREATE_MODELS[model]
    aspect = aspect or meta.get("aspect") or "9:16"
    if aspect not in ASPECTS:
        raise ValueError(f"不支持的比例: {aspect}")
    if aspect not in pd_video.CIYUAN_ASPECTS:
        raise ValueError(f"Seedance 2.5（Ciyuan）不支持比例 {aspect}"
                         f"（可用: {'/'.join(pd_video.CIYUAN_ASPECTS)}）")
    res = (resolution or pd_video.default_resolution(model)).upper()
    if res not in spec["resolutions"]:
        raise ValueError(f"{spec['label']} 不支持分辨率 {resolution}"
                         f"（可用: {spec['resolutions']}）")
    dur = float(duration or 0)
    if dur < spec["duration_min"] or dur > spec["duration_max"]:
        raise ValueError(f"{spec['label']} 时长须 "
                         f"{spec['duration_min']}–{spec['duration_max']} 秒")
    images = [f.name for f in _image_files(pid)]
    matched = match_refs(prompt, images)
    refs, warnings = matched["refs"], list(matched["warnings"])
    if len(refs) > spec["ref_image_max"]:
        warnings.append(f"参考图 {len(refs)} 张超 {spec['label']} 上限 "
                        f"{spec['ref_image_max']} 张，超出的不传入: "
                        + "、".join(refs[spec["ref_image_max"]:]))
        refs = refs[:spec["ref_image_max"]]
    price = pd_video.segment_price(model, dur, res)
    unit, cost, estimated = (price["unit_price_per_second"],
                             price["cost"], price["estimated"])
    ready, hint = create_video._ready(
        model, meta.get("owner") or (user or {}).get("username") or "")
    return {"model": model, "label": spec["label"], "duration": dur,
            "resolution": res, "aspect": aspect, "refs": refs,
            "missing": matched["missing"], "warnings": warnings,
            "unit_price_per_second": unit, "estimated_cost": cost,
            "price_estimated": estimated, "ready": ready, "hint": hint,
            "platform_seconds": price["platform_seconds"],
            "duration_note": price["duration_note"],
            "resolutions": spec["resolutions"],
            "duration_min": spec["duration_min"],
            "duration_max": spec["duration_max"]}


# ------------------------------------------------------------------ 段 CRUD
def _seg_view(pid: str, seg: dict) -> dict:
    seg = _sync_muse(pid, dict(seg))
    started = seg.get("started_at") or 0
    seg["elapsed_seconds"] = max(0, int(time.time() - started)) \
        if started and seg.get("status") in ACTIVE else 0
    seg["has_output"] = bool(seg.get("output")) and \
        (_proj_dir(pid) / seg["output"]).is_file()
    seg["legacy_model"] = seg.get("model") != MODEL
    if seg["legacy_model"]:
        seg["model_notice"] = (
            f"旧模型段（{seg.get('model')}）：/video 现在只用 {MODEL_LABEL}。"
            + ("已完成成片不受影响；重新生成前会先确认迁移并按新模型计费。"
               if seg.get("status") == "succeeded" else
               "点「编辑」保存或生成时确认迁移后才会按新模型计费，"
               "不会静默换模型。"))
    else:
        seg["model_notice"] = ""
    return seg


def project_detail(user: dict, pid: str) -> dict:
    meta = get_project(user, pid)
    return {"project": meta, "images": list_images(user, pid),
            "segments": [_seg_view(pid, s) for s in _segments(pid)]}


def create_segment(user: dict, pid: str, *, prompt: str, title: str = "",
                   model: str = MODEL, duration: float = 10,
                   resolution: str = "", aspect: str = "") -> dict:
    if not (prompt or "").strip():
        raise ValueError("先粘贴本段提示词")
    pv = preview(user, pid, prompt=prompt, model=model, duration=duration,
                 resolution=resolution, aspect=aspect)
    seg = {"id": "seg-" + uuid.uuid4().hex[:8],
           "title": (title or "").strip()[:80], "prompt": prompt.strip(),
           "model": pv["model"], "duration": pv["duration"],
           "resolution": pv["resolution"], "aspect": pv["aspect"],
           "refs": pv["refs"], "missing": pv["missing"],
           "warnings": pv["warnings"], "estimated_cost": pv["estimated_cost"],
           "status": "draft", "output": "", "version": 0, "error": "",
           "provider_task_id": "", "provider_status": "", "phase": "",
           "charged": False, "refund_state": "", "task_id": "",
           "started_at": 0, "created_at": time.time(),
           "updated_at": time.time()}
    with _LOCK:
        segs = _segments(pid)
        segs.append(seg)
        _save_segments(pid, segs)
    return _seg_view(pid, seg)


def _get_segment(pid: str, sid: str) -> dict:
    for s in _segments(pid):
        if s["id"] == sid:
            return s
    raise NotFoundError("段不存在")


def update_segment(user: dict, pid: str, sid: str, **fields) -> dict:
    get_project(user, pid)
    seg = _get_segment(pid, sid)
    if seg.get("status") in ACTIVE:
        raise ConflictError("本段正在生成，生成完再改")
    merged = {**seg, **{k: v for k, v in fields.items() if v is not None}}
    pv = preview(user, pid, prompt=merged["prompt"], model=merged["model"],
                 duration=merged["duration"],
                 resolution=merged["resolution"], aspect=merged["aspect"])
    return _seg_view(pid, _update_segment(
        pid, sid, title=(merged.get("title") or "")[:80],
        prompt=merged["prompt"].strip(), model=pv["model"],
        duration=pv["duration"], resolution=pv["resolution"],
        aspect=pv["aspect"], refs=pv["refs"], missing=pv["missing"],
        warnings=pv["warnings"], estimated_cost=pv["estimated_cost"],
        status="draft", error=""))


def delete_segment(user: dict, pid: str, sid: str) -> dict:
    get_project(user, pid)
    seg = _get_segment(pid, sid)
    if seg.get("status") in ACTIVE:
        raise ConflictError("本段正在生成，不能删除")
    if seg.get("status") == "unknown":
        raise ConflictError("本段上次提交状态不明（可能已扣费），"
                            "先核对平台并解除拦截再删除")
    out = _proj_dir(pid) / seg["output"] if seg.get("output") else None
    if out and out.is_file():
        trash = _proj_dir(pid) / ".trash"
        trash.mkdir(parents=True, exist_ok=True)
        shutil.move(str(out), str(trash / out.name))
    with _LOCK:
        _save_segments(pid, [s for s in _segments(pid) if s["id"] != sid])
    return {"ok": True, "id": sid}


def batch_parse(user: dict, pid: str, *, text: str, model: str = MODEL,
                resolution: str = "", aspect: str = "") -> dict:
    """整份段提示词自动拆段（复用③解析器，含纯文本格式）→ 逐段建草稿。"""
    get_project(user, pid)
    parsed = pd_segments.parse_segment_prompts(text or "")
    if not parsed["segments"]:
        raise ValueError("解析不到段落：" + (parsed.get("diagnosis") or "") +
                         "（" + pd_segments.SEGMENT_FORMAT_HINT + "）")
    created, errors = [], []
    for s in parsed["segments"]:
        prompt = s["prompt"]
        if s["uploads"]:
            decl = "、".join(f"图{u['n']}={u.get('code') or u['file']}"
                             for u in s["uploads"])
            prompt = f"上传素材：{decl}\n{prompt}"
        if parsed["negative"] and parsed["negative"] not in prompt:
            prompt += f"\n负向清单：{parsed['negative']}"
        try:
            created.append(create_segment(
                user, pid, prompt=prompt, title=s.get("title") or s["label"],
                model=model, duration=s["duration"] or 10,
                resolution=resolution, aspect=aspect))
        except ValueError as e:
            errors.append(f"{s['label']}: {e}")
    return {"created": created, "errors": errors,
            "total_seconds": parsed["total_seconds"],
            "detail": project_detail(user, pid)}


# ------------------------------------------------------------------ 生成
def _repo_rel(path: Path) -> str:
    return path.resolve().relative_to(
        settings.app_data_dir.parent.parent.resolve()).as_posix()


def _next_output(pid: str, seg: dict) -> tuple[Path, int]:
    version = int(seg.get("version") or 0) + 1
    out = _proj_dir(pid) / "videos" / f"{seg['id']}_v{version}.mp4"
    while out.exists():
        version += 1
        out = _proj_dir(pid) / "videos" / f"{seg['id']}_v{version}.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    return out, version


def _create_muse_task(pid: str, seg: dict, out: Path) -> dict:
    home = _proj_dir(pid)
    task_id = f"MT-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:6]}"
    refs = [{"path": _repo_rel(home / "images" / name),
             "role": "reference_image", "label": f"图{i + 1} {name}"}
            for i, name in enumerate(seg["refs"])]
    manifest = {
        "task_id": task_id, "suite": "muse", "kind": "video",
        "mode": "reference_to_video" if refs else "text_to_video",
        "project": "__video__", "episode": "",
        "node": {"type": "video_page", "id": seg["id"],
                 "label": f"/video 段 {seg.get('title') or seg['id']}"},
        "asset": None, "prompt": seg["prompt"],
        "generation_instruction": (
            f"/video 项目化视频生成（项目 {pid}）：按提示词生成约 "
            f"{seg['duration']} 秒、{seg['aspect']} 画幅视频，写回 "
            "target.path（仓库相对路径）；参考图在 references"
            "（仓库相对路径），图号与提示词「图N」对应。"),
        "skill_refs": create_video.SKILL_REFS["video"],
        "aspect_ratio": seg["aspect"], "negative_prompt": "", "style": None,
        "params": {"duration": seg["duration"],
                   "aspect_ratio": seg["aspect"],
                   "video_project_id": pid, "segment_id": seg["id"]},
        "references": refs, "dialogue_voice": True, "chain_prev": "",
        "continuous_with_prev": False, "first_frame_source": "",
        "blocked_by": "", "stale": False, "history": [],
        "target": {"path": _repo_rel(out), "version": seg["version"]},
        "status": "pending",
        "created_at": datetime.now(timezone.utc).astimezone()
        .isoformat(timespec="seconds"),
        "result": None,
    }
    d = home / ".muse-tasks"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{task_id}.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    return manifest


def _sync_muse(pid: str, seg: dict) -> dict:
    if seg.get("model") != "muse" or not seg.get("task_id") \
            or seg.get("status") not in ACTIVE:
        return seg
    f = _proj_dir(pid) / ".muse-tasks" / f"{seg['task_id']}.json"
    task = _read_json(f, None)
    if not isinstance(task, dict):
        return seg
    st = task.get("status") or ""
    out = _proj_dir(pid) / seg["output"] if seg.get("output") else None
    if st in ("written_back", "awaiting_confirm", "done") and out \
            and out.is_file():
        return _update_segment(pid, seg["id"], status="succeeded",
                               phase="", error="")
    if st in ("failed", "cancelled"):
        return _update_segment(
            pid, seg["id"], status="failed", phase="",
            error=str((task.get("result") or {}).get("error")
                      or "Muse 任务失败，可重新生成"))
    return seg


def _progress(pid: str, sid: str):
    def cb(**kw):
        fields = {}
        if kw.get("phase"):
            fields["phase"] = kw["phase"]
        if kw.get("provider_task_id"):
            fields["provider_task_id"] = str(kw["provider_task_id"])
            fields["charged"] = True
        if kw.get("provider_status"):
            fields["provider_status"] = str(kw["provider_status"])
        if kw.get("charged"):
            fields["charged"] = True
        for _k in ("account", "key_label", "key_id", "key_source",
                   "key_fingerprint"):
            if kw.get(_k):
                fields[_k] = str(kw[_k])
        if kw.get("cost_points") not in (None, ""):
            try:
                fields["estimated_cost"] = float(kw["cost_points"])
            except (TypeError, ValueError):
                pass
        if kw.get("refunded") not in (None, "", "0", "false", "False", False):
            fields["refund_state"] = "refunded"
        if fields:
            try:
                _update_segment(pid, sid, **fields)
            except Exception:
                pass
    return cb


def _run_paid(pid: str, seg: dict, out: Path, client=None) -> None:
    """付费生成（confirm 后后台线程）：提交→持久化平台 id→轮询→下载。"""
    model = seg["model"]
    image_paths = [_proj_dir(pid) / "images" / n for n in seg["refs"]]
    cb = _progress(pid, seg["id"])
    cb(phase="submitting", provider_status="")
    if model == "minimax-h3":
        from . import media
        from .project import Project
        root = _proj_dir(pid) / "_h3" / seg["id"]
        (root / "剧集" / "EP001" / "inputs").mkdir(parents=True, exist_ok=True)
        cfg = root / "short-drama.json"
        if not cfg.is_file():
            cfg.write_text(json.dumps(
                {"title": "/video", "aspect_ratio": seg["aspect"]},
                ensure_ascii=False), encoding="utf-8")
        first = ""
        if image_paths:
            dst = root / "剧集" / "EP001" / "inputs" / image_paths[0].name
            shutil.copyfile(image_paths[0], dst)
            first = f"inputs/{image_paths[0].name}"
        spec = media.VideoJobSpec(
            prompt=seg["prompt"], duration=int(round(seg["duration"])),
            ratio=seg["aspect"], resolution=seg["resolution"],
            provider="minimax-h3",
            mode="first_frame" if first else "text_to_video",
            first_frame=first or None, node_id=seg["id"])
        job = media.run_video_spec(Project(root), spec)
        src = Path(job["output_path"])
        if src.resolve() != out.resolve():
            out.write_bytes(src.read_bytes())
        return
    import httpx
    client = client or httpx.Client(timeout=120)
    spec = pd_video.model_spec(model)
    if spec["provider"] == "dashscope":
        if not settings.wan3_configured:
            raise ValueError("DASHSCOPE_API_KEY 未配置（填 app/.env 后重启）")
        payload = pd_video.dashscope_payload(
            model, seg["prompt"], image_paths, duration=seg["duration"],
            ratio=seg["aspect"], resolution=seg["resolution"])
        host = pd_video.dashscope_host()
        headers = {"Authorization": f"Bearer {settings.dashscope_api_key}",
                   "Content-Type": "application/json",
                   "X-DashScope-Async": "enable"}
        r = client.post(
            f"{host}/api/v1/services/aigc/video-generation/video-synthesis",
            headers=headers, json=payload)
        if getattr(r, "status_code", 200) >= 400:
            bal = provider_errors.friendly_error("百炼", r.text[:300],
                                                 r.status_code)
            raise ValueError(bal or f"百炼提交失败 HTTP {r.status_code}: "
                                    f"{r.text[:300]}")
        task_id = str((r.json().get("output") or {}).get("task_id") or "")
        if not task_id:
            raise ValueError(f"百炼未返回 task_id: {r.text[:300]}")
        cb(phase="polling", provider_task_id=task_id,
           provider_status="queued")
        pd_video._poll_and_download(
            client, poll_url=f"{host}/api/v1/tasks/{task_id}",
            headers=headers, out=out,
            extract_url=lambda d: ((d.get("output") or {}).get("task_status"),
                                   (d.get("output") or {}).get("video_url")),
            provider="百炼", progress_cb=cb, provider_task_id=task_id)
    elif spec["provider"] == "ciyuan":
        payload = pd_video.ciyuan_payload(
            seg["prompt"], image_paths, duration=seg["duration"],
            ratio=seg["aspect"], resolution=seg["resolution"])
        pd_video.run_ciyuan_video(
            client, payload, out, progress_cb=cb,
            account=(_meta(pid) or {}).get("owner") or "")
    else:  # ark Seedance 2.0
        from . import key_pool
        try:
            _rk = key_pool.resolve((_meta(pid) or {}).get("owner") or "",
                                   "ark", settings.ark_api_key)
        except key_pool.KeyPoolError as e:
            raise ValueError(str(e)) from e
        if not _rk.key:
            raise ValueError("ARK_API_KEY 未配置（填 app/.env 后重启）")
        cb(**_rk.ref())
        payload = pd_video.seedance_payload(
            model, seg["prompt"], image_paths, duration=seg["duration"],
            ratio=seg["aspect"], resolution=seg["resolution"])
        if settings.seedance_model:
            payload["model"] = settings.seedance_model
        base = settings.ark_base_url.rstrip("/")
        headers = {"Authorization": f"Bearer {_rk.key}",
                   "Content-Type": "application/json"}
        r = client.post(f"{base}/contents/generations/tasks",
                        headers=headers, json=payload)
        if getattr(r, "status_code", 200) >= 400:
            bal = provider_errors.friendly_error("火山方舟", r.text[:300],
                                                 r.status_code)
            raise ValueError(bal or f"方舟提交失败 HTTP {r.status_code}: "
                                    f"{r.text[:300]}")
        task_id = str(r.json().get("id") or "")
        if not task_id:
            raise ValueError(f"方舟未返回任务 id: {r.text[:300]}")
        cb(phase="polling", provider_task_id=task_id,
           provider_status="queued")
        pd_video._poll_and_download(
            client, poll_url=f"{base}/contents/generations/tasks/{task_id}",
            headers=headers, out=out,
            extract_url=lambda d: (d.get("status"),
                                   (d.get("content") or {}).get("video_url")),
            provider="火山方舟", progress_cb=cb, provider_task_id=task_id)


def _resume_paid(pid: str, seg: dict, out: Path, client=None) -> None:
    """重启恢复：只轮询已提交平台任务，绝不重新提交计费。"""
    model, task_id = seg["model"], seg.get("provider_task_id") or ""
    if not task_id:
        raise ValueError("无平台任务 id，无法恢复轮询（状态不明，勿重新生成）")
    cb = _progress(pid, seg["id"])
    cb(phase="recovering", provider_status="恢复轮询中")
    import httpx
    client = client or httpx.Client(timeout=120)
    spec = pd_video.model_spec(model)
    # 提交时落盘的账号/key标签：恢复用同一把key；旧段无记录=全局key
    _key_ref = {k: seg.get(k) for k in ("account", "key_label", "key_id",
                                        "key_source", "key_fingerprint")
                if seg.get(k)} or None
    if spec["provider"] == "ciyuan":
        pd_video.poll_ciyuan_video(client, task_id, out, progress_cb=cb,
                                   key_ref=_key_ref)
    elif spec["provider"] == "dashscope":
        headers = {"Authorization": f"Bearer {settings.dashscope_api_key}"}
        pd_video._poll_and_download(
            client, poll_url=f"{pd_video.dashscope_host()}"
                             f"/api/v1/tasks/{task_id}",
            headers=headers, out=out,
            extract_url=lambda d: ((d.get("output") or {}).get("task_status"),
                                   (d.get("output") or {}).get("video_url")),
            provider="百炼", progress_cb=cb, provider_task_id=task_id)
    elif spec["provider"] == "ark":
        from . import key_pool
        try:
            _rk = key_pool.resolve_ref(_key_ref, "ark", settings.ark_api_key)
        except key_pool.KeyPoolError as e:
            raise ValueError(str(e)) from e
        headers = {"Authorization": f"Bearer {_rk.key}"}
        base = settings.ark_base_url.rstrip("/")
        pd_video._poll_and_download(
            client, poll_url=f"{base}/contents/generations/tasks/{task_id}",
            headers=headers, out=out,
            extract_url=lambda d: (d.get("status"),
                                   (d.get("content") or {}).get("video_url")),
            provider="火山方舟", progress_cb=cb, provider_task_id=task_id)
    else:
        raise ValueError("该模型无平台任务恢复通道（状态不明，勿重新生成）")


def _finish(pid: str, sid: str, fn) -> None:
    try:
        fn()
        _update_segment(pid, sid, status="succeeded", phase="",
                        provider_status="", error="")
    except Exception as e:  # noqa: BLE001 失败落段记录供页面重试
        seg = _get_segment(pid, sid)
        refund = seg.get("refund_state") or ""
        if not refund and seg.get("provider_task_id") and \
                ("自动退" in str(e) or seg.get("phase") == "failed"):
            refund = "refund_pending"
        _update_segment(pid, sid, status="failed", phase="",
                        refund_state=refund, error=str(e)[:500])


def generate_segment(user: dict, pid: str, sid: str, *,
                     confirm: bool = False, model: str | None = None,
                     duration: float | None = None,
                     resolution: str | None = None,
                     aspect: str | None = None) -> dict:
    """单段生成：confirm 闸门后 Muse 建任务 / 付费后台生成。"""
    get_project(user, pid)
    seg = _get_segment(pid, sid)
    if seg.get("status") in ACTIVE:
        raise ConflictError("本段已在生成中，不要重复提交以免重复扣费，"
                            "等段卡状态更新")
    if seg.get("status") == "unknown":
        raise ConflictError("本段上次提交状态不明（可能已扣费），先去平台"
                            "核对任务/余额并在段卡解除拦截，"
                            "不要直接重新生成以免二次扣费")
    if model or duration or resolution or aspect:
        seg = update_segment(user, pid, sid, model=model,
                             duration=duration, resolution=resolution,
                             aspect=aspect)
    pv = preview(user, pid, prompt=seg["prompt"], model=seg["model"],
                 duration=seg["duration"], resolution=seg["resolution"],
                 aspect=seg["aspect"])
    if pv["missing"]:
        raise ValueError("缺图不能生成: " + "、".join(pv["missing"]) +
                         "，先上传项目图片或改提示词")
    if not pv["ready"]:
        raise ValueError(pv["hint"])
    if not confirm:
        raise ValueError("花钱闸门：必须显式 confirm=true 才会发起计费调用")
    out, version = _next_output(pid, seg)
    seg = _update_segment(
        pid, sid, status="generating", refs=pv["refs"], missing=[],
        warnings=pv["warnings"], estimated_cost=pv["estimated_cost"],
        output=out.relative_to(_proj_dir(pid)).as_posix(), version=version,
        error="", provider_task_id="", provider_status="", phase="queued",
        charged=False, refund_state="", task_id="",
        started_at=time.time())
    threading.Thread(target=_finish,
                     args=(pid, sid, lambda: _run_paid(pid, seg, out)),
                     daemon=True).start()
    return _seg_view(pid, seg)


def generate_all(user: dict, pid: str, *, confirm: bool = False,
                 only_missing: bool = True) -> dict:
    """多段并发10生成：逐段过同一闸门，完成一个补一个，提交错峰；
    余额错误/连续提交瞬时失败熔断停新提交，在途段完成。"""
    get_project(user, pid)
    segs = [s for s in _segments(pid)
            if s.get("status") not in ACTIVE + ("unknown",)
            and (not only_missing or s.get("status") != "succeeded")]
    if not segs:
        raise ValueError("没有可生成的段（先添加段提示词，"
                         "或取消「只生成未完成」）")
    if segs and not confirm:
        raise ValueError("花钱闸门：必须显式 confirm=true 才会发起计费调用")
    total = 0.0
    for s in segs:
        try:
            pv = preview(user, pid, prompt=s["prompt"], model=s["model"],
                         duration=s["duration"], resolution=s["resolution"],
                         aspect=s["aspect"])
        except ValueError as e:
            raise ValueError(f"段「{s.get('title') or s['id']}」: {e}")
        if pv["missing"]:
            raise ValueError(f"段「{s.get('title') or s['id']}」缺图: "
                             + "、".join(pv["missing"]))
        total += pv["estimated_cost"]
    ids = [s["id"] for s in segs]
    for sid in ids:
        _update_segment(pid, sid, status="queued", phase="queued",
                        error="", started_at=time.time())

    def _worker(sid):
        seg = _get_segment(pid, sid)
        if seg.get("status") != "queued":
            return {"ok": True, "skipped": True}
        try:
            # 复用单段入口（已 queued 时先回 draft 再走完整闸门）
            _update_segment(pid, sid, status="draft")
            generate_segment(user, pid, sid, confirm=True)
            while _seg_view(pid, _get_segment(pid, sid)).get("status") in ACTIVE:
                time.sleep(3)
            seg = _get_segment(pid, sid)
            if seg.get("status") == "failed":
                err = seg.get("error") or ""
                return {"ok": False, "error": err,
                        "balance": provider_errors.is_balance_error(err),
                        "transient": not seg.get("provider_task_id") and any(
                            k in err for k in ("404", "502", "断连", "Bad Gateway"))}
            return {"ok": True}
        except Exception as e:  # noqa: BLE001
            _update_segment(pid, sid, status="failed", phase="",
                            error=str(e)[:500])
            return {"ok": False, "error": str(e),
                    "balance": provider_errors.is_balance_error(str(e)),
                    "transient": bool(getattr(e, "transient_submit", False))}

    def _batch():
        result = video_concurrency.run_batch(ids, _worker)
        if result["stopped_reason"]:
            label = ("前段余额不足停批，未提交未计费"
                     if result["stopped_reason"] == "balance"
                     else "平台连续提交失败熔断停批，未提交未计费")
            for rest in result["not_started"]:
                if _get_segment(pid, rest).get("status") == "queued":
                    _update_segment(pid, rest, status="draft", phase="",
                                    error=label)
    threading.Thread(target=_batch, daemon=True).start()
    return {"queued": ids, "count": len(ids),
            "concurrency": video_concurrency.VIDEO_CONCURRENCY,
            "estimated_total": round(total, 2),
            "detail": project_detail(user, pid)}


def resolve_unknown(user: dict, pid: str, sid: str) -> dict:
    """人工核对平台后解除状态不明拦截（回草稿可重新生成）。"""
    get_project(user, pid)
    seg = _get_segment(pid, sid)
    if seg.get("status") != "unknown":
        raise ValueError("本段不是状态不明，无需解除")
    return _seg_view(pid, _update_segment(
        pid, sid, status="draft", phase="", charged=False,
        error="已人工核对平台并解除拦截，可重新生成"))


def segment_file(user: dict, pid: str, sid: str) -> Path:
    get_project(user, pid)
    seg = _seg_view(pid, _get_segment(pid, sid))
    if not seg.get("has_output"):
        raise NotFoundError("视频文件不存在（还没生成完成）")
    return _proj_dir(pid) / seg["output"]


def recover_all() -> None:
    """启动恢复：已提交平台的段只轮询；排队未提交回草稿；
    已提交无平台 id 标状态不明拦截重生。Muse 段靠任务文件同步。"""
    base = root_dir()
    if not base.is_dir():
        return
    for d in base.iterdir():
        if not d.is_dir() or d.name.startswith("."):
            continue
        pid = d.name
        for seg in _segments(pid):
            if seg.get("status") == "queued":
                _update_segment(pid, seg["id"], status="draft", phase="",
                                error="服务重启，排队段未提交未计费，"
                                      "可重新生成")
            elif seg.get("status") == "generating" and \
                    seg.get("model") != "muse":
                out = _proj_dir(pid) / seg["output"] \
                    if seg.get("output") else None
                if seg.get("provider_task_id") and out:
                    threading.Thread(
                        target=_finish,
                        args=(pid, seg["id"],
                              lambda pid=pid, seg=seg, out=out:
                              _resume_paid(pid, seg, out)),
                        daemon=True).start()
                else:
                    _update_segment(
                        pid, seg["id"], status="unknown", phase="",
                        error="服务重启导致任务中断且无平台任务 id"
                              "（可能已扣费），先去平台核对任务/余额，"
                              "核对后在段卡解除拦截再重新生成")
