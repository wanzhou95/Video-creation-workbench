"""创作页独立视频生成：不建项目、不跑流水线，输入提示词直接出视频。

通道：Muse（¥0，队列任务巡检回写）/ Wan3 / HappyWan / Seedance / MiniMax H3。
计费纪律：preview 只估价；confirm 后才建 Muse 任务或调用付费 API。
存储与项目完全解耦：记录 app/data/creation.json（带 owner，账号隔离，
预留 project_id 字段供二期挂项目）；文件落 app/data/creation_media/<id>/；
Muse 任务放 app/data/creation_media/.muse-tasks/（巡检按 .muse-tasks
目录名全树扫描可达，回写 target.path 为仓库相对路径）。
密钥只从 settings 读，绝不落盘。
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

from . import product_drama
from .config import settings
from .project import Project

_LOCK = threading.Lock()
ASPECTS = ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"]
MODES = ("text_to_video", "first_frame", "first_last_frame", "reference_image")

# 创作页模型注册表：付费三家复用 product_drama.VIDEO_MODELS，H3/Muse 单列。
CREATE_MODELS: dict[str, dict] = {
    "muse": {"label": "Muse · ¥0 半自动", "provider": "muse",
             "duration_min": 4, "duration_max": 15, "ref_image_max": 10,
             "modes": list(MODES), "resolutions": ["720P"],
             "price_per_second": {"720P": 0.0}, "price_estimated": False},
    "minimax-h3": {"label": "MiniMax H3", "provider": "minimax",
                   "duration_min": 4, "duration_max": 15, "ref_image_max": 1,
                   "modes": ["text_to_video", "first_frame"],
                   "resolutions": ["480P", "720P", "1080P"],
                   "price_per_second": {}, "price_estimated": False},
}
for _k in ("wan3", "happywan", "seedance", "seedance-2.5"):
    _s = product_drama.VIDEO_MODELS[_k]
    CREATE_MODELS[_k] = {
        "label": _s["label"], "provider": _s["provider"],
        "duration_min": _s["duration_min"], "duration_max": _s["duration_max"],
        "ref_image_max": _s["ref_image_max"], "modes": list(MODES),
        "resolutions": _s["resolutions"],
        "price_per_second": _s["price_per_second"],
        "price_estimated": _s["price_estimated"],
    }


def models_payload() -> dict:
    out = {}
    for k, s in CREATE_MODELS.items():
        ready, hint = _ready(k)
        out[k] = {**s, "ready": ready, "hint": hint}
    return {"models": out, "aspects": ASPECTS}


def _ready(model: str) -> tuple[bool, str]:
    if model == "muse":
        return True, "建队列任务，巡检自动生成回写（约 10 秒/条）"
    if model == "happywan" and not settings.dashscope_workspace_id:
        return False, "HappyWan 需在 app/.env 填 DASHSCOPE_WORKSPACE_ID（百炼业务空间 ID）后重启"
    if model in ("wan3", "happywan") and not settings.wan3_configured:
        return False, "DASHSCOPE_API_KEY 未配置（填 app/.env 后重启）"
    if model.startswith("seedance") and not settings.ark_api_key:
        return False, "ARK_API_KEY 未配置（填 app/.env 后重启）"
    if model == "minimax-h3" and not (settings.minimax_configured and settings.minimax_video_model):
        return False, "MINIMAX_API_KEY / MINIMAX_VIDEO_MODEL 未配置（填 app/.env 后重启）"
    return True, ""


def _spec(model: str) -> dict:
    spec = CREATE_MODELS.get((model or "").strip().lower())
    if not spec:
        raise ValueError(f"未知视频模型: {model}（可用: {', '.join(CREATE_MODELS)}）")
    return spec


def validate(*, prompt: str, model: str, mode: str, duration: float,
             aspect: str, resolution: str, image_count: int) -> dict:
    """参数校验（预览与确认共用）：模式/时长/参考图上限/互斥由 mode 单选保证。"""
    spec = _spec(model)
    if not (prompt or "").strip():
        raise ValueError("先写视频提示词")
    if mode not in MODES:
        raise ValueError(f"未知生成模式: {mode}")
    if mode not in spec["modes"]:
        raise ValueError(f"{spec['label']} 不支持该模式（仅文生/首帧），请换模型或改模式")
    if aspect not in ASPECTS:
        raise ValueError(f"不支持的比例: {aspect}")
    res = (resolution or "720P").upper()
    if res not in spec["resolutions"]:
        raise ValueError(f"{spec['label']} 不支持分辨率 {resolution}（可用: {spec['resolutions']}）")
    dur = int(round(float(duration or 0)))
    if dur < spec["duration_min"] or dur > spec["duration_max"]:
        raise ValueError(f"{spec['label']} 时长须 {spec['duration_min']}–{spec['duration_max']} 秒")
    need = {"text_to_video": (0, 0), "first_frame": (1, 1),
            "first_last_frame": (2, 2), "reference_image": (1, spec["ref_image_max"])}[mode]
    if image_count < need[0] or image_count > need[1]:
        raise ValueError(f"该模式需 {need[0]}–{need[1]} 张图片，当前 {image_count} 张"
                         "（首尾帧与参考图互斥，只能选一种模式）")
    return {"model": model, "mode": mode, "duration": dur, "aspect": aspect,
            "resolution": res, "image_count": image_count}


def preview(**kw) -> dict:
    v = validate(**kw)
    spec = _spec(v["model"])
    if v["model"] == "minimax-h3":
        from .media import price_for
        unit = price_for(settings.minimax_video_model or "MiniMax-H3", v["resolution"])
    else:
        unit = spec["price_per_second"].get(v["resolution"], 0.0)
    ready, hint = _ready(v["model"])
    return {**v, "label": spec["label"], "unit_price_per_second": unit,
            "estimated_cost": round(unit * v["duration"], 2),
            "price_estimated": spec["price_estimated"],
            "ready": ready, "hint": hint}


# ------------------------------------------------------------------ 存储
def _records_path() -> Path:
    return settings.app_data_dir / "creation.json"


def _load() -> list[dict]:
    p = _records_path()
    if not p.is_file():
        return []
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
        return data if isinstance(data, list) else []
    except (ValueError, OSError):
        return []


def _save(records: list[dict]) -> None:
    p = _records_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(".tmp")
    tmp.write_text(json.dumps(records, ensure_ascii=False, indent=2), encoding="utf-8")
    tmp.replace(p)


def creation_home() -> Path:
    """独立创作目录（项目外）：记录媒体与 Muse 任务都在这里。"""
    home = settings.app_data_dir / "creation_media"
    (home / ".muse-tasks").mkdir(parents=True, exist_ok=True)
    return home


def _repo_rel(path: Path) -> str:
    """仓库相对路径（巡检回写定位用）：app/data/creation_media/..."""
    return path.resolve().relative_to(settings.app_data_dir.parent.parent.resolve()).as_posix()


def _sync_muse(rec: dict) -> dict:
    """Muse 任务状态同步回记录（巡检回写后页面轮询即可见）。"""
    if rec.get("model") != "muse" or not rec.get("task_id"):
        return rec
    f = creation_home() / ".muse-tasks" / f"{rec['task_id']}.json"
    if not f.is_file():
        return rec
    try:
        t = json.loads(f.read_text(encoding="utf-8"))
    except (ValueError, OSError):
        return rec
    st = t.get("status") or ""
    rec["task_status"] = st
    out = creation_home() / rec["id"] / "output.mp4"
    if st in ("written_back", "awaiting_confirm", "done"):
        if out.is_file():
            rec["status"] = "succeeded"
            rec["output_path"] = f"{rec['id']}/output.mp4"
        else:
            rec["status"] = "generating"
    elif st == "failed":
        rec["status"] = "failed"
        rec["error"] = str((t.get("result") or {}).get("error") or "Muse 任务失败，可重试")
    elif st == "cancelled":
        rec["status"] = "failed"
        rec["error"] = "任务已取消，可重试"
    else:
        rec["status"] = "generating"
    return rec


def list_records(user: dict) -> list[dict]:
    with _LOCK:
        records = [_sync_muse(dict(r)) for r in _load()]
        _save(records)
    if user.get("role") != "admin":
        records = [r for r in records if r.get("owner") == user.get("username")]
    return sorted(records, key=lambda r: r.get("created_at", 0), reverse=True)


def get_record(user: dict, rid: str) -> dict:
    for r in list_records(user):
        if r["id"] == rid:
            return r
    raise ValueError("创作记录不存在")


def _update(rid: str, **fields) -> dict:
    with _LOCK:
        records = _load()
        for r in records:
            if r["id"] == rid:
                r.update(fields)
                _save(records)
                return dict(r)
    raise ValueError("创作记录不存在")


def create_record(user: dict, *, prompt: str, model: str, mode: str,
                  duration: float, aspect: str, resolution: str,
                  images: list[tuple[str, bytes]]) -> dict:
    """落记录+存上传图（不生成）：生成必须再过 confirm。"""
    v = validate(prompt=prompt, model=model, mode=mode, duration=duration,
                 aspect=aspect, resolution=resolution, image_count=len(images))
    rid = "CV-" + uuid.uuid4().hex[:10]
    img_dir = creation_home() / rid / "inputs"
    img_dir.mkdir(parents=True, exist_ok=True)
    rels = []
    for i, (name, data) in enumerate(images, 1):
        ext = Path(name or "").suffix.lower()
        if ext not in (".jpg", ".jpeg", ".png", ".webp"):
            raise ValueError(f"不支持的图片格式: {name}")
        f = img_dir / f"{i:02d}{ext}"
        f.write_bytes(data)
        rels.append(f"{rid}/inputs/{f.name}")
    price = preview(prompt=prompt, model=model, mode=mode, duration=duration,
                     aspect=aspect, resolution=resolution, image_count=len(images))
    rec = {"id": rid, "owner": user.get("username") or "", "prompt": prompt.strip(),
           **v, "images": rels, "status": "pending_confirm",
           "estimated_cost": price["estimated_cost"],
           "price_estimated": price["price_estimated"],
           "output_path": "", "task_id": "", "task_status": "", "error": "",
           "project_id": "",  # 二期挂项目预留，本期恒空
           "created_at": time.time()}
    with _LOCK:
        records = _load()
        records.append(rec)
        _save(records)
    return rec


def confirm_record(user: dict, rid: str) -> dict:
    """确认门禁后生成：Muse 建队列任务；付费后台线程调用适配器。"""
    rec = get_record(user, rid)
    if rec["status"] in ("generating", "succeeded"):
        return rec
    ready, hint = _ready(rec["model"])
    if not ready:
        raise ValueError(hint)
    if rec["model"] == "muse":
        task = _create_muse_task(rec)
        return _update(rid, status="generating", task_id=task["task_id"],
                       task_status="pending", error="")
    _update(rid, status="generating", error="")
    threading.Thread(target=_run_paid, args=(rid,), daemon=True).start()
    return get_record(user, rid)


def retry_record(user: dict, rid: str) -> dict:
    rec = get_record(user, rid)
    if rec["status"] == "generating":
        return rec
    _update(rid, status="pending_confirm", task_id="", task_status="", error="")
    return confirm_record(user, rid)


def _create_muse_task(rec: dict) -> dict:
    """Muse 套：创作专属任务文件（creation_media/.muse-tasks，巡检全树扫描可达）。

    target.path / references.path 均为仓库相对路径，巡检按此回写 output.mp4；
    回写后状态 written_back/awaiting_confirm 即在作品区可见（不自行确认）。
    """
    from datetime import datetime, timezone
    home = creation_home()
    task_id = f"MT-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:6]}"
    roles = {"first_frame": ["first_frame"],
             "first_last_frame": ["first_frame", "last_frame"]}
    refs = []
    for i, rel in enumerate(rec["images"]):
        role = roles[rec["mode"]][i] if rec["mode"] in roles else "reference_image"
        refs.append({"path": _repo_rel(home / rel), "role": role,
                     "label": f"图{i + 1}"})
    mode = {"text_to_video": "text_to_video", "first_frame": "first_frame",
            "first_last_frame": "first_last_frame",
            "reference_image": "reference_to_video"}[rec["mode"]]
    out = home / rec["id"] / "output.mp4"
    manifest = {
        "task_id": task_id, "suite": "muse", "kind": "video", "mode": mode,
        "project": "__creation__", "episode": "",
        "node": {"type": "create", "id": rec["id"], "label": f"创作页 {rec['id']}"},
        "asset": None, "prompt": rec["prompt"],
        "generation_instruction": (
            f"创作页独立视频（无项目）：按提示词生成约 {rec['duration']} 秒、"
            f"{rec['aspect']} 画幅视频，写回 target.path（仓库相对路径）；"
            "参考图在 references（仓库相对路径），首帧/尾帧/参考图角色见 role。"),
        "aspect_ratio": rec["aspect"], "negative_prompt": "", "style": None,
        "params": {"duration": rec["duration"], "aspect_ratio": rec["aspect"],
                   "create_id": rec["id"]},
        "references": refs, "dialogue_voice": True, "chain_prev": "",
        "continuous_with_prev": False, "first_frame_source": "",
        "blocked_by": "", "stale": False, "history": [],
        "target": {"path": _repo_rel(out), "version": 1},
        "status": "pending",
        "created_at": datetime.now(timezone.utc).astimezone().isoformat(timespec="seconds"),
        "result": None,
    }
    (home / ".muse-tasks" / f"{task_id}.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return manifest


def _run_paid(rid: str) -> None:
    try:
        rec = next(r for r in _load() if r["id"] == rid)
        out = run_paid(rec)
        _update(rid, status="succeeded", output_path=out, error="")
    except Exception as e:  # noqa: BLE001 —— 真实错误落记录供页面重试
        _update(rid, status="failed", error=str(e)[:500])


def run_paid(rec: dict, client=None) -> str:
    """付费生成（confirm 后调用）：返回承载项目内相对路径。"""
    home = creation_home()
    image_paths = [home / rel for rel in rec["images"]]
    from . import media
    out = home / rec["id"] / "output.mp4"
    out.parent.mkdir(parents=True, exist_ok=True)
    if rec["model"] == "minimax-h3":
        # H3 适配器需 Project 形态：用记录目录作临时根（与项目系统解耦）
        root = home / rec["id"]
        (root / "剧集" / "EP001").mkdir(parents=True, exist_ok=True)
        cfg = root / "short-drama.json"
        if not cfg.is_file():
            cfg.write_text(json.dumps({"title": "创作页", "aspect_ratio": rec["aspect"]},
                                      ensure_ascii=False), encoding="utf-8")
        spec = media.VideoJobSpec(
            prompt=rec["prompt"], duration=rec["duration"], ratio=rec["aspect"],
            resolution=rec["resolution"], provider="minimax-h3", mode=rec["mode"],
            first_frame=rec["images"][0].split("/", 1)[1] if rec["images"] else None,
            node_id=rec["id"])
        job = media.run_video_spec(Project(root), spec)
        src = Path(job["output_path"])
        if src.resolve() != out.resolve():
            out.write_bytes(src.read_bytes())
        return f"{rec['id']}/output.mp4"
    # Wan/HappyWan/Seedance：复用段生产 payload 骨架，图片角色按模式
    import httpx
    client = client or httpx.Client(timeout=120)
    roles = {"first_frame": ["first_frame"], "first_last_frame": ["first_frame", "last_frame"]}
    role_list = roles.get(rec["mode"]) or ["reference_image"] * len(image_paths)
    spec = product_drama.model_spec(rec["model"])
    if spec["provider"] == "dashscope":
        payload = product_drama.dashscope_payload(
            rec["model"], rec["prompt"], image_paths, duration=rec["duration"],
            ratio=rec["aspect"], resolution=rec["resolution"])
        for item, role in zip(payload["input"]["media"], role_list):
            item["type"] = role
        host = product_drama.dashscope_host()
        headers = {"Authorization": f"Bearer {settings.dashscope_api_key}",
                   "Content-Type": "application/json", "X-DashScope-Async": "enable"}
        r = client.post(f"{host}/api/v1/services/aigc/video-generation/video-synthesis",
                        headers=headers, json=payload)
        r.raise_for_status()
        task_id = (r.json().get("output") or {}).get("task_id")
        if not task_id:
            raise ValueError(f"百炼未返回 task_id: {r.text[:300]}")
        product_drama._poll_and_download(
            client, poll_url=f"{host}/api/v1/tasks/{task_id}", headers=headers, out=out,
            extract_url=lambda d: ((d.get("output") or {}).get("task_status"),
                                   (d.get("output") or {}).get("video_url")))
    else:
        payload = product_drama.seedance_payload(
            rec["model"], rec["prompt"], image_paths, duration=rec["duration"],
            ratio=rec["aspect"], resolution=rec["resolution"])
        for item, role in zip(payload["content"][1:], role_list):
            item["role"] = role
        if rec["model"] == "seedance" and settings.seedance_model:
            payload["model"] = settings.seedance_model
        base = settings.ark_base_url.rstrip("/")
        headers = {"Authorization": f"Bearer {settings.ark_api_key}",
                   "Content-Type": "application/json"}
        r = client.post(f"{base}/contents/generations/tasks", headers=headers, json=payload)
        r.raise_for_status()
        task_id = r.json().get("id")
        if not task_id:
            raise ValueError(f"方舟未返回任务 id: {r.text[:300]}")
        product_drama._poll_and_download(
            client, poll_url=f"{base}/contents/generations/tasks/{task_id}",
            headers=headers, out=out,
            extract_url=lambda d: (d.get("status"),
                                   (d.get("content") or {}).get("video_url")))
    return f"{rec['id']}/output.mp4"


def delete_record(user: dict, rid: str) -> dict:
    """删除创作记录与文件（账号隔离；生成中不可删）。"""
    rec = get_record(user, rid)
    if rec["status"] == "generating":
        raise ValueError("生成中不能删除，等完成或失败后再删")
    import shutil
    shutil.rmtree(creation_home() / rid, ignore_errors=True)
    if rec.get("task_id"):
        (creation_home() / ".muse-tasks" / f"{rec['task_id']}.json").unlink(missing_ok=True)
    with _LOCK:
        _save([r for r in _load() if r["id"] != rid])
    return {"ok": True, "id": rid}


def file_path(user: dict, rid: str, kind: str, index: int = 0) -> Path:
    rec = get_record(user, rid)
    if kind == "output":
        rel = rec.get("output_path") or ""
    elif kind == "image":
        rel = rec["images"][index] if 0 <= index < len(rec["images"]) else ""
    else:
        rel = ""
    if not rel:
        raise ValueError("文件不存在")
    home = creation_home().resolve()
    f = (home / rel).resolve()
    if home not in f.parents:
        raise ValueError("文件不存在")
    if not f.is_file():
        raise ValueError("文件不存在")
    return f
