"""FastAPI 入口：健康检查 + 项目/文档接口 + 阶段运行（后台任务）+ 前端页面。

当前进度（对照《开发计划.md》§8）：
- write / assets / storyboard 三阶段已接真实引擎（M0-0.4）；
- 生产 / 花钱闸门 / 任务流水 / collect 已接（M0-0.5）；
- 剪辑拼接已接（M0-0.6）：/edit/preview 只读预览、/edit/run 后台拼接成片。
  计费调用只存在于 /produce/run（confirm=true）与 /media/jobs/{jid}/collect（不重投）。
"""
from __future__ import annotations

import base64
import json
import os
import re
import shutil
from datetime import date, datetime
import secrets
import sys
import threading
import time
import uuid
from pathlib import Path

from fastapi import Body, FastAPI, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response, StreamingResponse
from fastapi.staticfiles import StaticFiles
from starlette.background import BackgroundTask
from pydantic import BaseModel

from .checker import run_check
from .config import settings
from .edit import edit_preview, edit_render
from .engine import run_stage
from .jobs import JOBS, init_jobs_db, list_jobs as list_app_jobs
from .skills import STAGES
from .media import (MediaError, active_model, active_provider, available_resolutions,
                    collect_shot, get_job, init_db, list_jobs, parse_shots,
                    price_for, provider_ready, run_image, run_shot, run_voice)
from .project import Project, list_projects, parse_scene_registry, unregistered_photos
from . import nodes as node_layer
from . import styles
from . import users as user_store
from . import muse_auto
from . import product_drama
try:
    from . import transcribe as transcribe_mod
except Exception:  # 转写模块未落盘/依赖缺失时后端照常启动，功能明示未安装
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
from . import provider_errors
from . import pd_auto
from . import canvas as canvas_layer
from . import create_video
from . import video_concurrency
from . import video_page

# 公共层转发（第 6a 步）：同名属性保留，TestClient(main.app)/路由裸名调用不变
from .web_common import (APP_DIR, WEB, EP_DOCS, INPUT_DOCS, ALLOWED_FORMS, _COMIC_KEYS,
    _PRODUCT_KEYS, ALLOWED_IMAGE_EXT, MAX_UPLOAD_BYTES, _LOCKS, _LOCK_OWNERS, _LOCK_META,
    LOCK_STALE_SEC, CANCEL_FORCE_SEC, _lock_holder, _acquire_lock, _release_lock, _lock_busy_error,
    _project_lock_key, JOB_TTL, JOB_MAX, _TERMINAL, _JOB_CANCEL, _SESSIONS_FILE, SESSION_TTL,
    _session_cookie_name, _load_sessions, _save_sessions, _current_user, _check_session,
    _auth_user, PAID_DENIED, _paid_allowed, _require_paid, _project_owner, _can_access,
    _visible_pids, _not_found, _prune_jobs, ProjectIn, ProjectPatch, DocIn, ProduceIn, _project,
    _download_name, ROOT_DOCS, _ROOT_DOC_ALIASES, _doc_path, _meta, _pd_step_state, STUDIO_MODELS,
    PD_MODEL, PD_RESOLUTION, PD_PRICE_PER_SECOND, PD_MODEL_MSG, _is_drama10, _studio_model,
    _apply_studio_model, _require_admin, _pd_resolution, _node_call)

# 商品短剧 router 第一刀（第 6b1 步）：同名属性保留，残余裸名调用/test 引用不变
from . import routes_pd
from .routes_pd import (ProductDramaIn, _direct_estimate, product_drama_settings, product_drama_settings_put, product_drama_reference_upload, product_drama_reference_status, product_drama_reference_transcribe, product_drama_transcribe_install, product_drama_transcribe_status, ReferenceTranscriptIn, product_drama_reference_transcript_get, product_drama_reference_transcript_put, _ASSET_ACTIVE, _asset_job_view, _asset_jobs, _attach_asset_jobs, _active_asset_job, _asset_channel_meta, _require_studio_image_channel, _start_asset_batch, ProductAssetsIn, product_drama_assets, ProductAssetPromptManualIn, product_drama_asset_prompt_manual, product_drama_asset_prompt_manual_clear, ProductAssetSkipIn, product_drama_asset_skip, SegmentMountOptionalIn, product_drama_segment_mount_optional, product_drama_asset_delete, product_drama_assets_download_zip, ProductAssetsCleanupIn, product_drama_assets_cleanup, CharacterTableIn, product_drama_character_table, CharacterTableSaveIn, product_drama_character_table_save, product_drama_character_table_generate, CharacterPromptsIn, product_drama_character_prompts, CharacterPromptsSaveIn, product_drama_character_prompts_save, product_drama_character_prompts_generate, product_drama_assets_generate, ProductAssetsCancelIn, product_drama_assets_generate_cancel, SegmentGenerateIn, _SEG_ACTIVE, _segment_charge_state, _segment_job_view, _segment_jobs, _active_segment_job, _segment_job_failed, _recover_segment_jobs, product_drama_segments, product_drama_segments_download_zip, product_drama_segment_generate, product_drama_segments_generate_all, SegmentResolveUnknownIn, product_drama_segment_resolve_unknown, product_drama_segment_recover_provider, product_drama_segments_generate_all_cancel, ProductCustomAssetIn, product_drama_asset_custom, ProductAssetRedownloadIn, product_drama_asset_redownload, product_drama_asset_upload, ProductAssetLibraryIn, product_drama_asset_from_library, SegmentPromptIn, product_drama_segment_prompt, product_drama_segment_prompts_cleanup, product_drama_segment_prompts_fix_mounts, SyncDurationsIn, product_drama_segment_prompts_sync_durations, RepairSegmentFormatIn, product_drama_segment_prompts_repair_format, RewriteSegmentsIn, product_drama_rewrite_segments, product_drama_rewrite_candidate, product_drama_rewrite_apply, DeleteSegmentsIn, product_drama_delete_segments_preview, product_drama_delete_segments, product_drama_segment_prompts_preview_upload, product_drama_segment_prompts_upload, product_drama_doc_preview_upload, product_drama_doc_upload, SegmentSelectIn, product_drama_segment_select, product_drama_splice, _auto_stage_runner, ProductAutoIn, product_drama_auto_preview, product_drama_auto_status, product_drama_auto_start, product_drama_auto_cancel)

# 项目/阶段/produce router（第 6c 步）：同名属性保留，残余裸名调用/test 引用不变
from . import routes_projects
from .routes_projects import (projects, _suggest_project_id, suggest_project_id, create_project, patch_project, ProjectDeleteIn, _project_trash_root, _trash_item_meta, _can_access_trash, _trash_dir, delete_project, list_project_trash, restore_project, purge_project, project_detail, set_project_form, read_doc, write_doc, list_assets, list_scenes, get_asset, upload_assets, _run_job, job_stream, cost_dashboard, _stage_prereq_error, run_stage_api, job_status, run_lock_status, run_lock_cancel, check_project, produce_preview, produce_run, BatchProduceIn, produce_run_batch, _batch_produce_job, VoiceIn, produce_voice, ImageIn, produce_image, AnchorsIn, produce_anchors, produce_anchors_run, edit_pre, edit_run, media_jobs, media_collect, _PROJECT_ID_RE, _produce_job, _collect_job, _edit_job)


app = FastAPI(title="AI 视频与漫剧平台", version="0.3.0")
init_db()        # 媒体任务库（= 成本流水），首次启动建表
init_jobs_db()   # 应用任务库（= 阶段/生产/拼接/出图任务），并把上次遗留的 running 收敛成 error
user_store.load_users()  # 触发种子管理员创建（若配了 SEED_ADMIN_* 且 users.json 不存在）


@app.middleware("http")
async def basic_auth(request, call_next):
    """认证：账号体系为准。/api/session、/api/login、/api/health 与静态资源不拦；
    其余 /api/* 必须带有效 session cookie，或 BasicAuth（用户名+密码走账号校验）。"""
    path = request.url.path
    if path in ("/api/session", "/api/login", "/api/health") or path.startswith("/static/") \
            or path.endswith((".html", ".js", ".css", ".svg", ".ico", ".png", ".jpg")) \
            or path in ("/", "/short", "/short/", "/minsu", "/minsu/", "/video", "/video/"):
        return await call_next(request)
    user = _auth_user(request)
    if user:
        # 账号隔离：/api/projects/{pid}/... 与 /api/jobs/{jid} 统一校验归属
        parts = [s for s in path.split("/") if s]
        if len(parts) >= 3 and parts[0] == "api" and parts[1] == "projects":
            from urllib.parse import unquote
            if not _can_access(user, unquote(parts[2])):
                return _not_found()
        elif len(parts) >= 3 and parts[0] == "api" and parts[1] == "jobs":
            job = JOBS.get(parts[2]) or {}
            pid = job.get("pid")
            if not pid and job.get("media_job_id"):
                mj = get_job(job["media_job_id"]) or {}
                pid = mj.get("pid")
            if pid and not _can_access(user, pid):
                return _not_found()
        return await call_next(request)
    # 未认证：只回 401 JSON，绝不带 WWW-Authenticate——否则浏览器弹原生
    # BasicAuth 白框，与深色 UI 不搭；前端收到 401 后弹应用内登录卡。
    # 带 Authorization: Basic 头的 API 客户端仍可在上面走账号校验兜底。
    return Response(status_code=401, media_type="application/json",
                    content=json.dumps({"error": "login_required", "detail": "未登录"},
                                       ensure_ascii=False).encode("utf-8"))


@app.get("/api/health")
def health():
    """自检：给前端/CLI 看配置是否齐、阶段清单、视频适配就绪度。不触碰任何密钥明文。"""
    return {
        "ok": True,
        "llm_configured": settings.text_configured(),
        "llm_model": settings.text_model_label(),
        "llm_fallback_model": settings.text_fallback_label(),
        "skills_root_exists": settings.skills_root.exists(),
        "projects_root": str(settings.projects_root),
        "stages": list(STAGES.keys()),
        "video_enabled": provider_ready(),
        "active_video_provider": active_provider(),
        "admin_password_configured": bool(user_store.load_users()),  # 账号体系已启用
        "auth_mode": "accounts",
        "session_ttl_days": SESSION_TTL // 86400,
        # 媒体适配层已接：True 只代表「可生产」，真正发起计费仍要过 /produce 闸门
        "video": {
            "minimax": {
                "model": settings.minimax_video_model or None,
                "resolutions": settings.minimax_video_resolutions or None,
                "base_url": settings.minimax_video_base_url or "api.minimax.io/v2(默认)",
                "key_configured": settings.minimax_configured,
            },
            "seedance": {
                "model": settings.seedance_model or None,
                "key_configured": settings.seedance_configured,
            },
            "seedance-2.5": {
                "provider": "ciyuan",
                "model": settings.ciyuanart_seedance_model,
                "base_url": settings.ciyuanart_base_url,
                "key_configured": settings.ciyuanart_configured,
            },
            "wan3": {
                "model": settings.wan3_model,
                "base_url": settings.wan3_api_host,
                "key_configured": settings.wan3_configured,
                "adapter": "app/wan3_adapter.py",
                "resolutions": ["480P", "720P", "1080P"],
                "note": "百炼万相3.0（HTTP 异步：提交→轮询→下载）；首帧图用 base64 data URI 传入",
            },
        },
        "speech": {
            "minimax": {
                "model": settings.minimax_speech_model or None,
                "base_url": settings.minimax_speech_url or None,
                "enabled": settings.minimax_speech_configured,
            },
        },
        "image": {
            "provider": settings.image_provider,
            "volcengine": {
                "model": settings.seedream_image_model,
                "enabled": settings.volcengine_image_configured,
                "price_per_image": 0.12,
            },
            "siliconflow": {
                "model": settings.siliconflow_image_model,
                "enabled": bool(settings.siliconflow_api_key),
            },
            "minimax": {
                "model": settings.minimax_image_model or None,
                "base_url": settings.minimax_image_url or None,
                "enabled": settings.minimax_image_configured,
            },
        },
    }


@app.get("/api/session")
def get_session(request: Request):
    """当前登录状态：authed + username + role（前端头像菜单据此显示账号管理）。"""
    user = _current_user(request)
    if user:
        return {"authed": True, "username": user["username"], "role": user["role"],
                "paid_enabled": _paid_allowed(user)}
    return {"authed": False}


class LoginIn(BaseModel):
    username: str = ""
    password: str


@app.post("/api/login")
def login(body: LoginIn, response: Response):
    """用户名+密码登录：校验通过写 cookie session（多 session 并存）。"""
    user = user_store.verify(body.username.strip(), body.password)
    if not user:
        raise HTTPException(401, "用户名或密码错误")
    token = secrets.token_urlsafe(32)
    sessions = _load_sessions()
    sessions[token] = {"username": user["username"], "role": user["role"],
                       "created_at": time.time()}
    _save_sessions(sessions)
    response.set_cookie(_session_cookie_name(), token, httponly=True, samesite="lax",
                        max_age=SESSION_TTL)
    return {"ok": True, "username": user["username"], "role": user["role"],
            "paid_enabled": user.get("paid_enabled", True)}


@app.post("/api/logout")
def logout(request: Request, response: Response):
    """登出：只删当前 session，不影响其他设备/账号。"""
    response.delete_cookie(_session_cookie_name())
    cookie = request.cookies.get(_session_cookie_name())
    if cookie:
        sessions = _load_sessions()
        sessions.pop(cookie, None)
        _save_sessions(sessions)
    return {"ok": True}


class UserIn(BaseModel):
    username: str
    password: str
    role: str = "user"
    paid_enabled: bool = True


class PasswordIn(BaseModel):
    password: str
    current_password: str | None = None


class RoleIn(BaseModel):
    role: str


@app.get("/api/admin/users")
def admin_list_users(request: Request):
    _require_admin(request)
    return [user_store.public(u) for u in user_store.load_users()]


@app.post("/api/admin/users")
def admin_create_user(body: UserIn, request: Request):
    _require_admin(request)
    try:
        return user_store.create_user(body.username, body.password, body.role,
                                      body.paid_enabled)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/admin/users/{username}")
def admin_delete_user(username: str, request: Request):
    actor = _require_admin(request)
    try:
        user_store.delete_user(username, actor["username"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    sessions = {t: v for t, v in _load_sessions().items() if v["username"] != username}
    _save_sessions(sessions)
    return {"ok": True}


@app.post("/api/admin/users/{username}/password")
def admin_reset_password(username: str, body: PasswordIn, request: Request):
    """管理员改任意账号密码；改自己密码须验当前密码。
    改完该账号全部旧 session 失效，须用新密码重新登录。"""
    actor = _require_admin(request)
    if username == actor["username"]:
        if not body.current_password or not user_store.verify(
                username, body.current_password):
            raise HTTPException(400, "改自己的密码需输入正确的当前密码")
    try:
        user_store.reset_password(username, body.password)
    except ValueError as e:
        raise HTTPException(400, str(e))
    sessions = {t: v for t, v in _load_sessions().items()
                if v["username"] != username}
    _save_sessions(sessions)
    return {"ok": True}


class PaidIn(BaseModel):
    paid_enabled: bool


@app.put("/api/admin/users/{username}/paid")
def admin_set_paid(username: str, body: PaidIn, request: Request):
    """管理员开关某账号付费功能权限（普通账号调用 403；管理员账号不可关）。"""
    _require_admin(request)
    try:
        return user_store.set_paid_enabled(username, body.paid_enabled)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.put("/api/admin/users/{username}/role")
def admin_set_role(username: str, body: RoleIn, request: Request):
    """管理员改账号级别（普通 ↔ 管理员），对已登录 session 立即生效；
    不能把自己降级、不能降级最后一个管理员。"""
    actor = _require_admin(request)
    try:
        return user_store.set_role(username, body.role, actor["username"])
    except ValueError as e:
        raise HTTPException(400, str(e))


# 项目/阶段/produce router（第 6c 步）：原注册位置 include，路由顺序不变
app.include_router(routes_projects.router)


# --- 2.0 第一期：节点化工作台（文本/分镜/参考图节点 + 双套选择器）---

class NodeTextIn(BaseModel):
    name: str
    content: str
    expected_mtime: int | None = None


class NodeShotIn(BaseModel):
    shot: str
    fields: dict
    expected_mtime: int | None = None


class NodeSuiteIn(BaseModel):
    suite: str = ""
    provider: str | None = None
    ep: str | None = None  # 带 ep 时同时写当前集级套（集级优先于项目级，顶部切换须两级一起改才生效）
    model: str | None = None  # 顶部统一模型选择（muse/wan3/happywan/seedance/seedance-2.5/h3）


class NodeGenerateIn(BaseModel):
    suite: str | None = None
    kind: str = "image"
    mode: str = "text_to_image"
    prompt: str
    node_type: str = "shot"
    node_id: str = ""
    label: str = ""
    params: dict = {}
    references: list = []
    fragments: list = []
    confirm: bool = False
    category: str = "character"
    name: str = ""
    character: str = ""
    look: str = ""
    preview: bool = False
    slot: str = ""
    slot: str = ""


@app.get("/api/projects/{pid}/nodes")
def get_nodes(pid: str, ep: str = "EP001", request: Request = None):
    """节点聚合：文本/分镜/参考图资产/Muse 任务 + 当前生效双套。"""
    out = node_layer.aggregate(_project(pid), ep)
    out["paid_allowed"] = _paid_allowed(_auth_user(request)) \
        if request is not None else True
    return out


@app.put("/api/projects/{pid}/nodes/text")
def put_node_text(pid: str, body: NodeTextIn, ep: str = "EP001"):
    return _node_call(lambda: node_layer.save_text(_project(pid), ep, body.name, body.content, body.expected_mtime))


@app.put("/api/projects/{pid}/nodes/shot")
def put_node_shot(pid: str, body: NodeShotIn, ep: str = "EP001"):
    return _node_call(lambda: node_layer.save_shot(_project(pid), ep, body.shot, body.fields, body.expected_mtime))


@app.put("/api/projects/{pid}/nodes/suite")
def put_node_suite(pid: str, body: NodeSuiteIn):
    """项目级双套/顶部模型选择。带 model 时统一映射（见 _apply_studio_model）；
    只带 suite/provider 时保持旧语义（节点工作台双套按钮）。"""
    p = _project(pid)
    if body.model:
        return _apply_studio_model(p, body.model)
    def _set():
        suite = node_layer.set_project_suite(p, body.suite, body.provider)
        out = {"suite": suite, "provider": node_layer.project_provider(p)}
        if body.ep:
            out["episode"] = node_layer.set_episode_suite(p, body.ep, suite)["episode"]
        return out
    return _node_call(_set)


@app.post("/api/projects/{pid}/nodes/asset/upload", status_code=201)
async def upload_node_asset(pid: str, file: UploadFile = File(...), category: str = "character",
                            name: str = "", character: str = "", look: str = "", slot: str = ""):
    """参考图节点上传/替换：三层资产落位 + assets.json 登记 REF 与版本。"""
    data = await file.read()
    return _node_call(lambda: node_layer.upload_asset(
        _project(pid), data, file.filename or "upload.png",
        category=category, name=name or Path(file.filename or "asset").stem,
        character=character, look=look, slot=slot))


@app.get("/api/projects/{pid}/nodes/asset/file")
def get_node_asset_file(pid: str, path: str, download: int = 0, dl_name: str = ""):
    """按项目相对路径取媒体文件（路径越界拦截）；download=1 时附件下载原文件。"""
    p = _project(pid)
    try:
        f = p.resolve(path)
    except PermissionError:
        raise HTTPException(400, "路径越界")
    if not f.is_file():
        raise HTTPException(404, "文件不存在")
    if download:
        return FileResponse(f, filename=_download_name(dl_name, f))
    return FileResponse(f)


@app.post("/api/projects/{pid}/nodes/generate")
def node_generate(pid: str, body: NodeGenerateIn, request: Request, ep: str = "EP001"):
    """节点单独生成统一入口：suite=muse 只建任务清单；suite=api 图片需 confirm。
    非 preview 且生效套为 api（文本/图片/视频/配音都调付费 API）时先过付费权限闸门。"""
    p = _project(pid)
    if not body.preview and node_layer.effective_suite(p, ep, body.suite) != "muse":
        _require_paid(request)
    out = _node_call(lambda: node_layer.generate(
        p, ep=ep, suite=body.suite, kind=body.kind, mode=body.mode,
        prompt=body.prompt, node_type=body.node_type, node_id=body.node_id, label=body.label,
        params=dict(body.params), references=body.references, fragments=body.fragments,
        confirm=body.confirm, category=body.category, name=body.name,
        character=body.character, look=body.look, preview=body.preview, slot=body.slot))
    if isinstance(out, dict):
        out.setdefault("paid_allowed", _paid_allowed(_auth_user(request)))
    return out


@app.get("/api/projects/{pid}/muse-tasks")
def get_muse_tasks(pid: str, ep: str = "EP001"):
    """Muse 队列：同步回写状态后返回（含 claimable/blocked_by/stale）。"""
    return node_layer.sync_muse_tasks(_project(pid), ep)


@app.get("/api/projects/{pid}/muse-tasks/next-batch")
def get_muse_next_batch(pid: str, ep: str = "EP001", limit: int = 6):
    return node_layer.next_muse_batch(_project(pid), ep, limit)


@app.get("/api/projects/{pid}/muse-tasks/{task_id}")
def get_muse_task(pid: str, task_id: str, ep: str = "EP001"):
    """单任务清单详情（旁聊 agent 读清单生成；含输入/技能规则/期望输出）。"""
    for t in node_layer.sync_muse_tasks(_project(pid), ep):
        if t["task_id"] == task_id:
            return t
    raise HTTPException(404, f"Muse 任务不存在: {task_id}")


@app.get("/api/projects/{pid}/stage-task/{stage}")
def get_stage_task(pid: str, stage: str, ep: str = "EP001"):
    """某文本阶段最新 Muse 任务状态（阶段页状态条）；无任务返回 task=null。"""
    if stage not in STAGES:
        raise HTTPException(400, f"未知阶段: {stage}")
    return {"stage": stage, "stage_label": node_layer.STAGE_LABELS.get(stage, stage),
            "task": node_layer.stage_task_status(_project(pid), ep, stage)}


@app.post("/api/projects/{pid}/muse-tasks/{task_id}/{action}")
def muse_task_action(pid: str, task_id: str, action: str, ep: str = "EP001",
                     regen_downstream: bool | None = None):
    """队列动作 claim/generating/written_back/release/retry/cancel/fail/confirm。

    confirm 文本阶段时 regen_downstream：true=一键重生下游（建下一阶段任务链），
    false=只确认不重生（下游标记过期），不传=旧行为 auto_next。
    """
    return _node_call(lambda: node_layer.muse_task_action(
        _project(pid), ep, task_id, action, regen_downstream=regen_downstream))


@app.post("/api/projects/{pid}/stages/{stage}/regen-downstream")
def regen_downstream(pid: str, stage: str, ep: str = "EP001"):
    """上游改后一键重生下游：Muse 套建任务链，原配置套返回清单走原流程。"""
    if stage not in STAGES:
        raise HTTPException(400, f"未知阶段: {stage}")
    return _node_call(lambda: node_layer.regen_downstream(_project(pid), ep, stage))


class SceneAutofillIn(BaseModel):
    file: str


@app.post("/api/projects/{pid}/scenes/autofill")
def post_scene_autofill(pid: str, body: SceneAutofillIn):
    """场景登记自动填写：Muse 套建看图任务（巡检回写 JSON 后弹窗自动填入，不自动登记）。"""
    return _node_call(lambda: node_layer.create_scene_autofill(_project(pid), body.file))


@app.get("/api/projects/{pid}/scenes/autofill")
def get_scene_autofill(pid: str, file: str):
    """查自动填写状态：ready 带 place/desc/anchor，pending 生成中，failed 带原因。"""
    return _node_call(lambda: node_layer.scene_autofill_status(_project(pid), file))


class StyleIn(BaseModel):
    style_id: str = ""
    name: str = ""
    prompt: str = ""
    negative: str = ""
    ref: str = ""
    desc: str = ""
    color_light: str = ""
    line_texture: str = ""
    source: str = ""


@app.get("/api/projects/{pid}/style")
def get_project_style(pid: str, ep: str = "EP001"):
    """画风定版数据源：预设库 + 当前定版（未定版时兼容识别视觉设定已有风格）。"""
    return styles.style_payload(_project(pid), ep)


@app.put("/api/projects/{pid}/style")
def put_project_style(pid: str, body: StyleIn, ep: str = "EP001"):
    """定版画风：选预设或自定义（参考图识别确认后），存 short-drama.json。"""
    p = _project(pid)
    try:
        cur = styles.set_project_style(
            p, style_id=body.style_id, name=body.name, prompt=body.prompt,
            negative=body.negative, ref=body.ref, desc=body.desc,
            color_light=body.color_light, line_texture=body.line_texture,
            source=body.source)
    except styles.StyleError as e:
        raise HTTPException(400, str(e))
    return {"ok": True, "current": cur, "style": styles.style_payload(p, ep)}


@app.post("/api/projects/{pid}/style/detect")
async def post_style_detect(pid: str, file: UploadFile = File(...)):
    """上传画风参考图 → Muse 看图识别任务（巡检回写，关弹窗不取消）。

    参考图落 输入/画风参考/；原配置套无视觉模型时明确报错提示切 Muse，
    不假装能看图、不走计费。识别结果页面预览确认后才定版。"""
    p = _project(pid)
    name = Path(file.filename or "style.png").name
    if Path(name).suffix.lower() not in ALLOWED_IMAGE_EXT:
        raise HTTPException(400, "画风参考图只支持 jpg/png/webp")
    data = await file.read()
    if len(data) > MAX_UPLOAD_BYTES:
        raise HTTPException(400, "参考图超过 30MB")
    d = p.root / "输入" / "画风参考"
    d.mkdir(parents=True, exist_ok=True)
    target = d / name
    if target.exists() and target.read_bytes() != data:
        target = d / f"{target.stem}_{uuid.uuid4().hex[:6]}{target.suffix}"
    target.write_bytes(data)
    rel = target.relative_to(p.root).as_posix()
    return _node_call(lambda: node_layer.create_style_detect(p, rel))


@app.get("/api/projects/{pid}/style/detect")
def get_style_detect(pid: str, file: str):
    """查画风识别状态：ready 带风格名/提示词块/负面/色彩光影/线条质感。"""
    return _node_call(lambda: node_layer.style_detect_status(_project(pid), file))


# 商品短剧路由已全部搬 routes_pd（6b 两刀），include 位置即原注册顺序
app.include_router(routes_pd.router)


@app.get("/api/capabilities")

def get_capabilities():
    """供应商能力矩阵（前端下拉/灰化）：视频模式、图片/配音供应商与模型、单价。"""
    from .media import capabilities
    return capabilities()


# ---- 创作页独立视频生成（Muse ¥0 / 付费模型，预览→确认计费）----
class CreatePreviewIn(BaseModel):
    prompt: str = ""
    model: str = "muse"
    mode: str = "text_to_video"
    duration: float = 10
    aspect: str = "16:9"
    resolution: str = ""
    image_count: int = 0


@app.get("/api/create-video/models")
def create_video_models():
    return create_video.models_payload()


@app.post("/api/create-video/preview")
def create_video_preview(body: CreatePreviewIn, request: Request):
    try:
        out = create_video.preview(prompt=body.prompt, model=body.model, mode=body.mode,
                                   duration=body.duration, aspect=body.aspect,
                                   resolution=body.resolution,
                                   image_count=body.image_count)
    except ValueError as e:
        raise HTTPException(400, str(e))
    out["paid_allowed"] = _paid_allowed(_auth_user(request))
    return out


@app.get("/api/create-video/records")
def create_video_records(request: Request, kind: str = ""):
    return create_video.list_records(_auth_user(request) or {}, kind=kind)


@app.post("/api/create-video/records", status_code=201)
async def create_video_create(request: Request, prompt: str = Form(""),
                              model: str = Form("muse"), mode: str = Form("text_to_video"),
                              duration: float = Form(10), aspect: str = Form("16:9"),
                              resolution: str = Form(""),
                              files: list[UploadFile] = File(default=[])):
    if model != "muse":
        _require_paid(request)  # 付费模型不建记录、不落上传图
    images = []
    for f in files or []:
        if not f.filename:
            continue
        data = await f.read()
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(400, f"图片过大: {f.filename}")
        images.append((f.filename, data))
    try:
        return create_video.create_record(
            _auth_user(request) or {}, prompt=prompt, model=model, mode=mode,
            duration=duration, aspect=aspect, resolution=resolution, images=images)
    except ValueError as e:
        raise HTTPException(400, str(e))


def _gate_creation_record(request: Request, rid: str) -> None:
    """创作记录 confirm/retry 闸门：付费模型且未在生成/已完成时查权限
    （权限在建记录后被关也要拦；生成中/已完成不重复计费，放行看结果）。"""
    try:
        rec = create_video.get_record(_auth_user(request) or {}, rid)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if rec.get("model") != "muse" and \
            rec.get("status") not in ("generating", "succeeded"):
        _require_paid(request)


@app.post("/api/create-video/records/{rid}/confirm")
def create_video_confirm(rid: str, request: Request):
    _gate_creation_record(request, rid)
    try:
        return create_video.confirm_record(_auth_user(request) or {}, rid)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/create-video/records/{rid}/retry")
def create_video_retry(rid: str, request: Request):
    _gate_creation_record(request, rid)
    try:
        return create_video.retry_record(_auth_user(request) or {}, rid)
    except ValueError as e:
        raise HTTPException(400, str(e))


class CreateRegenerateIn(BaseModel):
    prompt: str | None = None      # None=原提示词；传了为编辑后正文
    instruction: str = ""          # 修改意见（最高优先级）
    confirm: bool = False


@app.post("/api/create-video/records/{rid}/regenerate")
def create_video_regenerate(rid: str, body: CreateRegenerateIn,
                            request: Request):
    """创作视频重新生成：克隆新记录（旧片保留），可改提示词+修改意见；
    付费模型必须 confirm 且有付费权限（已完成记录重生同样计费）。"""
    user = _auth_user(request) or {}
    try:
        rec = create_video.get_record(user, rid)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if rec.get("model") != "muse":
        _require_paid(request)
        if not body.confirm:
            raise HTTPException(400, "花钱闸门：必须显式 confirm=true 才会重新计费生成")
    try:
        return create_video.regenerate_record(
            user, rid, prompt=body.prompt, instruction=body.instruction)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.delete("/api/create-video/records/{rid}")
def create_video_delete(rid: str, request: Request):
    try:
        return create_video.delete_record(_auth_user(request) or {}, rid)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/create-video/records/{rid}/file")
def create_video_file(rid: str, request: Request, kind: str = "output",
                      index: int = 0, download: int = 0):
    try:
        f = create_video.file_path(_auth_user(request) or {}, rid, kind, index)
    except ValueError as e:
        raise HTTPException(404, str(e))
    return FileResponse(f, filename=f.name if download else None)


# ---- 3.0 创作图片生成 + 作品挂项目（与视频同记录/同闸门，kind 区分）----
class CreateImagePreviewIn(BaseModel):
    prompt: str = ""
    model: str = "muse"
    mode: str = "text_to_image"
    aspect: str = "16:9"
    image_count: int = 0


@app.get("/api/create-image/models")
def create_image_models():
    return create_video.image_models_payload()


@app.post("/api/create-image/preview")
def create_image_preview(body: CreateImagePreviewIn, request: Request):
    try:
        out = create_video.preview_image(prompt=body.prompt, model=body.model,
                                         mode=body.mode, aspect=body.aspect,
                                         image_count=body.image_count)
    except ValueError as e:
        raise HTTPException(400, str(e))
    out["paid_allowed"] = _paid_allowed(_auth_user(request))
    return out


@app.post("/api/create-image/records", status_code=201)
async def create_image_create(request: Request, prompt: str = Form(""),
                              model: str = Form("muse"),
                              mode: str = Form("text_to_image"),
                              aspect: str = Form("16:9"),
                              files: list[UploadFile] = File(default=[])):
    if model != "muse":
        _require_paid(request)
    images = []
    for f in files or []:
        if not f.filename:
            continue
        data = await f.read()
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(400, f"图片过大: {f.filename}")
        images.append((f.filename, data))
    try:
        return create_video.create_image_record(
            _auth_user(request) or {}, prompt=prompt, model=model, mode=mode,
            aspect=aspect, images=images)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/create/attach-options")
def create_attach_options(request: Request):
    """挂项目选择器数据：可见项目 + 各项目剧集（账号隔离）。"""
    user = _auth_user(request) or {}
    out = []
    for proj in list_projects():
        if not _can_access(user, proj.root.name):
            continue
        eps = sorted(d.name for d in (proj.root / "剧集").iterdir() if d.is_dir()) \
            if (proj.root / "剧集").exists() else []
        try:
            title = str(json.loads(
                proj.config_path.read_text(encoding="utf-8")).get("title") or "")
        except Exception:
            title = ""
        out.append({"id": proj.root.name, "title": title, "episodes": eps})
    return {"projects": out}


class AttachIn(BaseModel):
    project_id: str
    episode: str = ""      # 视频必填（选剧集）
    segment: str = ""      # 空=自动新建下一段
    category: str = "scene"  # 图片：character/scene/prop/product
    name: str = ""
    select: bool = False


@app.post("/api/create-video/records/{rid}/attach")
def create_record_attach(rid: str, body: AttachIn, request: Request):
    user = _auth_user(request) or {}
    if not _can_access(user, body.project_id):
        raise HTTPException(404, "项目不存在")
    try:
        return create_video.attach_record(
            user, rid, _project(body.project_id), episode=body.episode,
            segment=body.segment, category=body.category, name=body.name,
            select=body.select)
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---- 3.0 无限画布（布局持久化 + 节点生成，数据与节点工作台同源）----
@app.get("/api/projects/{pid}/canvas")
def get_canvas(pid: str, ep: str = "EP001"):
    return canvas_layer.canvas_data(_project(pid), ep)


class CanvasLayoutIn(BaseModel):
    positions: dict = {}
    edges: list = []
    free_nodes: list = []
    groups: list = []
    viewport: dict = {}


@app.put("/api/projects/{pid}/canvas/layout")
def put_canvas_layout(pid: str, body: CanvasLayoutIn, ep: str = "EP001"):
    return canvas_layer.save_layout(_project(pid), ep, body.model_dump())


class CanvasGenerateIn(BaseModel):
    target_id: str
    kind: str = "video"
    mode: str = "text_to_video"
    prompt: str = ""
    suite: str | None = None
    params: dict = {}
    preview: bool = False
    confirm: bool = False
    category: str = "scene"
    name: str = ""


@app.post("/api/projects/{pid}/canvas/generate")
def canvas_generate(pid: str, body: CanvasGenerateIn, request: Request, ep: str = "EP001"):
    p = _project(pid)
    if not body.preview and node_layer.effective_suite(p, ep, body.suite) != "muse":
        _require_paid(request)
    out = _node_call(lambda: canvas_layer.generate_on_canvas(
        p, ep, target_id=body.target_id, kind=body.kind,
        mode=body.mode, prompt=body.prompt, suite=body.suite,
        params=dict(body.params), preview=body.preview, confirm=body.confirm,
        category=body.category, name=body.name))
    if isinstance(out, dict):
        out.setdefault("paid_allowed", _paid_allowed(_auth_user(request)))
    return out


class MuseAutoIn(BaseModel):
    enabled: bool | None = None
    last_check: str | None = None
    last_result: str | None = None


def _muse_auto_payload(user: dict) -> dict:
    """自动运行状态 + 可见项目队列概览；普通用户只读，管理员可改开关。"""
    payload = muse_auto.load_state()
    payload.update(muse_auto.scan_queue(_visible_pids(user)))
    payload["can_edit"] = user.get("role") == "admin"
    return payload


@app.get("/api/muse-auto")
def get_muse_auto(request: Request):
    """Muse 自动运行开关状态（默认关闭）：开关/巡检间隔/上次巡检/待处理数/最近完成。"""
    return _muse_auto_payload(_auth_user(request) or {})


@app.put("/api/muse-auto")
def put_muse_auto(body: MuseAutoIn, request: Request):
    """改开关（仅管理员；普通用户只读）。巡检 agent 也可经此回写 last_check/last_result。"""
    user = _auth_user(request) or {}
    if user.get("role") != "admin":
        raise HTTPException(403, "只有管理员能修改 Muse 自动运行开关")
    if body.enabled is None and body.last_check is None and body.last_result is None:
        raise HTTPException(400, "没有要更新的字段")
    muse_auto.update_state(enabled=body.enabled, last_check=body.last_check,
                           last_result=body.last_result)
    return _muse_auto_payload(user)


class CharacterIn(BaseModel):
    name: str
    fields: dict = {}


@app.get("/api/projects/{pid}/nodes/characters")
def get_characters(pid: str):
    """人物保存区：人物列表（圣经字段/设定图槽位/造型/锁定版），数据在 设定集/人物/。"""
    return node_layer.list_characters(_project(pid))


@app.put("/api/projects/{pid}/nodes/characters")
def put_character(pid: str, body: CharacterIn):
    """新建/保存人物圣经（识别标记/不变特征/提示词块/固定音色）。"""
    return _node_call(lambda: node_layer.save_character(_project(pid), body.name, body.fields))


@app.post("/api/projects/{pid}/nodes/asset/lock")
def lock_node_asset(pid: str, ref: str, locked: bool = True):
    """选定锁定/解锁资产；锁定的人物设定图会被分镜/视频生成自动引用。"""
    return _node_call(lambda: node_layer.lock_asset(_project(pid), ref, locked))


@app.post("/api/projects/{pid}/nodes/select-version")
def node_select_version(pid: str, ref: str, version: int):
    """选定/回退参考图版本（登记切到该版本并锁定，旧版文件保留）。"""
    return _node_call(lambda: node_layer.select_version(_project(pid), ref, version))


class AssetRegenIn(BaseModel):
    ref: str
    prompt: str | None = None   # 可编辑提示词，空=按资产名/槽位默认
    note: str | None = None     # 修改意见
    confirm: bool = False       # 原配置套计费确认
    provider: str | None = None
    model: str | None = None


@app.post("/api/projects/{pid}/nodes/asset/regenerate")
def regenerate_node_asset(pid: str, body: AssetRegenIn, request: Request, ep: str = "EP001"):
    """参考图单张重新生成新版本：Muse 建队列任务待确认登记；原配置 confirm 后出图。旧图不删。"""
    p = _project(pid)
    if node_layer.effective_suite(p, ep) != "muse":
        _require_paid(request)
    return _node_call(lambda: node_layer.regenerate_asset(
        p, ep, body.ref, prompt=body.prompt or "", note=body.note or "",
        confirm=body.confirm, provider=body.provider, model=body.model))


# ---- 第三期：视频工作树 ----
class SegmentIn(BaseModel):
    ep: str = "EP001"; seg: str; shots: list = []; prompt: str = ""
    duration: int = 5; insert: bool = False

class DialogueIn(BaseModel):
    ep: str = "EP001"; seg: str; lines: list = []

@app.get("/api/projects/{pid}/video-tree")
def get_video_tree(pid: str):
    return node_layer.video_tree(_project(pid))

@app.post("/api/projects/{pid}/video-tree/segments", status_code=201)
def create_video_segment(pid: str, body: SegmentIn):
    return _node_call(lambda: node_layer.create_segment(
        _project(pid), body.ep, body.seg, body.shots, body.prompt, body.duration, body.insert))

@app.post("/api/projects/{pid}/video-tree/import", status_code=201)
async def import_video_segment(pid: str, file: UploadFile = File(...), ep: str = "EP001", seg: str = ""):
    data = await file.read()
    return _node_call(lambda: node_layer.import_video(_project(pid), ep, seg, data, file.filename or "import.mp4"))

@app.post("/api/projects/{pid}/video-tree/select")
def select_video_segment(pid: str, ep: str = "EP001", seg: str = "", version: int = 1):
    return _node_call(lambda: node_layer.select_video_version(_project(pid), ep, seg, version))

@app.put("/api/projects/{pid}/video-tree/episode-suite")
def put_episode_suite(pid: str, ep: str = "EP001", suite: str = "api"):
    return _node_call(lambda: node_layer.set_episode_suite(_project(pid), ep, suite))

@app.post("/api/projects/{pid}/video-tree/export-muse")
def export_episode_muse(pid: str, ep: str = "EP001", regenerate: bool = False):
    return _node_call(lambda: node_layer.export_episode_muse(
        _project(pid), ep, regenerate=regenerate))

@app.post("/api/projects/{pid}/video-tree/keyframe")
def keyframe_segment(pid: str, request: Request, ep: str = "EP001", seg: str = "",
                     action: str = "generate", prompt: str = "",
                     suite: str | None = None, confirm: bool = False):
    p = _project(pid)
    if action in ("generate", "video") and \
            node_layer.effective_suite(p, ep, suite) != "muse":
        _require_paid(request)
    return _node_call(lambda: node_layer.keyframe_action(
        p, ep, seg, action, prompt=prompt, suite=suite, confirm=confirm))

@app.get("/api/projects/{pid}/video-tree/dialogue")
def get_dialogue_track(pid: str, ep: str = "EP001", seg: str = ""):
    return node_layer.get_dialogue(_project(pid), ep, seg)

@app.put("/api/projects/{pid}/video-tree/dialogue")
def put_dialogue_track(pid: str, body: DialogueIn):
    return _node_call(lambda: node_layer.save_dialogue(_project(pid), body.ep, body.seg, body.lines))

@app.post("/api/projects/{pid}/video-tree/dubbing")
def export_dubbing_track(pid: str, request: Request, ep: str = "EP001", seg: str = "",
                         suite: str | None = None):
    if (suite or "muse") != "muse":
        _require_paid(request)
    return _node_call(lambda: node_layer.export_dubbing(_project(pid), ep, seg, suite))


# ---- 第四期：素材库 / 音频聚合 / 草稿箱 ----
class MaterialRefIn(BaseModel):
    source_pid: str = ""; path: str; category: str = ""  # 空=按来源推断，人物图不默认场景
    name: str = ""; character: str = ""; look: str = ""; slot: str = ""; locked: bool = False

class TrashIn(BaseModel):
    kind: str; ep: str = "EP001"; ref: str = ""; seg: str = ""; version: int = 0

@app.get("/api/materials")
def get_all_materials(request: Request):
    """跨项目素材库聚合：普通用户只聚合自己可见的项目。"""
    user = _auth_user(request) or {}
    out = []
    for proj in list_projects():
        if not _can_access(user, proj.root.name):
            continue
        try:
            out.extend(node_layer.list_materials(proj))
        except Exception:  # noqa: BLE001 单项目损坏不阻断聚合
            continue
    return {"materials": out}

@app.get("/api/projects/{pid}/materials")
def get_materials(pid: str):
    return {"materials": node_layer.list_materials(_project(pid)),
            "audio": node_layer.list_audio(_project(pid))}

@app.post("/api/projects/{pid}/materials/upload", status_code=201)
async def upload_materials(pid: str, files: list[UploadFile] = File(...)):
    """素材库批量上传：落本项目 素材库/ 后聚合可见，③清单同名/词干自动关联④。

    账号隔离由中间件统一校验 pid 归属（他人项目 404）；逐个失败
    不中断整批，saved/failed 分开返回。"""
    payload = [(f.filename or "", await f.read()) for f in files]
    return _node_call(lambda: node_layer.upload_materials(_project(pid), payload))


@app.post("/api/projects/{pid}/materials/reference", status_code=201)
def reference_material(pid: str, body: MaterialRefIn, request: Request):
    """素材引用到任意节点（跨项目复制登记为三层资产）；源项目无权则 404。"""
    if body.source_pid and not _can_access(_auth_user(request) or {}, body.source_pid):
        raise HTTPException(404, "项目不存在")
    src = _project(body.source_pid) if body.source_pid else _project(pid)
    return _node_call(lambda: node_layer.reference_material(
        _project(pid), source=src, path=body.path, category=body.category,
        name=body.name, character=body.character, look=body.look,
        slot=body.slot, locked=body.locked))

@app.post("/api/projects/{pid}/materials/reference/preview")
def preview_reference_material(pid: str, body: MaterialRefIn, request: Request):
    """引用确认框预览：推断类别/登记名/REF/去向，不落盘。"""
    if body.source_pid and not _can_access(_auth_user(request) or {}, body.source_pid):
        raise HTTPException(404, "项目不存在")
    src = _project(body.source_pid) if body.source_pid else _project(pid)
    return _node_call(lambda: node_layer.preview_material_reference(
        _project(pid), source=src, path=body.path, category=body.category,
        name=body.name, character=body.character, look=body.look,
        slot=body.slot, locked=body.locked))

@app.get("/api/projects/{pid}/trash")
def get_trash(pid: str):
    return {"items": node_layer.list_trash(_project(pid))}

@app.post("/api/projects/{pid}/trash/delete")
def delete_to_trash(pid: str, body: TrashIn):
    return _node_call(lambda: node_layer.trash_delete(
        _project(pid), kind=body.kind, ep=body.ep, ref=body.ref,
        seg=body.seg, version=body.version))

@app.post("/api/projects/{pid}/trash/{trash_id}/restore")
def restore_trash(pid: str, trash_id: str):
    return _node_call(lambda: node_layer.trash_restore(_project(pid), trash_id))


@app.get("/api/projects/{pid}/outputs")
def list_outputs(pid: str):
    """已产出视频清单：制作成果/视频/ 的单镜 + 制作成果/成片/ 的整集成片。"""
    p = _project(pid)
    ep = _meta(p)["episode"]
    base = p.ep_dir(ep) / "制作成果"
    out = []
    for sub, kind in (("视频", "shot"), ("成片", "episode")):
        d = base / sub
        if not d.exists():
            continue
        out += [{"name": f.name, "kind": kind, "size": f.stat().st_size,
                 "url": f"/api/projects/{pid}/outputs/{f.name}",
                 "mtime": int(f.stat().st_mtime)} for f in sorted(d.iterdir()) if f.is_file()]
    return out


@app.get("/api/projects/{pid}/outputs/{name}")
def get_output(pid: str, name: str, download: int = 0, dl_name: str = ""):
    """取一个视频 mp4（前端播放 / 下载）：先找单镜目录再找成片目录。"""
    p = _project(pid)
    ep = _meta(p)["episode"]
    for sub in ("视频", "成片"):
        base = (p.ep_dir(ep) / "制作成果" / sub).resolve()
        f = (base / name).resolve()
        if base in f.parents and f.is_file():
            if download:
                return FileResponse(f, media_type="video/mp4",
                                    filename=_download_name(dl_name, f))
            return FileResponse(f, media_type="video/mp4")
    raise HTTPException(404, "视频不存在")


# ---- /video 项目化视频生成页（独立存储 video_projects，不污染工作室项目）----
class VideoProjectIn(BaseModel):
    title: str
    aspect: str = "9:16"


class VideoProjectPatch(BaseModel):
    title: str | None = None
    aspect: str | None = None


class VideoSegmentIn(BaseModel):
    prompt: str = ""
    title: str = ""
    model: str = "seedance-2.5"
    duration: float = 10
    resolution: str = ""
    aspect: str = ""


class VideoSegmentPatch(BaseModel):
    prompt: str | None = None
    title: str | None = None
    model: str | None = None
    duration: float | None = None
    resolution: str | None = None
    aspect: str | None = None


class VideoGenerateIn(BaseModel):
    confirm: bool = False
    model: str | None = None
    duration: float | None = None
    resolution: str | None = None
    aspect: str | None = None


class VideoBatchIn(BaseModel):
    text: str = ""
    model: str = "seedance-2.5"
    resolution: str = ""
    aspect: str = ""


class VideoGenerateAllIn(BaseModel):
    confirm: bool = False
    only_missing: bool = True


def _video_call(fn):
    try:
        return fn()
    except video_page.NotFoundError as e:
        raise HTTPException(404, str(e))
    except video_page.ConflictError as e:
        raise HTTPException(409, str(e))
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/video/models")
def video_models(request: Request):
    # /video 只用 Seedance 2.5（Ciyuan）；其他页面模型列表不受影响
    out = create_video.models_payload()
    out["models"] = {k: v for k, v in out["models"].items()
                     if k == video_page.MODEL}
    out["aspects"] = list(product_drama.CIYUAN_ASPECTS)
    out["paid_allowed"] = _paid_allowed(_auth_user(request))
    return out


@app.get("/api/video/projects")
def video_projects(request: Request):
    return {"projects": video_page.list_projects(_auth_user(request) or {})}


@app.post("/api/video/projects", status_code=201)
def video_project_create(body: VideoProjectIn, request: Request):
    return _video_call(lambda: video_page.create_project(
        _auth_user(request) or {}, body.title, body.aspect))


@app.get("/api/video/projects/{pid}")
def video_project_detail(pid: str, request: Request):
    return _video_call(lambda: video_page.project_detail(
        _auth_user(request) or {}, pid))


@app.put("/api/video/projects/{pid}")
def video_project_update(pid: str, body: VideoProjectPatch, request: Request):
    return _video_call(lambda: video_page.update_project(
        _auth_user(request) or {}, pid, title=body.title,
        aspect=body.aspect))


@app.post("/api/video/projects/{pid}/delete")
def video_project_delete(pid: str, request: Request):
    return _video_call(lambda: video_page.delete_project(
        _auth_user(request) or {}, pid))


@app.post("/api/video/projects/{pid}/images", status_code=201)
async def video_images_upload(pid: str, request: Request,
                              overwrite: int = 0,
                              files: list[UploadFile] = File(default=[])):
    images = []
    for f in files or []:
        if not f.filename:
            continue
        data = await f.read()
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(400, f"图片过大（上限 30MB）: {f.filename}")
        images.append((f.filename, data))
    return _video_call(lambda: video_page.upload_images(
        _auth_user(request) or {}, pid, images, overwrite=bool(overwrite)))


@app.put("/api/video/projects/{pid}/images/{name}")
def video_image_rename(pid: str, name: str, body: dict, request: Request):
    return _video_call(lambda: video_page.rename_image(
        _auth_user(request) or {}, pid, name,
        str(body.get("new_name") or "")))


@app.delete("/api/video/projects/{pid}/images/{name}")
def video_image_delete(pid: str, name: str, request: Request):
    return _video_call(lambda: video_page.delete_image(
        _auth_user(request) or {}, pid, name))


@app.get("/api/video/projects/{pid}/images/{name}/file")
def video_image_file(pid: str, name: str, request: Request):
    f = _video_call(lambda: video_page.image_path(
        _auth_user(request) or {}, pid, name))
    return FileResponse(f)


@app.post("/api/video/projects/{pid}/segments/preview")
def video_segment_preview(pid: str, body: VideoSegmentIn, request: Request):
    user = _auth_user(request) or {}
    out = _video_call(lambda: video_page.preview(
        user, pid, prompt=body.prompt, model=body.model,
        duration=body.duration, resolution=body.resolution,
        aspect=body.aspect))
    out["paid_allowed"] = _paid_allowed(user)
    return out


@app.post("/api/video/projects/{pid}/segments", status_code=201)
def video_segment_create(pid: str, body: VideoSegmentIn, request: Request):
    return _video_call(lambda: video_page.create_segment(
        _auth_user(request) or {}, pid, prompt=body.prompt,
        title=body.title, model=body.model, duration=body.duration,
        resolution=body.resolution, aspect=body.aspect))


@app.put("/api/video/projects/{pid}/segments/{sid}")
def video_segment_update(pid: str, sid: str, body: VideoSegmentPatch,
                         request: Request):
    return _video_call(lambda: video_page.update_segment(
        _auth_user(request) or {}, pid, sid, prompt=body.prompt,
        title=body.title, model=body.model, duration=body.duration,
        resolution=body.resolution, aspect=body.aspect))


@app.delete("/api/video/projects/{pid}/segments/{sid}")
def video_segment_delete(pid: str, sid: str, request: Request):
    return _video_call(lambda: video_page.delete_segment(
        _auth_user(request) or {}, pid, sid))


@app.post("/api/video/projects/{pid}/segments/batch-parse")
def video_segments_batch(pid: str, body: VideoBatchIn, request: Request):
    return _video_call(lambda: video_page.batch_parse(
        _auth_user(request) or {}, pid, text=body.text, model=body.model,
        resolution=body.resolution, aspect=body.aspect))


@app.post("/api/video/projects/{pid}/segments/generate-all", status_code=202)
def video_segments_generate_all(pid: str, body: VideoGenerateAllIn,
                                request: Request):
    user = _auth_user(request) or {}
    detail = _video_call(lambda: video_page.project_detail(user, pid))
    if any(s.get("status") not in ("generating", "queued", "unknown")
           and (not body.only_missing or s.get("status") != "succeeded")
           for s in detail["segments"]):
        _require_paid(request)
    return _video_call(lambda: video_page.generate_all(
        user, pid, confirm=body.confirm, only_missing=body.only_missing))


@app.post("/api/video/projects/{pid}/segments/{sid}/generate",
          status_code=202)
def video_segment_generate(pid: str, sid: str, body: VideoGenerateIn,
                           request: Request):
    user = _auth_user(request) or {}
    detail = _video_call(lambda: video_page.project_detail(user, pid))
    seg = next((s for s in detail["segments"] if s["id"] == sid), None)
    if not seg:
        raise HTTPException(404, "段不存在")
    if seg.get("status") not in ("generating", "queued", "unknown"):
        _require_paid(request)
    return _video_call(lambda: video_page.generate_segment(
        user, pid, sid, confirm=body.confirm, model=body.model,
        duration=body.duration, resolution=body.resolution,
        aspect=body.aspect))


@app.post("/api/video/projects/{pid}/segments/{sid}/resolve-unknown")
def video_segment_resolve(pid: str, sid: str, request: Request):
    return _video_call(lambda: video_page.resolve_unknown(
        _auth_user(request) or {}, pid, sid))


@app.get("/api/video/projects/{pid}/segments/{sid}/file")
def video_segment_file(pid: str, sid: str, request: Request,
                       download: int = 0):
    f = _video_call(lambda: video_page.segment_file(
        _auth_user(request) or {}, pid, sid))
    return FileResponse(f, media_type="video/mp4",
                        filename=f.name if download else None)


if "pytest" not in sys.modules:   # /video 段重启恢复（只轮询不重提）
    threading.Thread(target=video_page.recover_all, daemon=True).start()


@app.get("/short")
@app.get("/short/")
def short_page():
    """商品短剧独立路由：返回与主页面同一 index.html，前端按 pathname 进
    short 模式（只保留商品短剧工作室）。登录态/账号隔离与主页面共用，
    未登录时页面壳照常下发、API 401 弹应用内登录卡（与 / 一致）。"""
    return FileResponse(WEB / "index.html", media_type="text/html")


@app.get("/minsu")
@app.get("/minsu/")
def minsu_page():
    """民宿独立路由：返回与主页面同一 index.html，前端按 pathname 进
    minsu 模式（只保留民宿工作室）。登录态/账号隔离与主页面共用，
    未登录时页面壳照常下发、API 401 弹应用内登录卡（与 / 一致）。"""
    return FileResponse(WEB / "index.html", media_type="text/html")


@app.get("/video")
@app.get("/video/")
def video_page_route():
    """/video 项目化视频生成独立路由：同一 index.html，前端按 pathname
    进 video 模式（只有项目列表+图片管理+逐段生成）。登录/隔离同主页面。"""
    return FileResponse(WEB / "index.html", media_type="text/html")


# 前端静态资源挂在根路径（index.html 用相对路径引 adapter.js）；
# 显式 API 路由在上面注册，优先匹配。Basic 认证中间件对静态资源同样生效。
app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
