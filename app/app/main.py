"""FastAPI 入口：app 创建 + 认证中间件 + 各 router include + 静态挂载。

第 6 步拆分收尾（6f）：路由已全部搬入 routes_* 模块（商品短剧/项目阶段/
节点canvas/创作/video入口/账号health），公共层在 web_common；本文件只保留
app 创建、初始化、basic_auth 中间件、原顺序 include 与末尾静态 mount。
同名 re-export 保留，TestClient(main.app) 与既有 main.<name> 引用不变。
计费调用只存在于各 router 的确认闸门内（confirm=true），入口层不触碰。
"""
from __future__ import annotations

import json
import sys
import threading

from fastapi import FastAPI, Response
from fastapi.staticfiles import StaticFiles

from .jobs import JOBS, init_jobs_db
from .media import get_job, init_db
from . import users as user_store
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

# 节点/canvas/素材 router（第 6d 步）：同名属性保留，残余裸名调用/test 引用不变
from . import routes_nodes
from .routes_nodes import (NodeTextIn, NodeShotIn, NodeSuiteIn, NodeGenerateIn, get_nodes, put_node_text, put_node_shot, put_node_suite, upload_node_asset, get_node_asset_file, node_generate, get_muse_tasks, get_muse_next_batch, get_muse_task, get_stage_task, muse_task_action, regen_downstream, SceneAutofillIn, post_scene_autofill, get_scene_autofill, StyleIn, get_project_style, put_project_style, post_style_detect, get_style_detect, get_canvas, CanvasLayoutIn, put_canvas_layout, CanvasGenerateIn, canvas_generate, MuseAutoIn, _muse_auto_payload, get_muse_auto, put_muse_auto, CharacterIn, get_characters, put_character, lock_node_asset, node_select_version, AssetRegenIn, regenerate_node_asset, SegmentIn, DialogueIn, get_video_tree, create_video_segment, import_video_segment, select_video_segment, put_episode_suite, export_episode_muse, keyframe_segment, get_dialogue_track, put_dialogue_track, export_dubbing_track, MaterialRefIn, TrashIn, get_all_materials, get_materials, upload_materials, reference_material, preview_reference_material, get_trash, delete_to_trash, restore_trash)

# 漫剧新流程 router（第1a步）：①原著来源/分集规划，零费用系统计算
from . import routes_manju

# 创作页 router（第 6e 步）：同名属性保留，残余裸名调用/test 引用不变
from . import routes_creation
from .routes_creation import (get_capabilities, CreatePreviewIn, create_video_models, create_video_preview, create_video_records, create_video_create, _gate_creation_record, create_video_confirm, create_video_retry, CreateRegenerateIn, create_video_regenerate, create_video_delete, create_video_file, CreateImagePreviewIn, create_image_models, create_image_preview, create_image_create, create_attach_options, AttachIn, create_record_attach)

# video/入口页 router（第 6e 步）：同名属性保留，残余裸名调用/test 引用不变
from . import routes_video
from .routes_video import (list_outputs, get_output, VideoProjectIn, VideoProjectPatch, VideoSegmentIn, VideoSegmentPatch, VideoGenerateIn, VideoBatchIn, VideoGenerateAllIn, _video_call, video_models, video_projects, video_project_create, video_project_detail, video_project_update, video_project_delete, video_images_upload, video_image_rename, video_image_delete, video_image_file, video_segment_preview, video_segment_create, video_segment_update, video_segment_delete, video_segments_batch, video_segments_generate_all, video_segment_generate, video_segment_resolve, video_segment_file, short_page, minsu_page, video_page_route)

# 账号/health router（第 6f 步）：同名属性保留，test 引用不变
from . import routes_account
from .routes_account import (health, get_session, LoginIn, login, logout, UserIn, PasswordIn, RoleIn, admin_list_users, admin_create_user, admin_delete_user, admin_reset_password, PaidIn, admin_set_paid, admin_set_role)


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
            or path in ("/", "/short", "/short/", "/minsu", "/minsu/",
                        "/manju", "/manju/", "/video", "/video/"):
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


# 账号/health 路由已搬 routes_account（6f），include 位置即原注册顺序
app.include_router(routes_account.router)


# 项目/阶段/produce router（第 6c 步）：原注册位置 include，路由顺序不变
app.include_router(routes_projects.router)


# 节点/队列路由已搬 routes_nodes.router（6d），include 位置即原注册顺序
app.include_router(routes_nodes.router)


# 商品短剧路由已全部搬 routes_pd（6b 两刀），include 位置即原注册顺序
app.include_router(routes_pd.router)


# 漫剧新流程路由（第1a步）：注册在商品短剧之后、创作页之前
app.include_router(routes_manju.router)


# 创作页路由已搬 routes_creation（6e），include 位置即原注册顺序
app.include_router(routes_creation.router)


# canvas/素材路由已搬 routes_nodes.canvas_router（6d），include 位置即原注册顺序
app.include_router(routes_nodes.canvas_router)


# 产出/video/入口页路由已搬 routes_video（6e），include 位置即原注册顺序
app.include_router(routes_video.router)


if "pytest" not in sys.modules:   # /video 段重启恢复（只轮询不重提）
    threading.Thread(target=video_page.recover_all, daemon=True).start()


# 前端静态资源挂在根路径（index.html 用相对路径引 adapter.js）；
# 显式 API 路由在上面注册，优先匹配。Basic 认证中间件对静态资源同样生效。
app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
