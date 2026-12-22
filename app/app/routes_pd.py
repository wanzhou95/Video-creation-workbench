"""商品短剧 router（架构拆分第 6b 两刀自 main.py 逐字搬出）：设置/参考视频/
转写/④资产/⑤段/③维护/自动化。main 在原注册位置 include_router，路由顺序不变；公共助手从
web_common import，业务调用直引 pd_*（load_segments 已归
pd_common，拆分7b/7c）。付费确认闸门逻辑零改动。
"""
from __future__ import annotations

import json
import sys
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
from . import pd_auto
from . import pd_common, pd_doc_edit
from . import video_concurrency
from . import key_pool, pd_assets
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
from .web_common import (PAID_DENIED, PD_MODEL, PD_MODEL_MSG, PD_PRICE_PER_SECOND,
    PD_RESOLUTION, _JOB_CANCEL, _apply_studio_model, _auth_user, _lock_holder,
    _paid_allowed, _pd_resolution, _project, _project_lock_key, _prune_jobs,
    _require_paid, _studio_model)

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
                pd_common.load_segments(p.root, "EP001"), target, model,
                characters=pd_script.load_character_table(
                    p.root, "EP001")["characters"],
                script_text=_script, duration_source=_dur),
                "auto_repaired": pd_assets.auto_repair_deterministic(
                    p, "EP001")},
            "suite": full.get("generation_suite") or "",
            "studio_model": _studio_model(full),
            "text_models": settings.text_channel_options(
                key_pool.account_for_pid(pid)),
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
            opt = next((o for o in settings.text_channel_options(
                key_pool.account_for_pid(pid))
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


def _require_studio_image_channel(scene, suite, provider, model,
                                  label: str = "商品短剧工作室"):
    """工作室④生图只保留 Seedream + Muse（2026-12-17，漫剧④同口径）：
    scene=studio/manju 且付费通道不是火山 Seedream 时明确拒绝，不
    静默换通道计费；节点工作台等其他入口不带 scene，不受影响。"""
    if scene in ("studio", "manju") and suite != "muse" and provider \
            and provider != "volcengine":
        raise HTTPException(
            400, f"{label}生图只保留火山 Seedream 与 Muse 队列，"
                 f"已移除的模型（{provider}/{model or ''}）不能在这里使用，"
                 "请在确认框换 Seedream 或 Muse ¥0")


def _start_asset_batch(pid: str, ep: str, todo: list, *, suite: str,
                       provider, model, confirm: bool, status: dict,
                       prompt_overrides: dict | None = None,
                       prompt_variable_overrides: dict | None = None,
                       generate_fn=None) -> dict:
    """批量缺图后台逐张生成：子 job 先排队落库，进度/取消/失败继续，
    余额不足停批；Muse 逐张建队列任务（巡检回写）。

    ep 是 job 归属键（商品=EP001，漫剧共享④=MANJU 切集同进度）；
    generate_fn(proj, file, character_prompts_auto) 覆盖逐张生成
    入口（漫剧走 pd_assets scope），缺省商品 generate_assets。"""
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
                if generate_fn is not None:
                    out = generate_fn(proj, a["file"], _cp_auto)
                else:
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


def _segment_mount_optional_impl(
        pid: str, index: int, body: SegmentMountOptionalIn,
        ep: str = "EP001", scope=None, flow: str = ""):
    """⑤段卡移除/恢复挂载：移除后不被缺图拦截，文字描述生成。免费。"""
    try:
        return pd_assets.set_segment_mount_optional(
            _project(pid), ep, index, body.file, body.optional,
            scope=(scope or {}).get("assets_scope") or scope)
    except ValueError as e:
        raise HTTPException(400, str(e))

@router.put("/api/projects/{pid}/product-drama/segments/{index}/mount-optional")
def product_drama_segment_mount_optional(pid: str, index: int, body: SegmentMountOptionalIn, ep: str = "EP001"):
    return _segment_mount_optional_impl(pid, index, body, ep)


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


def _cancel_asset_batch(pid: str, ep: str, job_id: str | None = None) -> dict:
    """取消批量设定图生成（商品/漫剧共用）：未开始的不再生成未计费；
    正在生成的那张已提交无法撤回，结果保留。ep=job 归属键。"""
    _by_file, batch = _asset_jobs(pid, ep)
    target = None
    if job_id:
        raw = JOBS.get(job_id)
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


@router.post("/api/projects/{pid}/product-drama/assets/generate/cancel")
def product_drama_assets_generate_cancel(pid: str, body: ProductAssetsCancelIn,
                                         ep: str = "EP001"):
    """取消批量设定图生成：未开始的不再生成未计费；正在生成的那张
    已提交无法撤回，结果保留，面板明示。"""
    _project(pid)
    return _cancel_asset_batch(pid, ep, body.job_id)


class SegmentGenerateIn(BaseModel):
    model: str | None = None
    resolution: str | None = None
    suite: str | None = None
    confirm: bool = False
    instruction: str = ""
    # 单段重生确认框改的提示词：None=不改；传了落盘为该段当前提示词
    prompt_override: str | None = None
    only_missing: bool = True


_SEG_ACTIVE = ("queued", "running")


def _segment_charge_state(job: dict) -> str:
    """扣费状态：charged 已扣费生成中 / recovering 恢复轮询 /
    refunded 失败已退款 / refund_pending 失败待退款确认 /
    unknown 已提交但状态不明（禁止重提）/ '' 未扣费或不适用。"""
    if job.get("kind") != "segment_produce":
        return ""
    if job.get("refund_state"):
        return str(job["refund_state"])
    status = job.get("status")
    if status in _SEG_ACTIVE:
        if job.get("phase") == "recovering":
            return "recovering"
        return "charged" if job.get("provider_task_id") else ""
    if status == "error" and job.get("phase") == "unknown":
        return "unknown"   # 已扣费轮询重试超时：保留任务号拦截重生
    if status == "error" and not job.get("provider_task_id") and \
            "服务重启" in str(job.get("error") or ""):
        return "unknown"   # 旧版未持久化平台 id：可能已扣费/已完成
    return ""


def _segment_job_view(job: dict) -> dict:
    started = job.get("started") or 0
    return {"id": job.get("id"), "kind": job.get("kind"),
            "status": job.get("status"), "segment": job.get("segment"),
            "model": job.get("model"), "resolution": job.get("resolution"),
            "cost": job.get("cost"), "started": started,
            # 排队段 started 是批次开始时间，显示已用时会误导（74分钟排队）：
            # 排队/排队被取消只显示等待提交，不报已用时；当前段 started 在开跑时重置
            "elapsed_seconds": (max(0, int(time.time() - started))
                                if started and job.get("status") not in ("queued", "cancelled")
                                else 0),
            "finished": job.get("finished"), "error": job.get("error"),
            "phase": job.get("phase") or "",
            "provider_task_id": job.get("provider_task_id") or "",
            "provider_status": job.get("provider_status") or "",
            "cost_points": job.get("cost_points"),
            "charge_state": _segment_charge_state(job),
            "cancel_requested": bool(job.get("cancel_requested")),
            "recoverable_task_id": job.get("recoverable_task_id") or "",
            "batch_id": job.get("batch_id") or "",
            "flow": job.get("flow") or ""}


def _segment_jobs(pid: str, ep: str) -> tuple[dict, dict | None]:
    """⑤段 job 状态：每段最新单段 job + 最新批量 job（刷新恢复显示）。"""
    jobs = [j for j in list_app_jobs(
        pid, kinds=("segment_produce", "segment_batch"), limit=300)
        if j.get("episode") == ep]
    by_seg: dict[int, dict] = {}
    batch = None
    for job in jobs:  # 新→旧，每段只取最新一条
        if job.get("kind") == "segment_batch":
            if batch is None:
                batch = {**_segment_job_view(job),
                         "total": job.get("total") or 0,
                         "done": job.get("done") or 0,
                         "current": job.get("current"),
                         "total_cost": job.get("total_cost"),
                         "errors": job.get("errors") or [],
                         "note": job.get("note") or "",
                         "concurrency": job.get("concurrency")
                         or video_concurrency.VIDEO_CONCURRENCY,
                         "running_segments": sorted({
                             j["segment"] for j in jobs
                             if j.get("batch_id") == job.get("id")
                             and j.get("status") == "running"
                             and isinstance(j.get("segment"), int)}),
                         "queued_count": len({
                             j["segment"] for j in jobs
                             if j.get("batch_id") == job.get("id")
                             and j.get("status") == "queued"
                             and isinstance(j.get("segment"), int)} - {
                             j["segment"] for j in jobs
                             if j.get("batch_id") == job.get("id")
                             and j.get("status") == "running"
                             and isinstance(j.get("segment"), int)}),
                         "stopped_reason": job.get("stopped_reason") or ""}
            continue
        seg = job.get("segment")
        if isinstance(seg, int) and seg not in by_seg:
            by_seg[seg] = _segment_job_view(job)
    # 最新 job 无平台任务号时（如排队/提交失败），附上更早已扣费失败
    # job 的任务号，段卡仍可「按平台任务号恢复下载」不重复扣费
    for job in jobs:  # 新→旧
        if job.get("kind") != "segment_produce":
            continue
        seg = job.get("segment")
        if not isinstance(seg, int) or seg not in by_seg:
            continue
        view = by_seg[seg]
        if view.get("recoverable_task_id") or view.get("provider_task_id"):
            continue
        if job.get("provider_task_id") and job.get("status") == "error" \
                and job.get("refund_state") != "refunded":
            view["recoverable_task_id"] = job["provider_task_id"]
    return by_seg, batch


def _active_segment_job(pid: str, ep: str, index: int | None = None):
    """生成中/排队/已扣费状态不明都拦截重提，防二次扣费。"""
    by_seg, batch = _segment_jobs(pid, ep)
    if batch and batch["status"] in _SEG_ACTIVE:
        return batch
    for seg, job in by_seg.items():
        if (job["status"] in _SEG_ACTIVE
                or job.get("charge_state") == "unknown") and \
                (index is None or seg == index):
            return job
    return None


def _segment_job_failed(jid: str, exc: Exception) -> None:
    """段 job 失败落库：Ciyuan 失败区分已退款/待退款确认/已扣费状态不明。"""
    job = JOBS.get(jid) or {}
    refund_state = ""
    extra = {}
    if getattr(exc, "charged_unknown", False):
        # 已扣费轮询重试超时：拦截重生，保留任务号可恢复下载
        refund_state = "unknown"
        extra = {"phase": "unknown",
                 "provider_task_id": getattr(exc, "task_id", "")
                 or job.get("provider_task_id") or ""}
    elif job.get("model") == "seedance-2.5" or job.get("provider_task_id"):
        refunded = getattr(exc, "refunded", None)
        if refunded is None:
            refunded = job.get("refunded")
        extra = {"refunded": refunded}
        if refunded not in (None, "", "0", "false", "False", False):
            refund_state = "refunded"
        elif "自动退" in str(exc) or job.get("phase") == "failed":
            refund_state = "refund_pending"
    JOBS[jid].update(status="error", ok=False,
                     error=f"{type(exc).__name__}: {exc}",
                     refund_state=refund_state, finished=time.time(), **extra)


def _recover_segment_jobs() -> None:
    """启动恢复：已提交平台的段 job 只轮询拿成片/退款，绝不重新提交；
    排队未提交的段取消（未计费）；批量 job 按子 job 终态收尾。"""
    try:
        jobs = list_app_jobs(kinds=("segment_produce", "segment_batch"),
                             limit=300)
    except Exception:  # noqa: BLE001 恢复失败不挡启动
        return
    batches = [j for j in jobs if j.get("kind") == "segment_batch"
               and j.get("status") in _SEG_ACTIVE]
    for job in jobs:
        if job.get("kind") != "segment_produce":
            continue
        jid = job["id"]
        if job.get("status") == "queued":
            JOBS[jid].update(status="cancelled", ok=False,
                             error="服务重启，排队段未提交未计费，可重新生成",
                             finished=time.time())
        elif job.get("status") == "running" and job.get("provider_task_id"):
            def _resume(job=job):
                jid = job["id"]
                try:
                    JOBS[jid].update(phase="recovering",
                                     provider_status="恢复轮询中")
                    _proj = Project(settings.projects_root / job["pid"])
                    _scope = None
                    if job.get("flow") == "manju10":
                        from . import manju_video as _mv
                        _epn = int(str(job.get("episode") or "EP001")[2:])
                        _scope = _mv.build_scope(_proj, _epn)
                    elif job.get("flow") == "manju-ad":
                        # 广告段重启恢复：只轮询已提交任务不重提
                        from . import manju_ad as _mad
                        _scope = _mad.build_scope(
                            _proj, str(job.get("episode") or ""))
                    res = pd_video.resume_segment_api(
                        _proj, job.get("episode") or "EP001", job["segment"],
                        model=job.get("model") or "seedance-2.5",
                        provider_task_id=job["provider_task_id"],
                        resolution=job.get("resolution") or None,
                        scope=_scope,
                        # 提交时落盘的账号/key标签：恢复用同一把key轮询
                        key_ref={k: job.get(k) for k in
                                 ("account", "key_label", "key_id",
                                  "key_source", "key_fingerprint")
                                 if job.get(k)} or None,
                        progress_cb=lambda **kw: JOBS[jid].update(**kw))
                    JOBS[jid].update(status="done", ok=True, result=res,
                                     phase="recovered", finished=time.time())
                except Exception as e:  # noqa: BLE001
                    _segment_job_failed(jid, e)
            threading.Thread(target=_resume, daemon=True).start()
    for batch in batches:
        def _finalize(batch=batch):
            bid = batch["id"]
            for _ in range(240):   # 最多等 20 分钟子 job 恢复轮询
                children = [j for j in list_app_jobs(
                    batch.get("pid"), kinds=("segment_produce",), limit=300)
                    if j.get("batch_id") == bid]
                if children and all(j.get("status") not in _SEG_ACTIVE
                                    for j in children):
                    done = sum(1 for j in children
                               if j.get("status") == "done")
                    JOBS[bid].update(
                        status="done", ok=done == len(children), done=done,
                        current=None, finished=time.time(),
                        note="服务重启后恢复：已提交段轮询完成，"
                             "排队未提交段已取消未计费")
                    return
                if not children:
                    break
                time.sleep(5)
            JOBS[bid].update(status="done", ok=False, current=None,
                             finished=time.time(),
                             note="服务重启后恢复收尾（详见各段卡状态）")
        threading.Thread(target=_finalize, daemon=True).start()


if "pytest" not in sys.modules:   # 测试导入不触发真实平台轮询
    threading.Thread(target=_recover_segment_jobs, daemon=True).start()


def _segments_status_impl(pid: str, ep: str = "EP001",
                           model: str | None = None,
                           resolution: str | None = None, scope=None, flow: str = "", status_override=None):
    """⑤段卡数据源：分辨率缺省取项目已存档位；附档位清单与各档单价，
    前端选择器/段价/总价据此联动（单价不前端写死）。"""
    p = _project(pid)
    cfg = (scope or {}).get("cfg")
    if cfg is None:
        cfg = p.product_drama() or {}
    eff_model = model or PD_MODEL
    try:
        res = _pd_resolution(eff_model, resolution, cfg)
        out = status_override if status_override is not None else \
            pd_video.segments_status(p, ep, model=eff_model,
                                     resolution=res, **({"scope": scope} if scope else {}))
    except ValueError as e:
        raise HTTPException(400, str(e))
    out["resolutions"] = [PD_RESOLUTION]
    out["price_per_second"] = {PD_RESOLUTION: PD_PRICE_PER_SECOND}
    # 段生成 job 状态随段卡下发：生成中/排队/失败刷新后仍可见，
    # 前端据此轮询、禁用重复提交（此前只看版本登记，生成中误显未生成）
    by_seg, batch = _segment_jobs(pid, ep)
    for seg in out["segments"]:
        seg["job"] = by_seg.get(seg["index"])
    out["batch_job"] = batch
    out["running_segments"] = sorted(
        i for i, j in by_seg.items() if j["status"] in _SEG_ACTIVE)
    out["unknown_segments"] = sorted(
        i for i, j in by_seg.items() if j.get("charge_state") == "unknown")
    if out["unknown_segments"]:
        # 状态不明段（可能已扣费）不进生成缺失预览口径，段卡明示排除
        _unk = set(out["unknown_segments"])
        out["preview_missing_indices"] = [
            i for i in out.get("preview_missing_indices") or []
            if i not in _unk]
        out["missing_count"] = len(out["preview_missing_indices"])
        _price = {s["index"]: (s.get("price") or {}).get("cost") or 0
                  for s in out["segments"]}
        out["preview_missing_cost"] = round(
            sum(_price.get(i, 0) for i in out["preview_missing_indices"]), 2)
    return out

@router.get("/api/projects/{pid}/product-drama/segments")
def product_drama_segments(pid: str, ep: str = "EP001", model: str | None = None, resolution: str | None = None):
    return _segments_status_impl(pid, ep, model, resolution)


def _segments_download_zip_impl(pid: str, ep: str = "EP001", scope=None, flow: str = ""):
    """批量下载全部已选定版段视频 zip（顺序命名+顺序清单，方便剪辑）。

    下载不计费，付费禁用账号也可用；无选定版 400 明确提示先选版。
    临时 zip 在响应结束后清理。
    """
    try:
        tmp_path, zip_name, _plan = pd_video.build_selected_zip(
            _project(pid), ep, **({"scope": scope} if scope else {}))
    except ValueError as e:
        raise HTTPException(400, str(e))
    return FileResponse(
        tmp_path, media_type="application/zip", filename=zip_name,
        background=BackgroundTask(lambda: tmp_path.unlink(missing_ok=True)))

@router.get("/api/projects/{pid}/product-drama/segments/download-zip")
def product_drama_segments_download_zip(pid: str, ep: str = "EP001"):
    return _segments_download_zip_impl(pid, ep)


def _segment_generate_impl(pid: str, index: int, body: SegmentGenerateIn,
                                   request: Request, ep: str = "EP001", scope=None, flow: str = ""):
    """单段生成：Muse 套建队列任务；API 套 confirm 后后台生成（计费闸门）。"""
    p = _project(pid)
    cfg = (scope or {}).get("cfg")
    if cfg is None:
        cfg = p.product_drama() or {}
    model = body.model or PD_MODEL
    suite = node_layer.effective_suite(p, ep, body.suite)
    try:
        seg_res = _pd_resolution(model, body.resolution, cfg)
        if suite == "muse":
            out = pd_video.create_segment_muse_task(
                p, ep, index, instruction=body.instruction,
                prompt_override=body.prompt_override, **({"scope": scope} if scope else {}))
            return {"suite": "muse", "task": out["task"]}
        _require_paid(request)
        if not body.confirm:
            raise HTTPException(400, "花钱闸门：必须显式 confirm=true 才会发起计费调用")
        status = pd_video.segments_status(p, ep, model=model,
                                          resolution=seg_res, **({"scope": scope} if scope else {}))
        seg = next((x for x in status["segments"] if x["index"] == index), None)
        if not seg:
            raise HTTPException(404, f"段{index} 不存在")
        if seg.get("ref_over_limit"):
            raise HTTPException(
                400, f"段{index} 参考素材超限 {seg.get('ref_counts')}，"
                     f"上限 {seg.get('ref_limits')}（图片≤10/视频≤5/"
                     "音频≤5），提交已拦截不扣费：回③拆段或减挂"
                     "（优先主出镜人物+场景+产品，反应/小道具先取舍）")
        if seg.get("duration_out_of_range") and (
                body.prompt_override is None
                or body.prompt_override.strip()
                == (seg.get("prompt") or "").strip()):
            raise HTTPException(400, seg.get("duration_range_reason")
                                or f"段{index} 段时长不在单段5–28s范围，"
                                "提交已拦截不扣费，回③拆分超限段")
        _mm = seg.get("duration_mismatch") or {}
        if _mm.get("blocking") and (body.prompt_override is None
                                    or body.prompt_override.strip()
                                    == (seg.get("prompt") or "").strip()):
            # 段头/分镜不一致：不建 job 不扣费（改了提示词的
            # 由 run_segment_api 落稿后复检同口径拦截）
            raise HTTPException(400, _mm["message"])
        if (seg.get("tail_frame") or {}).get("waiting"):
            raise HTTPException(
                400, f"段{index} 与段{seg['tail_frame'].get('prev_index')}"
                     "同场连续，尾帧衔接等待上一段选定版：先生成上一段"
                     "并选定（抽尾帧作本段首帧），再生成本段，未提交不扣费")
        if seg["missing"]:
            raise HTTPException(400, f"段{index} 缺设定图 {seg['missing']}，先去④设定图补齐")
    except ValueError as e:
        raise HTTPException(400, str(e))
    active = _active_segment_job(pid, ep, index)
    if active:
        if active.get("charge_state") == "unknown":
            raise HTTPException(
                409, f"段{index} 上次提交状态不明（job {active['id']}，可能已扣费），"
                     "先去平台核对任务/余额并在段卡解除拦截，不要直接重新生成以免二次扣费")
        raise HTTPException(
            409, f"段{index} 已在生成中（job {active['id']}，"
                 f"{active.get('model') or model} · {active.get('resolution') or seg_res}），"
                 "不要重复提交以免重复扣费，等段卡状态更新")
    jid = "SEG-" + uuid.uuid4().hex[:10]
    JOBS[jid] = {"id": jid, "kind": "segment_produce", "stage": "produce",
                 "episode": ep, "status": "running", "started": time.time(),
                 "pid": pid, "flow": flow, "segment": index, "model": model,
                 "resolution": seg_res, "cost": seg["price"]["cost"],
                 "instruction": body.instruction,
                 "prompt_edited": body.prompt_override is not None,
                 "phase": "submitting", "provider_status": ""}

    def _run():
        try:
            res = pd_video.run_segment_api(
                Project(settings.projects_root / pid), ep, index, model=model,
                resolution=seg_res, instruction=body.instruction,
                prompt_override=body.prompt_override, **({"scope": scope} if scope else {}),
                progress_cb=lambda **kw: JOBS[jid].update(**kw))
            JOBS[jid].update(status="done", ok=True, result=res,
                             finished=time.time())
        except Exception as e:  # noqa: BLE001 后台失败落 job 供前端轮询
            _segment_job_failed(jid, e)
    threading.Thread(target=_run, daemon=True).start()
    return JOBS[jid]

@router.post("/api/projects/{pid}/product-drama/segments/{index}/generate", status_code=202)
def product_drama_segment_generate(pid: str, index: int, body: SegmentGenerateIn, request: Request, ep: str = "EP001"):
    return _segment_generate_impl(pid, index, body, request, ep)


def _segments_generate_all_impl(pid: str, body: SegmentGenerateIn,
                                        request: Request, ep: str = "EP001", scope=None, flow: str = ""):
    """一键生成全部：Muse 套逐段建任务；API 套 confirm 后后台并发10生成。"""
    if body.prompt_override is not None:
        raise HTTPException(400, "一键生成全部不支持单段改提示词："
                                 "逐段点「重新生成本段」改，或只填统一修改意见")
    p = _project(pid)
    cfg = (scope or {}).get("cfg")
    if cfg is None:
        cfg = p.product_drama() or {}
    model = body.model or PD_MODEL
    suite = node_layer.effective_suite(p, ep, body.suite)
    try:
        res = _pd_resolution(model, body.resolution, cfg)
        status = pd_video.segments_status(p, ep, model=model,
                                          resolution=res, **({"scope": scope} if scope else {}))
    except ValueError as e:
        raise HTTPException(400, str(e))
    # 与 segments_status 预览价同一 todo 口径（pd_video 单一来源）
    todo = pd_video.segment_generate_todo(
        status["segments"], only_missing=body.only_missing)
    # 状态不明段（可能已扣费）排除并明示，不进批次防二次扣费
    _by_seg0, _batch0 = _segment_jobs(pid, ep)
    _unknown = {i for i, j in _by_seg0.items()
                if j.get("charge_state") == "unknown"}
    if _unknown:
        todo = [x for x in todo if x["index"] not in _unknown]
    skipped = [{"index": x["index"], "missing": x["missing"]}
               for x in status["segments"] if x["missing"]]
    skipped += [{"index": x["index"], "missing": [],
                 "reason": "状态不明（可能已扣费），已排除不提交："
                           "先去平台核对并在段卡解除拦截"}
                for x in status["segments"] if x["index"] in _unknown]
    skipped += [{"index": x["index"], "missing": [],
                 "reason": f"与段{(x.get('tail_frame') or {}).get('prev_index')}"
                           "同场连续，尾帧衔接等待上一段选定版："
                           "先生成上一段并选定后再一键生成本段"}
                for x in status["segments"]
                if (x.get("tail_frame") or {}).get("waiting")]
    skipped += [{"index": x["index"], "missing": [],
                 "reason": "正文与其它段完全重复（疑似复制凑时长），"
                           "已拦截不提交不扣费，回③删段或重写指定段"}
                for x in status["segments"] if x.get("duplicate_body")
                and not x.get("duplicate_dialogue")]
    skipped += [{"index": x["index"], "missing": [],
                 "reason": "台词与其它段完全重复（"
                           + "=".join(x.get("duplicate_dialogue_with")
                                      or [])
                           + "），已拦截不提交不扣费，回③删段或重写指定段"}
                for x in status["segments"]
                if x.get("duplicate_dialogue")]
    skipped += [{"index": x["index"], "missing": [],
                 "ref_over_limit": x.get("ref_over_limit"),
                 "ref_counts": x.get("ref_counts"),
                 "reason": "参考素材超限（图片≤10/视频≤5/音频≤5），"
                           "已拦截不提交不扣费，回③拆段或减挂"}
                for x in status["segments"] if x.get("ref_over_limit")]
    skipped += [{"index": x["index"], "missing": [],
                 "duration_mismatch": x.get("duration_mismatch"),
                 "reason": (x.get("duration_mismatch") or {})["message"]}
                for x in status["segments"]
                if (x.get("duration_mismatch") or {}).get("blocking")]
    skipped += [{"index": x["index"], "missing": [],
                 "duration_out_of_range": True,
                 "reason": x.get("duration_range_reason") or
                 f"段{x['index']} 段时长不在单段5–28s范围，"
                 "已拦截不提交不扣费，回③拆分超限段"}
                for x in status["segments"]
                if x.get("duration_out_of_range")]
    # 生成时校验前置：无段/全缺图先拦并指明去哪步补，不建任务不计费
    if not status["segments"]:
        raise HTTPException(400, "还缺③段提示词：先去③生成段提示词，再生成段视频")
    if not todo and skipped:
        dup = [x["index"] for x in skipped
               if "完全重复" in (x.get("reason") or "")]
        miss0 = sorted({m for x in skipped for m in x["missing"]})
        if dup and not miss0:
            raise HTTPException(
                400, f"段{'、'.join(map(str, dup))} 正文/台词与其它段"
                     "完全重复，提交已拦截不扣费：回③删段或重写指定段"
                     "后再一键生成")
        mm_segs = [x for x in skipped if x.get("duration_mismatch")]
        miss = sorted({m for x in skipped for m in x["missing"]})
        oor_segs = [x for x in skipped if x.get("duration_out_of_range")]
        if oor_segs and not miss and not dup and not mm_segs:
            raise HTTPException(
                400, "；".join(x["reason"] for x in oor_segs[:5])
                + "。先回③点「拆分超限段/重排段号」后再一键生成")
        if mm_segs and not miss and not dup:
            raise HTTPException(
                400, "；".join(x["reason"] for x in mm_segs[:5])
                + "。先回③一键同步段头后再一键生成")
        over = [x["index"] for x in skipped if x.get("ref_over_limit")]
        if over and not miss:
            raise HTTPException(
                400, f"段{'、'.join(map(str, over))} 参考素材超限"
                     "（图片≤10/视频≤5/音频≤5），提交已拦截不扣费："
                     "回③拆段或减挂（优先主出镜人物+场景+产品，"
                     "反应/小道具先取舍）后再一键生成")
        _tail_only = [x for x in skipped
                      if "尾帧衔接等待" in (x.get("reason") or "")]
        _unk_only = [x for x in skipped
                     if "状态不明" in (x.get("reason") or "")]
        if _tail_only and not miss and not dup and not mm_segs \
                and not oor_segs and not over:
            raise HTTPException(
                400, "；".join(x["reason"] for x in _tail_only[:5])
                + "。尾帧就绪后一键生成会包含这些段")
        if _unk_only and not miss and not dup and not mm_segs \
                and not oor_segs and not over and not _tail_only:
            raise HTTPException(
                400, "；".join(
                    f"段{x['index']} " + x["reason"] for x in _unk_only[:5]))
        raise HTTPException(
            400, f"所有段都缺设定图（{'、'.join(miss)}）：先去④设定图补齐，再一键生成")
    if not todo:
        raise HTTPException(400, "所有段都已有版本，无需一键生成（单段可点重新生成）")
    if suite == "muse":
        created = []
        for x in todo:
            out = pd_video.create_segment_muse_task(
                p, ep, x["index"], instruction=body.instruction,
                **({"scope": scope} if scope else {}))
            created.append(out["task"]["task_id"])
        return {"suite": "muse", "created": created, "skipped": skipped,
                "total_cost": 0}
    if todo:
        _require_paid(request)
    if not body.confirm:
        raise HTTPException(400, "花钱闸门：必须显式 confirm=true 才会发起计费调用")
    active = _active_segment_job(pid, ep)
    if active:
        raise HTTPException(
            409, f"已有段在生成中（job {active['id']}），不要重复提交以免重复扣费，"
                 "等段卡状态更新后再一键生成")
    jid = "SEGB-" + uuid.uuid4().hex[:10]
    JOBS[jid] = {"id": jid, "kind": "segment_batch", "stage": "produce",
                 "episode": ep, "status": "running", "started": time.time(),
                 "pid": pid, "flow": flow, "total": len(todo), "done": 0,
                 "current": None,
                 "concurrency": video_concurrency.VIDEO_CONCURRENCY,
                 "running_segments": [], "queued_count": len(todo),
                 "model": model, "resolution": res,
                 "total_cost": round(sum(x["price"]["cost"] for x in todo), 2),
                 "skipped": skipped, "errors": []}
    # 每段子 job 先排队落库：段卡立刻显示排队/生成中，刷新可恢复
    child_ids = {}
    for x in todo:
        cid = "SEG-" + uuid.uuid4().hex[:10]
        child_ids[x["index"]] = cid
        JOBS[cid] = {"id": cid, "kind": "segment_produce", "stage": "produce",
                     "episode": ep, "status": "queued", "started": time.time(),
                     "pid": pid, "flow": flow, "segment": x["index"],
                     "model": model,
                     "resolution": res, "cost": x["price"]["cost"],
                     "phase": "queued", "provider_status": "",
                     "batch_id": jid}

    def _run_all():
        """并发10：同时最多10段提交/轮询，完成一个补一个，提交匀速限速12次/分（每5秒1个）；
        取消/熔断/余额停批只停新提交，在途段轮询到终态，未启动段
        标未提交未计费。进度/错误在协调线程串行落库免竞态。"""
        proj = Project(settings.projects_root / pid)
        lock = threading.Lock()
        running: set[int] = set()
        state = {"done": 0, "errors": []}

        def _sync_batch():
            with lock:
                segs = sorted(running)
            JOBS[jid].update(
                done=state["done"], running_segments=segs,
                current=segs[0] if segs else None,
                queued_count=max(0, len(todo) - state["done"] - len(segs)))

        def _worker(x):
            cid = child_ids[x["index"]]
            if JOBS[jid].get("cancel_requested") or \
                    (JOBS.get(cid) or {}).get("status") == "cancelled":
                return {"ok": False, "cancelled": True}
            if body.only_missing:
                # 排队期间该段已被「恢复下载」登记版本：跳过不重复扣费
                try:
                    fresh = pd_video.segments_status(
                        proj, ep, model=model, resolution=res, **({"scope": scope} if scope else {}))
                    fseg = next((z for z in fresh["segments"]
                                 if z["index"] == x["index"]), None)
                except Exception:  # noqa: BLE001 查不到不阻断正常生成
                    fseg = None
                if fseg and fseg.get("versions"):
                    JOBS[cid].update(
                        status="done", ok=True, phase="recovered_skip",
                        error="", finished=time.time(),
                        result={"index": x["index"], "skipped": "已恢复登记"})
                    return {"ok": True, "skipped": True}
            with lock:
                running.add(x["index"])
            JOBS[cid].update(status="running", started=time.time(),
                             phase="submitting")
            _sync_batch()
            try:
                res_seg = pd_video.run_segment_api(
                    proj, ep, x["index"], model=model,
                    resolution=res, instruction=body.instruction, **({"scope": scope} if scope else {}),
                    progress_cb=lambda _cid=cid, **kw: JOBS[_cid].update(**kw))
                JOBS[cid].update(status="done", ok=True, result=res_seg,
                                 finished=time.time())
                return {"ok": True}
            except Exception as e:  # noqa: BLE001 单段失败记录后继续其余段
                _segment_job_failed(cid, e)
                return {"ok": False, "error": str(e),
                        "transient": bool(getattr(e, "transient_submit", False)),
                        "balance": bool(getattr(e, "balance", False))
                        or provider_errors.is_balance_error(str(e))}
            finally:
                with lock:
                    running.discard(x["index"])

        def _on_outcome(x, outcome):
            state["done"] += 1
            if not outcome.get("ok") and not outcome.get("cancelled"):
                state["errors"].append(
                    {"index": x["index"], "error": outcome.get("error", "")})
                JOBS[jid].update(errors=list(state["errors"]))
            _sync_batch()
            return ""

        result = video_concurrency.run_batch(
            todo, _worker,
            should_stop=lambda: "cancelled"
            if JOBS[jid].get("cancel_requested") else "",
            on_outcome=_on_outcome)
        stopped = result["stopped_reason"]
        not_started = result["not_started"]
        if stopped:
            label = {"cancelled": "批次已取消，未提交未计费",
                     "balance": "余额不足停批，未提交未计费",
                     "provider_transient":
                         "平台连续提交失败熔断停批，未提交未计费"}[stopped]
            for y in not_started:
                yc = child_ids[y["index"]]
                if (JOBS.get(yc) or {}).get("status") == "queued":
                    JOBS[yc].update(status="cancelled", ok=False,
                                    error=label, finished=time.time())
            note = {
                "cancelled": f"批次已取消：已处理 {state['done']} 段，"
                             f"剩余 {len(not_started)} 段未提交未计费，可一键续跑",
                "balance": f"余额不足已停止后续生成：已处理 {state['done']} 段，"
                           f"剩余 {len(not_started)} 段未生成未计费，"
                           "充值后重新一键生成",
                "provider_transient":
                    f"平台连续 3 段提交失败（404/502）已熔断停批："
                    f"已处理 {state['done']} 段，剩余 {len(not_started)} "
                    "段未提交未计费，平台恢复后一键续跑"}[stopped]
            JOBS[jid].update(stopped_reason=stopped, note=note)
        _sync_batch()
        JOBS[jid].update(current=None, running_segments=[], queued_count=0,
                         status="done", ok=not state["errors"],
                         finished=time.time())
    threading.Thread(target=_run_all, daemon=True).start()
    return JOBS[jid]

@router.post("/api/projects/{pid}/product-drama/segments/generate-all", status_code=202)
def product_drama_segments_generate_all(pid: str, body: SegmentGenerateIn, request: Request, ep: str = "EP001"):
    return _segments_generate_all_impl(pid, body, request, ep)


class SegmentResolveUnknownIn(BaseModel):
    confirm_checked: bool = False


def _segment_resolve_unknown_impl(
        pid: str, index: int, body: SegmentResolveUnknownIn,
        ep: str = "EP001", scope=None, flow: str = ""):
    """已扣费状态不明段：用户去平台核对后人工解除重提拦截（不自动生成）。"""
    _project(pid)
    if not body.confirm_checked:
        raise HTTPException(400, "须先去平台核对任务与余额，再确认解除拦截")
    by_seg, _batch = _segment_jobs(pid, ep)
    job = by_seg.get(index)
    if not job or job.get("charge_state") != "unknown":
        raise HTTPException(400, f"段{index} 没有待核对的状态不明任务")
    JOBS[job["id"]].update(
        status="cancelled", ok=False, phase="resolved_unknown",
        error="已人工核对平台后解除拦截（原任务状态不明，未自动重新生成）",
        finished=time.time())
    return {"ok": True, "job": job["id"], "segment": index}

@router.post("/api/projects/{pid}/product-drama/segments/{index}/resolve-unknown")
def product_drama_segment_resolve_unknown(pid: str, index: int, body: SegmentResolveUnknownIn, ep: str = "EP001"):
    return _segment_resolve_unknown_impl(pid, index, body, ep)


@router.post("/api/projects/{pid}/product-drama/segments/{index}/recover-provider",
          status_code=202)
def _segment_recover_provider_impl(pid: str, index: int,
                                           ep: str = "EP001", scope=None, flow: str = ""):
    """按平台任务号恢复下载：只 GET 查询已有任务（不提交、不扣费）。

    success 下载登记新版本（已有选定版不抢选）；failed 触发平台退款
    并显示退款状态；404/抖动轮询重试后标状态不明，提示同账户/稍后再查。
    """
    p = _project(pid)
    jobs = [j for j in list_app_jobs(
        pid, kinds=("segment_produce",), limit=300)
        if j.get("episode") == ep and j.get("segment") == index]
    active = next((j for j in jobs if j.get("status") in _SEG_ACTIVE), None)
    if active:
        raise HTTPException(
            409, f"段{index} 正在生成/排队中（job {active['id']}），"
                 "等当前批次结束后再恢复下载，避免与队列重复生成")
    cand = next((j for j in jobs if j.get("provider_task_id")
                 and j.get("status") in ("error", "cancelled")), None)
    if not cand:
        raise HTTPException(
            400, f"段{index} 没有可恢复的平台任务号（已扣费失败任务才有），"
                 "无法按任务号找回")
    model = cand.get("model") or "seedance-2.5"
    res = cand.get("resolution") or None
    try:
        status = pd_video.segments_status(p, ep, model=model,
                                          resolution=res, **({"scope": scope} if scope else {}))
        seg = next((x for x in status["segments"] if x["index"] == index),
                   None)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not seg:
        raise HTTPException(404, f"段{index} 不存在")
    jid = "SEG-" + uuid.uuid4().hex[:10]
    JOBS[jid] = {"id": jid, "kind": "segment_produce", "stage": "produce",
                 "episode": ep, "status": "running", "started": time.time(),
                 "pid": pid, "flow": flow, "segment": index, "model": model,
                 "resolution": res or status.get("resolution"),
                 "cost": cand.get("cost"), "phase": "recovering",
                 "provider_status": "恢复查询中",
                 "provider_task_id": cand["provider_task_id"],
                 **{k: cand[k] for k in ("account", "key_label", "key_id",
                                         "key_source", "key_fingerprint")
                    if cand.get(k)}}

    def _run():
        try:
            out = pd_video.resume_segment_api(
                Project(settings.projects_root / pid), ep, index, model=model,
                provider_task_id=cand["provider_task_id"], resolution=res,
                **({"scope": scope} if scope else {}),
                select_version=not bool(seg.get("versions")),
                key_ref={k: cand.get(k) for k in
                         ("account", "key_label", "key_id", "key_source",
                          "key_fingerprint") if cand.get(k)} or None,
                progress_cb=lambda **kw: JOBS[jid].update(**kw))
            JOBS[jid].update(status="done", ok=True, result=out,
                             phase="recovered", finished=time.time())
        except Exception as e:  # noqa: BLE001
            _segment_job_failed(jid, e)
    threading.Thread(target=_run, daemon=True).start()
    return JOBS[jid]

def product_drama_segment_recover_provider(pid: str, index: int, ep: str = "EP001"):
    return _segment_recover_provider_impl(pid, index, ep)


def _segments_generate_all_cancel_impl(pid: str,
                                               ep: str = "EP001", scope=None, flow: str = ""):
    """取消一键生成批次：排队未提交段立刻标取消未计费、不再提交；
    正在提交/轮询的当前段不强杀（已扣费，轮询到终态下载登记或标
    状态不明）；批次落库刷新一致，取消后可一键续跑剩余。"""
    _project(pid)
    _by_seg, batch = _segment_jobs(pid, ep)
    if not batch or batch["status"] not in _SEG_ACTIVE:
        raise HTTPException(400, "没有正在进行的一键生成批次可取消")
    bid = batch["id"]
    JOBS[bid].update(cancel_requested=True,
                     note="批次取消中：排队段已取消未计费，当前段已扣费"
                          "轮询到终态后停止")
    cancelled = []
    for j in list_app_jobs(pid, kinds=("segment_produce",), limit=300):
        if j.get("batch_id") == bid and j.get("episode") == ep \
                and j.get("status") == "queued":
            JOBS[j["id"]].update(status="cancelled", ok=False,
                                 error="批次已取消，未提交未计费",
                                 finished=time.time())
            cancelled.append(j.get("segment"))
    return {"ok": True, "job": bid, "cancelled_segments": sorted(
        x for x in cancelled if isinstance(x, int)),
        "note": "排队段已取消未计费；在途段已扣费不强杀，"
                "轮询到终态下载登记或标状态不明后批次停止，可一键续跑"}

@router.post("/api/projects/{pid}/product-drama/segments/generate-all/cancel")
def product_drama_segments_generate_all_cancel(pid: str, ep: str = "EP001"):
    return _segments_generate_all_cancel_impl(pid, ep)


class ProductCustomAssetIn(BaseModel):
    kind: str = "character"
    name: str = ""
    file_id: str = ""
    prompt: str = ""
    # 双框单张：差异框内容 + 修改意见（后端拼接，预览=提交）；
    # None=旧全文 prompt 口径
    prompt_variable: str | None = None
    instruction: str = ""
    suite: str | None = None
    confirm: bool = False
    provider: str | None = None
    model: str | None = None
    scene: str = ""  # studio=商品短剧工作室（生图只留 Seedream/Muse）
    aspect: str = ""
    reference_path: str = ""
    preview: bool = False
    allow_incomplete: bool = False  # 空提示词二次确认后才放行



def _start_asset_custom_job(pid: str, job_ep: str, *, fname: str, name: str,
                            kind: str, suite: str, status: dict,
                            provider, model, custom_fn) -> dict:
    """单张设定图后台 job（商品/漫剧共用）：落 job 供卡片进度/刷新
    恢复，Muse 建任务转 queued 等回写，下载失败明示重新下载。
    job_ep 是 job 归属键（商品=EP001，漫剧共享④=MANJU）；
    custom_fn(proj) 执行实际 custom_asset（漫剧带 scope）。"""
    active = _active_asset_job(pid, job_ep, fname)
    if active:
        raise HTTPException(
            409, f"{fname} 已在生成中（job {active['id']}），不要重复提交以免重复扣费")
    provider, model, label, price = _asset_channel_meta(
        status, suite, provider, model)
    jid = "AST-" + uuid.uuid4().hex[:10]
    JOBS[jid] = {"id": jid, "kind": "asset_produce", "stage": "assets",
                 "episode": job_ep, "status": "running",
                 "started": time.time(),
                 "pid": pid, "file": fname, "name": name,
                 "asset_kind": kind, "suite": suite,
                 "provider": provider, "model": model,
                 "model_label": label,
                 "cost": price, "phase": "generating", "batch_id": ""}

    def _run():
        try:
            out = custom_fn(Project(settings.projects_root / pid))
            if out.get("status") == "muse_task":
                JOBS[jid].update(status="queued", phase="muse_task",
                                 task_id=out.get("task_id") or "", error="")
            elif out.get("status") == "download_failed":
                JOBS[jid].update(status="error", ok=False,
                                 phase="download_failed",
                                 error=out.get("error") or "已生成待下载",
                                 finished=time.time())
            else:
                JOBS[jid].update(status="done", ok=True,
                                 phase=out.get("status") or "generated",
                                 result={k: out.get(k) for k in
                                         ("status", "file", "path")},
                                 finished=time.time(), error="")
        except Exception as e:  # noqa: BLE001 失败落 job 供卡片重试
            JOBS[jid].update(status="error", ok=False,
                             error=f"{type(e).__name__}: {e}",
                             finished=time.time())

    threading.Thread(target=_run, daemon=True).start()
    return {**_asset_job_view(JOBS[jid]), "suite": suite, "file": fname}


@router.post("/api/projects/{pid}/product-drama/assets/custom")
def product_drama_asset_custom(pid: str, body: ProductCustomAssetIn, request: Request,
                               ep: str = "EP001"):
    """单张设定图生成：预览/产品图同步返回；其余确认后后台生成落 job，
    卡片显示排队/生成中/失败，刷新可恢复（Muse 建队列任务等待回写）。"""
    p = _project(pid)
    suite = node_layer.effective_suite(p, ep, body.suite)
    if body.kind != "product":
        _require_studio_image_channel(
            body.scene, suite, body.provider, body.model)
    if not body.preview and body.kind != "product" and suite != "muse":
        _require_paid(request)
        if not body.confirm:
            raise HTTPException(400, "花钱闸门：必须显式 confirm=true 才会发起计费调用")
    if body.preview or body.kind == "product":
        try:
            out = pd_assets.custom_asset(
                p, ep, kind=body.kind, name=body.name,
                file_id=body.file_id, prompt=body.prompt,
                prompt_variable=body.prompt_variable,
                instruction=body.instruction, suite=body.suite,
                confirm=body.confirm, provider=body.provider, model=body.model,
                aspect=body.aspect, reference_path=body.reference_path,
                preview=body.preview,
                allow_incomplete=body.allow_incomplete)
            if isinstance(out, dict):
                out.setdefault("paid_allowed", _paid_allowed(_auth_user(request)))
            return out
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(400, str(e))
    # 文件名与 custom_asset 同口径清洗，job 按文件挂卡
    fname = pd_assets._safe_asset_file(body.file_id, body.name)
    try:
        status = pd_assets.assets_status(p, ep)
    except Exception:  # noqa: BLE001 通道元信息读不出不阻断生成
        status = {}
    out = _start_asset_custom_job(
        pid, ep, fname=fname, name=body.name, kind=body.kind, suite=suite,
        status=status, provider=body.provider, model=body.model,
        custom_fn=lambda proj: pd_assets.custom_asset(
            proj, ep, kind=body.kind, name=body.name,
            file_id=body.file_id, prompt=body.prompt,
            prompt_variable=body.prompt_variable,
            instruction=body.instruction,
            suite=body.suite, confirm=body.confirm,
            provider=body.provider, model=body.model,
            aspect=body.aspect, reference_path=body.reference_path,
            preview=False, allow_incomplete=body.allow_incomplete))
    return {**out, "paid_allowed": _paid_allowed(_auth_user(request))}


class ProductAssetRedownloadIn(BaseModel):
    kind: str = "character"
    name: str = ""
    file_id: str = ""


@router.post("/api/projects/{pid}/product-drama/assets/redownload")
def product_drama_asset_redownload(pid: str,
                                   body: ProductAssetRedownloadIn,
                                   ep: str = "EP001"):
    """重新下载已生成待下载的设定图：零生成调用、不重复扣费，
    付费禁用账号也可用；无待下载记录 400 明示。"""
    try:
        return pd_assets.redownload_asset(
            _project(pid), ep, kind=body.kind, name=body.name,
            file_id=body.file_id)
    except Exception as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/product-drama/assets/upload", status_code=201)
async def product_drama_asset_upload(pid: str, file: UploadFile = File(...),
                                     kind: str = "prop", name: str = "",
                                     file_id: str = "", ep: str = "EP001"):
    """节点页④上传/替换设定图（旧图备份历史，登记同源）。"""
    data = await file.read()
    try:
        return pd_assets.upload_custom_asset(
            _project(pid), ep, data, file.filename or "asset.png",
            kind=kind, name=name, file_id=file_id)
    except ValueError as e:
        raise HTTPException(400, str(e))


class ProductAssetLibraryIn(BaseModel):
    kind: str = "prop"
    name: str = ""
    file_id: str = ""
    path: str = ""  # 本项目素材库图片相对路径


@router.post("/api/projects/{pid}/product-drama/assets/from-library",
          status_code=201)
def product_drama_asset_from_library(pid: str,
                                     body: ProductAssetLibraryIn,
                                     ep: str = "EP001"):
    """④从素材库选择设定图：复制落盘为资产文件，等同上传替换
    （旧图备份历史、登记、消过期），源素材保留。免费不计费。"""
    try:
        return pd_assets.pick_asset_from_library(
            _project(pid), ep, kind=body.kind, name=body.name,
            file_id=body.file_id, source_path=body.path)
    except ValueError as e:
        raise HTTPException(400, str(e))


class SegmentPromptIn(BaseModel):
    prompt: str


@router.put("/api/projects/{pid}/product-drama/segments/{index}/prompt")
def product_drama_segment_prompt(pid: str, index: int, body: SegmentPromptIn,
                                 ep: str = "EP001"):
    """节点页③⑤页内改单段提示词，写回 视频提示词.md。"""
    try:
        return pd_doc_edit.update_segment_prompt(_project(pid), ep, index,
                                                   body.prompt)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/product-drama/segment-prompts/cleanup-duplicates")
def product_drama_segment_prompts_cleanup(pid: str, ep: str = "EP001",
                                          expected_mtime: int | None = None):
    """③一键清理重复段/占位行（页面确认后）：每段号保留最新版，
    旧版备份到 历史/；不计费、不触发任何生成。生成中拒绝，避免与
    阶段引擎并发写同一文档。"""
    if _lock_holder(_project_lock_key(pid)):
        raise HTTPException(409, "有阶段正在生成中，先等生成结束或取消后再清理")
    try:
        return pd_segments.cleanup_duplicate_segments(
            _project(pid), ep, expected_mtime=expected_mtime)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/product-drama/segment-prompts/fix-mounts")
def product_drama_segment_prompts_fix_mounts(pid: str, ep: str = "EP001"):
    """③一键补挂出镜漏挂（页面确认后）：已知资产追加进段清单+引用句，
    错造型换正确资产，旧版备份 历史/；超 10 张的低优先级项取舍
    明示不补。不计费、不触发任何生成；不点则旧文档原样、⑤照常。"""
    if _lock_holder(_project_lock_key(pid)):
        raise HTTPException(409, "有阶段正在生成中，先等生成结束或取消后再补挂")
    try:
        return pd_segments.fix_segment_mounts(_project(pid), ep)
    except ValueError as e:
        raise HTTPException(400, str(e))


class SyncDurationsIn(BaseModel):
    confirm: bool = False
    index: int | None = None
    expected_mtime: int | None = None


@router.post("/api/projects/{pid}/product-drama/segment-prompts/sync-durations")
def product_drama_segment_prompts_sync_durations(
        pid: str, body: SyncDurationsIn, ep: str = "EP001"):
    """③一键同步段头：按分镜最大结束秒改段头秒数+起止、后续段
    顺延，正文台词不动。confirm=False 只预览（改动段数/总时长
    变化/超28拆段拦截清单）；confirm=True 备份旧版到历史/后
    写回。不计费、不触发任何生成；生成中拒绝防并发写文档。"""
    if body.confirm and _lock_holder(_project_lock_key(pid)):
        raise HTTPException(409, "有阶段正在生成中，先等生成结束或取消后再同步段头")
    try:
        return pd_segments.sync_segment_durations(
            _project(pid), ep, confirm=body.confirm, index=body.index,
            expected_mtime=body.expected_mtime)
    except ValueError as e:
        raise HTTPException(400, str(e))


class RepairSegmentFormatIn(BaseModel):
    confirm: bool = False
    expected_mtime: int | None = None


@router.post("/api/projects/{pid}/product-drama/segment-prompts/repair-format")
def product_drama_segment_prompts_repair_format(
        pid: str, body: RepairSegmentFormatIn, ep: str = "EP001"):
    """③拆分超限段/重排段号/上传去重：confirm=False 只预览
    （拆后段数/每段秒数/台词字数不变/总时长/段号映射/受影响
    选定版/仍拦截项，不写盘不计费）；confirm=True 备份旧③+
    旧段版本.json 后写回并迁移登记。生成中拒绝防并发写文档。"""
    if body.confirm and _lock_holder(_project_lock_key(pid)):
        raise HTTPException(409, "有阶段正在生成中，先等生成结束或取消后再修复段格式")
    if body.confirm and _active_segment_job(pid, ep):
        raise HTTPException(409, "有段视频正在生成中，先等生成结束或取消批次后再修复段格式")
    try:
        return pd_segments.repair_segment_format(
            _project(pid), ep, confirm=body.confirm,
            expected_mtime=body.expected_mtime)
    except ValueError as e:
        raise HTTPException(400, str(e))


class RewriteSegmentsIn(BaseModel):
    spec: str = ""
    suite: str | None = None
    confirm: bool = False
    instruction: str = ""
    candidate_text: str = ""
    expected_mtime: int | None = None


@router.post("/api/projects/{pid}/product-drama/segment-prompts/rewrite")
def product_drama_rewrite_segments(pid: str, body: RewriteSegmentsIn,
                                   request: Request, ep: str = "EP001"):
    """重写指定段·生成候选：Muse ¥0 建队列任务；付费文本 confirm
    后调用返回候选+台词覆盖/语速校验报告，不直接写回③。"""
    p = _project(pid)
    suite = node_layer.effective_suite(p, ep, body.suite)
    if suite != "muse":
        _require_paid(request)
    if _lock_holder(_project_lock_key(pid)):
        raise HTTPException(409, "有阶段正在生成中，先等生成结束或取消后再重写")
    try:
        return pd_doc_edit.rewrite_segments_preview(
            p, ep, body.spec, suite=suite, confirm=body.confirm,
            instruction=body.instruction)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/projects/{pid}/product-drama/segment-prompts/rewrite-candidate")
def product_drama_rewrite_candidate(pid: str, spec: str,
                                    ep: str = "EP001"):
    """查看重写候选（Muse 回写后）：只预览校验，不写回。"""
    try:
        return pd_doc_edit.rewrite_segments_candidate(
            _project(pid), ep, spec)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/product-drama/segment-prompts/rewrite-apply")
def product_drama_rewrite_apply(pid: str, body: RewriteSegmentsIn,
                                ep: str = "EP001"):
    """确认写回重写候选：只替换指定段，旧版备份历史/，不计费。"""
    if _lock_holder(_project_lock_key(pid)):
        raise HTTPException(409, "有阶段正在生成中，先等生成结束或取消后再写回")
    try:
        return pd_doc_edit.apply_rewrite_segments(
            _project(pid), ep, body.spec, body.candidate_text,
            expected_mtime=body.expected_mtime)
    except ValueError as e:
        raise HTTPException(400, str(e))


class DeleteSegmentsIn(BaseModel):
    spec: str = ""
    expected_mtime: int | None = None


@router.post("/api/projects/{pid}/product-drama/segment-prompts/delete-preview")
def product_drama_delete_segments_preview(pid: str,
                                          body: DeleteSegmentsIn,
                                          ep: str = "EP001"):
    """安全删段·预览（不写盘不计费）：删后段数/总时长/台词覆盖
    变化/受影响选定版/段号映射/拦截项，确认框明示后才执行。"""
    try:
        return pd_doc_edit.delete_segments_preview(
            _project(pid), ep, body.spec)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/product-drama/segment-prompts/delete")
def product_drama_delete_segments(pid: str, body: DeleteSegmentsIn,
                                  ep: str = "EP001"):
    """安全删段·确认执行：备份旧③+旧段版本.json、删段+段号重排+
    版本登记映射迁移；不删视频文件、不触发生成、不计费。生成中
    （阶段引擎/段批次）拒绝，避免与在途任务按旧段号回写冲突。"""
    if _lock_holder(_project_lock_key(pid)):
        raise HTTPException(409, "有阶段正在生成中，先等生成结束或取消后再删段")
    if _active_segment_job(pid, ep):
        raise HTTPException(409, "有段视频正在生成中，先等生成结束或取消批次后再删段")
    try:
        return pd_doc_edit.delete_segments(
            _project(pid), ep, body.spec,
            expected_mtime=body.expected_mtime)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/product-drama/segment-prompts/preview-upload")
async def product_drama_segment_prompts_preview_upload(
        pid: str, file: UploadFile = File(...), ep: str = "EP001"):
    """③上传视频提示词·预览校验：只解析不落盘（段数/总时长/引用素材/格式问题）。
    上传导入不计费，付费禁用账号也可用。"""
    data = await file.read()
    try:
        return pd_doc_edit.preview_segment_prompt_upload(
            _project(pid), ep, data, file.filename or "")
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/product-drama/segment-prompts/upload", status_code=201)
async def product_drama_segment_prompts_upload(
        pid: str, file: UploadFile = File(...), ep: str = "EP001",
        expected_mtime: int | None = None):
    """③上传视频提示词·确认导入：写回 视频提示词.md，旧版备份到 历史/。
    0 段拒绝不覆盖；不计费、不自动触发任何生成。"""
    data = await file.read()
    try:
        return pd_doc_edit.import_segment_prompt_upload(
            _project(pid), ep, data, file.filename or "",
            expected_mtime=expected_mtime)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/product-drama/docs/{stage}/preview-upload")
async def product_drama_doc_preview_upload(
        pid: str, stage: str, file: UploadFile = File(...), ep: str = "EP001"):
    """①②上传剧本文档·预览：只统计不落盘（字数/场次/段落）。
    stage=script-source 写原剧本.md，product-implant 写剧本.md。
    上传导入不计费，付费禁用账号也可用。"""
    data = await file.read()
    try:
        return pd_doc_edit.preview_doc_upload(
            _project(pid), ep, stage, data, file.filename or "")
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/product-drama/docs/{stage}/upload",
          status_code=201)
async def product_drama_doc_upload(
        pid: str, stage: str, file: UploadFile = File(...), ep: str = "EP001",
        expected_mtime: int | None = None):
    """①②上传剧本文档·确认导入：写回原剧本.md/剧本.md，旧版备份到 历史/，
    下游已有产物按 mtime 标过期不删除；不计费、不自动触发任何生成。"""
    data = await file.read()
    try:
        return pd_doc_edit.import_doc_upload(
            _project(pid), ep, stage, data, file.filename or "",
            expected_mtime=expected_mtime)
    except ValueError as e:
        raise HTTPException(400, str(e))


class SegmentSelectIn(BaseModel):
    version: int


def _segment_select_impl(pid: str, index: int, body: SegmentSelectIn,
                                 ep: str = "EP001", scope=None, flow: str = ""):
    try:
        return pd_video.select_segment_version(_project(pid), ep, index,
                                                    body.version, scope=scope)
    except ValueError as e:
        raise HTTPException(400, str(e))

@router.post("/api/projects/{pid}/product-drama/segments/{index}/select")
def product_drama_segment_select(pid: str, index: int, body: SegmentSelectIn, ep: str = "EP001"):
    return _segment_select_impl(pid, index, body, ep)


def _splice_impl(pid: str, ep: str = "EP001", scope=None, flow: str = ""):
    try:
        return pd_video.splice_segments(_project(pid), ep, **({"scope": scope} if scope else {}))
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---- 商品短剧五步一键自动化（选跑到哪步/进度持久化/可取消续跑）----

@router.post("/api/projects/{pid}/product-drama/splice")
def product_drama_splice(pid: str, ep: str = "EP001"):
    return _splice_impl(pid, ep)


def _auto_stage_runner(p, ep: str, stage: str, cancel_event) -> dict:
    """自动化 API 文本阶段：走既有 _run_job（项目锁/JOBS/快照/真取消），同步等完成。"""
    pid = p.root.name
    _prune_jobs()
    jid = uuid.uuid4().hex[:12]
    _JOB_CANCEL[jid] = cancel_event
    JOBS[jid] = {"id": jid, "stage": stage, "episode": ep, "status": "running",
                 "stage_label": node_layer.STAGE_LABELS.get(stage, stage),
                 "model": settings.text_model_label(), "suite": "api",
                 "started": time.time(), "pid": pid, "autoflow": True}
    from .routes_projects import _run_job  # 6c: 阶段任务运行器随阶段路由搬 routes_projects
    _run_job(jid, pid, ep, stage, "")
    job = JOBS.get(jid) or {}
    if job.get("status") == "cancelled":
        raise pd_auto._Cancelled()
    if job.get("status") != "done" or not job.get("ok"):
        raise pd_auto.AutoError(job.get("error") or job.get("check_output")
                                or f"阶段 {stage} 生成失败")
    return {"turns": job.get("turns"), "tokens": job.get("tokens")}


pd_auto.STAGE_API_RUNNER = _auto_stage_runner


class ProductAutoIn(BaseModel):
    target_step: int = 5
    confirm: bool = False


@router.get("/api/projects/{pid}/product-drama/auto/preview")
def product_drama_auto_preview(pid: str, request: Request, ep: str = "EP001",
                               target_step: int = 5):
    try:
        pv = pd_auto.preview(_project(pid), ep, target_step)
    except ValueError as e:
        raise HTTPException(400, str(e))
    pv["paid_allowed"] = _paid_allowed(_auth_user(request))
    if pv.get("suite") != "muse" and pv.get("will_run") and not pv["paid_allowed"]:
        pv["blockers"] = list(pv.get("blockers") or []) + [PAID_DENIED]
    return pv


@router.get("/api/projects/{pid}/product-drama/auto")
def product_drama_auto_status(pid: str, ep: str = "EP001"):
    _project(pid)
    return {"state": pd_auto.public_state(_project(pid), ep)}


@router.post("/api/projects/{pid}/product-drama/auto/start", status_code=202)
def product_drama_auto_start(pid: str, body: ProductAutoIn, request: Request,
                             ep: str = "EP001"):
    """一键自动化启动：confirm=true 为选择框一次性确认（含费用预估与自动确认授权）。"""
    user = _auth_user(request) or {}
    p = _project(pid)
    try:
        pv = pd_auto.preview(p, ep, body.target_step)
    except ValueError:
        pv = None  # 非 drama10 等错误交给 start 统一报
    if pv and pv.get("suite") != "muse" and pv.get("will_run"):
        _require_paid(request)  # 付费自动化开始前拦，不跑到一半才失败
    try:
        return {"state": pd_auto.start(p, ep, body.target_step,
                                       confirm=body.confirm,
                                       owner=user.get("username", ""))}
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/product-drama/auto/cancel")
def product_drama_auto_cancel(pid: str, ep: str = "EP001"):
    _project(pid)
    return pd_auto.cancel(_project(pid), ep)
