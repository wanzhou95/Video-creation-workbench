"""商品短剧 router（架构拆分第 6b 第一刀自 main.py 逐字搬出）：设置/参考视频/
转写/④资产。main 在原注册位置 include_router，路由顺序不变；公共助手从
web_common import，业务调用直引 pd_*（load_segments 仍在 product_drama 残余，
第 7 步再直引）。付费确认闸门逻辑零改动。
"""
from __future__ import annotations

import json
import threading
import time
import uuid
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from starlette.background import BackgroundTask
from pydantic import BaseModel

from .config import settings
from .jobs import JOBS, list_jobs as list_app_jobs
from .project import Project
from . import nodes as node_layer
from . import provider_errors
from . import product_drama
from . import pd_assets
from . import pd_duration
from . import pd_script
from . import pd_segments
from . import pd_video
try:
    from . import transcribe as transcribe_mod
except Exception:  # 转写模块未落盘/依赖缺失时后端照常启动，功能明示未安装（同 main 口径）
    class _TranscribeStub:
        @staticmethod
        def status():
            return {"ready": False, "package": False, "package_version": "",
                    "model": False, "vad": False, "model_dir": "",
                    "model_name": "SenseVoice-Small int8（sherpa-onnx）",
                    "installing": False, "install_progress": "",
                    "install_error": "本地转写模块未安装"}

        @staticmethod
        def install_models_async():
            return _TranscribeStub.status()

    transcribe_mod = _TranscribeStub()
from .web_common import (PD_MODEL, PD_MODEL_MSG, PD_RESOLUTION, _apply_studio_model,
    _auth_user, _lock_holder, _paid_allowed, _pd_resolution, _project,
    _project_lock_key, _require_paid, _studio_model)

router = APIRouter()


class ProductDramaIn(BaseModel):
    """商品短剧设置写回：只传要改的字段。"""
    flow: str | None = None
    target_seconds: float | None = None
    target_seconds_manual: bool | None = None
    target_model: str | None = None
    resolution: str | None = None
    inspiration: str | None = None
    instruction: str | None = None
    product: dict | None = None
    text_provider: str | None = None  # ark|siliconflow|zhipu|muse（①②③文本模型）


def _direct_estimate(p, stage: str):
    """②③直调批预计调用次数/token（确认框测算口径）。"""
    try:
        from .engine import estimate_direct_stage
        return estimate_direct_stage(p, "EP001", stage)
    except Exception:  # noqa: BLE001 估算失败不阻塞设置页
        return None


@router.get("/api/projects/{pid}/product-drama/settings")
def product_drama_settings(pid: str):
    p = _project(pid)
    cfg = p.product_drama()
    model = PD_MODEL  # 旧 target 自动回退，不改旧项目文档本身
    _sf_notice = ""
    if cfg.get("text_provider") == "siliconflow":
        cfg = {**cfg, "text_provider": "ark"}
        _sf_notice = "原选硅基流动已下线，已回落火山方舟 DeepSeek"
    cfg = {**cfg, "target_model": PD_MODEL, "resolution": PD_RESOLUTION}
    _script = pd_segments.load_script_text(p.root, "EP001")
    _orig_f = p.ep_dir("EP001") / "原剧本.md"
    _orig = (_orig_f.read_text(encoding="utf-8", errors="replace")
             if _orig_f.is_file() else "")
    # 时长来源对照①原剧本（975s），不拿②页眉自报当实际时长
    _dur = pd_duration.effective_target_seconds(cfg, _orig or _script)
    _implant_plan = pd_script.implant_duration_plan(
        cfg, _orig, _script)
    target = _dur["seconds"]
    full = json.loads(p.config_path.read_text(encoding="utf-8"))
    try:
        resolution = _pd_resolution(model, cfg=cfg)
    except ValueError:
        resolution = pd_video.default_resolution(model)
    _holder = _lock_holder(_project_lock_key(pid))
    if not _holder:
        pd_assets.auto_repair_deterministic(p, "EP001")
    return {"settings": cfg,
            "models": {PD_MODEL: pd_video.VIDEO_MODELS[PD_MODEL]},
            "running_stage": (_holder or {}).get("stage") or "",
            "resolution": resolution,
            "duration_source": _dur,
            "implant_duration_plan": _implant_plan,
            "direct_estimates": {
                st: _direct_estimate(p, st)
                for st in ("product-implant", "segment-prompts")},
            "plan": pd_duration.plan_segments(target, model),
            "completeness": {**pd_segments.segment_completeness(
                product_drama.load_segments(p.root, "EP001"), target, model,
                characters=pd_script.load_character_table(
                    p.root, "EP001")["characters"],
                script_text=_script, duration_source=_dur),
                "auto_repaired": pd_assets.auto_repair_deterministic(
                    p, "EP001")},
            "suite": full.get("generation_suite") or "",
            "studio_model": _studio_model(full),
            "text_models": settings.text_channel_options(),
            "text_provider_notice": _sf_notice,
            "llm_model": settings.text_model_label(
                prefer=cfg.get("text_provider") or None)}


@router.put("/api/projects/{pid}/product-drama/settings")
def product_drama_settings_put(pid: str, body: ProductDramaIn,
                               request: Request):
    p = _project(pid)
    if body.text_provider:
        tp = body.text_provider.strip().lower()
        if tp == "siliconflow":
            tp = "ark"
            body.text_provider = "ark"
        if tp not in ("ark", "zhipu", "muse"):
            raise HTTPException(400, f"未知文本模型通道: {tp}")
        if tp == "muse":
            node_layer.set_project_suite(p, "muse")
        else:
            _require_paid(request)
            opt = next((o for o in settings.text_channel_options()
                        if o["id"] == tp), None)
            if not opt or not opt["configured"]:
                raise HTTPException(400, f"文本通道 {tp} 未配置 key，不能选")
            node_layer.set_project_suite(p, "api")
    if body.target_model and body.target_model != PD_MODEL:
        raise HTTPException(400, PD_MODEL_MSG + f"（收到 {body.target_model}）")
    old_cfg = p.product_drama() or {}
    old_model = str(old_cfg.get("target_model") or "")
    eff_model = PD_MODEL
    data = body.model_dump(exclude_none=True)
    if body.target_seconds is not None and body.target_seconds_manual is None:
        data["target_seconds_manual"] = body.target_seconds > 0
    if body.resolution is not None:
        try:
            data["resolution"] = _pd_resolution(eff_model, body.resolution)
        except ValueError as e:
            raise HTTPException(400, str(e))
    elif str(old_cfg.get("resolution") or "").upper() != PD_RESOLUTION:
        # 旧 720P/未存档位回退固定 480P 并落盘
        data["resolution"] = PD_RESOLUTION
    if old_model != PD_MODEL:
        data["target_model"] = PD_MODEL
    cfg = p.set_product_drama(data)
    if body.target_model and body.target_model != old_model:
        # ①③改目标模型 = 选付费通道：同步 api 套与顶部选择器（双向一致）；
        # 未改模型只存其它设置时不动套件（Muse 套保存灵感不被踢出）
        _apply_studio_model(p, body.target_model)
        cfg = p.product_drama()
    if body.target_seconds:
        p.update_basic(target_seconds=int(body.target_seconds))
    return {"settings": cfg}


@router.post("/api/projects/{pid}/product-drama/reference-video", status_code=201)
async def product_drama_reference_upload(pid: str, file: UploadFile = File(...)):
    """上传参考视频并解析：时长/关键帧/音频/转写（可选）落 输入/参考视频/。"""
    p = _project(pid)
    name = Path(file.filename or "reference.mp4").name
    if Path(name).suffix.lower() not in (".mp4", ".mov", ".mkv", ".webm", ".avi"):
        raise HTTPException(400, "参考视频只支持 mp4/mov/mkv/webm/avi")
    data = await file.read()
    if len(data) > 2 * 1024 * 1024 * 1024:
        raise HTTPException(413, "参考视频过大（上限 2GB）")
    d = p.input_dir() / "参考视频"
    d.mkdir(parents=True, exist_ok=True)
    target = d / name
    target.write_bytes(data)
    rel = target.relative_to(p.root).as_posix()
    try:
        result = pd_script.analyze_reference_video(p.root, rel)
    except ValueError as e:
        raise HTTPException(400, str(e))
    # 尽量还原原剧本：手动时长留空时按原片实际时长，不写手动值
    p.set_product_drama({"reference": {"file": rel, "duration": result["duration"]}})
    result["target_seconds"] = int(round(result["duration"]))
    return result


@router.get("/api/projects/{pid}/product-drama/reference-video")
def product_drama_reference_status(pid: str):
    p = _project(pid)
    f = p.input_dir() / "参考视频" / "解析.json"
    if not f.is_file():
        return {"exists": False, "transcribe": transcribe_mod.status()}
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return {"exists": False, "transcribe": transcribe_mod.status()}
    # ①确认框明示将发送的全帧张数/台词字数/估算（与实际发送同一计划）
    plan = pd_script.reference_frame_plan(p.root)
    data["frame_plan"] = {k: plan[k] for k in (
        "count", "frames_total", "over_limit", "has_subtitle",
        "has_transcript", "transcript_chars", "transcript_lines",
        "transcript_source", "est_image_tokens", "est_text_tokens",
        "est_cost_per_round")}
    data["transcribe"] = transcribe_mod.status()
    data["transcribing"] = bool(_REF_TRANSCRIBE_JOBS.get(pid, {}).get("running"))
    data["transcribe_error"] = _REF_TRANSCRIBE_JOBS.get(pid, {}).get("error", "")
    return {"exists": True, **data}


# 参考视频补转写后台任务（pid → {running, error}），页面轮询状态
_REF_TRANSCRIBE_JOBS: dict[str, dict] = {}


@router.post("/api/projects/{pid}/product-drama/reference-transcribe")
def product_drama_reference_transcribe(pid: str):
    """对已解析参考视频补跑 SenseVoice 本地转写（后台，状态轮询）。"""
    p = _project(pid)
    if _REF_TRANSCRIBE_JOBS.get(pid, {}).get("running"):
        return {"running": True}
    if not transcribe_mod.status()["ready"]:
        raise HTTPException(400, "本地转写未安装，先点「一键安装本地转写模型」")
    _REF_TRANSCRIBE_JOBS[pid] = {"running": True, "error": ""}

    def _run():
        try:
            pd_script.transcribe_reference(p.root)
            _REF_TRANSCRIBE_JOBS[pid] = {"running": False, "error": ""}
        except Exception as e:      # 页面明示失败原因，可重试
            _REF_TRANSCRIBE_JOBS[pid] = {"running": False, "error": str(e)}

    threading.Thread(target=_run, daemon=True,
                     name=f"ref-transcribe-{pid}").start()
    return {"running": True}


@router.post("/api/product-drama/transcribe-install")
def product_drama_transcribe_install():
    """一键安装本地转写（sherpa-onnx + SenseVoice 模型，后台下载）。"""
    return transcribe_mod.install_models_async()


@router.get("/api/product-drama/transcribe-status")
def product_drama_transcribe_status():
    return transcribe_mod.status()


class ReferenceTranscriptIn(BaseModel):
    text: str


@router.get("/api/projects/{pid}/product-drama/reference-transcript")
def product_drama_reference_transcript_get(pid: str):
    p = _project(pid)
    f = p.input_dir() / "参考视频" / "解析.json"
    if not f.is_file():
        raise HTTPException(404, "还没有参考视频解析")
    meta = json.loads(f.read_text(encoding="utf-8"))
    text, source = pd_script.reference_transcript_text(p.root, meta)
    return {"text": text, "source": source,
            "edited": bool(meta.get("transcript_edited")),
            "note": meta.get("transcript_note") or ""}


@router.put("/api/projects/{pid}/product-drama/reference-transcript")
def product_drama_reference_transcript_put(pid: str,
                                          body: ReferenceTranscriptIn):
    """保存用户修订台词（生成优先用修订版，等同手动字幕优先级）。"""
    p = _project(pid)
    d = p.input_dir() / "参考视频"
    f = d / "解析.json"
    if not f.is_file():
        raise HTTPException(404, "还没有参考视频解析")
    meta = json.loads(f.read_text(encoding="utf-8"))
    (d / "转写台词.txt").write_text(body.text, encoding="utf-8")
    meta["transcript_edited"] = True
    f.write_text(json.dumps(meta, ensure_ascii=False, indent=2),
                 encoding="utf-8")
    return {"ok": True, "chars": len(body.text)}


# ---- ④设定图生成进度（批量/单张 job 落库，刷新可恢复）----
_ASSET_ACTIVE = ("queued", "running")


def _asset_job_view(job: dict) -> dict:
    started = job.get("started") or 0
    return {"id": job.get("id"), "kind": job.get("kind"),
            "status": job.get("status"), "file": job.get("file") or "",
            "name": job.get("name") or "", "asset_kind": job.get("asset_kind") or "",
            "suite": job.get("suite") or "", "provider": job.get("provider") or "",
            "model": job.get("model") or "",
            "model_label": job.get("model_label") or "",
            "cost": job.get("cost"), "started": started,
            "elapsed_seconds": max(0, int(time.time() - started)) if started else 0,
            "finished": job.get("finished"), "error": job.get("error") or "",
            "phase": job.get("phase") or "", "task_id": job.get("task_id") or "",
            "batch_id": job.get("batch_id") or "",
            "total": job.get("total") or 0, "done": job.get("done") or 0,
            "success": job.get("success") or 0, "failed": job.get("failed") or 0,
            "muse_created": job.get("muse_created") or 0,
            "current": job.get("current") or "",
            "current_name": job.get("current_name") or "",
            "total_cost": job.get("total_cost"),
            "errors": job.get("errors") or [], "note": job.get("note") or "",
            "stopped_reason": job.get("stopped_reason") or "",
            "cancel_requested": bool(job.get("cancel_requested"))}


def _asset_jobs(pid: str, ep: str) -> tuple[dict, dict | None]:
    """④每张最新子 job + 最新批量 job（刷新恢复进度面板/卡状态）。"""
    jobs = [j for j in list_app_jobs(
        pid, kinds=("asset_produce", "asset_batch"), limit=300)
        if j.get("episode") == ep]
    by_file: dict[str, dict] = {}
    batch = None
    for job in jobs:  # 新→旧，每文件只取最新
        if job.get("kind") == "asset_batch":
            if batch is None:
                batch = _asset_job_view(job)
            continue
        f = job.get("file")
        if f and f not in by_file:
            by_file[f] = _asset_job_view(job)
    return by_file, batch


def _attach_asset_jobs(out: dict, pid: str, ep: str) -> dict:
    by_file, batch = _asset_jobs(pid, ep)
    for a in out.get("assets") or []:
        job = by_file.get(a.get("file"))
        if job and job.get("phase") == "muse_task" and a.get("exists"):
            # Muse 巡检已回写落盘：排队任务视为完成，不再假装等待
            job = {**job, "status": "done", "phase": "written_back",
                   "error": ""}
        a["job"] = job
    out["batch_job"] = batch
    return out


def _active_asset_job(pid: str, ep: str, file: str | None = None):
    by_file, batch = _asset_jobs(pid, ep)
    if batch and batch["status"] in _ASSET_ACTIVE and not batch.get("cancel_requested"):
        if file is None or file in by_file and \
                by_file[file]["status"] in _ASSET_ACTIVE:
            return batch
        if file is None:
            return batch
    for f, job in by_file.items():
        if job["status"] in _ASSET_ACTIVE and job.get("phase") != "muse_task" \
                and (file is None or f == file):
            return job
    return None


def _asset_channel_meta(status: dict, suite: str, provider, model):
    if suite == "muse":
        return "muse", "", "Muse 队列", 0
    for c in status.get("image_channels") or []:
        if c.get("provider") == provider and (not model or c.get("model") == model):
            return provider, c.get("model") or model or "", c.get("label") or provider, c.get("price") or 0
    return provider or "", model or "", provider or "生图模型", 0


def _require_studio_image_channel(scene, suite, provider, model):
    """商品短剧工作室④生图只保留 Seedream + Muse（2026-12-17）：
    scene=studio 且付费通道不是火山 Seedream 时明确拒绝，不静默换
    通道计费；节点工作台等其他入口不带 scene，不受影响。"""
    if scene == "studio" and suite != "muse" and provider \
            and provider != "volcengine":
        raise HTTPException(
            400, "商品短剧工作室生图只保留火山 Seedream 与 Muse 队列，"
                 f"已移除的模型（{provider}/{model or ''}）不能在这里使用，"
                 "请在确认框换 Seedream 或 Muse ¥0")


def _start_asset_batch(pid: str, ep: str, todo: list, *, suite: str,
                       provider, model, confirm: bool, status: dict,
                       prompt_overrides: dict | None = None,
                       prompt_variable_overrides: dict | None = None) -> dict:
    """批量缺图后台逐张生成：子 job 先排队落库，进度/取消/失败继续，
    余额不足停批；Muse 逐张建队列任务（巡检回写）。"""
    # 同一文件只排一张：todo 重复条目会覆盖 child_ids 并把同一
    # 张图生成两次重复扣费；保留首现、顺序不变。
    _seen_files: set[str] = set()
    _unique_todo: list = []
    for a in todo:
        if a["file"] in _seen_files:
            continue
        _seen_files.add(a["file"])
        _unique_todo.append(a)
    todo = _unique_todo
    provider, model, label, price = _asset_channel_meta(
        status, suite, provider, model)
    jid = "ASTB-" + uuid.uuid4().hex[:10]
    billable = [a for a in todo if a.get("kind") != "product"
                and not a.get("prompt_incomplete")]
    JOBS[jid] = {"id": jid, "kind": "asset_batch", "stage": "assets",
                 "episode": ep, "status": "running", "started": time.time(),
                 "pid": pid, "total": len(todo), "done": 0, "success": 0,
                 "failed": 0, "muse_created": 0, "current": "",
                 "current_name": "", "suite": suite, "provider": provider,
                 "model": model, "model_label": label,
                 "total_cost": round(price * len(billable), 2),
                 "errors": [], "cancel_requested": False}
    child_ids = {}
    for a in todo:
        cid = "AST-" + uuid.uuid4().hex[:10]
        child_ids[a["file"]] = cid
        JOBS[cid] = {"id": cid, "kind": "asset_produce", "stage": "assets",
                     "episode": ep, "status": "queued", "started": time.time(),
                     "pid": pid, "file": a["file"], "name": a.get("name") or "",
                     "asset_kind": a.get("kind") or "", "suite": suite,
                     "provider": provider, "model": model,
                     "model_label": label,
                     "cost": 0 if a.get("kind") == "product"
                     or a.get("prompt_incomplete") else price,
                     "phase": "queued", "batch_id": jid}

    def _run_all():
        proj = Project(settings.projects_root / pid)
        success = failed = muse_created = processed = 0
        stopped = ""
        cp_auto_attempted = False
        for idx, a in enumerate(todo):
            cid = child_ids[a["file"]]
            if (JOBS[jid].get("cancel_requested")
                    or (JOBS.get(cid) or {}).get("status") == "cancelled"):
                if (JOBS.get(cid) or {}).get("status") != "cancelled":
                    JOBS[cid].update(status="cancelled", ok=False,
                                     error="已取消，未开始生成未计费",
                                     finished=time.time())
                processed += 1
                JOBS[jid].update(done=processed, success=success,
                                 failed=failed, muse_created=muse_created)
                continue
            JOBS[jid].update(current=a["file"],
                             current_name=a.get("name") or a["file"],
                             done=processed, success=success, failed=failed,
                             muse_created=muse_created)
            JOBS[cid].update(status="running", started=time.time(),
                             phase="generating")
            try:
                # 差异化提示词整批只自动生成一次：逐张调用
                # generate_assets 时若每张都 ensure，失败回落
                # （缓存仍非 fresh）会让每张人物图重复付费文本
                # 调用且拖慢整批（取消/等待超时后线程串批）；
                # 首张尝试后后续张不再重试。
                _cp_eligible = (
                    a.get("kind") == "character"
                    and not (prompt_overrides or {}).get(a["file"])
                    and a["file"] not in (prompt_variable_overrides or {})
                    and not a.get("prompt_manual_locked"))
                _cp_auto = _cp_eligible and not cp_auto_attempted
                if _cp_eligible:
                    cp_auto_attempted = True
                out = pd_assets.generate_assets(
                    proj, ep, suite=suite, confirm=confirm,
                    files=[a["file"]], provider=provider, model=model,
                    prompt_overrides=prompt_overrides,
                    prompt_variable_overrides=prompt_variable_overrides,
                    character_prompts_auto=_cp_auto)
                res = (out.get("results") or [{}])[0]
                st = res.get("status") or ""
                if st == "muse_task":
                    muse_created += 1
                    JOBS[cid].update(status="queued", phase="muse_task",
                                     task_id=res.get("task_id") or "",
                                     error="")
                elif st == "download_failed":
                    failed += 1
                    err = res.get("error") or "已生成待下载"
                    JOBS[cid].update(status="error", ok=False,
                                     phase="download_failed", error=err,
                                     finished=time.time())
                    errs = list(JOBS[jid].get("errors") or [])
                    errs.append({"file": a["file"], "error": err})
                    JOBS[jid].update(errors=errs)
                elif st in ("generated", "copied_original", "kept_existing"):
                    success += 1
                    JOBS[cid].update(status="done", ok=True, phase=st,
                                     finished=time.time(), error="")
                elif st == "failed_balance" or out.get("stopped"):
                    failed += 1
                    err = res.get("error") or (out.get("stopped") or {}).get("error") or "余额不足"
                    JOBS[cid].update(status="error", ok=False, error=err,
                                     finished=time.time())
                    errs = list(JOBS[jid].get("errors") or [])
                    errs.append({"file": a["file"], "error": err})
                    stopped = "balance"
                    # 剩余排队子 job 标未提交未计费
                    for b in todo[idx + 1:]:
                        bid2 = child_ids[b["file"]]
                        if (JOBS.get(bid2) or {}).get("status") == "queued":
                            JOBS[bid2].update(
                                status="cancelled", ok=False,
                                error="余额不足停批，未提交未计费",
                                finished=time.time())
                    processed += 1
                    JOBS[jid].update(done=processed, success=success,
                                     failed=failed, muse_created=muse_created,
                                     errors=errs, current="", current_name="",
                                     stopped_reason="balance", error=err,
                                     note="余额不足已停止后续生成；已生成的保留，"
                                          "未生成的未计费；充值后重试，或换 Muse ¥0 继续")
                    break
                else:
                    failed += 1
                    err = res.get("error") or res.get("note") or f"生成未完成（{st or '无结果'}）"
                    JOBS[cid].update(status="error", ok=False, error=err,
                                     finished=time.time())
                    errs = list(JOBS[jid].get("errors") or [])
                    errs.append({"file": a["file"], "error": err})
                    JOBS[jid].update(errors=errs)
            except Exception as e:  # noqa: BLE001 单张失败继续整批
                failed += 1
                JOBS[cid].update(status="error", ok=False,
                                 error=f"{type(e).__name__}: {e}",
                                 finished=time.time())
                errs = list(JOBS[jid].get("errors") or [])
                errs.append({"file": a["file"], "error": str(e)})
                JOBS[jid].update(errors=errs)
                if getattr(e, "balance", False) or \
                        provider_errors.is_balance_error(str(e)):
                    stopped = "balance"
                    for b in todo[idx + 1:]:
                        bid2 = child_ids[b["file"]]
                        if (JOBS.get(bid2) or {}).get("status") == "queued":
                            JOBS[bid2].update(
                                status="cancelled", ok=False,
                                error="余额不足停批，未提交未计费",
                                finished=time.time())
                    processed += 1
                    JOBS[jid].update(done=processed, success=success,
                                     failed=failed, muse_created=muse_created,
                                     current="", current_name="",
                                     stopped_reason="balance", error=str(e),
                                     note="余额不足已停止后续生成；已生成的保留，"
                                          "未生成的未计费；充值后重试，或换 Muse ¥0 继续")
                    break
            processed += 1
            JOBS[jid].update(done=processed, success=success, failed=failed,
                             muse_created=muse_created)
        cancelled = bool(JOBS[jid].get("cancel_requested"))
        note = JOBS[jid].get("note") or ""
        if cancelled and not stopped:
            note = ("已取消：未开始的设定图不再生成未计费；"
                    "取消时正在生成的那张已提交，结果保留")
        elif muse_created and not stopped:
            note = (f"已建 {muse_created} 个 Muse 任务，巡检生成回写后"
                    "回④确认登记；卡片显示排队等待回写")
        JOBS[jid].update(status="cancelled" if cancelled and not stopped else "done",
                         ok=failed == 0 and not cancelled,
                         done=max(processed, JOBS[jid].get("done") or 0),
                         success=success, failed=failed,
                         muse_created=muse_created, current="",
                         current_name="", note=note, finished=time.time())

    threading.Thread(target=_run_all, daemon=True).start()
    return _asset_job_view(JOBS[jid])



class ProductAssetsIn(BaseModel):
    suite: str | None = None
    confirm: bool = False
    files: list[str] | None = None
    provider: str | None = None
    model: str | None = None
    scene: str = ""  # studio=商品短剧工作室（生图只留 Seedream/Muse）
    prompt_overrides: dict | None = None
    # 双框批量：每张差异框内容（改过即手动锁定）；旧全文
    # prompt_overrides 兼容迁移，固定段不重复拼接
    prompt_variable_overrides: dict | None = None


@router.get("/api/projects/{pid}/product-drama/assets")
def product_drama_assets(pid: str, ep: str = "EP001", request: Request = None):
    out = _attach_asset_jobs(pd_assets.assets_status(_project(pid), ep),
                             pid, ep)
    # ④确认框生图模型下拉据此灰化付费通道（付费禁用只能选 Muse）
    out["paid_allowed"] = _paid_allowed(_auth_user(request)) \
        if request is not None else True
    return out


class ProductAssetPromptManualIn(BaseModel):
    file: str = ""
    variable: str = ""


@router.put("/api/projects/{pid}/product-drama/assets/prompt-manual")
def product_drama_asset_prompt_manual(pid: str,
                                      body: ProductAssetPromptManualIn,
                                      ep: str = "EP001"):
    """卡片差异框编辑保存：手动锁定落盘，系统汇总不覆盖。免费。"""
    try:
        return pd_assets.save_manual_asset_prompt(
            _project(pid), ep, body.file, body.variable)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/product-drama/assets/prompt-manual/clear")
def product_drama_asset_prompt_manual_clear(
        pid: str, body: ProductAssetPromptManualIn, ep: str = "EP001"):
    """恢复系统汇总：清除手动锁定。免费。"""
    try:
        return pd_assets.clear_manual_asset_prompt(
            _project(pid), ep, body.file)
    except ValueError as e:
        raise HTTPException(400, str(e))


class ProductAssetSkipIn(BaseModel):
    file: str = ""
    skip: bool = True


@router.put("/api/projects/{pid}/product-drama/assets/skip")
def product_drama_asset_skip(pid: str, body: ProductAssetSkipIn,
                             ep: str = "EP001"):
    """④卡片「不生成/恢复生成」开关：批量跳过不扣费、⑤降级文字。免费。"""
    try:
        return pd_assets.set_asset_skip(
            _project(pid), ep, body.file, body.skip)
    except ValueError as e:
        raise HTTPException(400, str(e))


class SegmentMountOptionalIn(BaseModel):
    file: str = ""
    optional: bool = True


@router.put("/api/projects/{pid}/product-drama/segments/{index}/mount-optional")
def product_drama_segment_mount_optional(
        pid: str, index: int, body: SegmentMountOptionalIn,
        ep: str = "EP001"):
    """⑤段卡移除/恢复挂载：移除后不被缺图拦截，文字描述生成。免费。"""
    try:
        return pd_assets.set_segment_mount_optional(
            _project(pid), ep, index, body.file, body.optional)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/product-drama/assets/delete")
def product_drama_asset_delete(pid: str, body: ProductAssetSkipIn,
                               ep: str = "EP001"):
    """④删除/取消选定图片：移入备份可恢复，回到缺图待选。免费。"""
    try:
        return pd_assets.delete_asset_image(_project(pid), ep, body.file)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/projects/{pid}/product-drama/assets/download-zip")
def product_drama_assets_download_zip(pid: str, ep: str = "EP001"):
    """批量下载④全部已就绪设定图 zip（内含文件名=卡片显示名+清单）。

    下载不计费，付费禁用账号也可用；账号隔离由中间件按 pid 校验
    （普通账号只能下自己项目，admin 全部）；无已就绪图 400 明示。
    临时 zip 在响应结束后清理。
    """
    try:
        tmp_path, zip_name, _plan = pd_video.build_assets_zip(
            _project(pid), ep)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return FileResponse(
        tmp_path, media_type="application/zip", filename=zip_name,
        background=BackgroundTask(lambda: tmp_path.unlink(missing_ok=True)))


class ProductAssetsCleanupIn(BaseModel):
    files: list[str] | None = None
    all: bool = False


@router.post("/api/projects/{pid}/product-drama/assets/cleanup-unreferenced")
def product_drama_assets_cleanup(pid: str, body: ProductAssetsCleanupIn,
                                 ep: str = "EP001"):
    """清理④未引用旧图（换剧本遗留）：整组移入 设定图/历史/
    未引用清理_<时间>/ 不直接抹除；被当前③引用的图拒绝清理。
    删除免费，不走付费拦截；项目归属校验同 _project。"""
    try:
        return pd_assets.cleanup_unreferenced_assets(
            _project(pid), ep, files=body.files, cleanup_all=body.all)
    except ValueError as e:
        raise HTTPException(400, str(e))


class CharacterTableIn(BaseModel):
    suite: str | None = None
    confirm: bool = False
    preview: bool = False


@router.get("/api/projects/{pid}/product-drama/character-table")
def product_drama_character_table(pid: str, ep: str = "EP001"):
    """人物表查看：五列行+来源+原文区块；缺表 found=false。免费。"""
    return pd_script.character_table_view(_project(pid), ep)


class CharacterTableSaveIn(BaseModel):
    rows: list[dict] | None = None
    raw_markdown: str | None = None
    source: str | None = None
    expected_mtime: int | None = None


@router.put("/api/projects/{pid}/product-drama/character-table")
def product_drama_character_table_save(pid: str,
                                       body: CharacterTableSaveIn,
                                       ep: str = "EP001"):
    """人物表保存：结构化行/原文二选一，写回来源文档（内嵌只换
    人物表区块），备份历史+mtime 冲突 409。编辑免费不拦付费。"""
    try:
        return pd_script.save_character_table(
            _project(pid), ep, rows=body.rows,
            raw_markdown=body.raw_markdown, source=body.source,
            expected_mtime=body.expected_mtime)
    except ValueError as e:
        raise HTTPException(409 if "保存冲突" in str(e) else 400, str(e))


@router.post("/api/projects/{pid}/product-drama/character-table/generate")
def product_drama_character_table_generate(pid: str, body: CharacterTableIn,
                                           request: Request,
                                           ep: str = "EP001"):
    """补生成人物表：Muse 套 ¥0 建队列任务；付费套文本模型
    preview 报价、confirm 才调用，付费禁用账号拦截。"""
    p = _project(pid)
    if not body.preview and \
            node_layer.effective_suite(p, ep, body.suite) != "muse":
        _require_paid(request)
    try:
        out = pd_script.generate_character_table(
            p, ep, suite=body.suite, confirm=body.confirm,
            preview=body.preview)
        if isinstance(out, dict):
            out.setdefault("paid_allowed", _paid_allowed(_auth_user(request)))
        return out
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, str(e))


class CharacterPromptsIn(BaseModel):
    suite: str | None = None
    confirm: bool = False
    preview: bool = False


@router.get("/api/projects/{pid}/product-drama/character-prompts")
def product_drama_character_prompts(pid: str, ep: str = "EP001"):
    """差异化提示词缓存状态+内容（查看/编辑用）。免费。"""
    return pd_assets.character_prompt_cache(_project(pid), ep)


class CharacterPromptsSaveIn(BaseModel):
    style_dna: dict | str | None = None
    prompts: dict | None = None


@router.put("/api/projects/{pid}/product-drama/character-prompts")
def product_drama_character_prompts_save(
        pid: str, body: CharacterPromptsSaveIn, ep: str = "EP001"):
    """编辑保存差异化提示词，保存即按当前剧本生效。免费。"""
    try:
        return pd_assets.save_character_prompts(
            _project(pid), ep, style_dna=body.style_dna,
            prompts=body.prompts)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/product-drama/character-prompts/generate")
def product_drama_character_prompts_generate(
        pid: str, body: CharacterPromptsIn, request: Request,
        ep: str = "EP001"):
    """生成差异化提示词：Muse¥0队列；付费文本 preview/confirm，付费禁用拦截。"""
    p = _project(pid)
    if not body.preview and \
            node_layer.effective_suite(p, ep, body.suite) != "muse":
        _require_paid(request)
    try:
        out = pd_assets.generate_character_prompts(
            p, ep, suite=body.suite, confirm=body.confirm,
            preview=body.preview)
        if isinstance(out, dict):
            out.setdefault("paid_allowed", _paid_allowed(_auth_user(request)))
        return out
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/product-drama/assets/generate", status_code=202)
def product_drama_assets_generate(pid: str, body: ProductAssetsIn, request: Request,
                                  ep: str = "EP001"):
    """批量生成缺图：确认后后台逐张生成并落 job 进度（刷新可恢复）；
    Muse 逐张建队列任务；单张失败继续，余额不足停批。"""
    p = _project(pid)
    suite = node_layer.effective_suite(p, ep, body.suite)
    _require_studio_image_channel(body.scene, suite, body.provider, body.model)
    try:
        status = pd_assets.assets_status(p, ep)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e))
    todo = [a for a in status["missing"]
            if not body.files or a["file"] in body.files]
    if not status["segment_count"] and not body.files:
        raise HTTPException(400, "还缺③段提示词：先去③生成段提示词，再生成设定图")
    if not todo:
        raise HTTPException(400, "没有缺图需要生成（设定图已齐或所选文件已就绪）")
    billable = [a for a in todo if a.get("kind") != "product"
                and not a.get("prompt_incomplete")]
    skipped = [a["file"] for a in todo if a.get("prompt_incomplete")]
    if suite != "muse" and billable:
        _require_paid(request)
        if not body.confirm:
            raise HTTPException(400, "花钱闸门：必须显式 confirm=true 才会发起计费调用")
        # 通道先校验，未配置/未知模型整批不启动
        from . import media as _media
        try:
            provider, model = _media.validate_image_channel(
                body.provider, body.model)
        except ValueError as e:
            raise HTTPException(400, str(e))
    else:
        provider, model = body.provider, body.model
    # 缺商品图整批先拦去①（产品图用原图不 AI 重画），不建 job 不计费
    from . import media as _media0
    if any(a.get("kind") == "product" for a in todo) and \
            not _media0.product_images(p.root):
        raise HTTPException(
            400, "还缺商品图：先去①剧本来源上传商品图"
                 "（产品图用原图不 AI 重画），再生成设定图")
    active = _active_asset_job(pid, ep)
    if active:
        raise HTTPException(
            409, f"已有设定图在生成中（job {active['id']}，"
                 f"{active.get('model_label') or ''}），不要重复提交以免重复扣费，"
                 "等④进度面板更新")
    job = _start_asset_batch(
        pid, ep, todo, suite=suite, provider=provider,
        model=model, confirm=body.confirm, status=status,
        prompt_overrides=body.prompt_overrides,
        prompt_variable_overrides=body.prompt_variable_overrides)
    return {**job, "suite": suite, "total": len(todo),
            "billable": len(billable),
            "skipped_incomplete": skipped}


class ProductAssetsCancelIn(BaseModel):
    job_id: str | None = None


@router.post("/api/projects/{pid}/product-drama/assets/generate/cancel")
def product_drama_assets_generate_cancel(pid: str, body: ProductAssetsCancelIn,
                                         ep: str = "EP001"):
    """取消批量设定图生成：未开始的不再生成未计费；正在生成的那张
    已提交无法撤回，结果保留，面板明示。"""
    _project(pid)
    _by_file, batch = _asset_jobs(pid, ep)
    target = None
    if body.job_id:
        raw = JOBS.get(body.job_id)
        if raw and raw.get("pid") == pid and raw.get("episode") == ep                 and raw.get("kind") == "asset_batch":
            target = _asset_job_view(raw)
    else:
        target = batch
    if not target or target["status"] not in _ASSET_ACTIVE:
        raise HTTPException(400, "没有正在进行的批量设定图生成可取消")
    JOBS[target["id"]].update(cancel_requested=True)
    # 排队子 job 立刻标取消（卡片即时可见），正在生成的不动
    for j in list_app_jobs(pid, kinds=("asset_produce",), limit=300):
        if j.get("batch_id") == target["id"] and j.get("status") == "queued"                 and j.get("phase") != "muse_task":
            JOBS[j["id"]].update(status="cancelled", ok=False,
                                 error="已取消，未开始生成未计费",
                                 finished=time.time())
    return {"ok": True, "job": target["id"],
            "note": "已取消：未开始的设定图不再生成未计费；"
                    "正在生成的那张已提交，结果保留"}
