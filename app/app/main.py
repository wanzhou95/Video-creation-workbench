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

APP_DIR = Path(__file__).resolve().parent.parent          # .../app
WEB = APP_DIR / "web"                                      # 前端静态目录（唯一前端源，不再有生成产物）

# 一集内允许读写的文档；「卖点 / 场景登记」在 输入/ 下，其余五份在 剧集/<EP>/ 下
EP_DOCS = ("原剧本.md", "剧本.md", "视觉设定.md", "分镜.md", "图片提示词.md", "视频提示词.md", "剪辑单.md")
INPUT_DOCS = {"卖点": "输入/卖点.md", "场景登记": "输入/场景登记.md", "原著": "输入/原著.md"}

# 项目 form 合法值（决定项目归属哪个工作室）
ALLOWED_FORMS = (
    "实拍", "二维动态漫", "风格化三维", "水墨笔触", "Q版表达", "Q 版表达", "国漫二次元",
    "live_action", "motion_comic", "2d_dynamic_comic", "ink_wash", "chibi", "guoman", "anime", "2d_anime",
    "商品短剧", "商品广告", "电商短剧", "ad_short", "product_drama",
)
_COMIC_KEYS = ("二维动态漫", "国漫二次元", "Q版", "Q 版", "动态漫", "motion_comic", "2d_dynamic_comic", "guoman", "comic", "anime")
_PRODUCT_KEYS = ("商品短剧", "商品广告", "电商短剧", "ad_short", "product_drama")

# 实景照片上传限制：格式白名单 + 单张大小上限（边界防护，防呆不防库）
ALLOWED_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
MAX_UPLOAD_BYTES = 30 * 1024 * 1024

# 阶段/生产任务表：已落 SQLite（app/jobs.py），JOBS 是 dict 替身，用法与原来完全一致。
# 读取时内存没有会自动从库回填 —— 进程重启后 /api/jobs/{jid} 不再 404。
# _LOCKS 仍是内存态：它锁的是「本进程内在跑的任务」，重启后没有在跑任务，无需持久化。
_LOCKS: dict[str, threading.Lock] = {}   # 每个项目一把锁：同一项目同时只跑一个阶段
_LOCK_OWNERS: dict[str, dict] = {}       # key -> {jid, stage, pid, started}，报错/页面要能说清谁占着
_LOCK_META = threading.Lock()
LOCK_STALE_SEC = 3600                    # 持有超 1 小时视为卡死残留，自动释放（阶段正常远短于此）
CANCEL_FORCE_SEC = 60                    # 点取消后当前模型调用最长再等 60 秒，超时强制标已取消释放锁


def _lock_holder(key: str) -> dict | None:
    """当前持有者；残留锁（持有 job 已终态/不存在/超时）自动释放并返回 None。"""
    with _LOCK_META:
        owner = _LOCK_OWNERS.get(key)
        if not owner:
            return None
        job = JOBS.get(owner["jid"]) or {}
        # 已点取消但当前模型调用迟迟不返回（LLM 无超时可阻塞数分钟）：
        # 超过 CANCEL_FORCE_SEC 强制收敛为已取消并释放锁，用户可立刻重新操作；
        # 旧线程返回后写文件仍被取消事件拦截，也不会误放新持有者的锁。
        cancel_stale = bool(job.get("cancelling") and job.get("cancel_requested_at")
                            and time.time() - job["cancel_requested_at"] > CANCEL_FORCE_SEC)
        stale = (job.get("status") in _TERMINAL or not job or cancel_stale
                 or time.time() - owner["started"] > LOCK_STALE_SEC)
        if not stale:
            return dict(owner)
        # 残留/卡死：标记原 job 终态（若还挂着 running），强制释放锁
        if job.get("status") == "running":
            if cancel_stale:
                job.update(status="cancelled", ok=False, cancelling=False,
                           error="已手动取消：当前模型调用超时未返回，已强制释放"
                                 "（已落盘内容保留，未回滚）",
                           finished=time.time())
            else:
                job.update(status="error", error="运行超时/残留锁已自动释放", finished=time.time())
        lock = _LOCKS.get(key)
        if lock is not None and lock.locked():
            lock.release()
        _LOCK_OWNERS.pop(key, None)
        return None


def _acquire_lock(key: str, jid: str, stage: str, pid: str) -> dict | None:
    """抢项目锁。成功返回 None；失败返回持有者信息（供报错写明阶段与开始时间）。"""
    holder = _lock_holder(key)   # 先清残留
    if holder:
        return holder
    lock = _LOCKS.setdefault(key, threading.Lock())
    if not lock.acquire(blocking=False):
        return _lock_holder(key) or {"jid": "", "stage": "未知", "pid": pid, "started": time.time()}
    with _LOCK_META:
        _LOCK_OWNERS[key] = {"jid": jid, "stage": stage, "pid": pid, "started": time.time()}
    return None


def _release_lock(key: str, jid: str) -> None:
    """只释放自己持有的锁（被取消/超时释放后，旧线程结束不能误放新持有者的锁）。"""
    with _LOCK_META:
        owner = _LOCK_OWNERS.get(key)
        if not owner or owner["jid"] != jid:
            return
        _LOCK_OWNERS.pop(key, None)
        lock = _LOCKS.get(key)
        if lock is not None and lock.locked():
            lock.release()


def _lock_busy_error(holder: dict) -> str:
    started = time.strftime("%H:%M:%S", time.localtime(holder["started"]))
    mins = max(0, int((time.time() - holder["started"]) // 60))
    return (f"该项目已有阶段在运行：{holder['stage']}（{started} 开始，已运行 {mins} 分钟）。"
            f"等它完成，或在页面点「取消运行」释放后再试")


def _project_lock_key(pid: str) -> str:
    return str((settings.projects_root / pid).resolve())
JOB_TTL = 1800        # 内存缓存里已结束任务保留 30 分钟（库里永久保留）
JOB_MAX = 200         # 内存缓存条数上限，超限只淘汰缓存、不删库
# SSE 的终态集合：除了阶段任务的 done/error/blocked，还有生产子任务的 succeeded/failed/collected。
_TERMINAL = {"done", "error", "blocked", "succeeded", "failed", "collected", "cancelled"}
# 阶段任务取消事件（只活内存、不进 JOBS 落库）：取消接口置位，引擎在每轮/写文件前检查
_JOB_CANCEL: dict[str, threading.Event] = {}

# Cookie session（多账号：sessions.json 存 token -> {username, role, created_at}，在 app/data/ 不入库）
_SESSIONS_FILE = settings.app_data_dir / "sessions.json"
SESSION_TTL = 7 * 24 * 3600   # 7 天


def _session_cookie_name() -> str:
    """登录 cookie 名按端口区分：浏览器 cookie 不区分端口，线上8000与
    测试8001同名会互相覆盖、token 又不在对方 sessions.json，来回切换就掉线。
    8000 保持原名兼容线上已登录用户，其他端口加后缀。"""
    port = os.environ.get("PORT", "8000").strip()
    return "ai_video_session" if port in ("", "8000") else f"ai_video_session_{port}"

app = FastAPI(title="AI 视频与漫剧平台", version="0.3.0")
init_db()        # 媒体任务库（= 成本流水），首次启动建表
init_jobs_db()   # 应用任务库（= 阶段/生产/拼接/出图任务），并把上次遗留的 running 收敛成 error
user_store.load_users()  # 触发种子管理员创建（若配了 SEED_ADMIN_* 且 users.json 不存在）


def _load_sessions() -> dict:
    try:
        if _SESSIONS_FILE.exists():
            data = json.loads(_SESSIONS_FILE.read_text(encoding="utf-8"))
            now = time.time()
            return {t: v for t, v in data.items()
                    if now - v.get("created_at", 0) < SESSION_TTL}
    except Exception:
        pass
    return {}


def _save_sessions(sessions: dict) -> None:
    _SESSIONS_FILE.parent.mkdir(parents=True, exist_ok=True)
    _SESSIONS_FILE.write_text(json.dumps(sessions, ensure_ascii=False), encoding="utf-8")


def _current_user(request) -> dict | None:
    """cookie session -> {username, role}；无/过期返回 None。"""
    cookie = request.cookies.get(_session_cookie_name())
    if not cookie:
        return None
    sess = _load_sessions().get(cookie)
    if not sess:
        return None
    # 级别每次回查 users.json 最新记录：改级别/删账号对已登录 session 立即生效
    rec = user_store.get_user(sess["username"])
    if rec is None:
        return None
    return {"username": sess["username"], "role": rec.get("role", "user")}


def _check_session(request) -> bool:
    return _current_user(request) is not None


def _auth_user(request) -> dict | None:
    """cookie session 或 BasicAuth -> {username, role}；都无效返回 None。"""
    user = _current_user(request)
    if user:
        return user
    header = request.headers.get("authorization", "")
    if header.startswith("Basic "):
        try:
            raw = base64.b64decode(header[6:]).decode("utf-8", "replace")
            name, _, given = raw.partition(":")
        except Exception:  # noqa: BLE001
            name, given = "", ""
        if name:
            return user_store.verify(name, given)
    return None


PAID_DENIED = "该账号未开通付费功能，请联系管理员开通（Muse ¥0 通道仍可用）"


def _paid_allowed(user: dict | None) -> bool:
    """当前账号是否可用付费功能。每次按用户名回查 users.json 最新记录，
    管理员关权限后已登录 session 立即生效；管理员永远允许；
    存量账号无 paid_enabled 字段默认允许。"""
    if not user or not user.get("username"):
        return True  # 未登录请求已被中间件拦下，这里只判定已登录账号
    if user.get("role") == "admin":
        return True
    rec = user_store.get_user(user["username"])
    if rec is None:
        return True
    return user_store.paid_enabled(rec)


def _require_paid(request: Request) -> None:
    """付费生成闸门：凡调用外部付费 API 通道（不看登记单价是否为 0），
    被禁账号在建任务/起线程/调 API 之前一律 403 拒绝，不产生费用。
    Muse 半自动队列（¥0）不走这里。"""
    if not _paid_allowed(_auth_user(request)):
        raise HTTPException(403, PAID_DENIED)


def _project_owner(pid: str) -> str | None:
    """项目 owner；项目不存在返回 None，存量无 owner 返回 ""（视为管理员所有）。"""
    cfg_path = settings.projects_root / pid / "short-drama.json"
    if not cfg_path.exists():
        return None
    try:
        cfg = json.loads(cfg_path.read_text(encoding="utf-8"))
    except Exception:
        return ""
    return str(cfg.get("owner") or "")


def _can_access(user: dict, pid: str) -> bool:
    """账号隔离：admin 全部可访问；普通用户仅 owner=自己；存量无 owner 仅 admin。"""
    if user.get("role") == "admin":
        return True
    owner = _project_owner(pid)
    return bool(owner) and owner == user.get("username")


def _visible_pids(user: dict) -> set[str] | None:
    """普通用户可见项目 id 集合；admin 返回 None 表示全部。"""
    if user.get("role") == "admin":
        return None
    return {p.root.name for p in list_projects() if _can_access(user, p.root.name)}


def _not_found() -> Response:
    # 无权与不存在统一 404，防枚举他人项目
    return Response(status_code=404, media_type="application/json",
                    content=json.dumps({"detail": "项目不存在"},
                                       ensure_ascii=False).encode("utf-8"))


def _prune_jobs() -> None:
    """JOBS 只增不清理会随长期运行无限增长；每次提交新任务前清一次。"""
    now = time.time()
    for jid in [k for k, v in JOBS.items() if v.get("finished") and now - v["finished"] > JOB_TTL]:
        JOBS.pop(jid, None)
    while len(JOBS) > JOB_MAX:
        JOBS.pop(next(iter(JOBS)), None)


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


class ProjectIn(BaseModel):
    """新建项目入参：id 即目录名（projects/<id>/），aspect 与目标时长写进 short-drama.json。
    form 决定项目归属的工作室（实拍→民宿 / 漫剧类→漫剧 / 商品类→商品短剧）。"""
    id: str
    title: str
    aspect: str = "9:16"
    target_seconds: int | None = None
    form: str = ""
    note: str = ""


class ProjectPatch(BaseModel):
    """项目基础信息修改：只传要改的字段，其余保持不变。"""
    title: str | None = None
    aspect: str | None = None
    target_seconds: int | None = None
    form: str | None = None
    note: str | None = None


class DocIn(BaseModel):
    """文档写回入参：整篇内容覆盖写。字段级白名单写回（起点/终点/运镜/台词 + mtime 比对）是 M1-1.4 计划。"""
    content: str


class ProduceIn(BaseModel):
    """生产入参：confirm 必须显式为 true——这是花钱闸门的最后一道闩（缺省 false 直接 400）。"""
    shot: str
    confirm: bool = False
    instruction: str = ""   # 单镜重新生成对话框填的修改意见（可选，留空按原提示词）


def _project(pid: str) -> Project:
    """按 id 取项目；目录下必须有 short-drama.json 才算合法项目，防路径穿越。"""
    root = (settings.projects_root / pid).resolve()
    if not (root / "short-drama.json").exists():
        raise HTTPException(404, "项目不存在")
    return Project(root)


def _download_name(raw: str, fallback: Path) -> str:
    """下载文件名清洗：去路径/控制字符，缺扩展名时补原文件扩展名。"""
    name = Path(raw or "").name.strip().replace("\x00", "")
    name = "".join(c for c in name if c not in '<>:"/\\|?*' and ord(c) >= 32)
    if not name:
        return fallback.name
    if not Path(name).suffix and fallback.suffix:
        name += fallback.suffix
    return name


# 项目根阶段产物（novel-analyze/develop/product-analyze）：读写路径必须与 skills.STAGES target 一致，
# 之前白名单缺这组，②页读 creative-brief/triage 恒 404 显示空状态（产物其实已生成）。
ROOT_DOCS = {
    "项目开发/source-analysis/triage.md": "项目开发/source-analysis/triage.md",
    "项目开发/creative-brief.md": "项目开发/creative-brief.md",
    "项目开发/product-brief.md": "项目开发/product-brief.md",
    "分集地图.md": "项目开发/creative-brief.md",
}
# 旧路径兼容读取：规范路径不存在时依次找这些位置（不搬用户数据）
_ROOT_DOC_ALIASES = {
    "项目开发/creative-brief.md": ("分集地图.md", "creative-brief.md", "项目开发/分集地图.md"),
    "项目开发/source-analysis/triage.md": ("项目开发/triage.md", "triage.md"),
    "项目开发/product-brief.md": ("product-brief.md",),
}


def _doc_path(p: Project, name: str, ep: str = "EP001") -> Path:
    """把文档名解析成真实路径：输入类在 输入/，剧集类在 剧集/<ep>/，阶段产物在项目根。"""
    if name in INPUT_DOCS:
        return p.resolve(INPUT_DOCS[name])
    if name in EP_DOCS:
        return p.ep_dir(ep) / name
    if name in ROOT_DOCS:
        f = p.resolve(ROOT_DOCS[name])
        if not f.exists():
            for alt in _ROOT_DOC_ALIASES.get(ROOT_DOCS[name], ()):
                cand = p.resolve(alt)
                if cand.exists():
                    return cand
        return f
    raise HTTPException(404, f"未知文档: {name}")


def _meta(p: Project, light: bool = False) -> dict:
    """项目概要：配置 + 各文档存在性 + 分镜数。前端首页卡片与项目页头都用它。

    light=True（项目列表/换项目弹窗）：只读项目配置返回卡片字段，
    不算文档清单/封面/画风/过期与④⑤状态——那些进项目后再算。
    否则列表对每个商品短剧项目跑 segments_status 逐视频 ffprobe，
    视频越多列表越慢（2026-12-17 实测冷 11.3s）。"""
    cfg = json.loads(p.config_path.read_text(encoding="utf-8"))
    fmt = cfg.get("format", {})
    eps = [d.name for d in (p.root / "剧集").iterdir() if d.is_dir()] if (p.root / "剧集").exists() else []
    ep = sorted(eps)[0] if eps else "EP001"
    docs = []
    for name in (() if light else EP_DOCS):
        f = p.ep_dir(ep) / name
        docs.append({"name": name, "exists": f.exists(), "size": f.stat().st_size if f.exists() else 0,
                     "mtime": int(f.stat().st_mtime) if f.exists() else 0})
    shots = []
    board = p.ep_dir(ep) / "分镜.md"
    if board.exists():
        shots = [ln[3:].strip() for ln in board.read_text(encoding="utf-8").splitlines() if ln.startswith("## SHOT-")]
    # 封面：优先实景照片，其次单镜产物，都没有就用前端占位图
    cover = ""
    photo_dir = p.input_dir() / "实景"
    if not light and photo_dir.exists():
        photos = sorted(f.name for f in photo_dir.iterdir()
                        if f.is_file() and f.suffix.lower() in ALLOWED_IMAGE_EXT)
        if photos:
            cover = f"/api/projects/{p.root.name}/assets/{photos[0]}?category=%E5%AE%9E%E6%99%AF"
    # 商品短剧顶部时长走统一口径（手动>修改意见>实际/标注>默认600）：
    # 手动留空时 format.target_seconds_per_episode 为空，旧口径回落
    # 民宿22s 显示在商品短剧页头（山珍海味 9:16·22s 误读）
    _pd_cfg = cfg.get("product_drama") or {}
    _dur = product_drama.effective_target_seconds(
        _pd_cfg, product_drama.load_script_text(p.root, ep)) \
        if _pd_cfg.get("flow") == "drama10" else None
    return {
        "id": p.root.name,
        "title": cfg.get("title", p.root.name),
        "aspect": fmt.get("aspect_ratio", "9:16"),
        "seconds": (int(round(_dur["seconds"])) if _dur
                    else fmt.get("target_seconds_per_episode") or 22),
        "duration_source": _dur,
        # 编辑表单只回填手动值，避免把有效时长存成手动覆盖实际来源
        "manual_seconds": (int(_pd_cfg["target_seconds"])
                           if _pd_cfg.get("target_seconds")
                           and _pd_cfg.get("target_seconds_manual")
                           is True else None),
        "generation_suite": cfg.get("generation_suite") or "",
        "video_provider": cfg.get("video_provider") or "",
        # 顶部模型选择器与剧本生成标注同源：studio_model=当前选中通道，
        # llm_model=原配置套文本阶段实际模型（非密钥，可下发前端展示）
        "studio_model": _studio_model(cfg),
        # 硅基流动已从文本模型下拉移除：旧选择回落火山方舟并明示（后端兜底保留）
        "text_provider": ("ark" if (cfg.get("product_drama") or {}).get("text_provider") == "siliconflow"
                          else (cfg.get("product_drama") or {}).get("text_provider") or ""),
        "text_provider_notice": ("原选硅基流动已下线，已回落火山方舟 DeepSeek"
                                 if (cfg.get("product_drama") or {}).get("text_provider") == "siliconflow" else ""),
        "text_models": settings.text_channel_options(),
        "llm_model": settings.text_model_label(
            prefer=(cfg.get("product_drama") or {}).get("text_provider") or None),
        "llm_fallback_model": settings.text_fallback_label(),
        "note": cfg.get("note", "") or "",
        "owner": cfg.get("owner", "") or "",  # 空 = 存量项目，归管理员
        "form": p.form(),
        "product_drama": p.product_drama(),
        "style": {} if light else styles.style_payload(p, ep),
        "stage_stale": {} if light else node_layer.stage_stale_map(p, ep),
        # 商品短剧④⑤过期（④按设定图内容指纹、⑤按成片时间）：步骤条黄点同源，
        # 带原因（哪张图/为什么）与完成态，图齐未过期时④显示✓不再挂黄点
        **(_pd_step_state(p, ep)
           if not light and (p.product_drama() or {}).get("flow") == "drama10"
           else {"pd_step_stale": {}, "pd_step_stale_reason": {},
                 "pd_step_done": {}}),
        "prompt_language": fmt.get("prompt_language", "en"),
        "episode": ep,
        "docs": docs,
        "shot_count": len(shots),
        "cover": cover,
    }


def _pd_step_state(p, ep: str) -> dict:
    """商品短剧④⑤步骤条状态：完成/过期/过期原因（pd_auto 同源口径）。"""
    st4 = product_drama.assets_status(p, ep)
    reasons = {"4": pd_auto.step_stale_reason(p, ep, 4, _assets_status=st4),
               "5": pd_auto.step_stale_reason(p, ep, 5)}
    return {"pd_step_stale": {k: bool(v) for k, v in reasons.items()},
            "pd_step_stale_reason": reasons,
            "pd_step_done": {"4": bool(st4["ready"]),
                             "5": pd_auto.step_done(p, ep, 5)}}


STUDIO_MODELS = ("muse", "wan3", "happywan", "seedance", "seedance-2.5", "h3")
# 商品短剧（drama10）只留 Muse ¥0 与 Seedance 2.5 480P（2026-12-17 用户定版）；
# 其它工作室/创作页/节点模型列表不受影响。旧选择自动回退 Seedance 2.5 480P。
PD_MODEL = "seedance-2.5"
PD_RESOLUTION = "480P"
PD_PRICE_PER_SECOND = product_drama.VIDEO_MODELS[PD_MODEL]["price_per_second"][PD_RESOLUTION]
PD_MODEL_MSG = (f"商品短剧只支持 Muse ¥0 与 Seedance 2.5 480P ¥{PD_PRICE_PER_SECOND:.2f}/s，"
                "已移除 Wan3/HappyWan/Seedance 2.0/H3 与 720P")


def _is_drama10(p) -> bool:
    return (p.product_drama() or {}).get("flow") == "drama10"


def _studio_model(cfg: dict) -> str:
    """顶部选择器当前值：Muse 套=muse；drama10 付费=target_model；其余按 provider。"""
    if (cfg.get("generation_suite") or "") == "muse":
        return "muse"
    pd_cfg = cfg.get("product_drama") if isinstance(cfg.get("product_drama"), dict) else {}
    if pd_cfg.get("flow") == "drama10":
        # 旧选择（wan3/happywan/seedance/h3）自动回退 Seedance 2.5
        return PD_MODEL
    return "wan3" if cfg.get("video_provider") == "wan3" else "h3"


def _apply_studio_model(p, model: str) -> dict:
    """顶部模型选择持久化：muse=全流程半自动；付费模型=api 套 +
    drama10 target_model（③段提示词规格与⑤段生产通道同源）+
    wan3/h3 同步旧工作室 video_provider。文本阶段语义：muse 建任务巡检
    生成（¥0），付费时走原配置文本主通道（settings.text_model_label()，默认方舟 DeepSeek）。"""
    model = (model or "").strip().lower()
    if model not in STUDIO_MODELS:
        raise HTTPException(400, f"未知模型: {model}（可用: {', '.join(STUDIO_MODELS)}）")
    pd_cfg = p.product_drama() or {}
    drama10 = pd_cfg.get("flow") == "drama10"
    if drama10 and model not in ("muse", PD_MODEL):
        raise HTTPException(400, PD_MODEL_MSG + f"（收到 {model}，未切换）")
    if model in ("happywan", "seedance", "seedance-2.5") and not drama10:
        raise HTTPException(400, f"{model} 仅商品短剧五步流程可选（段提示词/段生产通道）")
    if model == "muse":
        node_layer.set_project_suite(p, "muse")
        if drama10:
            # ③规格同步 Seedance 2.5 480P，旧 target/720P 一并回退
            p.set_product_drama({"target_model": PD_MODEL,
                                 "resolution": PD_RESOLUTION})
    elif model == "wan3":
        node_layer.set_project_suite(p, "api", "wan3")
        if drama10:
            p.set_product_drama({"target_model": "wan3"})
    elif model == "h3":
        node_layer.set_project_suite(p, "api", "minimax-h3")
        if drama10:
            p.set_product_drama({"target_model": "h3"})
    else:
        node_layer.set_project_suite(p, "api")
        p.set_product_drama({"target_model": model,
                             **({"resolution": PD_RESOLUTION}
                                if drama10 else {})})
    cfg = json.loads(p.config_path.read_text(encoding="utf-8"))
    return {"model": model, "suite": cfg.get("generation_suite") or "",
            "provider": node_layer.project_provider(p),
            "target_model": (p.product_drama() or {}).get("target_model") or "",
            "llm_model": settings.text_model_label()}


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


def _require_admin(request: Request) -> dict:
    user = _current_user(request)
    if not user:
        raise HTTPException(401, "未登录")
    if user["role"] != "admin":
        raise HTTPException(403, "只有管理员能管理账号")
    return user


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


@app.get("/api/projects")
def projects(request: Request):
    """项目列表（首页卡片/换项目弹窗）：轻量字段，普通用户只看自己的，
    admin 看全部。④⑤状态等重计算进项目后由单项目接口返回。"""
    user = _auth_user(request) or {}
    return [_meta(p, light=True) for p in list_projects()
            if _can_access(user, p.root.name)]


_PROJECT_ID_RE = re.compile(r"^[A-Za-z0-9][A-Za-z0-9_-]*$")


def _suggest_project_id(form: str = "") -> str:
    """默认项目 ID：<工作室前缀>_<日期>_<序号>，查 projects/ 全部目录避重（隔离下也撞不上他人项目）。"""
    f = form or ""
    prefix = "product" if any(k in f for k in _PRODUCT_KEYS) else \
        "manju" if any(k in f for k in _COMIC_KEYS) else "minsu"
    base = f"{prefix}_{date.today():%Y%m%d}"
    taken = {d.name for d in settings.projects_root.iterdir()} \
        if settings.projects_root.exists() else set()
    n = 1
    while f"{base}_{n}" in taken:
        n += 1
    return f"{base}_{n}"


@app.get("/api/projects/suggest-id")
def suggest_project_id(form: str = ""):
    """新建项目表单预填的默认 ID（可改）；只建议不占位，提交时再校验防重。"""
    return {"id": _suggest_project_id(form)}


@app.post("/api/projects", status_code=201)
def create_project(body: ProjectIn, request: Request):
    """新建项目：vendor 的 project_tool.py init + EP001 骨架 + 实景目录。"""
    pid = body.id.strip()
    if not _PROJECT_ID_RE.match(pid):
        raise HTTPException(400, "项目 ID 只能用英文/数字/下划线/短横线，且不能以符号开头")
    if (settings.projects_root / pid).exists():
        raise HTTPException(409, f"项目 ID「{pid}」已存在，换一个")
    root = settings.projects_root / pid
    try:
        p = Project.init(root, title=body.title, aspect=body.aspect, target_seconds=body.target_seconds)
        creator = _auth_user(request) or {}
        if creator.get("username"):
            p.set_owner(creator["username"])
        p.scaffold_episode("EP001", title=body.title)
        (p.input_dir() / "实景").mkdir(exist_ok=True)
        if body.form or body.note:
            p.update_basic(form=body.form or None, note=body.note or None)
        if any(k in (body.form or "") for k in _PRODUCT_KEYS):
            # 商品短剧新项目默认进重构五步流程（旧项目无此标记，保持旧链）
            p.set_product_drama({"flow": "drama10",
                                 "target_seconds": body.target_seconds or None,
                                 "target_seconds_manual": bool(body.target_seconds),
                                 "target_model": PD_MODEL,
                                 "resolution": PD_RESOLUTION})
            # 商品短剧默认画风：超写实真人剧（右上角可切换）
            styles.set_project_style(
                p, style_id=styles.DEFAULT_PRODUCT_DRAMA_STYLE_ID)
    except FileExistsError:
        raise HTTPException(409, "项目已存在")
    except Exception as e:  # noqa: BLE001 —— init 失败原因（多为目录权限/名称非法）原样透出
        raise HTTPException(500, str(e))
    return _meta(p)


@app.patch("/api/projects/{pid}")
def patch_project(pid: str, body: ProjectPatch):
    """改项目基础信息：标题 / 画幅 / 目标时长 / 备注 / 工作室类型(form)。"""
    p = _project(pid)
    if body.form is not None and body.form not in ALLOWED_FORMS:
        raise HTTPException(400, f"未知 form: {body.form}")
    p.update_basic(title=body.title, aspect=body.aspect, target_seconds=body.target_seconds,
                   note=body.note, form=body.form)
    return _meta(p)



class ProjectDeleteIn(BaseModel):
    """删除/彻底删除确认入参：必须回填项目 ID，防止误点。"""
    confirm_id: str = ""


_PROJECT_TRASH_DIR = ".trash"
_TRASH_NAME_RE = re.compile(r"^(.+)_(\d{8}-\d{6})(?:_(\d+))?$")


def _project_trash_root() -> Path:
    return settings.projects_root / _PROJECT_TRASH_DIR


def _trash_item_meta(d: Path) -> dict | None:
    """回收站条目元信息：优先读删除时写的 .deleted.json，缺失则按目录名/配置推导。"""
    if not d.is_dir() or not (d / "short-drama.json").exists():
        return None
    meta: dict = {}
    mf = d / ".deleted.json"
    if mf.exists():
        try:
            meta = json.loads(mf.read_text(encoding="utf-8"))
        except Exception:
            meta = {}
    cfg: dict = {}
    try:
        cfg = json.loads((d / "short-drama.json").read_text(encoding="utf-8"))
    except Exception:
        cfg = {}
    m = _TRASH_NAME_RE.match(d.name)
    pid = str(meta.get("id") or (m.group(1) if m else d.name))
    pd_cfg = cfg.get("product_drama") if isinstance(cfg.get("product_drama"), dict) else {}
    return {"trash_id": d.name, "id": pid,
            "form": str(cfg.get("form") or ""), "flow": str(pd_cfg.get("flow") or ""),
            "title": str(meta.get("title") or cfg.get("title") or pid),
            "owner": str(meta.get("owner") if meta.get("owner") is not None else cfg.get("owner") or ""),
            "deleted_by": str(meta.get("deleted_by") or ""),
            "deleted_at": str(meta.get("deleted_at") or "")}


def _can_access_trash(user: dict, meta: dict) -> bool:
    """回收站账号隔离：admin 全部；普通用户仅自己 owner 的项目（存量无 owner 仅 admin）。"""
    if user.get("role") == "admin":
        return True
    owner = meta.get("owner") or ""
    return bool(owner) and owner == user.get("username")


def _trash_dir(trash_id: str) -> Path:
    if not trash_id or trash_id != Path(trash_id).name or trash_id in (".", ".."):
        raise HTTPException(404, "回收站条目不存在")
    d = _project_trash_root() / trash_id
    if d.resolve().parent != _project_trash_root().resolve():
        raise HTTPException(404, "回收站条目不存在")
    return d


@app.post("/api/projects/{pid}/delete")
def delete_project(pid: str, body: ProjectDeleteIn, request: Request):
    """软删除项目：整目录移入 projects/.trash/<id>_<时间戳>，可从回收站恢复，禁止直接物理删除。
    账号隔离由中间件校验（普通只能删自己，admin 全部）；须回填项目 ID 确认。"""
    if not _PROJECT_ID_RE.match(pid):
        raise HTTPException(404, "项目不存在")
    if body.confirm_id.strip() != pid:
        raise HTTPException(400, "确认 ID 与项目 ID 不一致，未删除")
    p = _project(pid)
    if _lock_holder(_project_lock_key(pid)):
        raise HTTPException(409, "项目有阶段正在运行，先取消运行再删除")
    user = _auth_user(request) or {}
    try:
        cfg = json.loads(p.config_path.read_text(encoding="utf-8"))
    except Exception:
        cfg = {}
    trash_root = _project_trash_root()
    trash_root.mkdir(parents=True, exist_ok=True)
    stamp = datetime.now().strftime("%Y%m%d-%H%M%S")
    dest = trash_root / f"{pid}_{stamp}"
    n = 2
    while dest.exists():
        dest = trash_root / f"{pid}_{stamp}_{n}"
        n += 1
    meta = {"id": pid, "title": str(cfg.get("title") or pid),
            "owner": str(cfg.get("owner") or ""),
            "deleted_by": str(user.get("username") or ""),
            "deleted_at": datetime.now().isoformat(timespec="seconds")}
    shutil.move(str(p.root), str(dest))
    try:
        (dest / ".deleted.json").write_text(
            json.dumps(meta, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    except Exception:
        pass  # 元信息写失败仍可按目录名恢复，不回滚删除
    return {"ok": True, "id": pid, "trash_id": dest.name, "recoverable": True}


@app.get("/api/project-trash")
def list_project_trash(request: Request):
    """项目回收站：普通用户只看自己删的，admin 看全部。"""
    user = _auth_user(request) or {}
    root = _project_trash_root()
    items = []
    if root.exists():
        for d in root.iterdir():
            meta = _trash_item_meta(d)
            if meta and _can_access_trash(user, meta):
                items.append(meta)
    items.sort(key=lambda x: (x["deleted_at"], x["trash_id"]), reverse=True)
    return {"items": items}


@app.post("/api/project-trash/{trash_id}/restore")
def restore_project(trash_id: str, request: Request):
    """从回收站恢复项目到 projects/<原ID>；同 ID 已存在则 409 不覆盖。"""
    user = _auth_user(request) or {}
    d = _trash_dir(trash_id)
    meta = _trash_item_meta(d)
    if not meta or not _can_access_trash(user, meta):
        raise HTTPException(404, "回收站条目不存在")
    pid = meta["id"]
    if not _PROJECT_ID_RE.match(pid):
        raise HTTPException(400, f"原项目 ID 不合法，无法恢复：{pid}")
    dest = settings.projects_root / pid
    if dest.exists():
        raise HTTPException(409, f"同 ID 项目「{pid}」已存在，先处理现有项目再恢复")
    shutil.move(str(d), str(dest))
    mf = dest / ".deleted.json"
    if mf.exists():
        mf.unlink()
    return {"ok": True, "id": pid, "restored": trash_id}


@app.post("/api/project-trash/{trash_id}/purge")
def purge_project(trash_id: str, body: ProjectDeleteIn, request: Request):
    """彻底删除回收站条目（不可恢复）；须再次回填项目 ID 确认。"""
    user = _auth_user(request) or {}
    d = _trash_dir(trash_id)
    meta = _trash_item_meta(d)
    if not meta or not _can_access_trash(user, meta):
        raise HTTPException(404, "回收站条目不存在")
    if body.confirm_id.strip() != meta["id"]:
        raise HTTPException(400, "确认 ID 与项目 ID 不一致，未彻底删除")
    shutil.rmtree(d)
    return {"ok": True, "id": meta["id"], "purged": trash_id}


@app.get("/api/projects/{pid}")
def project_detail(pid: str):
    """单个项目概要（项目页头 / 步骤条状态 / form）。"""
    meta = _meta(_project(pid))
    meta["form"] = _project(pid).form()
    return meta


@app.put("/api/projects/{pid}/form")
def set_project_form(pid: str, form: str):
    """设置项目 form（二维动态漫 / 国漫二次元 / 实拍 / 水墨笔触 / Q版表达 等）。
    漫剧 form 会自动触发 checker.py 的一致性强校验。"""
    p = _project(pid)
    if form not in ALLOWED_FORMS:
        raise HTTPException(400, f"未知 form: {form}（合法值: {', '.join(ALLOWED_FORMS)}）")
    p.set_form(form)
    is_comic = any(cf in form for cf in _COMIC_KEYS)
    is_product = any(pf in form for pf in _PRODUCT_KEYS)
    return {"pid": pid, "form": form, "is_comic": is_comic, "is_product": is_product}


@app.get("/api/projects/{pid}/docs/{name:path}")
def read_doc(pid: str, name: str, ep: str = "EP001"):
    """读一份文档的全文 + 元信息；不存在时返回空串（前端按「未生成」处理）。"""
    p = _project(pid)
    f = _doc_path(p, name, ep)
    exists = f.exists()
    return {
        "name": name,
        "path": f.relative_to(p.root).as_posix(),
        "exists": exists,
        "size": f.stat().st_size if exists else 0,
        "mtime": int(f.stat().st_mtime) if exists else 0,
        "content": f.read_text(encoding="utf-8") if exists else "",
    }


@app.put("/api/projects/{pid}/docs/{name:path}")
def write_doc(pid: str, name: str, body: DocIn, ep: str = "EP001", expected_mtime: int | None = None):
    """md 写回：**白名单字段级**（分镜每镜的起点/动作/终点/运镜/时长/台词 等）+ mtime 比对防冲突。

    非白名单字段（如整段标题、引擎写的章节头、REF-SCENE 编号）**不允许**前端改——
    引擎重跑会覆盖这些，前端改了也白改，反而导致冲突。前端用整篇覆盖改的话：
    1) 不传 expected_mtime → 直接整篇覆盖（兼容旧逻辑，但冲突时可能互相覆盖）
    2) 传了 expected_mtime 但不匹配 → 409 冲突
    """
    p = _project(pid)
    f = _doc_path(p, name, ep)
    f.parent.mkdir(parents=True, exist_ok=True)

    # mtime 比对（前端读的时候拿 mtime，写的时候带回来）
    if f.exists() and expected_mtime is not None:
        actual_mtime = int(f.stat().st_mtime)
        if actual_mtime != expected_mtime:
            raise HTTPException(409, f"文档被其他人修改（客户端看到 {expected_mtime}，磁盘 {actual_mtime}），请刷新后重试")

    # 白名单字段级写回（分镜.md / 剧本.md / 视觉设定.md 允许的字段）
    WHITELIST = {
        "分镜.md": {"起点", "动作", "终点", "运镜", "时长", "台词", "备注", "标题"},
        "剧本.md": {"台词", "旁白", "钩子", "兑现", "高点", "CTA"},
        "视觉设定.md": {"地点锚点", "角色锚点", "描述", "备注"},
        "输入/卖点": {"卖点", "钩子", "CTA"},
        "输入/场景登记": {"地点", "描述", "锚点", "备注"},
    }
    allowed_keys = WHITELIST.get(name)
    if allowed_keys and f.exists():
        # 解析前端传来的整篇内容里被改过的「- 键：值」行（和磁盘对比）
        disk_text = f.read_text(encoding="utf-8")
        disk_lines = disk_text.splitlines(keepends=True)
        new_lines = body.content.splitlines(keepends=True)
        if len(disk_lines) == len(new_lines):
            # 按行对比，只替换字段名在白名单里的「- 键：」行
            import re as _re
            key_line = _re.compile(r"^\s*-\s*\**\s*([^:：*]+?)\s*\**\s*[：:]\s*(.*)$")
            changed = 0
            for i in range(len(disk_lines)):
                dm = key_line.match(disk_lines[i].rstrip("\n"))
                nm = key_line.match(new_lines[i].rstrip("\n"))
                if dm and nm and dm.group(1).strip() == nm.group(1).strip() \
                        and dm.group(1).strip() in allowed_keys \
                        and dm.group(2) != nm.group(2):
                    disk_lines[i] = new_lines[i]
                    changed += 1
            if changed:
                body = type(body)(content="".join(disk_lines))
    if name == "视频提示词.md" and f.exists():
        # ③保存闸门：整篇覆盖前解析段数，0段/骤降直接拒绝（防编辑器
        # 内容残缺把完整③覆盖成碎片、⑤已生成段随之消失）；正常保存
        # 也先备份旧版到历史/，任何覆盖都可恢复。
        _old_n = len(product_drama.parse_segment_prompts(
            f.read_text(encoding="utf-8", errors="replace"))["segments"])
        _new_n = len(product_drama.parse_segment_prompts(
            body.content)["segments"])
        if _old_n and (_new_n == 0 or _new_n * 2 < _old_n):
            raise HTTPException(
                400, f"保存已拦截：③现行 {_old_n} 段，新内容只解析出 "
                     f"{_new_n} 段，疑似内容残缺，覆盖会让⑤已生成段对不上。"
                     "请刷新页面确认③全文后再保存；确要换整篇请走③上传导入。")
        product_drama._backup_doc_version(p, f)
    f.write_text(body.content, encoding="utf-8")
    return {"ok": True, "name": name, "size": f.stat().st_size,
            "mtime": int(f.stat().st_mtime), "note": "字段级写回（白名单）"}


@app.get("/api/projects/{pid}/assets")
def list_assets(pid: str, category: str = "实景"):
    """资产清单（按 category 分目录：实景 / 商品图 / 其他）。"""
    p = _project(pid)
    d = p.input_dir() / category
    if not d.exists():
        return []
    return [{"name": f.name, "size": f.stat().st_size,
             "url": f"/api/projects/{pid}/assets/{f.name}?category={category}",
             "category": category}
            for f in sorted(d.iterdir()) if f.is_file()]


@app.get("/api/projects/{pid}/scenes")
def list_scenes(pid: str):
    """场景登记全景：已登记条目（带真实照片 URL）+ 已上传未登记照片。

    前端场景登记页以此为准渲染——没有照片就是空，不拿占位插图冒充实拍。
    """
    p = _project(pid)
    registered = []
    for e in parse_scene_registry(p):
        name = Path(e["file"]).name if e["file"] else ""
        registered.append({**e, "photo_name": name,
                           "url": (f"/api/projects/{pid}/assets/{name}?category=%E5%AE%9E%E6%99%AF"
                                   if e["photo_exists"] else "")})
    unregistered = [{"name": n, "url": f"/api/projects/{pid}/assets/{n}?category=%E5%AE%9E%E6%99%AF"}
                    for n in unregistered_photos(p)]
    return {"registered": registered, "unregistered": unregistered}


@app.get("/api/projects/{pid}/assets/{name}")
def get_asset(pid: str, name: str, category: str = "实景", download: int = 0, dl_name: str = ""):
    """按文件名取一张资产（category 路由到对应目录）；download=1 时附件下载。"""
    p = _project(pid)
    base = (p.input_dir() / category).resolve()
    f = (base / name).resolve()
    if base not in f.parents or not f.is_file():
        raise HTTPException(404, "素材不存在")
    if download:
        return FileResponse(f, filename=_download_name(dl_name, f))
    return FileResponse(f)


@app.post("/api/projects/{pid}/assets", status_code=201)
async def upload_assets(pid: str, files: list[UploadFile] = File(...), category: str = "实景"):
    """批量上传资产（category 路由到对应目录）。格式白名单 + 单张大小上限；同名覆盖。"""
    p = _project(pid)
    d = p.input_dir() / category
    d.mkdir(parents=True, exist_ok=True)
    saved = []
    for f in files:
        name = Path(f.filename or "upload.jpg").name        # 去掉任何路径成分，只留文件名
        if Path(name).suffix.lower() not in ALLOWED_IMAGE_EXT:
            raise HTTPException(400, f"不支持的格式: {name}")
        data = await f.read()
        if len(data) > MAX_UPLOAD_BYTES:
            raise HTTPException(413, f"文件过大（单张上限 30MB）: {name}")
        target = d / name
        target.write_bytes(data)
        saved.append({"name": name, "size": target.stat().st_size})
    return saved


def _run_job(jid: str, pid: str, ep: str, stage: str, user_instruction: str = ""):
    """后台线程体：真正跑阶段引擎。项目级互斥锁保证同一项目同时只有一个阶段在写文档。"""
    job = JOBS[jid]
    # 初始化 events（deque 自动裁剪，防止长阶段爆内存）
    from collections import deque
    job["events"] = deque(maxlen=200)
    job.setdefault("stage_label", node_layer.STAGE_LABELS.get(stage, stage))
    job.setdefault("model", settings.text_model_label())
    job["events"].append({"t": time.time(), "action": "queued",
                          "chunk": f"{job['stage_label']}（{stage}）排队中 · 模型 {job['model']}（原配置文本 API）"})

    # on_turn 绑定：每 turn 调一次，供 SSE 端点推给前端
    def _emit(turn: int, action: str, chunk: str, usage: dict) -> None:
        job["events"].append({"t": time.time(), "turn": turn, "action": action, "chunk": chunk[:300], "usage": usage})
    p = Project(settings.projects_root / pid)
    lock_key = _project_lock_key(pid)
    holder = _acquire_lock(lock_key, jid, stage, pid)
    if holder:
        job.update(status="error", error=_lock_busy_error(holder), finished=time.time())
        _JOB_CANCEL.pop(jid, None)
        return
    cancel_event = _JOB_CANCEL.setdefault(jid, threading.Event())
    # 运行前把目标文档备份到 历史/（可恢复），但取消绝不回滚覆盖已落盘新内容：
    # 2026-12-16 实测续写已生成到 54 段，用户点取消后旧逻辑恢复运行前
    # 51 段快照，刚生成的 52–54 段被丢弃。取消只停后续生成。
    _st = STAGES[stage]
    _target = ((p.root / _st.target) if getattr(_st, "target_scope", "ep") == "root"
               else (p.ep_dir(ep) / _st.target))
    if _target.is_file():
        try:
            _hist = _target.parent / "历史"
            _hist.mkdir(parents=True, exist_ok=True)
            _n = 1
            while (_hist / f"{_target.stem}_v{_n}{_target.suffix}").exists():
                _n += 1
            (_hist / f"{_target.stem}_v{_n}{_target.suffix}").write_bytes(
                _target.read_bytes())
        except OSError:
            pass
    try:
        brief_file = p.resolve("输入/卖点.md")
        brief = brief_file.read_text(encoding="utf-8") if brief_file.exists() else ""
        from .llm import LLMClient as _LLM
        _prefer = (p.product_drama() or {}).get("text_provider") or None
        r = run_stage(p, ep, stage, brief, marketing=True,
                      client=_LLM.from_settings(settings, prefer=_prefer),
                      duration_range=(settings.video_duration_min, settings.video_duration_max)
                      if stage == "storyboard" else None,
                      on_turn=_emit, user_instruction=user_instruction,
                      cancel_event=cancel_event)
        if cancel_event.is_set() or getattr(r, "cancelled", False):
            # 真取消：只停后续生成，已落盘内容原样保留不回滚
            # （运行前版在 历史/ 备份里，需要时可手动恢复）
            if job.get("status") == "running":
                job.update(status="cancelled", ok=False, cancelling=False,
                           turns=r.turns, tokens=r.usage,
                           error="已被手动取消：已停止后续生成，已落盘内容保留（未回滚）",
                           log=r.log[-12:], finished=time.time())
        elif job.get("status") == "running":
            # 只回传最近 12 条日志给前端展示；完整日志在 CLI 模式才落 .engine-<stage>.log
            job.update(status="done", ok=r.ok, turns=r.turns, tokens=r.usage,
                       check_output=r.check_output, log=r.log[-12:],
                       incomplete_reason=getattr(r, "incomplete_reason", ""),
                       finished=time.time())
    except Exception as e:  # noqa: BLE001 —— 线程内异常必须落到 job，否则前端轮询永远 running
        if cancel_event.is_set() and job.get("status") == "running":
            job.update(status="cancelled", ok=False, cancelling=False,
                       error="已被手动取消：已停止后续生成，已落盘内容保留（未回滚）",
                       finished=time.time())
        elif job.get("status") == "running":
            job.update(status="error", error=f"{type(e).__name__}: {e}", finished=time.time())
    finally:
        _JOB_CANCEL.pop(jid, None)
        _release_lock(lock_key, jid)


@app.get("/api/jobs/{jid}/stream")
def job_stream(jid: str, request: Request):
    """SSE 流：每 1s 拉一次 JOBS[jid]["events"]，有新事件就推一条。
    前端 EventSource 自动重连；后端在 job 结束或客户端断开时退出。
    """
    job = JOBS.get(jid)
    if not job:
        raise HTTPException(404, "job 不存在")

    def gen():
        seen = 0
        try:
            while True:
                # 客户端断开检测
                if request.is_disconnected():
                    break
                events = list(job.get("events", []))
                if len(events) > seen:
                    for ev in events[seen:]:
                        yield f"data: {json.dumps(ev, ensure_ascii=False)}\n\n"
                    seen = len(events)
                # job 已结束且 events 全部推完 → 退出
                # 历史任务（重启后从库回填）没有 events：0 == seen，首轮即退出，不会挂住连接
                if job.get("status") in _TERMINAL and len(events) == seen:
                    break
                time.sleep(0.8)
        except Exception:
            pass
    return StreamingResponse(gen(), media_type="text/event-stream",
                              headers={"Cache-Control": "no-cache",
                                       "X-Accel-Buffering": "no"})


@app.get("/api/costs")
def cost_dashboard(request: Request, pid: str | None = None,
                   days: int | None = None):
    """本项目成本（2026-12-17 定版）：按项目累计，不滚动窗口。

    pid 给定 = 该项目累计（带项目名）；不给 = 全部可见真实项目合计
    （admin 全部、普通账号仅自己项目；mock/假 pid 永不计入）。
    明细 categories：文本/设定图/视频/音频/Muse 的数量×单价/总价；
    pending 单列不计总价，失败已扣计入并单列，退款冲减。
    days 仅兼容旧调用（传了才按天过滤），前端已不再传。
    """
    from . import costs as cost_ledger
    user = _auth_user(request) or {}
    real = {p.root.name: p for p in list_projects()}
    visible = _visible_pids(user)
    if pid:
        if pid not in real or (visible is not None and pid not in visible):
            raise HTTPException(404, "项目不存在")
        pids = {pid}
        title = pid
        try:
            cfg = json.loads(real[pid].config_path.read_text(encoding="utf-8"))
            title = cfg.get("title") or pid
        except Exception:  # noqa: BLE001 标题读不到用 pid，不编造
            pass
        scope = {"type": "project", "pid": pid, "title": title,
                 "label": f"本项目成本（{title}）"}
    else:
        pids = set(real) if visible is None else (set(real) & visible)
        scope = {"type": "all", "pid": None, "title": None,
                 "label": "全部项目成本合计"}
    agg = cost_ledger.project_costs(pids, days=days)
    notes = ["按项目累计（不滚动）；pending 不计入总价；"
             "文本按实际 token 估算（方舟 DeepSeek 高峰/空闲价，缓存命中按命中价、与未命中分开计）"]
    if agg["categories"]["text"]["count"] == 0:
        notes.append("历史文本未入账（文本入账上线前的①②③费用无记录，不编造）")
    if agg["categories"]["text"]["unknown_price_calls"]:
        notes.append("部分文本通道单价未登记：只记次数/token，未计入总价")
    if agg["failed_uncounted"]["count"]:
        notes.append(f"{agg['failed_uncounted']['count']} 条历史失败无已扣标记，"
                     "未计入总价（可能已扣未记录，以平台流水为准）")
    return {**agg, "scope": scope, "range_days": days, "notes": notes,
            "by_suite": {}}


def _stage_prereq_error(p: Project, ep: str, stage: str) -> str | None:
    """生成时校验前置（步骤本身不设门禁，任意一步可打开）：
    缺上游内容返回可读错误并指明去哪一步补，不建任务、不计费。
    一键自动化/auto-next 直调 create_stage_task/_run_job，不走这里，不受影响。"""
    ep_dir = p.ep_dir(ep)

    def doc(rel: str) -> bool:
        f = ep_dir / rel
        return f.is_file() and len(f.read_text(encoding="utf-8", errors="replace").strip()) > 10

    def root_doc(rel: str) -> bool:
        f = p.resolve(rel)
        return f.is_file() and len(f.read_text(encoding="utf-8", errors="replace").strip()) > 10

    def input_doc(rel: str) -> bool:
        f = p.resolve(rel)
        return f.is_file() and bool(f.read_text(encoding="utf-8", errors="replace").strip())

    if stage == "script-source":
        cfg = p.product_drama() or {}
        ref = p.input_dir() / "参考视频" / "解析.json"
        if not str(cfg.get("inspiration") or "").strip() and not ref.is_file():
            return ("还缺剧本来源输入：先在①剧本来源上传参考视频，或填写灵感/想法，"
                    "再生成原剧本")
    elif stage == "product-implant":
        if not doc("原剧本.md"):
            return ("还缺①原剧本：先去①剧本来源生成原剧本"
                    "（上传参考视频或填灵感），再生成商品植入")
        prod = (p.product_drama() or {}).get("product") or {}
        if not str(prod.get("name") or "").strip():
            return "还缺产品信息：先在②商品植入填产品名（保存后），再生成植入版剧本"
    elif stage == "segment-prompts":
        if not doc("剧本.md"):
            return ("还缺②植入版剧本：先去②商品植入生成植入版剧本，"
                    "再生成段提示词")
    elif stage == "product-analyze":
        if not input_doc("输入/卖点.md"):
            return "还缺卖点：先去①上传商品图并填写卖点，再生成商品剧情分析"
    elif stage == "novel-analyze":
        if not input_doc("输入/原著.md"):
            return "还缺原著内容：先去①粘贴或导入原著/一句话点子，再生成原著分析"
    elif stage == "develop":
        if not (input_doc("输入/原著.md") or input_doc("输入/卖点.md")
                or root_doc("项目开发/source-analysis/triage.md")
                or root_doc("项目开发/product-brief.md")):
            return ("还缺上游输入：先去①填写原著/卖点"
                    "（或先生成原著分析/商品分析），再生成分集")
    elif stage == "write":
        # 已有剧本时重写/一句话修改不拦（输入就是现有剧本）
        if not (doc("剧本.md")
                or root_doc("项目开发/creative-brief.md")
                or root_doc("项目开发/source-analysis/triage.md")
                or root_doc("项目开发/product-brief.md")
                or input_doc("输入/原著.md") or input_doc("输入/卖点.md")
                or input_doc("输入/场景登记.md")):
            return ("还缺上游输入：先去①填写卖点/原著"
                    "（漫剧/商品先完成②分集更好），再生成剧本")
    elif stage == "assets":
        if not doc("剧本.md"):
            return "还缺③剧本：先去③生成剧本，再生成视觉设定"
    elif stage == "storyboard":
        if not doc("剧本.md"):
            return "还缺③剧本：先去③生成剧本，再生成分镜"
        if not doc("视觉设定.md"):
            return "还缺④视觉设定：先去④生成视觉设定，再生成分镜"
    elif stage == "image-prompts":
        if not doc("视觉设定.md"):
            return "还缺④视觉设定：先去④生成视觉设定，再生成图片提示词"
        if not doc("分镜.md"):
            return "还缺⑤分镜：先去⑤生成分镜，再生成图片提示词"
    elif stage == "video-prompts":
        if not doc("分镜.md"):
            return "还缺⑤分镜：先去⑤生成分镜，再生成视频提示词"
    return None


@app.post("/api/projects/{pid}/run/{stage}", status_code=202)
def run_stage_api(pid: str, stage: str, request: Request, ep: str = "EP001",
                  auto_next: bool = True, instruction: str = ""):
    """提交一个阶段任务。Muse 套：只建文本任务清单进队列（¥0，不调 LLM），
    旁聊生成回写后页面确认，确认后 auto_next 自动建下一阶段任务。
    原配置套：后台线程跑文本 API，返回 jid 供前端轮询 /api/jobs/{jid}。"""
    if stage not in STAGES:
        raise HTTPException(400, f"未知阶段: {stage}（可用: {', '.join(STAGES.keys())}）")
    p = _project(pid)
    suite = node_layer.effective_suite(p, ep)
    if suite != "muse":
        _require_paid(request)  # 原配置套文本阶段调付费文本 API，被禁账号先拦
    prereq = _stage_prereq_error(p, ep, stage)
    if prereq:
        raise HTTPException(400, prereq)
    if suite == "muse":
        brief_file = p.resolve("输入/卖点.md")
        brief = brief_file.read_text(encoding="utf-8") if brief_file.exists() else ""
        out = _node_call(lambda: node_layer.create_stage_task(
            p, ep=ep, stage=stage, brief=brief, auto_next=auto_next,
            user_instruction=instruction))
        task = out["task"]
        return {"id": task["task_id"], "kind": "stage", "stage": stage,
                "stage_label": task.get("stage_label", stage), "episode": ep,
                "status": "muse_task", "suite": "muse", "ok": True, "pid": pid,
                "created": out["created"], "muse_task": task,
                "message": "已建 Muse 文本任务，等旁聊生成回写（不调文本 API，¥0）"}
    _prune_jobs()
    jid = uuid.uuid4().hex[:12]
    _JOB_CANCEL[jid] = threading.Event()
    JOBS[jid] = {"id": jid, "stage": stage, "episode": ep, "status": "running",
                 "stage_label": node_layer.STAGE_LABELS.get(stage, stage),
                 "model": settings.text_model_label(), "suite": "api",
                 "started": time.time(), "pid": pid}
    threading.Thread(target=_run_job, args=(jid, pid, ep, stage, instruction), daemon=True).start()
    return JOBS[jid]


@app.get("/api/jobs/{jid}")
def job_status(jid: str):
    """阶段任务轮询：运行中附 elapsed 秒数；结束后附 ok/turns/tokens/check_output。"""
    job = JOBS.get(jid)
    if not job:
        raise HTTPException(404, "任务不存在")
    if job.get("status") == "running" and job.get("cancelling") and job.get("pid"):
        _lock_holder(_project_lock_key(job["pid"]))   # 取消超时则强制收敛+释放锁
        job = JOBS.get(jid) or job
    out = dict(job)
    if job["status"] == "running":
        out["elapsed"] = round(time.time() - job["started"], 1)
    # 实时反馈：阶段中文名/模型/事件尾部/日志尾部，页面据此显示「在干什么、卡在哪」
    out.setdefault("stage_label", node_layer.STAGE_LABELS.get(job.get("stage", ""), job.get("stage", "")))
    events = list(job.get("events") or [])
    out["events_tail"] = events[-8:]
    out["log_tail"] = (job.get("log") or [])[-8:]
    out["timeout_hint"] = bool(job["status"] == "running" and out.get("elapsed", 0) > 300)
    return out


@app.get("/api/projects/{pid}/run-lock")
def run_lock_status(pid: str):
    """项目运行锁状态：页面据此显示「某阶段运行中 + 取消」而非空状态。残留锁自动释放。"""
    _project(pid)
    holder = _lock_holder(_project_lock_key(pid))
    if not holder:
        return {"locked": False}
    job = JOBS.get(holder["jid"]) or {}
    cancelling = bool(job.get("cancelling"))
    cancel_elapsed = (round(time.time() - job["cancel_requested_at"], 1)
                      if cancelling and job.get("cancel_requested_at") else 0)
    return {"locked": True, "stage": holder["stage"], "jid": holder["jid"],
            "stage_label": node_layer.STAGE_LABELS.get(holder["stage"], holder["stage"]),
            "model": job.get("model") or settings.text_model_label(),
            "cancelling": cancelling, "cancel_elapsed": cancel_elapsed,
            "cancel_force_in": max(0, round(CANCEL_FORCE_SEC - cancel_elapsed, 1))
            if cancelling else None,
            "events_tail": list(job.get("events") or [])[-8:],
            "started": holder["started"], "elapsed": round(time.time() - holder["started"], 1)}


@app.post("/api/projects/{pid}/run-lock/cancel")
def run_lock_cancel(pid: str):
    """取消正在运行的阶段（项目属主/管理员经中间件校验）。

    真取消语义：置取消事件并落库 cancelling+时间，引擎在当前模型调用
    结束后停下、不再写文件；已落盘内容保留不回滚（运行前版在 历史/）。
    当前调用无法强杀，但超过 CANCEL_FORCE_SEC 未返回就强制标已取消释放锁
    （旧线程写文件仍被取消事件拦截），刷新后状态一致不复活运行中。"""
    _project(pid)
    key = _project_lock_key(pid)
    holder = _lock_holder(key)
    if not holder:
        return {"locked": False, "cancelled": False}
    job = JOBS.get(holder["jid"])
    ev = _JOB_CANCEL.get(holder["jid"])
    if ev is None:
        # 无取消事件的旧任务（不应出现）：退回标记错误+释放锁
        if job is not None and job.get("status") == "running":
            job.update(status="cancelled", ok=False, error="已被手动取消",
                       finished=time.time())
        _release_lock(key, holder["jid"])
        return {"locked": False, "cancelled": True, "stage": holder["stage"],
                "status": "cancelled"}
    ev.set()
    if job is not None and job.get("status") == "running":
        job.update(cancelling=True,
                   cancel_requested_at=job.get("cancel_requested_at") or time.time())
        evts = job.get("events")
        if evts is not None:
            evts.append({"t": time.time(), "turn": 0, "action": "cancel",
                         "chunk": "取消中：停止后续生成，已落盘内容保留",
                         "usage": {}})
    return {"locked": True, "cancelled": True, "stage": holder["stage"],
            "status": "cancelling",
            "message": f"取消中：已停止后续生成，已落盘内容保留不回滚；"
                       f"当前模型调用最长再等 {CANCEL_FORCE_SEC} 秒自动释放"}


@app.post("/api/projects/{pid}/check")
def check_project(pid: str, ep: str = "EP001"):
    """真实软门禁：vendor 的 creator_markdown_check.py（--partial）+ 平台时长规则（4–15 整数秒）。"""
    p = _project(pid)
    ep_dir = p.ep_dir(ep)
    if not ep_dir.exists():
        raise HTTPException(404, "该集目录不存在，请先跑过剧本/分镜阶段")
    r = run_check(ep_dir, p.root, partial=True,
                  duration_range=(settings.video_duration_min, settings.video_duration_max))
    return {"ok": r.ok, "output": r.output, "errors": r.errors}


@app.get("/api/projects/{pid}/produce/preview")
def produce_preview(pid: str, ep: str = "EP001", request: Request = None):
    """花钱闸门 · 预览：逐镜清单 + 汇总（镜数/秒数/模型/单价/总额/缺图）。只读，不发起任何计费调用。"""
    p = _project(pid)
    try:
        plans = parse_shots(p.ep_dir(ep))
    except MediaError as e:
        raise HTTPException(400, str(e))
    suite = node_layer.effective_suite(p, ep)
    provider = node_layer.project_provider(p) or active_provider()
    model = "Muse（半自动）" if suite == "muse" else active_model(provider)
    res = settings.produce_resolution.strip().upper()
    if provider == "wan3" and res == "768P":
        res = "720P"
    price = 0.0 if suite == "muse" else price_for(model, res)
    # 分镜/视频提示词任一比已出片新 → 该镜旧版过期，主按钮应按新提示词重生
    prompt_mtime = 0.0
    for _doc in ("视频提示词.md", "分镜.md"):
        _f = p.ep_dir(ep) / _doc
        if _f.is_file():
            prompt_mtime = max(prompt_mtime, _f.stat().st_mtime)
    def _item(pl):
        ref = node_layer.shot_reference_status(p, pl)
        # 状态以段版本登记为准（选定新版/待确认/生成中），不只看旧产物文件名
        st = node_layer.produce_shot_status(p, ep, pl.shot, prompt_mtime)
        return {
        **st,
        "shot": pl.shot, "title": pl.title, "seconds": pl.duration,
        "ref_file": pl.ref_path, "ref_pending": ref["ref_pending"],
        "missing_refs": ref["missing"], "anchor_refs": ref["satisfied"],
        "ref_exists": bool(pl.ref_path) and (p.root / pl.ref_path).is_file(),
        "ready": (not ref["ref_pending"]) and (not pl.ref_path or (p.root / pl.ref_path).is_file()) and pl.duration > 0,
        # 每镜预估价：前端「批量生产 N 镜 ≈ ¥X」与逐镜清单都按这个算（不再各自硬编码单价）
        "estimated_cost": round(price * pl.duration, 2),
        }
    items = [_item(pl) for pl in plans]
    total_seconds = sum(i["seconds"] for i in items)
    return {
        "suite": suite,
        "aspect": node_layer.project_aspect(p),
        "model": model or None,
        "provider": "muse" if suite == "muse" else provider,
        "resolution": res,
        "price_per_second": price,
        "price_note": (
            "Muse 半自动：不产生 API 费用，生产只建任务清单，到旁聊让 Muse 生成回写（文本阶段仍走原配置）"
            if suite == "muse" else
            "百炼官方价：wan3.0-video 480P 0.3 / 720P 0.6 / 1080P 1.2 元/秒"
            if provider == "wan3" else
            "MiniMax 官方价：768P 0.50 元/秒 · Lite 480P 0.16；未登记模型按 0 显示"
        ),
        "shot_count": len(items),
        # 已出片只数当前分镜镜头（≤总镜数），不把历史版本/历史段算进去
        "produced_count": sum(1 for i in items if i["has_output"]),
        "to_build_count": sum(1 for i in items if i["needs_build"]),
        "total_seconds": total_seconds,
        "estimated_cost": round(price * total_seconds, 2),
        "shots": items,
        # 黄字只统计仍是旧版且没在重生队列里的镜，全部更新后消失
        "prompt_newer_count": sum(1 for i in items
                                  if i["prompt_newer"] and not i["in_progress"]),
        "in_progress_count": sum(1 for i in items if i["in_progress"]),
        "stale_stages": [v for v in node_layer.stage_stale_map(p, ep).values() if v["stale"]],
        "ready": bool(items) and all(i["ready"] for i in items),
        "video_configured": True if suite == "muse" else provider_ready(provider),
        "paid_allowed": _paid_allowed(_auth_user(request)) if request is not None else True,
    }


@app.post("/api/projects/{pid}/produce/run", status_code=202)
def produce_run(pid: str, body: ProduceIn, request: Request, ep: str = "EP001"):
    """花钱闸门 · 确认生产单镜：api 套 confirm=false 直接 400；muse 套只建任务清单不计费。"""
    p = _project(pid)
    if node_layer.effective_suite(p, ep) == "muse":
        # 单镜生产=该镜（重新）生成：已出片也建新版本任务，不覆盖旧片
        out = _node_call(lambda: node_layer.export_episode_muse(
            p, ep, regenerate=True, shots=[body.shot],
            user_instruction=body.instruction))
        return {"id": "muse-" + uuid.uuid4().hex[:8], "kind": "produce", "stage": "produce",
                "episode": ep, "status": "done", "ok": True, "suite": "muse",
                "pid": pid, "shot": body.shot, "muse_tasks": out["created"],
                "skipped": out.get("skipped", []), "total": len(out["created"]),
                "media_job": {"cost": 0}}
    _require_paid(request)
    if not body.confirm:
        raise HTTPException(400, "花钱闸门：必须显式 confirm=true 才会发起计费调用")
    provider = node_layer.project_provider(p) or active_provider()
    if not provider_ready(provider):
        need = ("DASHSCOPE_API_KEY" if provider == "wan3"
                else "MINIMAX_API_KEY / MINIMAX_VIDEO_MODEL")
        raise HTTPException(400, f"{need} 未配置（当前 provider={provider}）")
    _prune_jobs()
    jid = uuid.uuid4().hex[:12]
    JOBS[jid] = {"id": jid, "kind": "produce", "stage": "produce", "episode": ep,
                 "status": "running", "started": time.time(), "pid": pid, "shot": body.shot}
    threading.Thread(target=_produce_job,
                     args=(jid, pid, ep, body.shot, None, body.instruction),
                     daemon=True).start()
    return JOBS[jid]


class BatchProduceIn(BaseModel):
    instruction: str = ""   # 整集/全部重生统一修改意见（可选，应用于每镜）


@app.post("/api/projects/{pid}/produce/run-batch", status_code=202)
def produce_run_batch(pid: str, request: Request, ep: str = "EP001",
                      confirm: bool = False, only_missing: bool = True,
                      body: BatchProduceIn | None = Body(default=None)):
    """花钱闸门 · 批量生产：一次 confirm 后顺序跑整集未出片的镜头。
    only_missing=true（默认）只生产 status!=succeeded 的镜头；false 强制重抽全部。
    返回 batch job + 将要生产的 shots 清单 + 预估总额（只读预览里已算过，这里复算一次避免前后不一致）。"""
    p = _project(pid)
    if node_layer.effective_suite(p, ep) == "muse":
        # only_missing=false = 重新生成全部（含已出片，新版本不覆盖旧片）
        out = _node_call(lambda: node_layer.export_episode_muse(
            p, ep, regenerate=not only_missing,
            user_instruction=(body.instruction if body else "")))
        return {"id": "muse-batch-" + uuid.uuid4().hex[:8], "kind": "batch_produce",
                "stage": "produce", "episode": ep, "status": "done", "ok": True,
                "suite": "muse", "shots": [], "total": len(out["created"]),
                "done": len(out["created"]), "total_cost": 0,
                "skipped": out.get("skipped", []),
                "muse_tasks": out["created"], "batches": out["batches"]}
    _require_paid(request)
    if not confirm:
        raise HTTPException(400, "花钱闸门：必须显式 confirm=true 才会发起计费调用")
    provider = node_layer.project_provider(p) or active_provider()
    if not provider_ready(provider):
        need = ("DASHSCOPE_API_KEY" if provider == "wan3"
                else "MINIMAX_API_KEY / MINIMAX_VIDEO_MODEL")
        raise HTTPException(400, f"{need} 未配置（当前 provider={provider}）")
    _prune_jobs()

    try:
        plans = parse_shots(p.ep_dir(ep))
    except MediaError as e:
        raise HTTPException(400, str(e))
    model = active_model(provider)
    res = settings.produce_resolution.strip().upper()
    if provider == "wan3" and res == "768P":
        res = "720P"
    price = price_for(model, res)

    # 已成功的镜头 → 跳过（only_missing=true 时）
    from .media import list_jobs as _lj
    existing_jobs = {}
    for j in _lj(p.root.name):
        if j["ep"] == ep and j["status"] in ("succeeded", "collected"):
            existing_jobs[j["shot"]] = j

    doc_mtime = 0.0
    for _doc in ("视频提示词.md", "分镜.md"):
        _f = p.ep_dir(ep) / _doc
        if _f.is_file():
            doc_mtime = max(doc_mtime, _f.stat().st_mtime)
    to_run = []
    total_cost = 0.0
    for plan in plans:
        if node_layer.shot_reference_status(p, plan)["ref_pending"]:
            continue   # 待补锚点未登记齐的跳过；已登记自动放行
        if only_missing and plan.shot in existing_jobs:
            # 已出片但分镜/提示词已更新 → 旧版过期，仍按新提示词重生
            _sel = node_layer.selected_clip_path(p, ep, plan.shot)
            _out = _sel if _sel and _sel.is_file() else \
                p.ep_dir(ep) / "制作成果" / "视频" / f"{plan.shot}.mp4"
            if not (_out.is_file() and doc_mtime > _out.stat().st_mtime + 1):
                continue
        cost = round(price * plan.duration, 2)
        to_run.append({"shot": plan.shot, "duration": plan.duration, "cost": cost})
        total_cost += cost

    if not to_run:
        raise HTTPException(400, "没有待生产的镜头")

    batch_jid = "B-" + uuid.uuid4().hex[:10]
    JOBS[batch_jid] = {
        "id": batch_jid, "kind": "batch_produce", "stage": "produce", "episode": ep,
        "status": "running", "started": time.time(), "pid": pid,
        "shots": [s["shot"] for s in to_run], "total": len(to_run), "done": 0,
        "total_cost": round(total_cost, 2), "model": model, "price": price,
        "provider": provider, "resolution": res,
    }
    threading.Thread(target=_batch_produce_job,
                     args=(batch_jid, pid, ep, [s["shot"] for s in to_run], provider,
                           body.instruction if body else ""),
                     daemon=True).start()
    return JOBS[batch_jid]


def _batch_produce_job(batch_jid: str, pid: str, ep: str, shots: list[str],
                       provider: str | None = None, user_instruction: str = "") -> None:
    """批量后台线程：顺序生产，每完成一个镜头更新 batch job 的 done 计数。"""
    job = JOBS[batch_jid]
    lock_key = pid + ":" + ep
    holder = _acquire_lock(lock_key, batch_jid, "produce-batch", pid)
    if holder:
        job["status"] = "blocked"
        job["error"] = _lock_busy_error(holder)
        job["finished"] = time.time()
        return
    try:
        for i, shot in enumerate(shots):
            sub_jid = uuid.uuid4().hex[:12]
            JOBS[sub_jid] = {"id": sub_jid, "kind": "produce", "stage": "produce", "episode": ep,
                             "status": "running", "started": time.time(), "pid": pid, "shot": shot,
                             "batch_id": batch_jid}
            try:
                p = Project(settings.projects_root / pid)
                res = run_shot(p, ep=ep, shot=shot, provider=provider,
                               user_instruction=user_instruction)
                JOBS[sub_jid]["status"] = res["status"]
                JOBS[sub_jid]["output_path"] = res.get("output_path")
            except MediaError as e:
                JOBS[sub_jid]["status"] = "failed"
                JOBS[sub_jid]["error"] = str(e)
            finally:
                JOBS[sub_jid]["finished"] = time.time()
                job["done"] = i + 1
                # 简化：batch job 里只记 done/total，不存 shots_status（轮询看 done 即可）
        if job.get("status") == "running":
            job["status"] = "done"
            job["finished"] = time.time()
    finally:
        _release_lock(lock_key, batch_jid)


# --- M2.6 Speech TTS ---

class VoiceIn(BaseModel):
    text: str
    voice_id: str = "male-qn-qingse"
    shot: str | None = None
    confirm: bool = False
    provider: str | None = None
    model: str | None = None


@app.post("/api/projects/{pid}/produce/voice", status_code=202)
def produce_voice(pid: str, body: VoiceIn, request: Request, ep: str = "EP001"):
    """单镜/单句配音。2.0 第二期：confirm 闸门 + 供应商/模型选择（minimax|siliconflow）。
    配音恒走外部 TTS API，被禁账号直接拦（Muse 配音走节点 voice 任务）。"""
    _require_paid(request)
    if not body.confirm:
        raise HTTPException(400, "花钱闸门：必须显式 confirm=true 才会发起计费调用")
    if (body.provider or settings.speech_provider) == "minimax" and not settings.minimax_speech_configured:
        raise HTTPException(400, "MINIMAX_SPEECH_URL 未配置")
    jid = uuid.uuid4().hex[:12]
    JOBS[jid] = {"id": jid, "kind": "voice", "stage": "voice", "episode": ep,
                 "status": "running", "started": time.time(), "pid": pid}

    def _run():
        try:
            res = run_voice(body.text, pid=pid, ep=ep, voice_id=body.voice_id, shot=body.shot,
                        provider=body.provider, model=body.model)
            JOBS[jid]["status"] = res["status"]
            JOBS[jid]["output_path"] = res.get("output_path")
            JOBS[jid]["seconds"] = res.get("seconds")
            if res["status"] not in ("succeeded", "collected"):
                JOBS[jid]["error"] = res.get("error") or res.get("detail") or f"配音任务状态 {res['status']}"
        except Exception as e:  # noqa: BLE001 具体原因透传前端，不留空错误
            JOBS[jid]["status"] = "failed"
            JOBS[jid]["error"] = str(e) or type(e).__name__
        finally:
            JOBS[jid]["finished"] = time.time()

    threading.Thread(target=_run, daemon=True).start()
    return {"jid": jid, "status": "running"}


# --- M2.3 Image 出图 ---

class ImageIn(BaseModel):
    prompt: str
    aspect_ratio: str = "9:16"
    image_model: str | None = None
    shot: str | None = None
    anchor_label: str | None = None
    confirm: bool = False
    provider: str | None = None


@app.post("/api/projects/{pid}/produce/image", status_code=202)
def produce_image(pid: str, body: ImageIn, request: Request, ep: str = "EP001"):
    """单张出图（原配置套）。Muse 套走 /produce/anchors 建队列任务，不调计费 API。"""
    p = _project(pid)
    if node_layer.effective_suite(p, ep) == "muse":
        raise HTTPException(400, "当前是 Muse 套：锚点出图请走建 Muse 出图任务（巡检生成回写），不调付费生图 API")
    _require_paid(request)
    if not body.confirm:
        raise HTTPException(400, "花钱闸门：必须显式 confirm=true 才会发起计费调用")
    _img_prov = (body.provider or settings.image_provider or "volcengine").strip().lower()
    if _img_prov == "volcengine" and not settings.volcengine_image_configured:
        raise HTTPException(400, "火山方舟 key 未配置：请在 app/.env 填 ARK_API_KEY 后重启后端")
    if _img_prov == "minimax" and not settings.minimax_image_configured:
        raise HTTPException(400, "MINIMAX_IMAGE_URL 未配置")
    jid = uuid.uuid4().hex[:12]
    JOBS[jid] = {"id": jid, "kind": "image", "stage": "image", "episode": ep,
                 "status": "running", "started": time.time(), "pid": pid}

    def _run():
        try:
            res = run_image(styles.apply_style_to_prompt(
                                body.prompt, styles.project_style(p, ep)),
                            pid=pid, ep=ep, aspect_ratio=body.aspect_ratio,
                            image_model=body.image_model, shot=body.shot, anchor_label=body.anchor_label,
                            provider=body.provider)
            JOBS[jid]["status"] = res["status"]
            JOBS[jid]["output_path"] = res.get("output_path")
            if res["status"] not in ("succeeded", "collected"):
                JOBS[jid]["error"] = res.get("error") or res.get("detail") or f"出图任务状态 {res['status']}"
        except Exception as e:  # noqa: BLE001 具体原因透传前端，不留空错误
            JOBS[jid]["status"] = "failed"
            JOBS[jid]["error"] = str(e) or type(e).__name__
        finally:
            JOBS[jid]["finished"] = time.time()

    threading.Thread(target=_run, daemon=True).start()
    return {"jid": jid, "status": "running"}


class AnchorsIn(BaseModel):
    labels: list[str] | None = None   # 空 = 全部未登记锚点（一键建任务，已登记不重复）
    confirm: bool = False             # 原配置套计费确认；Muse 套忽略
    provider: str | None = None
    model: str | None = None
    regenerate: bool = False          # 单张重新生成新版本（旧图保留可回退）
    prompt: str | None = None         # 重生时可编辑的提示词（空=原锚点提示词）
    note: str | None = None           # 重生修改意见，追加进提示词


@app.get("/api/projects/{pid}/produce/anchors")
def produce_anchors(pid: str, ep: str = "EP001"):
    """出图锚点清单：套件/画幅/登记与任务状态（生产页按钮数据源，只读）。"""
    return node_layer.anchor_status(_project(pid), ep)


@app.post("/api/projects/{pid}/produce/anchors", status_code=202)
def produce_anchors_run(pid: str, body: AnchorsIn, request: Request, ep: str = "EP001"):
    """锚点出图按套件分流：Muse 建队列任务同步返回；原配置 confirm 后后台出图登记。"""
    p = _project(pid)
    if node_layer.effective_suite(p, ep) == "muse":
        return _node_call(lambda: node_layer.create_anchor_image_tasks(
            p, ep, body.labels, confirm=body.confirm, provider=body.provider, model=body.model,
            regenerate=body.regenerate, prompt_override=body.prompt or "", note=body.note or ""))
    _require_paid(request)
    if not body.confirm:
        raise HTTPException(400, "花钱闸门：原配置套锚点出图必须显式 confirm=true")
    jid = uuid.uuid4().hex[:12]
    JOBS[jid] = {"id": jid, "kind": "anchor_image", "stage": "image", "episode": ep,
                 "status": "running", "started": time.time(), "pid": pid}

    def _run():
        try:
            out = node_layer.create_anchor_image_tasks(
                p, ep, body.labels, confirm=True, provider=body.provider, model=body.model,
                regenerate=body.regenerate, prompt_override=body.prompt or "", note=body.note or "")
            JOBS[jid]["result"] = out
            if out["failures"] and not out["created"]:
                JOBS[jid]["status"] = "failed"
                JOBS[jid]["error"] = "；".join(
                    f"{f['label']} 出图失败：{f['error']}" for f in out["failures"])
            else:
                JOBS[jid]["status"] = "succeeded"
                if out["failures"]:
                    JOBS[jid]["error"] = "；".join(
                        f"{f['label']} 出图失败：{f['error']}" for f in out["failures"])
        except Exception as e:  # noqa: BLE001
            JOBS[jid]["status"] = "failed"
            JOBS[jid]["error"] = str(e) or type(e).__name__
        finally:
            JOBS[jid]["finished"] = time.time()

    threading.Thread(target=_run, daemon=True).start()
    return {"jid": jid, "status": "running", "suite": "api"}


@app.get("/api/projects/{pid}/edit/preview")
def edit_pre(pid: str, ep: str = "EP001"):
    """拼接预览（只读）：分镜顺序 × 镜头 mp4 现状 + 缺镜清单 + ffmpeg 可用性。"""
    p = _project(pid)
    try:
        return edit_preview(p, ep)
    except MediaError as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/{pid}/edit/run", status_code=202)
def edit_run(pid: str, ep: str = "EP001"):
    """拼接成片（后台线程）：免费、无计费，但走同一把项目锁（同一项目串行）。"""
    p = _project(pid)
    _prune_jobs()
    jid = uuid.uuid4().hex[:12]
    JOBS[jid] = {"id": jid, "kind": "edit", "stage": "edit", "episode": ep,
                 "status": "running", "started": time.time(), "pid": pid}
    threading.Thread(target=_edit_job, args=(jid, pid, ep), daemon=True).start()
    return JOBS[jid]


@app.get("/api/media/jobs")
def media_jobs(request: Request, pid: str | None = None):
    """媒体任务列表（= 成本流水）：普通用户只看自己项目的。"""
    visible = _visible_pids(_auth_user(request) or {})
    if pid and visible is not None and pid not in visible:
        raise HTTPException(404, "项目不存在")
    rows = list_jobs(pid)
    if visible is not None:
        rows = [r for r in rows if r.get("pid") in visible]
    return rows


@app.post("/api/media/jobs/{jid}/collect", status_code=202)
def media_collect(jid: str, request: Request):
    """断点续跑：凭远端任务号只查询/下载既有结果，绝不重新提交（不重复扣费）。"""
    mj = get_job(jid)
    if not mj or not _can_access(_auth_user(request) or {}, mj.get("pid") or ""):
        raise HTTPException(404, "任务不存在")
    _prune_jobs()
    jid2 = uuid.uuid4().hex[:12]
    JOBS[jid2] = {"id": jid2, "kind": "collect", "stage": "collect", "status": "running",
                  "started": time.time(), "media_job_id": jid, "pid": mj.get("pid")}
    threading.Thread(target=_collect_job, args=(jid2, jid), daemon=True).start()
    return JOBS[jid2]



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


def _node_call(fn):
    try:
        return fn()
    except node_layer.ConflictError as e:
        raise HTTPException(409, str(e))
    except node_layer.NodeError as e:
        raise HTTPException(400, str(e))
    except MediaError as e:
        raise HTTPException(400, str(e))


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


def _pd_resolution(model: str, resolution: str | None = None,
                   cfg: dict | None = None) -> str:
    """⑤分辨率档位校验：显式传参 > 项目已存档位 > 模型默认（2.5 为 480P）；
    显式不支持档位明确报错（计费预览与实际提交同档）。"""
    if (model or "") != PD_MODEL:
        raise ValueError(PD_MODEL_MSG + f"（收到 {model or '空'}，提交已拦截不扣费）")
    # 显式传 720P 等旧档位拦截明示；已存旧档位自动回退 480P
    if resolution and str(resolution).upper() != PD_RESOLUTION:
        raise ValueError(
            f"商品短剧固定 480P，不支持分辨率 {str(resolution).upper()}"
            "（720P 已移除，提交已拦截不扣费）")
    return PD_RESOLUTION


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


@app.get("/api/projects/{pid}/product-drama/settings")
def product_drama_settings(pid: str):
    p = _project(pid)
    cfg = p.product_drama()
    model = PD_MODEL  # 旧 target 自动回退，不改旧项目文档本身
    _sf_notice = ""
    if cfg.get("text_provider") == "siliconflow":
        cfg = {**cfg, "text_provider": "ark"}
        _sf_notice = "原选硅基流动已下线，已回落火山方舟 DeepSeek"
    cfg = {**cfg, "target_model": PD_MODEL, "resolution": PD_RESOLUTION}
    _script = product_drama.load_script_text(p.root, "EP001")
    _orig_f = p.ep_dir("EP001") / "原剧本.md"
    _orig = (_orig_f.read_text(encoding="utf-8", errors="replace")
             if _orig_f.is_file() else "")
    # 时长来源对照①原剧本（975s），不拿②页眉自报当实际时长
    _dur = product_drama.effective_target_seconds(cfg, _orig or _script)
    _implant_plan = product_drama.implant_duration_plan(
        cfg, _orig, _script)
    target = _dur["seconds"]
    full = json.loads(p.config_path.read_text(encoding="utf-8"))
    try:
        resolution = _pd_resolution(model, cfg=cfg)
    except ValueError:
        resolution = product_drama.default_resolution(model)
    _holder = _lock_holder(_project_lock_key(pid))
    if not _holder:
        product_drama.auto_repair_deterministic(p, "EP001")
    return {"settings": cfg,
            "models": {PD_MODEL: product_drama.VIDEO_MODELS[PD_MODEL]},
            "running_stage": (_holder or {}).get("stage") or "",
            "resolution": resolution,
            "duration_source": _dur,
            "implant_duration_plan": _implant_plan,
            "direct_estimates": {
                st: _direct_estimate(p, st)
                for st in ("product-implant", "segment-prompts")},
            "plan": product_drama.plan_segments(target, model),
            "completeness": {**product_drama.segment_completeness(
                product_drama.load_segments(p.root, "EP001"), target, model,
                characters=product_drama.load_character_table(
                    p.root, "EP001")["characters"],
                script_text=_script, duration_source=_dur),
                "auto_repaired": product_drama.auto_repair_deterministic(
                    p, "EP001")},
            "suite": full.get("generation_suite") or "",
            "studio_model": _studio_model(full),
            "text_models": settings.text_channel_options(),
            "text_provider_notice": _sf_notice,
            "llm_model": settings.text_model_label(
                prefer=cfg.get("text_provider") or None)}


@app.put("/api/projects/{pid}/product-drama/settings")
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


@app.post("/api/projects/{pid}/product-drama/reference-video", status_code=201)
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
        result = product_drama.analyze_reference_video(p.root, rel)
    except ValueError as e:
        raise HTTPException(400, str(e))
    # 尽量还原原剧本：手动时长留空时按原片实际时长，不写手动值
    p.set_product_drama({"reference": {"file": rel, "duration": result["duration"]}})
    result["target_seconds"] = int(round(result["duration"]))
    return result


@app.get("/api/projects/{pid}/product-drama/reference-video")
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
    plan = product_drama.reference_frame_plan(p.root)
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


@app.post("/api/projects/{pid}/product-drama/reference-transcribe")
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
            product_drama.transcribe_reference(p.root)
            _REF_TRANSCRIBE_JOBS[pid] = {"running": False, "error": ""}
        except Exception as e:      # 页面明示失败原因，可重试
            _REF_TRANSCRIBE_JOBS[pid] = {"running": False, "error": str(e)}

    threading.Thread(target=_run, daemon=True,
                     name=f"ref-transcribe-{pid}").start()
    return {"running": True}


@app.post("/api/product-drama/transcribe-install")
def product_drama_transcribe_install():
    """一键安装本地转写（sherpa-onnx + SenseVoice 模型，后台下载）。"""
    return transcribe_mod.install_models_async()


@app.get("/api/product-drama/transcribe-status")
def product_drama_transcribe_status():
    return transcribe_mod.status()


class ReferenceTranscriptIn(BaseModel):
    text: str


@app.get("/api/projects/{pid}/product-drama/reference-transcript")
def product_drama_reference_transcript_get(pid: str):
    p = _project(pid)
    f = p.input_dir() / "参考视频" / "解析.json"
    if not f.is_file():
        raise HTTPException(404, "还没有参考视频解析")
    meta = json.loads(f.read_text(encoding="utf-8"))
    text, source = product_drama.reference_transcript_text(p.root, meta)
    return {"text": text, "source": source,
            "edited": bool(meta.get("transcript_edited")),
            "note": meta.get("transcript_note") or ""}


@app.put("/api/projects/{pid}/product-drama/reference-transcript")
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
                out = product_drama.generate_assets(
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


@app.get("/api/projects/{pid}/product-drama/assets")
def product_drama_assets(pid: str, ep: str = "EP001", request: Request = None):
    out = _attach_asset_jobs(product_drama.assets_status(_project(pid), ep),
                             pid, ep)
    # ④确认框生图模型下拉据此灰化付费通道（付费禁用只能选 Muse）
    out["paid_allowed"] = _paid_allowed(_auth_user(request)) \
        if request is not None else True
    return out


class ProductAssetPromptManualIn(BaseModel):
    file: str = ""
    variable: str = ""


@app.put("/api/projects/{pid}/product-drama/assets/prompt-manual")
def product_drama_asset_prompt_manual(pid: str,
                                      body: ProductAssetPromptManualIn,
                                      ep: str = "EP001"):
    """卡片差异框编辑保存：手动锁定落盘，系统汇总不覆盖。免费。"""
    try:
        return product_drama.save_manual_asset_prompt(
            _project(pid), ep, body.file, body.variable)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/{pid}/product-drama/assets/prompt-manual/clear")
def product_drama_asset_prompt_manual_clear(
        pid: str, body: ProductAssetPromptManualIn, ep: str = "EP001"):
    """恢复系统汇总：清除手动锁定。免费。"""
    try:
        return product_drama.clear_manual_asset_prompt(
            _project(pid), ep, body.file)
    except ValueError as e:
        raise HTTPException(400, str(e))


class ProductAssetSkipIn(BaseModel):
    file: str = ""
    skip: bool = True


@app.put("/api/projects/{pid}/product-drama/assets/skip")
def product_drama_asset_skip(pid: str, body: ProductAssetSkipIn,
                             ep: str = "EP001"):
    """④卡片「不生成/恢复生成」开关：批量跳过不扣费、⑤降级文字。免费。"""
    try:
        return product_drama.set_asset_skip(
            _project(pid), ep, body.file, body.skip)
    except ValueError as e:
        raise HTTPException(400, str(e))


class SegmentMountOptionalIn(BaseModel):
    file: str = ""
    optional: bool = True


@app.put("/api/projects/{pid}/product-drama/segments/{index}/mount-optional")
def product_drama_segment_mount_optional(
        pid: str, index: int, body: SegmentMountOptionalIn,
        ep: str = "EP001"):
    """⑤段卡移除/恢复挂载：移除后不被缺图拦截，文字描述生成。免费。"""
    try:
        return product_drama.set_segment_mount_optional(
            _project(pid), ep, index, body.file, body.optional)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/{pid}/product-drama/assets/delete")
def product_drama_asset_delete(pid: str, body: ProductAssetSkipIn,
                               ep: str = "EP001"):
    """④删除/取消选定图片：移入备份可恢复，回到缺图待选。免费。"""
    try:
        return product_drama.delete_asset_image(_project(pid), ep, body.file)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/projects/{pid}/product-drama/assets/download-zip")
def product_drama_assets_download_zip(pid: str, ep: str = "EP001"):
    """批量下载④全部已就绪设定图 zip（内含文件名=卡片显示名+清单）。

    下载不计费，付费禁用账号也可用；账号隔离由中间件按 pid 校验
    （普通账号只能下自己项目，admin 全部）；无已就绪图 400 明示。
    临时 zip 在响应结束后清理。
    """
    try:
        tmp_path, zip_name, _plan = product_drama.build_assets_zip(
            _project(pid), ep)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return FileResponse(
        tmp_path, media_type="application/zip", filename=zip_name,
        background=BackgroundTask(lambda: tmp_path.unlink(missing_ok=True)))


class ProductAssetsCleanupIn(BaseModel):
    files: list[str] | None = None
    all: bool = False


@app.post("/api/projects/{pid}/product-drama/assets/cleanup-unreferenced")
def product_drama_assets_cleanup(pid: str, body: ProductAssetsCleanupIn,
                                 ep: str = "EP001"):
    """清理④未引用旧图（换剧本遗留）：整组移入 设定图/历史/
    未引用清理_<时间>/ 不直接抹除；被当前③引用的图拒绝清理。
    删除免费，不走付费拦截；项目归属校验同 _project。"""
    try:
        return product_drama.cleanup_unreferenced_assets(
            _project(pid), ep, files=body.files, cleanup_all=body.all)
    except ValueError as e:
        raise HTTPException(400, str(e))


class CharacterTableIn(BaseModel):
    suite: str | None = None
    confirm: bool = False
    preview: bool = False


@app.get("/api/projects/{pid}/product-drama/character-table")
def product_drama_character_table(pid: str, ep: str = "EP001"):
    """人物表查看：五列行+来源+原文区块；缺表 found=false。免费。"""
    return product_drama.character_table_view(_project(pid), ep)


class CharacterTableSaveIn(BaseModel):
    rows: list[dict] | None = None
    raw_markdown: str | None = None
    source: str | None = None
    expected_mtime: int | None = None


@app.put("/api/projects/{pid}/product-drama/character-table")
def product_drama_character_table_save(pid: str,
                                       body: CharacterTableSaveIn,
                                       ep: str = "EP001"):
    """人物表保存：结构化行/原文二选一，写回来源文档（内嵌只换
    人物表区块），备份历史+mtime 冲突 409。编辑免费不拦付费。"""
    try:
        return product_drama.save_character_table(
            _project(pid), ep, rows=body.rows,
            raw_markdown=body.raw_markdown, source=body.source,
            expected_mtime=body.expected_mtime)
    except ValueError as e:
        raise HTTPException(409 if "保存冲突" in str(e) else 400, str(e))


@app.post("/api/projects/{pid}/product-drama/character-table/generate")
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
        out = product_drama.generate_character_table(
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


@app.get("/api/projects/{pid}/product-drama/character-prompts")
def product_drama_character_prompts(pid: str, ep: str = "EP001"):
    """差异化提示词缓存状态+内容（查看/编辑用）。免费。"""
    return product_drama.character_prompt_cache(_project(pid), ep)


class CharacterPromptsSaveIn(BaseModel):
    style_dna: dict | str | None = None
    prompts: dict | None = None


@app.put("/api/projects/{pid}/product-drama/character-prompts")
def product_drama_character_prompts_save(
        pid: str, body: CharacterPromptsSaveIn, ep: str = "EP001"):
    """编辑保存差异化提示词，保存即按当前剧本生效。免费。"""
    try:
        return product_drama.save_character_prompts(
            _project(pid), ep, style_dna=body.style_dna,
            prompts=body.prompts)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/{pid}/product-drama/character-prompts/generate")
def product_drama_character_prompts_generate(
        pid: str, body: CharacterPromptsIn, request: Request,
        ep: str = "EP001"):
    """生成差异化提示词：Muse¥0队列；付费文本 preview/confirm，付费禁用拦截。"""
    p = _project(pid)
    if not body.preview and \
            node_layer.effective_suite(p, ep, body.suite) != "muse":
        _require_paid(request)
    try:
        out = product_drama.generate_character_prompts(
            p, ep, suite=body.suite, confirm=body.confirm,
            preview=body.preview)
        if isinstance(out, dict):
            out.setdefault("paid_allowed", _paid_allowed(_auth_user(request)))
        return out
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/{pid}/product-drama/assets/generate", status_code=202)
def product_drama_assets_generate(pid: str, body: ProductAssetsIn, request: Request,
                                  ep: str = "EP001"):
    """批量生成缺图：确认后后台逐张生成并落 job 进度（刷新可恢复）；
    Muse 逐张建队列任务；单张失败继续，余额不足停批。"""
    p = _project(pid)
    suite = node_layer.effective_suite(p, ep, body.suite)
    _require_studio_image_channel(body.scene, suite, body.provider, body.model)
    try:
        status = product_drama.assets_status(p, ep)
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


@app.post("/api/projects/{pid}/product-drama/assets/generate/cancel")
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
            "batch_id": job.get("batch_id") or ""}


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
                    res = product_drama.resume_segment_api(
                        Project(settings.projects_root / job["pid"]),
                        job.get("episode") or "EP001", job["segment"],
                        model=job.get("model") or "seedance-2.5",
                        provider_task_id=job["provider_task_id"],
                        resolution=job.get("resolution") or None,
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


@app.get("/api/projects/{pid}/product-drama/segments")
def product_drama_segments(pid: str, ep: str = "EP001",
                           model: str | None = None,
                           resolution: str | None = None):
    """⑤段卡数据源：分辨率缺省取项目已存档位；附档位清单与各档单价，
    前端选择器/段价/总价据此联动（单价不前端写死）。"""
    p = _project(pid)
    cfg = p.product_drama() or {}
    eff_model = model or PD_MODEL
    try:
        res = _pd_resolution(eff_model, resolution, cfg)
        out = product_drama.segments_status(p, ep, model=eff_model,
                                            resolution=res)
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
    return out


@app.get("/api/projects/{pid}/product-drama/segments/download-zip")
def product_drama_segments_download_zip(pid: str, ep: str = "EP001"):
    """批量下载全部已选定版段视频 zip（顺序命名+顺序清单，方便剪辑）。

    下载不计费，付费禁用账号也可用；无选定版 400 明确提示先选版。
    临时 zip 在响应结束后清理。
    """
    try:
        tmp_path, zip_name, _plan = product_drama.build_selected_zip(
            _project(pid), ep)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return FileResponse(
        tmp_path, media_type="application/zip", filename=zip_name,
        background=BackgroundTask(lambda: tmp_path.unlink(missing_ok=True)))


@app.post("/api/projects/{pid}/product-drama/segments/{index}/generate", status_code=202)
def product_drama_segment_generate(pid: str, index: int, body: SegmentGenerateIn,
                                   request: Request, ep: str = "EP001"):
    """单段生成：Muse 套建队列任务；API 套 confirm 后后台生成（计费闸门）。"""
    p = _project(pid)
    cfg = p.product_drama() or {}
    model = body.model or PD_MODEL
    suite = node_layer.effective_suite(p, ep, body.suite)
    try:
        seg_res = _pd_resolution(model, body.resolution, cfg)
        if suite == "muse":
            out = product_drama.create_segment_muse_task(
                p, ep, index, instruction=body.instruction,
                prompt_override=body.prompt_override)
            return {"suite": "muse", "task": out["task"]}
        _require_paid(request)
        if not body.confirm:
            raise HTTPException(400, "花钱闸门：必须显式 confirm=true 才会发起计费调用")
        status = product_drama.segments_status(p, ep, model=model,
                                               resolution=seg_res)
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
                 "pid": pid, "segment": index, "model": model,
                 "resolution": seg_res, "cost": seg["price"]["cost"],
                 "instruction": body.instruction,
                 "prompt_edited": body.prompt_override is not None,
                 "phase": "submitting", "provider_status": ""}

    def _run():
        try:
            res = product_drama.run_segment_api(
                Project(settings.projects_root / pid), ep, index, model=model,
                resolution=seg_res, instruction=body.instruction,
                prompt_override=body.prompt_override,
                progress_cb=lambda **kw: JOBS[jid].update(**kw))
            JOBS[jid].update(status="done", ok=True, result=res,
                             finished=time.time())
        except Exception as e:  # noqa: BLE001 后台失败落 job 供前端轮询
            _segment_job_failed(jid, e)
    threading.Thread(target=_run, daemon=True).start()
    return JOBS[jid]


@app.post("/api/projects/{pid}/product-drama/segments/generate-all", status_code=202)
def product_drama_segments_generate_all(pid: str, body: SegmentGenerateIn,
                                        request: Request, ep: str = "EP001"):
    """一键生成全部：Muse 套逐段建任务；API 套 confirm 后后台并发10生成。"""
    if body.prompt_override is not None:
        raise HTTPException(400, "一键生成全部不支持单段改提示词："
                                 "逐段点「重新生成本段」改，或只填统一修改意见")
    p = _project(pid)
    cfg = p.product_drama() or {}
    model = body.model or PD_MODEL
    suite = node_layer.effective_suite(p, ep, body.suite)
    try:
        res = _pd_resolution(model, body.resolution, cfg)
        status = product_drama.segments_status(p, ep, model=model,
                                               resolution=res)
    except ValueError as e:
        raise HTTPException(400, str(e))
    todo = [x for x in status["segments"] if not x["missing"]
            and not x.get("ref_over_limit")
            and not x.get("duplicate_body")
            and not x.get("duplicate_dialogue")
            and not x.get("duration_out_of_range")
            and not (x.get("duration_mismatch") or {}).get("blocking")
            and (not body.only_missing or not x["versions"])]
    skipped = [{"index": x["index"], "missing": x["missing"]}
               for x in status["segments"] if x["missing"]]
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
        raise HTTPException(
            400, f"所有段都缺设定图（{'、'.join(miss)}）：先去④设定图补齐，再一键生成")
    if not todo:
        raise HTTPException(400, "所有段都已有版本，无需一键生成（单段可点重新生成）")
    if suite == "muse":
        created = []
        for x in todo:
            out = product_drama.create_segment_muse_task(
                p, ep, x["index"], instruction=body.instruction)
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
                 "pid": pid, "total": len(todo), "done": 0, "current": None,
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
                     "pid": pid, "segment": x["index"], "model": model,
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
                    fresh = product_drama.segments_status(
                        proj, ep, model=model, resolution=res)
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
                res_seg = product_drama.run_segment_api(
                    proj, ep, x["index"], model=model,
                    resolution=res, instruction=body.instruction,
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


class SegmentResolveUnknownIn(BaseModel):
    confirm_checked: bool = False


@app.post("/api/projects/{pid}/product-drama/segments/{index}/resolve-unknown")
def product_drama_segment_resolve_unknown(
        pid: str, index: int, body: SegmentResolveUnknownIn,
        ep: str = "EP001"):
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


@app.post("/api/projects/{pid}/product-drama/segments/{index}/recover-provider",
          status_code=202)
def product_drama_segment_recover_provider(pid: str, index: int,
                                           ep: str = "EP001"):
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
        status = product_drama.segments_status(p, ep, model=model,
                                               resolution=res)
        seg = next((x for x in status["segments"] if x["index"] == index),
                   None)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if not seg:
        raise HTTPException(404, f"段{index} 不存在")
    jid = "SEG-" + uuid.uuid4().hex[:10]
    JOBS[jid] = {"id": jid, "kind": "segment_produce", "stage": "produce",
                 "episode": ep, "status": "running", "started": time.time(),
                 "pid": pid, "segment": index, "model": model,
                 "resolution": res or status.get("resolution"),
                 "cost": cand.get("cost"), "phase": "recovering",
                 "provider_status": "恢复查询中",
                 "provider_task_id": cand["provider_task_id"]}

    def _run():
        try:
            out = product_drama.resume_segment_api(
                Project(settings.projects_root / pid), ep, index, model=model,
                provider_task_id=cand["provider_task_id"], resolution=res,
                select_version=not bool(seg.get("versions")),
                progress_cb=lambda **kw: JOBS[jid].update(**kw))
            JOBS[jid].update(status="done", ok=True, result=out,
                             phase="recovered", finished=time.time())
        except Exception as e:  # noqa: BLE001
            _segment_job_failed(jid, e)
    threading.Thread(target=_run, daemon=True).start()
    return JOBS[jid]


@app.post("/api/projects/{pid}/product-drama/segments/generate-all/cancel")
def product_drama_segments_generate_all_cancel(pid: str,
                                               ep: str = "EP001"):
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


@app.post("/api/projects/{pid}/product-drama/assets/custom")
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
            out = product_drama.custom_asset(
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
    fname = product_drama._safe_asset_file(body.file_id, body.name)
    active = _active_asset_job(pid, ep, fname)
    if active:
        raise HTTPException(
            409, f"{fname} 已在生成中（job {active['id']}），不要重复提交以免重复扣费")
    try:
        status = product_drama.assets_status(p, ep)
    except Exception:  # noqa: BLE001 通道元信息读不出不阻断生成
        status = {}
    provider, model, label, price = _asset_channel_meta(
        status, suite, body.provider, body.model)
    jid = "AST-" + uuid.uuid4().hex[:10]
    JOBS[jid] = {"id": jid, "kind": "asset_produce", "stage": "assets",
                 "episode": ep, "status": "running", "started": time.time(),
                 "pid": pid, "file": fname, "name": body.name,
                 "asset_kind": body.kind, "suite": suite,
                 "provider": provider, "model": model, "model_label": label,
                 "cost": price, "phase": "generating", "batch_id": ""}

    def _run():
        try:
            out = product_drama.custom_asset(
                Project(settings.projects_root / pid), ep, kind=body.kind,
                name=body.name, file_id=body.file_id, prompt=body.prompt,
                prompt_variable=body.prompt_variable,
                instruction=body.instruction,
                suite=body.suite, confirm=body.confirm,
                provider=body.provider, model=body.model,
                aspect=body.aspect, reference_path=body.reference_path,
                preview=False, allow_incomplete=body.allow_incomplete)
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
    return {**_asset_job_view(JOBS[jid]), "suite": suite, "file": fname,
            "paid_allowed": _paid_allowed(_auth_user(request))}


class ProductAssetRedownloadIn(BaseModel):
    kind: str = "character"
    name: str = ""
    file_id: str = ""


@app.post("/api/projects/{pid}/product-drama/assets/redownload")
def product_drama_asset_redownload(pid: str,
                                   body: ProductAssetRedownloadIn,
                                   ep: str = "EP001"):
    """重新下载已生成待下载的设定图：零生成调用、不重复扣费，
    付费禁用账号也可用；无待下载记录 400 明示。"""
    try:
        return product_drama.redownload_asset(
            _project(pid), ep, kind=body.kind, name=body.name,
            file_id=body.file_id)
    except Exception as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/{pid}/product-drama/assets/upload", status_code=201)
async def product_drama_asset_upload(pid: str, file: UploadFile = File(...),
                                     kind: str = "prop", name: str = "",
                                     file_id: str = "", ep: str = "EP001"):
    """节点页④上传/替换设定图（旧图备份历史，登记同源）。"""
    data = await file.read()
    try:
        return product_drama.upload_custom_asset(
            _project(pid), ep, data, file.filename or "asset.png",
            kind=kind, name=name, file_id=file_id)
    except ValueError as e:
        raise HTTPException(400, str(e))


class ProductAssetLibraryIn(BaseModel):
    kind: str = "prop"
    name: str = ""
    file_id: str = ""
    path: str = ""  # 本项目素材库图片相对路径


@app.post("/api/projects/{pid}/product-drama/assets/from-library",
          status_code=201)
def product_drama_asset_from_library(pid: str,
                                     body: ProductAssetLibraryIn,
                                     ep: str = "EP001"):
    """④从素材库选择设定图：复制落盘为资产文件，等同上传替换
    （旧图备份历史、登记、消过期），源素材保留。免费不计费。"""
    try:
        return product_drama.pick_asset_from_library(
            _project(pid), ep, kind=body.kind, name=body.name,
            file_id=body.file_id, source_path=body.path)
    except ValueError as e:
        raise HTTPException(400, str(e))


class SegmentPromptIn(BaseModel):
    prompt: str


@app.put("/api/projects/{pid}/product-drama/segments/{index}/prompt")
def product_drama_segment_prompt(pid: str, index: int, body: SegmentPromptIn,
                                 ep: str = "EP001"):
    """节点页③⑤页内改单段提示词，写回 视频提示词.md。"""
    try:
        return product_drama.update_segment_prompt(_project(pid), ep, index,
                                                   body.prompt)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/{pid}/product-drama/segment-prompts/cleanup-duplicates")
def product_drama_segment_prompts_cleanup(pid: str, ep: str = "EP001",
                                          expected_mtime: int | None = None):
    """③一键清理重复段/占位行（页面确认后）：每段号保留最新版，
    旧版备份到 历史/；不计费、不触发任何生成。生成中拒绝，避免与
    阶段引擎并发写同一文档。"""
    if _lock_holder(_project_lock_key(pid)):
        raise HTTPException(409, "有阶段正在生成中，先等生成结束或取消后再清理")
    try:
        return product_drama.cleanup_duplicate_segments(
            _project(pid), ep, expected_mtime=expected_mtime)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/{pid}/product-drama/segment-prompts/fix-mounts")
def product_drama_segment_prompts_fix_mounts(pid: str, ep: str = "EP001"):
    """③一键补挂出镜漏挂（页面确认后）：已知资产追加进段清单+引用句，
    错造型换正确资产，旧版备份 历史/；超 10 张的低优先级项取舍
    明示不补。不计费、不触发任何生成；不点则旧文档原样、⑤照常。"""
    if _lock_holder(_project_lock_key(pid)):
        raise HTTPException(409, "有阶段正在生成中，先等生成结束或取消后再补挂")
    try:
        return product_drama.fix_segment_mounts(_project(pid), ep)
    except ValueError as e:
        raise HTTPException(400, str(e))


class SyncDurationsIn(BaseModel):
    confirm: bool = False
    index: int | None = None
    expected_mtime: int | None = None


@app.post("/api/projects/{pid}/product-drama/segment-prompts/sync-durations")
def product_drama_segment_prompts_sync_durations(
        pid: str, body: SyncDurationsIn, ep: str = "EP001"):
    """③一键同步段头：按分镜最大结束秒改段头秒数+起止、后续段
    顺延，正文台词不动。confirm=False 只预览（改动段数/总时长
    变化/超28拆段拦截清单）；confirm=True 备份旧版到历史/后
    写回。不计费、不触发任何生成；生成中拒绝防并发写文档。"""
    if body.confirm and _lock_holder(_project_lock_key(pid)):
        raise HTTPException(409, "有阶段正在生成中，先等生成结束或取消后再同步段头")
    try:
        return product_drama.sync_segment_durations(
            _project(pid), ep, confirm=body.confirm, index=body.index,
            expected_mtime=body.expected_mtime)
    except ValueError as e:
        raise HTTPException(400, str(e))


class RepairSegmentFormatIn(BaseModel):
    confirm: bool = False
    expected_mtime: int | None = None


@app.post("/api/projects/{pid}/product-drama/segment-prompts/repair-format")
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
        return product_drama.repair_segment_format(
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


@app.post("/api/projects/{pid}/product-drama/segment-prompts/rewrite")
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
        return product_drama.rewrite_segments_preview(
            p, ep, body.spec, suite=suite, confirm=body.confirm,
            instruction=body.instruction)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.get("/api/projects/{pid}/product-drama/segment-prompts/rewrite-candidate")
def product_drama_rewrite_candidate(pid: str, spec: str,
                                    ep: str = "EP001"):
    """查看重写候选（Muse 回写后）：只预览校验，不写回。"""
    try:
        return product_drama.rewrite_segments_candidate(
            _project(pid), ep, spec)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/{pid}/product-drama/segment-prompts/rewrite-apply")
def product_drama_rewrite_apply(pid: str, body: RewriteSegmentsIn,
                                ep: str = "EP001"):
    """确认写回重写候选：只替换指定段，旧版备份历史/，不计费。"""
    if _lock_holder(_project_lock_key(pid)):
        raise HTTPException(409, "有阶段正在生成中，先等生成结束或取消后再写回")
    try:
        return product_drama.apply_rewrite_segments(
            _project(pid), ep, body.spec, body.candidate_text,
            expected_mtime=body.expected_mtime)
    except ValueError as e:
        raise HTTPException(400, str(e))


class DeleteSegmentsIn(BaseModel):
    spec: str = ""
    expected_mtime: int | None = None


@app.post("/api/projects/{pid}/product-drama/segment-prompts/delete-preview")
def product_drama_delete_segments_preview(pid: str,
                                          body: DeleteSegmentsIn,
                                          ep: str = "EP001"):
    """安全删段·预览（不写盘不计费）：删后段数/总时长/台词覆盖
    变化/受影响选定版/段号映射/拦截项，确认框明示后才执行。"""
    try:
        return product_drama.delete_segments_preview(
            _project(pid), ep, body.spec)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/{pid}/product-drama/segment-prompts/delete")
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
        return product_drama.delete_segments(
            _project(pid), ep, body.spec,
            expected_mtime=body.expected_mtime)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/{pid}/product-drama/segment-prompts/preview-upload")
async def product_drama_segment_prompts_preview_upload(
        pid: str, file: UploadFile = File(...), ep: str = "EP001"):
    """③上传视频提示词·预览校验：只解析不落盘（段数/总时长/引用素材/格式问题）。
    上传导入不计费，付费禁用账号也可用。"""
    data = await file.read()
    try:
        return product_drama.preview_segment_prompt_upload(
            _project(pid), ep, data, file.filename or "")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/{pid}/product-drama/segment-prompts/upload", status_code=201)
async def product_drama_segment_prompts_upload(
        pid: str, file: UploadFile = File(...), ep: str = "EP001",
        expected_mtime: int | None = None):
    """③上传视频提示词·确认导入：写回 视频提示词.md，旧版备份到 历史/。
    0 段拒绝不覆盖；不计费、不自动触发任何生成。"""
    data = await file.read()
    try:
        return product_drama.import_segment_prompt_upload(
            _project(pid), ep, data, file.filename or "",
            expected_mtime=expected_mtime)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/{pid}/product-drama/docs/{stage}/preview-upload")
async def product_drama_doc_preview_upload(
        pid: str, stage: str, file: UploadFile = File(...), ep: str = "EP001"):
    """①②上传剧本文档·预览：只统计不落盘（字数/场次/段落）。
    stage=script-source 写原剧本.md，product-implant 写剧本.md。
    上传导入不计费，付费禁用账号也可用。"""
    data = await file.read()
    try:
        return product_drama.preview_doc_upload(
            _project(pid), ep, stage, data, file.filename or "")
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/{pid}/product-drama/docs/{stage}/upload",
          status_code=201)
async def product_drama_doc_upload(
        pid: str, stage: str, file: UploadFile = File(...), ep: str = "EP001",
        expected_mtime: int | None = None):
    """①②上传剧本文档·确认导入：写回原剧本.md/剧本.md，旧版备份到 历史/，
    下游已有产物按 mtime 标过期不删除；不计费、不自动触发任何生成。"""
    data = await file.read()
    try:
        return product_drama.import_doc_upload(
            _project(pid), ep, stage, data, file.filename or "",
            expected_mtime=expected_mtime)
    except ValueError as e:
        raise HTTPException(400, str(e))


class SegmentSelectIn(BaseModel):
    version: int


@app.post("/api/projects/{pid}/product-drama/segments/{index}/select")
def product_drama_segment_select(pid: str, index: int, body: SegmentSelectIn,
                                 ep: str = "EP001"):
    try:
        return product_drama.select_segment_version(_project(pid), ep, index,
                                                    body.version)
    except ValueError as e:
        raise HTTPException(400, str(e))


@app.post("/api/projects/{pid}/product-drama/splice")
def product_drama_splice(pid: str, ep: str = "EP001"):
    try:
        return product_drama.splice_segments(_project(pid), ep)
    except ValueError as e:
        raise HTTPException(400, str(e))


# ---- 商品短剧五步一键自动化（选跑到哪步/进度持久化/可取消续跑）----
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


@app.get("/api/projects/{pid}/product-drama/auto/preview")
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


@app.get("/api/projects/{pid}/product-drama/auto")
def product_drama_auto_status(pid: str, ep: str = "EP001"):
    _project(pid)
    return {"state": pd_auto.public_state(_project(pid), ep)}


@app.post("/api/projects/{pid}/product-drama/auto/start", status_code=202)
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


@app.post("/api/projects/{pid}/product-drama/auto/cancel")
def product_drama_auto_cancel(pid: str, ep: str = "EP001"):
    _project(pid)
    return pd_auto.cancel(_project(pid), ep)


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


def _produce_job(jid: str, pid: str, ep: str, shot: str, resolution: str | None,
                 user_instruction: str = ""):
    """后台线程体：跑 media.run_shot。项目级互斥锁与阶段引擎共用（同一项目串行）。"""
    job = JOBS[jid]
    p = Project(settings.projects_root / pid)
    lock_key = _project_lock_key(pid)
    holder = _acquire_lock(lock_key, jid, "produce", pid)
    if holder:
        job.update(status="error", error=_lock_busy_error(holder), finished=time.time())
        return
    try:
        r = run_shot(p, ep=ep, shot=shot, resolution=resolution,
                     provider=node_layer.project_provider(p) or None,
                     user_instruction=user_instruction)
        job.update(status="done", ok=r["status"] in ("succeeded", "collected"),
                   media_job=r, finished=time.time())
    except MediaError as e:
        job.update(status="error", error=str(e), submitted=e.submitted, finished=time.time())
    except Exception as e:  # noqa: BLE001 —— 线程内异常必须落到 job，否则前端轮询永远 running
        job.update(status="error", error=f"{type(e).__name__}: {e}", finished=time.time())
    finally:
        _release_lock(lock_key, jid)


def _collect_job(jid: str, media_jid: str):
    """后台线程体：collect 找回已计费任务的结果（查询 + 下载，不重投）。"""
    job = JOBS[jid]
    try:
        r = collect_shot(media_jid)
        job.update(status="done", ok=r["status"] in ("succeeded", "collected"),
                   media_job=r, finished=time.time())
    except MediaError as e:
        job.update(status="error", error=str(e), finished=time.time())
    except Exception as e:  # noqa: BLE001
        job.update(status="error", error=f"{type(e).__name__}: {e}", finished=time.time())


def _edit_job(jid: str, pid: str, ep: str):
    """后台线程体：ffmpeg 拼接成片。与生产共用项目锁，避免边生产边拼接。"""
    job = JOBS[jid]
    p = Project(settings.projects_root / pid)
    lock_key = _project_lock_key(pid)
    holder = _acquire_lock(lock_key, jid, "edit", pid)
    if holder:
        job.update(status="error", error=_lock_busy_error(holder), finished=time.time())
        return
    try:
        r = edit_render(p, ep)
        job.update(status="done", ok=True, edit=r, finished=time.time())
    except MediaError as e:
        job.update(status="error", error=str(e), finished=time.time())
    except Exception as e:  # noqa: BLE001
        job.update(status="error", error=f"{type(e).__name__}: {e}", finished=time.time())
    finally:
        _release_lock(lock_key, jid)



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