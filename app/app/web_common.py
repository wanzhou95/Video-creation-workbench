"""Web 公共层（架构拆分第 6a 步自 main.py 逐字搬出）：锁/会话/鉴权/付费门禁/
项目与文档助手/模型常量。后续 router 只 import 本模块，不反向 import main。

monkeypatch 口径：_SESSIONS_FILE/_LOCKS/_LOCK_OWNERS/JOBS/_pd_step_state 的
读取方在本模块，测试 patch 目标为 web_common；main re-export 同名属性，
路由内裸名调用（_project/_auth_user 等）patch main 仍有效。
"""
from __future__ import annotations

import base64
import json
import os
import threading
import time
from pathlib import Path

from fastapi import HTTPException, Request
from fastapi.responses import Response
from pydantic import BaseModel

from .config import settings
from .jobs import JOBS
from .media import MediaError
from .project import Project, list_projects
from . import nodes as node_layer
from . import styles
from . import users as user_store
from . import pd_assets, pd_duration, pd_segments, pd_video  # 拆分7a直引
from . import pd_auto
from . import manju_season

APP_DIR = Path(__file__).resolve().parent.parent          # .../app
WEB = APP_DIR / "web"                                      # 前端静态目录（唯一前端源，不再有生成产物）

# 一集内允许读写的文档；「卖点 / 场景登记」在 输入/ 下，其余五份在 剧集/<EP>/ 下
EP_DOCS = ("原剧本.md", "剧本.md", "视觉设定.md", "分镜.md", "图片提示词.md", "视频提示词.md", "剪辑单.md")
INPUT_DOCS = {"卖点": "输入/卖点.md", "场景登记": "输入/场景登记.md", "原著": "输入/原著.md"}

# 旧漫剧 form（七步流程）：2026-12-22 下线，只作存量识别，不再允许新建/改型
LEGACY_MANJU_FORMS = (
    "二维动态漫", "风格化三维", "水墨笔触", "Q版表达", "Q 版表达", "国漫二次元",
    "motion_comic", "2d_dynamic_comic", "ink_wash", "chibi", "guoman", "anime", "2d_anime",
)
# 项目 form 合法值（决定项目归属哪个工作室）
ALLOWED_FORMS = (
    "实拍", "live_action",
    "商品短剧", "商品广告", "电商短剧", "ad_short", "product_drama",
    "漫剧新流程", "manju_drama",
)
_COMIC_KEYS = ("二维动态漫", "国漫二次元", "Q版", "Q 版", "动态漫", "motion_comic", "2d_dynamic_comic", "guoman", "comic", "anime")
_PRODUCT_KEYS = ("商品短剧", "商品广告", "电商短剧", "ad_short", "product_drama")
# 漫剧 form：新建据此写 manju_drama.flow="manju10" 进新五步；
# 旧 form 项目已删除/下线，无标记项目只给下线提示。
_MANJU_NEW_KEYS = ("漫剧新流程", "manju_drama")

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


class ProjectIn(BaseModel):
    """新建项目入参：id 即目录名（projects/<id>/），aspect 与目标时长写进 short-drama.json。
    form 决定项目归属的工作室（实拍→民宿 / 漫剧类→漫剧 / 商品类→商品短剧）。"""
    id: str
    title: str
    aspect: str = "9:16"
    target_seconds: int | None = None
    form: str = ""
    note: str = ""
    # 漫剧第二季关联：原项目 ID（仅同账号自己的 manju10 项目）；
    # 空 = 普通新建零变化。继承复制人物表/设定图/画风/世界观文档。
    inherit_from_project_id: str = ""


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
    _dur = pd_duration.effective_target_seconds(
        _pd_cfg, pd_segments.load_script_text(p.root, ep)) \
        if _pd_cfg.get("flow") == "drama10" else None
    return {
        "id": p.root.name,
        "title": cfg.get("title", p.root.name),
        "aspect": fmt.get("aspect_ratio", "9:16"),
        "seconds": (int(round(_dur["seconds"])) if _dur
                    else fmt.get("target_seconds_per_episode") or None),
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
        "text_provider": ("ark" if ((cfg.get("manju_drama") or {}).get("text_provider")
                                     if (cfg.get("manju_drama") or {}).get("flow") == "manju10"
                                     else (cfg.get("product_drama") or {}).get("text_provider")) == "siliconflow"
                          else ((cfg.get("manju_drama") or {}).get("text_provider")
                                if (cfg.get("manju_drama") or {}).get("flow") == "manju10"
                                else (cfg.get("product_drama") or {}).get("text_provider")) or ""),
        "text_provider_notice": ("原选硅基流动已下线，已回落火山方舟 DeepSeek"
                                 if (cfg.get("product_drama") or {}).get("text_provider") == "siliconflow" else ""),
        "text_models": settings.text_channel_options(),
        "llm_model": settings.text_model_label(
            prefer=(((cfg.get("manju_drama") or {}).get("text_provider")
                     if (cfg.get("manju_drama") or {}).get("flow") == "manju10"
                     else (cfg.get("product_drama") or {}).get("text_provider"))
                    or None)),
        "llm_fallback_model": settings.text_fallback_label(),
        "note": cfg.get("note", "") or "",
        "owner": cfg.get("owner", "") or "",  # 空 = 存量项目，归管理员
        "form": p.form(),
        "product_drama": p.product_drama(),
        "manju_drama": p.manju_drama(),
        # 第二季标签（列表/卡片轻量字段）：第N季·关联自 名称（ID）
        "season_label": manju_season.season_label(p.manju_drama()),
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
    st4 = pd_assets.assets_status(p, ep)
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
PD_PRICE_PER_SECOND = pd_video.VIDEO_MODELS[PD_MODEL]["price_per_second"][PD_RESOLUTION]
PD_MODEL_MSG = (f"商品短剧只支持 Muse ¥0 与 Seedance 2.5 480P ¥{PD_PRICE_PER_SECOND:.2f}/s，"
                "已移除 Wan3/HappyWan/Seedance 2.0/H3 与 720P")


def _is_drama10(p) -> bool:
    return (p.product_drama() or {}).get("flow") == "drama10"


def _is_manju10(p) -> bool:
    return (p.manju_drama() or {}).get("flow") == "manju10"


def _five_step_label(p) -> str:
    return "漫剧" if _is_manju10(p) else "商品短剧"


def _studio_model(cfg: dict) -> str:
    """顶部选择器当前值：Muse 套=muse；drama10 付费=target_model；其余按 provider。"""
    if (cfg.get("generation_suite") or "") == "muse":
        return "muse"
    pd_cfg = cfg.get("product_drama") if isinstance(cfg.get("product_drama"), dict) else {}
    mj_cfg = cfg.get("manju_drama") if isinstance(cfg.get("manju_drama"), dict) else {}
    if pd_cfg.get("flow") == "drama10" or mj_cfg.get("flow") == "manju10":
        # 五步（商品/漫剧）旧选择自动回退 Seedance 2.5 480P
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
    manju10 = _is_manju10(p)
    five = drama10 or manju10
    label = _five_step_label(p)
    if five and model not in ("muse", PD_MODEL):
        raise HTTPException(
            400, f"{label}只支持 Muse ¥0 与 Seedance 2.5 480P "
                 f"¥{PD_PRICE_PER_SECOND:.2f}/s，已移除 "
                 "Wan3/HappyWan/Seedance 2.0/H3 与 720P"
                 f"（收到 {model}，未切换）")
    if model in ("happywan", "seedance", "seedance-2.5") and not five:
        raise HTTPException(
            400, f"{model} 仅五步流程（商品短剧/漫剧）可选"
                 "（段提示词/段生产通道）")

    def _set_target(updates):
        if manju10:
            p.set_manju_drama(updates)
        elif drama10:
            p.set_product_drama(updates)

    if model == "muse":
        node_layer.set_project_suite(p, "muse")
        if five:
            # ③规格同步 Seedance 2.5 480P，旧 target/720P 一并回退
            _set_target({"target_model": PD_MODEL,
                         "resolution": PD_RESOLUTION})
    elif model == "wan3":
        node_layer.set_project_suite(p, "api", "wan3")
        if five:
            _set_target({"target_model": "wan3"})
    elif model == "h3":
        node_layer.set_project_suite(p, "api", "minimax-h3")
        if five:
            _set_target({"target_model": "h3"})
    else:
        node_layer.set_project_suite(p, "api")
        if manju10:
            p.set_manju_drama({"target_model": model,
                               "resolution": PD_RESOLUTION})
        else:
            p.set_product_drama({"target_model": model,
                                 **({"resolution": PD_RESOLUTION}
                                    if drama10 else {})})
    cfg = json.loads(p.config_path.read_text(encoding="utf-8"))
    target = ((p.manju_drama() or {}) if manju10
              else (p.product_drama() or {})).get("target_model") or ""
    return {"model": model, "suite": cfg.get("generation_suite") or "",
            "provider": node_layer.project_provider(p),
            "target_model": target,
            "llm_model": settings.text_model_label()}


def _require_admin(request: Request) -> dict:
    user = _current_user(request)
    if not user:
        raise HTTPException(401, "未登录")
    if user["role"] != "admin":
        raise HTTPException(403, "只有管理员能管理账号")
    return user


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


def _node_call(fn):
    try:
        return fn()
    except node_layer.ConflictError as e:
        raise HTTPException(409, str(e))
    except node_layer.NodeError as e:
        raise HTTPException(400, str(e))
    except MediaError as e:
        raise HTTPException(400, str(e))
