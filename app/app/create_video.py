"""创作页独立生成（视频+图片，3.0）：不建项目、不跑流水线，输入提示词直接出视频。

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

from . import pd_video  # 拆分7a：原经product_drama转发改直引
from .config import settings
from .project import Project

_LOCK = threading.Lock()
ASPECTS = ["16:9", "9:16", "1:1", "4:3", "3:4", "21:9"]
MODES = ("text_to_video", "first_frame", "first_last_frame", "reference_image")

# 创作页模型注册表：付费三家复用 pd_video.VIDEO_MODELS，H3/Muse 单列。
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
    _s = pd_video.VIDEO_MODELS[_k]
    CREATE_MODELS[_k] = {
        "label": _s["label"], "provider": _s["provider"],
        "duration_min": _s["duration_min"], "duration_max": _s["duration_max"],
        "ref_image_max": _s["ref_image_max"], "modes": list(MODES),
        "resolutions": _s["resolutions"],
        "default_resolution": _s.get("default_resolution", "720P"),
        "price_per_second": _s["price_per_second"],
        "price_estimated": _s["price_estimated"],
    }


# 3.0 创作图片生成：与视频同存储/同作品区（kind=image），双通道+计费闸门。
IMAGE_MODES = ("text_to_image", "reference_image")
CREATE_IMAGE_MODELS: dict[str, dict] = {
    "muse": {"label": "Muse · ¥0 半自动", "provider": "muse", "model": "muse-image",
             "modes": list(IMAGE_MODES), "ref_image_max": 10, "price": 0.0},
    "volcengine": {"label": "火山 Seedream-5.0-flash · ¥0.12/张", "provider": "volcengine",
                   "model": "doubao-seedream-5-0-flash-260915",
                   "modes": list(IMAGE_MODES), "ref_image_max": 1, "price": 0.12},
    "siliconflow": {"label": "硅基流动 Kolors", "provider": "siliconflow",
                    "model": "Kwai-Kolors/Kolors", "modes": ["text_to_image"],
                    "ref_image_max": 0, "price": 0.0},
    "siliconflow-kontext": {"label": "硅基流动 FLUX.1-Kontext-dev", "provider": "siliconflow",
                            "model": "black-forest-labs/FLUX.1-Kontext-dev",
                            "modes": list(IMAGE_MODES), "ref_image_max": 1, "price": 0.1},
    "minimax": {"label": "MiniMax Image", "provider": "minimax", "model": "image-01-live",
                "modes": ["text_to_image"], "ref_image_max": 0, "price": 0.0},
}
# 提示词全集注入（3.0 新入口延续 skills.py 口径：精选小文件、冲突以硬规则为准）
SKILL_REFS = {
    "image": ["02_影视分镜技能（film_storyboard）/02_Skills与模板/art-design-skill__SKILL.md",
              "03_条漫技能（webtoon）/03_参考规则/reference-rules.md"],
    "video": ["02_影视分镜技能（film_storyboard）/01_Agents角色/storyboard-artist.md",
              "02_影视分镜技能（film_storyboard）/03_规则与契约文档/motion-transition.md"],
}


def _pool_ready(account: str | None, channel: str, global_key: str) -> bool:
    """key 池就绪：account 给定时按指派判断（全局空已指派可用、
    回落关未指派不可用）；account=None 保持全局口径。"""
    if account is None:
        return bool(global_key)
    from . import key_pool
    return key_pool.configured(account, channel, global_key)


def _image_ready(model: str, account: str | None = None) -> tuple[bool, str]:
    if model == "muse":
        return True, "建队列任务，巡检自动生成回写"
    if model == "volcengine" and not _pool_ready(
            account, "ark", settings.ark_api_key):
        return False, ("Seedream key 未就绪：管理员未给该账号指派方舟 key，"
                       "且全局 ARK_API_KEY 未配置/回落已关闭，请联系管理员")
    if model.startswith("siliconflow") and not settings.siliconflow_api_key:
        return False, "硅基流动 key 未配置（SILICONFLOW_API_KEY / LLM_API_KEY）"
    if model == "minimax" and not settings.minimax_image_configured:
        return False, "MINIMAX_IMAGE_URL 未配置（填 app/.env 后重启）"
    return True, ""


def image_models_payload(account: str | None = None) -> dict:
    out = {}
    for k, s in CREATE_IMAGE_MODELS.items():
        ready, hint = _image_ready(k, account)
        out[k] = {**s, "ready": ready, "hint": hint}
    return {"models": out, "aspects": ASPECTS}


def validate_image(*, prompt: str, model: str, mode: str, aspect: str,
                   image_count: int, allow_empty_prompt: bool = False) -> dict:
    spec = CREATE_IMAGE_MODELS.get((model or "").strip().lower())
    if not spec:
        raise ValueError(f"未知图片模型: {model}（可用: {', '.join(CREATE_IMAGE_MODELS)}）")
    if not (prompt or "").strip() and not allow_empty_prompt:
        raise ValueError("先写图片提示词")
    if mode not in IMAGE_MODES or mode not in spec["modes"]:
        raise ValueError(f"{spec['label']} 不支持该模式，请换模型或改模式")
    if aspect not in ASPECTS:
        raise ValueError(f"不支持的比例: {aspect}")
    need = (0, 0) if mode == "text_to_image" else (1, spec["ref_image_max"])
    if image_count < need[0] or image_count > need[1]:
        raise ValueError(f"该模式需 {need[0]}–{need[1]} 张参考图，当前 {image_count} 张")
    return {"model": model, "mode": mode, "aspect": aspect, "image_count": image_count}


def preview_image(account: str | None = None, **kw) -> dict:
    v = validate_image(allow_empty_prompt=True, **kw)
    spec = CREATE_IMAGE_MODELS[v["model"]]
    ready, hint = _image_ready(v["model"], account)
    return {**v, "label": spec["label"], "estimated_cost": spec["price"],
            "unit_price": spec["price"], "price_estimated": False,
            "ready": ready, "hint": hint, "skill_refs": SKILL_REFS["image"]}


def models_payload(account: str | None = None) -> dict:
    out = {}
    for k, s in CREATE_MODELS.items():
        ready, hint = _ready(k, account)
        out[k] = {**s, "ready": ready, "hint": hint}
    return {"models": out, "aspects": ASPECTS}


def _ready(model: str, account: str | None = None) -> tuple[bool, str]:
    if model == "muse":
        return True, "建队列任务，巡检自动生成回写（约 10 秒/条）"
    if model == "happywan" and not settings.dashscope_workspace_id:
        return False, "HappyWan 需在 app/.env 填 DASHSCOPE_WORKSPACE_ID（百炼业务空间 ID）后重启"
    if model in ("wan3", "happywan") and not settings.wan3_configured:
        return False, "DASHSCOPE_API_KEY 未配置（填 app/.env 后重启）"
    if model == "seedance-2.5" and not _pool_ready(
            account, "ciyuan", settings.ciyuanart_api_key):
        return False, ("Seedance 2.5 key 未就绪：管理员未给该账号指派 "
                       "Ciyuan key，且全局 CIYUANART_API_KEY 未配置/回落已关闭，"
                       "请联系管理员")
    if model == "seedance" and not _pool_ready(
            account, "ark", settings.ark_api_key):
        return False, ("Seedance key 未就绪：管理员未给该账号指派方舟 key，"
                       "且全局 ARK_API_KEY 未配置/回落已关闭，请联系管理员")
    if model == "minimax-h3" and not (settings.minimax_configured and settings.minimax_video_model):
        return False, "MINIMAX_API_KEY / MINIMAX_VIDEO_MODEL 未配置（填 app/.env 后重启）"
    return True, ""


def _spec(model: str) -> dict:
    spec = CREATE_MODELS.get((model or "").strip().lower())
    if not spec:
        raise ValueError(f"未知视频模型: {model}（可用: {', '.join(CREATE_MODELS)}）")
    return spec


def validate(*, prompt: str, model: str, mode: str, duration: float,
             aspect: str, resolution: str, image_count: int,
             allow_empty_prompt: bool = False) -> dict:
    """参数校验（预览与确认共用）：模式/时长/参考图上限/互斥由 mode 单选保证。"""
    spec = _spec(model)
    if not (prompt or "").strip() and not allow_empty_prompt:
        raise ValueError("先写视频提示词")
    if mode not in MODES:
        raise ValueError(f"未知生成模式: {mode}")
    if mode not in spec["modes"]:
        raise ValueError(f"{spec['label']} 不支持该模式（仅文生/首帧），请换模型或改模式")
    if aspect not in ASPECTS:
        raise ValueError(f"不支持的比例: {aspect}")
    if model == "seedance-2.5" and aspect not in pd_video.CIYUAN_ASPECTS:
        raise ValueError(f"Seedance 2.5（Ciyuan）不支持比例 {aspect}"
                         f"（可用: {'/'.join(pd_video.CIYUAN_ASPECTS)}）")
    res = (resolution or spec.get("default_resolution") or "720P").upper()
    if res not in spec["resolutions"]:
        raise ValueError(f"{spec['label']} 不支持分辨率 {resolution}（可用: {spec['resolutions']}）")
    # Seedance 2.5 小数时长向上取整（13.5→14 生成/计费，用户定口径）
    import math as _math
    dur = (_math.ceil(float(duration or 0) - 1e-9)
           if model == "seedance-2.5"
           else int(round(float(duration or 0))))
    if dur < spec["duration_min"] or dur > spec["duration_max"]:
        raise ValueError(f"{spec['label']} 时长须 {spec['duration_min']}–{spec['duration_max']} 秒")
    need = {"text_to_video": (0, 0), "first_frame": (1, 1),
            "first_last_frame": (2, 2), "reference_image": (1, spec["ref_image_max"])}[mode]
    if image_count < need[0] or image_count > need[1]:
        raise ValueError(f"该模式需 {need[0]}–{need[1]} 张图片，当前 {image_count} 张"
                         "（首尾帧与参考图互斥，只能选一种模式）")
    return {"model": model, "mode": mode, "duration": dur, "aspect": aspect,
            "resolution": res, "image_count": image_count}


def preview(account: str | None = None, **kw) -> dict:
    v = validate(allow_empty_prompt=True, **kw)  # 预览只估价，空提示词也能看价
    spec = _spec(v["model"])
    if v["model"] == "minimax-h3":
        from .media import price_for
        unit = price_for(settings.minimax_video_model or "MiniMax-H3", v["resolution"])
    else:
        unit = spec["price_per_second"].get(v["resolution"], 0.0)
    ready, hint = _ready(v["model"], account)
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
    ext = "png" if rec.get("kind") == "image" else "mp4"
    out = creation_home() / rec["id"] / f"output.{ext}"
    if st in ("written_back", "awaiting_confirm", "done"):
        if out.is_file():
            rec["status"] = "succeeded"
            rec["output_path"] = f"{rec['id']}/output.{ext}"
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


def list_records(user: dict, kind: str = "") -> list[dict]:
    with _LOCK:
        records = [_sync_muse({**r, "kind": r.get("kind") or "video"}) for r in _load()]
        _save(records)
    if user.get("role") != "admin":
        records = [r for r in records if r.get("owner") == user.get("username")]
    if kind:
        records = [r for r in records if r.get("kind") == kind]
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


def _update_quiet(rid: str, **fields) -> None:
    """key标签落盘容错：记录不存在（测试直调等）不阻断生成主流程。"""
    try:
        _update(rid, **fields)
    except Exception:  # noqa: BLE001
        pass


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
    rec = {"id": rid, "kind": "video", "owner": user.get("username") or "", "prompt": prompt.strip(),
           **v, "images": rels, "status": "pending_confirm",
           "estimated_cost": price["estimated_cost"],
           "price_estimated": price["price_estimated"],
           "output_path": "", "task_id": "", "task_status": "", "error": "",
           "project_id": "", "attached": None,  # 3.0 挂项目后回填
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
    _acct = (user or {}).get("username") or rec.get("owner") or ""
    ready, hint = (_image_ready(rec["model"], _acct)
                   if rec.get("kind") == "image"
                   else _ready(rec["model"], _acct))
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


def _effective_prompt(rec: dict) -> str:
    """修改意见最高优先级硬约束置顶（与商品短剧⑤同口径）；记录里 prompt
    保存用户编辑后的正文，instruction 单独留痕，生成时才拼。"""
    instr = str(rec.get("instruction") or "").strip()
    if not instr:
        return rec["prompt"]
    from .checker import video_instruction_block
    block = video_instruction_block(instr)
    return (block + "\n" + rec["prompt"]) if block else rec["prompt"]


def regenerate_record(user: dict, rid: str, *, prompt: str | None = None,
                      instruction: str = "") -> dict:
    """视频重新生成：克隆为新记录生成（旧记录/旧片保留可查），
    提示词预填可改、修改意见最高优先级，参考图原样复制挂载不变。
    调用方已过 confirm/付费权限闸门。"""
    import shutil
    old = get_record(user, rid)
    if old["status"] == "generating":
        raise ValueError("该创作正在生成中，等完成或失败后再重新生成")
    new_prompt = old["prompt"] if prompt is None else str(prompt or "").strip()
    if not new_prompt:
        raise ValueError("提示词不能为空（取消重生则原记录不变）")
    home = creation_home()
    images = []
    for rel in old.get("images") or []:
        f = home / rel
        if f.is_file():
            images.append((f.name, f.read_bytes()))
    if old.get("kind") == "image":
        rec = create_image_record(user, prompt=new_prompt, model=old["model"],
                                  mode=old["mode"], aspect=old["aspect"],
                                  images=images)
    else:
        rec = create_record(user, prompt=new_prompt, model=old["model"],
                            mode=old["mode"], duration=old["duration"],
                            aspect=old["aspect"],
                            resolution=old["resolution"], images=images)
    _update(rec["id"], instruction=(instruction or "").strip(),
            parent_id=rid, prompt_edited=new_prompt != old["prompt"])
    return confirm_record(user, rec["id"])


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
    is_image = rec.get("kind") == "image"
    mode = ({"text_to_image": "text_to_image",
             "reference_image": "reference_to_image"}[rec["mode"]] if is_image else
            {"text_to_video": "text_to_video", "first_frame": "first_frame",
             "first_last_frame": "first_last_frame",
             "reference_image": "reference_to_video"}[rec["mode"]])
    out = home / rec["id"] / ("output.png" if is_image else "output.mp4")
    manifest = {
        "task_id": task_id, "suite": "muse", "kind": "image" if is_image else "video", "mode": mode,
        "project": "__creation__", "episode": "",
        "node": {"type": "create", "id": rec["id"], "label": f"创作页 {rec['id']}"},
        "asset": None, "prompt": _effective_prompt(rec),
        "generation_instruction": (
            f"创作页独立图片（无项目）：按提示词生成 {rec['aspect']} 画幅图片，"
            "写回 target.path（仓库相对路径）；参考图在 references，角色见 role。"
            if is_image else
            f"创作页独立视频（无项目）：按提示词生成约 {rec['duration']} 秒、"
            f"{rec['aspect']} 画幅视频，写回 target.path（仓库相对路径）；"
            "参考图在 references（仓库相对路径），首帧/尾帧/参考图角色见 role。"),
        "skill_refs": SKILL_REFS["image" if is_image else "video"],
        "aspect_ratio": rec["aspect"], "negative_prompt": "", "style": None,
        "params": {"duration": rec.get("duration", 0), "aspect_ratio": rec["aspect"],
                   "create_id": rec["id"],
                   "user_instruction": str(rec.get("instruction") or ""),
                   "parent_id": rec.get("parent_id") or "",
                   "segment_prompt": rec["prompt"]},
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
        out = run_paid_image(rec) if rec.get("kind") == "image" else run_paid(rec)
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
            prompt=_effective_prompt(rec), duration=rec["duration"], ratio=rec["aspect"],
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
    spec = pd_video.model_spec(rec["model"])
    if spec["provider"] == "dashscope":
        payload = pd_video.dashscope_payload(
            rec["model"], _effective_prompt(rec), image_paths, duration=rec["duration"],
            ratio=rec["aspect"], resolution=rec["resolution"])
        for item, role in zip(payload["input"]["media"], role_list):
            item["type"] = role
        host = pd_video.dashscope_host()
        headers = {"Authorization": f"Bearer {settings.dashscope_api_key}",
                   "Content-Type": "application/json", "X-DashScope-Async": "enable"}
        r = client.post(f"{host}/api/v1/services/aigc/video-generation/video-synthesis",
                        headers=headers, json=payload)
        r.raise_for_status()
        task_id = (r.json().get("output") or {}).get("task_id")
        if not task_id:
            raise ValueError(f"百炼未返回 task_id: {r.text[:300]}")
        pd_video._poll_and_download(
            client, poll_url=f"{host}/api/v1/tasks/{task_id}", headers=headers, out=out,
            extract_url=lambda d: ((d.get("output") or {}).get("task_status"),
                                   (d.get("output") or {}).get("video_url")))
    elif spec["provider"] == "ciyuan":
        first = image_paths[0] if rec["mode"] in ("first_frame", "first_last_frame") else None
        last = image_paths[1] if rec["mode"] == "first_last_frame" and len(image_paths) > 1 else None
        refs = image_paths if rec["mode"] == "reference_image" else []
        payload = pd_video.ciyuan_payload(
            _effective_prompt(rec), refs, duration=rec["duration"], ratio=rec["aspect"],
            resolution=rec["resolution"], first_frame=first, last_frame=last)
        pd_video.run_ciyuan_video(
            client, payload, out, account=rec.get("owner") or "",
            progress_cb=lambda **kw: _update_quiet(
                rec["id"],
                **{k: kw[k] for k in ("account", "key_label", "key_id",
                                      "key_source", "key_fingerprint")
                   if kw.get(k)}))
    else:
        payload = pd_video.seedance_payload(
            rec["model"], _effective_prompt(rec), image_paths, duration=rec["duration"],
            ratio=rec["aspect"], resolution=rec["resolution"])
        for item, role in zip(payload["content"][1:], role_list):
            item["role"] = role
        if rec["model"] == "seedance" and settings.seedance_model:
            payload["model"] = settings.seedance_model
        from . import key_pool
        try:
            _rk = key_pool.resolve(rec.get("owner") or "", "ark",
                                   settings.ark_api_key)
        except key_pool.KeyPoolError as e:
            raise ValueError(str(e)) from e
        if not _rk.key:
            raise ValueError("ARK_API_KEY 未配置（填 app/.env 后重启）")
        _update_quiet(rec["id"], **_rk.ref())
        base = settings.ark_base_url.rstrip("/")
        headers = {"Authorization": f"Bearer {_rk.key}",
                   "Content-Type": "application/json"}
        r = client.post(f"{base}/contents/generations/tasks", headers=headers, json=payload)
        r.raise_for_status()
        task_id = r.json().get("id")
        if not task_id:
            raise ValueError(f"方舟未返回任务 id: {r.text[:300]}")
        pd_video._poll_and_download(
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


def create_image_record(user: dict, *, prompt: str, model: str, mode: str,
                        aspect: str, images: list[tuple[str, bytes]]) -> dict:
    """创作图片记录（不生成）：生成必须再过 confirm 计费闸门。"""
    v = validate_image(prompt=prompt, model=model, mode=mode, aspect=aspect,
                       image_count=len(images))
    rid = "CI-" + uuid.uuid4().hex[:10]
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
    price = preview_image(prompt=prompt, model=model, mode=mode, aspect=aspect,
                          image_count=len(images))
    rec = {"id": rid, "kind": "image", "owner": user.get("username") or "",
           "prompt": prompt.strip(), **v, "duration": 0, "resolution": "",
           "images": rels, "status": "pending_confirm",
           "estimated_cost": price["estimated_cost"], "price_estimated": False,
           "output_path": "", "task_id": "", "task_status": "", "error": "",
           "project_id": "", "attached": None, "created_at": time.time()}
    with _LOCK:
        records = _load()
        records.append(rec)
        _save(records)
    return rec


def run_paid_image(rec: dict) -> str:
    """付费图片生成（confirm 后）：复用 media.run_image 落创作目录。"""
    from . import media
    spec = CREATE_IMAGE_MODELS[rec["model"]]
    home = creation_home()
    ref = str(home / rec["images"][0]) if rec["images"] else None
    job = media.run_image(_effective_prompt(rec), pid="__creation__", ep="EP001",
                          aspect_ratio=rec["aspect"], image_model=spec["model"],
                          shot="output", out_dir=home / rec["id"],
                          node_type="create_image", provider=spec["provider"],
                          reference_image=ref,
                          account=rec.get("owner") or "")
    if job.get("key_label"):
        _update_quiet(rec["id"], account=job.get("account") or "",
                      key_label=job.get("key_label") or "")
    src = Path(job["output_path"])
    out = home / rec["id"] / f"output{src.suffix.lower()}"
    if src.resolve() != out.resolve():
        out.write_bytes(src.read_bytes())
    return f"{rec['id']}/{out.name}"


# ------------------------------------------------------------------ 挂项目
def attach_record(user: dict, rid: str, project: Project, *, episode: str = "",
                  segment: str = "", category: str = "scene", name: str = "",
                  select: bool = False) -> dict:
    """作品挂项目直接复用：图片登记三层资产作参考图；视频选集登记段版本+尾帧。"""
    from . import nodes as node_layer
    rec = get_record(user, rid)
    if rec["status"] != "succeeded" or not rec.get("output_path"):
        raise ValueError("作品还没生成完成，不能挂项目")
    src = creation_home() / rec["output_path"]
    if not src.is_file():
        raise ValueError("作品文件不存在")
    if rec.get("kind") == "image":
        if category not in node_layer.ASSET_CATEGORIES:
            raise ValueError(f"未知资产类别: {category}")
        entry = node_layer.upload_asset(
            project, src.read_bytes(), src.name, category=category,
            name=(name or rec["prompt"][:24] or rid).strip())
        attached = {"kind": "image", "project_id": project.root.name,
                    "ref": entry["ref"], "category": category,
                    "name": entry["name"], "path": entry["path"],
                    "version": entry["version"]}
    else:
        ep = (episode or "").strip()
        if not ep:
            raise ValueError("视频挂项目必须选剧集")
        if not (project.root / "剧集" / ep).is_dir():
            raise ValueError(f"剧集不存在: {ep}")
        seg = (segment or "").strip()
        if not seg:  # 自动新建下一段
            tree = node_layer.video_tree(project)
            segs = next((e["segments"] for e in tree["episodes"]
                         if e["episode"] == ep), [])
            head = int(ep[2:]) if ep[2:].isdigit() else 1
            nums = [int(s["seg"].split("-")[1]) for s in segs
                    if s["seg"].startswith(f"{head}-")]
            seg = f"{head}-{(max(nums) + 1) if nums else 1}"
            node_layer.create_segment(project, ep, seg, prompt=rec["prompt"],
                                      duration=int(rec.get("duration") or 5))
        ver = node_layer.import_video(project, ep, seg, src.read_bytes(), src.name)
        if select:
            node_layer.select_video_version(project, ep, seg, ver["version"])
        attached = {"kind": "video", "project_id": project.root.name,
                    "episode": ep, "segment": seg, "version": ver["version"],
                    "path": ver["path"], "tail_frame": ver.get("tail_frame", ""),
                    "selected": bool(select)}
    _update(rid, project_id=project.root.name, attached=attached)
    return {"record": get_record(user, rid), "attached": attached}
