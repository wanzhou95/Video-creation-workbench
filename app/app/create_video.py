"""创作页独立视频生成：不建项目、不跑流水线，输入提示词直接出视频。

通道：Muse（¥0，队列任务巡检回写）/ Wan3 / HappyWan / Seedance / MiniMax H3。
计费纪律：preview 只估价；confirm 后才建 Muse 任务或调用付费 API。
存储：记录 app/data/create_video.json（带 owner，账号隔离）；
文件落 projects/_create/（隐藏承载项目，复用队列/版本/适配器，不进项目列表）。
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
    return settings.app_data_dir / "create_video.json"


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


def backing_project() -> Project:
    """隐藏承载项目：复用 Muse 队列/版本命名/适配器，不出现在项目列表。"""
    root = settings.projects_root / "_create"
    (root / "剧集" / "EP001" / "制作成果" / "视频").mkdir(parents=True, exist_ok=True)
    (root / "输入" / "创作").mkdir(parents=True, exist_ok=True)
    cfg = root / "short-drama.json"
    if not cfg.is_file():
        cfg.write_text(json.dumps({"title": "创作页视频生成", "aspect_ratio": "16:9"},
                                  ensure_ascii=False), encoding="utf-8")
    return Project(root)


def _sync_muse(rec: dict) -> dict:
    """Muse 任务状态同步回记录（巡检回写后页面轮询即可见）。"""
    if rec.get("model") != "muse" or not rec.get("task_id"):
        return rec
    from . import nodes
    for t in nodes.list_muse_tasks(backing_project(), "EP001"):
        if t.get("task_id") != rec["task_id"]:
            continue
        st = t.get("status") or ""
        rec["task_status"] = st
        target = (t.get("target") or {}).get("path") or ""
        if target:
            rec["output_path"] = target
        if st in ("written_back", "awaiting_confirm", "done"):
            rec["status"] = "succeeded" if (backing_project().root / target).is_file() else "generating"
        elif st == "failed":
            rec["status"] = "failed"
            rec["error"] = str((t.get("result") or {}).get("error") or "Muse 任务失败，可重试")
        elif st == "cancelled":
            rec["status"] = "failed"
            rec["error"] = "任务已取消，可重试"
        else:
            rec["status"] = "generating"
        break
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
    p = backing_project()
    img_dir = p.root / "输入" / "创作" / rid
    img_dir.mkdir(parents=True, exist_ok=True)
    rels = []
    for i, (name, data) in enumerate(images, 1):
        ext = Path(name or "").suffix.lower()
        if ext not in (".jpg", ".jpeg", ".png", ".webp"):
            raise ValueError(f"不支持的图片格式: {name}")
        f = img_dir / f"{i:02d}{ext}"
        f.write_bytes(data)
        rels.append(f.relative_to(p.root).as_posix())
    price = preview(prompt=prompt, model=model, mode=mode, duration=duration,
                     aspect=aspect, resolution=resolution, image_count=len(images))
    rec = {"id": rid, "owner": user.get("username") or "", "prompt": prompt.strip(),
           **v, "images": rels, "status": "pending_confirm",
           "estimated_cost": price["estimated_cost"],
           "price_estimated": price["price_estimated"],
           "output_path": "", "task_id": "", "task_status": "", "error": "",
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
    from . import nodes
    p = backing_project()
    refs = []
    roles = {"first_frame": ["first_frame"], "first_last_frame": ["first_frame", "last_frame"]}
    for i, rel in enumerate(rec["images"]):
        role = roles.get(rec["mode"], ["reference_image"] * len(rec["images"]))[i] \
            if rec["mode"] in roles else "reference_image"
        refs.append({"path": rel, "role": role, "label": f"图{i + 1}"})
    mode = {"text_to_video": "text_to_video", "first_frame": "first_frame",
            "first_last_frame": "first_last_frame",
            "reference_image": "reference_to_video"}[rec["mode"]]
    out = nodes.generate(
        p, ep="EP001", suite="muse", kind="video", mode=mode,
        prompt=rec["prompt"], node_type="create", node_id=rec["id"],
        label=f"创作页 {rec['id']}",
        params={"duration": rec["duration"], "aspect_ratio": rec["aspect"],
                "create_id": rec["id"]},
        references=refs)
    return out["task"]


def _run_paid(rid: str) -> None:
    try:
        rec = next(r for r in _load() if r["id"] == rid)
        out = run_paid(rec)
        _update(rid, status="succeeded", output_path=out, error="")
    except Exception as e:  # noqa: BLE001 —— 真实错误落记录供页面重试
        _update(rid, status="failed", error=str(e)[:500])


def run_paid(rec: dict, client=None) -> str:
    """付费生成（confirm 后调用）：返回承载项目内相对路径。"""
    p = backing_project()
    image_paths = [p.root / rel for rel in rec["images"]]
    out_dir = p.ep_dir("EP001") / "制作成果" / "视频"
    from . import media
    out, _version = media.versioned_output_path(out_dir, rec["id"], ".mp4")
    if rec["model"] == "minimax-h3":
        spec = media.VideoJobSpec(
            prompt=rec["prompt"], duration=rec["duration"], ratio=rec["aspect"],
            resolution=rec["resolution"], provider="minimax-h3", mode=rec["mode"],
            first_frame=rec["images"][0] if rec["images"] else None,
            node_id=rec["id"])
        job = media.run_video_spec(p, spec)
        src = Path(job["output_path"])
        if src.resolve() != out.resolve():
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(src.read_bytes())
        return out.relative_to(p.root).as_posix()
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
    return out.relative_to(p.root).as_posix()


def file_path(user: dict, rid: str, kind: str, index: int = 0) -> Path:
    rec = get_record(user, rid)
    p = backing_project()
    if kind == "output":
        rel = rec.get("output_path") or ""
    elif kind == "image":
        rel = rec["images"][index] if 0 <= index < len(rec["images"]) else ""
    else:
        rel = ""
    if not rel:
        raise ValueError("文件不存在")
    f = p.resolve(rel)
    if not f.is_file():
        raise ValueError("文件不存在")
    return f
