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
import secrets
import threading
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .checker import run_check
from .config import settings
from .edit import edit_preview, edit_render
from .engine import ORDER, run_stage
from .media import (MediaError, collect_shot, get_job, init_db, list_jobs,
                    parse_shots, price_for, run_shot)
from .project import Project, list_projects

APP_DIR = Path(__file__).resolve().parent.parent          # .../app
WEB = APP_DIR / "web"                                      # 前端静态目录（build_web.py 产物）
LEGACY = APP_DIR.parent / "index.html"                     # 仓库根的原型页（原样保留一份入口）

# 一集内允许读写的文档；「卖点 / 场景登记」在 输入/ 下，其余五份在 剧集/<EP>/ 下
EP_DOCS = ("剧本.md", "视觉设定.md", "分镜.md", "图片提示词.md", "视频提示词.md", "剪辑单.md")
INPUT_DOCS = {"卖点": "输入/卖点.md", "场景登记": "输入/场景登记.md"}

# 实景照片上传限制：格式白名单 + 单张大小上限（边界防护，防呆不防库）
ALLOWED_IMAGE_EXT = {".jpg", ".jpeg", ".png", ".webp"}
MAX_UPLOAD_BYTES = 30 * 1024 * 1024

# 阶段任务表（内存）：jid -> 状态/轮数/token/校验输出。进程重启即丢，M1 再落库续跑。
JOBS: dict[str, dict] = {}
_LOCKS: dict[str, threading.Lock] = {}   # 每个项目一把锁：同一项目同时只跑一个阶段
JOB_TTL = 1800        # 已结束任务保留 30 分钟，过期清理
JOB_MAX = 200         # 内存任务条数上限，超限先淘汰最早的

# Cookie session（单管理员：只有 1 个 session token，写在 app_data_dir / session.json）
_SESSION_FILE = settings.app_data_dir / "session.json"
SESSION_TTL = 7 * 24 * 3600   # 7 天

app = FastAPI(title="AI 视频与漫剧平台", version="0.3.0")
init_db()   # 媒体任务库（= 任务表 + 成本流水），首次启动建表


def _load_session() -> dict:
    """读 session.json；文件不存在 / 过期返回 {}。"""
    try:
        if _SESSION_FILE.exists():
            s = json.loads(_SESSION_FILE.read_text(encoding="utf-8"))
            if time.time() - s.get("created_at", 0) < SESSION_TTL:
                return s
    except Exception:
        pass
    return {}


def _save_session(token: str) -> None:
    _SESSION_FILE.parent.mkdir(parents=True, exist_ok=True)
    _SESSION_FILE.write_text(
        json.dumps({"token": token, "created_at": time.time()}, ensure_ascii=False),
        encoding="utf-8")


def _check_session(request) -> bool:
    """cookie session token 校验。没有 token → 没登录（BasicAuth 兜底已在 middleware）。"""
    cookie = request.cookies.get("ai_video_session")
    if not cookie:
        return False
    s = _load_session()
    return bool(s) and secrets.compare_digest(s["token"], cookie)


def _prune_jobs() -> None:
    """JOBS 只增不清理会随长期运行无限增长；每次提交新任务前清一次。"""
    now = time.time()
    for jid in [k for k, v in JOBS.items() if v.get("finished") and now - v["finished"] > JOB_TTL]:
        JOBS.pop(jid, None)
    while len(JOBS) > JOB_MAX:
        JOBS.pop(next(iter(JOBS)), None)


@app.middleware("http")
async def basic_auth(request, call_next):
    """认证链路（三级）：
    1) cookie session → 有 token 直接过；
    2) BasicAuth header → 对外隧道/局域网时用；
    3) ADMIN_PASSWORD 根本没设 → 本地开发免登放行（返回 X-Auth: none 给前端展示「未设密码」）。

    任何 /api/session、/api/login、静态资源（/adapter.js /demo-data.js / 首页 HTML）不拦——没登录
    时前端照样能开；只有 ADMIN_PASSWORD 设了才拦截未认证 API 写操作。
    """
    path = request.url.path
    # 免认证白名单
    if path in ("/api/session", "/api/login", "/api/health") or path.startswith("/static/") \
            or path.endswith((".html", ".js", ".css", ".svg", ".ico", ".png", ".jpg")) \
            or path == "/":
        return await call_next(request)

    password = settings.admin_password
    if not password:
        # 没设密码 → 免登，前端知道这一点（靠 health / admin_password_configured=false）
        return await call_next(request)

    # 有密码但已 session 过 → 放行
    if _check_session(request):
        return await call_next(request)

    # BasicAuth 兜底
    header = request.headers.get("authorization", "")
    if header.startswith("Basic "):
        try:
            raw = base64.b64decode(header[6:]).decode("utf-8", "replace")
            _user, _, given = raw.partition(":")
        except Exception:  # noqa: BLE001
            given = ""
        if secrets.compare_digest(given, password):
            return await call_next(request)

    # 都没过 → 401
    if path.startswith("/api/"):
        return Response(status_code=401,
                        headers={"WWW-Authenticate": 'Basic realm="ai-video", charset="UTF-8"'},
                        content=json.dumps({"detail": "未登录"}).encode("utf-8"))
    # 非 API（比如直接开首页）→ 返回登录 HTML 让前端接管
    return Response(status_code=401, content=b"login_required", media_type="text/plain")


class ProjectIn(BaseModel):
    """新建项目入参：id 即目录名（projects/<id>/），aspect 与目标时长写进 short-drama.json。"""
    id: str
    title: str
    aspect: str = "9:16"
    target_seconds: int | None = 22


class DocIn(BaseModel):
    """文档写回入参：整篇内容覆盖写。字段级白名单写回（起点/终点/运镜/台词 + mtime 比对）是 M1-1.4 计划。"""
    content: str


class ProduceIn(BaseModel):
    """生产入参：confirm 必须显式为 true——这是花钱闸门的最后一道闩（缺省 false 直接 400）。"""
    shot: str
    confirm: bool = False


def _project(pid: str) -> Project:
    """按 id 取项目；目录下必须有 short-drama.json 才算合法项目，防路径穿越。"""
    root = (settings.projects_root / pid).resolve()
    if not (root / "short-drama.json").exists():
        raise HTTPException(404, "项目不存在")
    return Project(root)


def _doc_path(p: Project, name: str, ep: str = "EP001") -> Path:
    """把文档名解析成真实路径：输入类文档在 输入/，剧集类在 剧集/<ep>/。"""
    if name in INPUT_DOCS:
        return p.resolve(INPUT_DOCS[name])
    if name in EP_DOCS:
        return p.ep_dir(ep) / name
    raise HTTPException(404, f"未知文档: {name}")


def _meta(p: Project) -> dict:
    """项目概要：配置 + 各文档存在性 + 分镜数。前端首页卡片与项目页头都用它。"""
    cfg = json.loads(p.config_path.read_text(encoding="utf-8"))
    fmt = cfg.get("format", {})
    eps = [d.name for d in (p.root / "剧集").iterdir() if d.is_dir()] if (p.root / "剧集").exists() else []
    ep = sorted(eps)[0] if eps else "EP001"
    docs = []
    for name in EP_DOCS:
        f = p.ep_dir(ep) / name
        docs.append({"name": name, "exists": f.exists(), "size": f.stat().st_size if f.exists() else 0,
                     "mtime": int(f.stat().st_mtime) if f.exists() else 0})
    shots = []
    board = p.ep_dir(ep) / "分镜.md"
    if board.exists():
        shots = [ln[3:].strip() for ln in board.read_text(encoding="utf-8").splitlines() if ln.startswith("## SHOT-")]
    return {
        "id": p.root.name,
        "title": cfg.get("title", p.root.name),
        "aspect": fmt.get("aspect_ratio", "9:16"),
        "seconds": fmt.get("target_seconds_per_episode"),
        "prompt_language": fmt.get("prompt_language", "en"),
        "episode": ep,
        "docs": docs,
        "shot_count": len(shots),
    }


@app.get("/api/health")
def health():
    """自检：给前端/CLI 看配置是否齐、阶段清单、视频适配就绪度。不触碰任何密钥明文。"""
    return {
        "ok": True,
        "llm_configured": bool(settings.llm_api_key),
        "llm_model": settings.llm_model,
        "llm_fallback_model": settings.llm_fallback_model or None,
        "skills_root_exists": settings.skills_root.exists(),
        "projects_root": str(settings.projects_root),
        "stages": list(ORDER),
        "video_enabled": bool(settings.minimax_configured and settings.minimax_video_model),
        "admin_password_configured": bool(settings.admin_password),
        "session_ttl_days": SESSION_TTL // 86400,
        # 媒体适配层已接（M0-0.5 代码就绪）：True 只代表「可生产」，真正发起计费仍要过 /produce 闸门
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
            "wan3": {"model": None, "adapter": None, "note": "produce 未内置，走挂图计划"},
        },
    }


@app.get("/api/session")
def get_session(request: Request):
    """当前登录状态：设了密码且 session 有效 → 已登录；没设密码 → always true（本地免登）。"""
    password = settings.admin_password
    if not password:
        return {"authed": True, "reason": "no_password_set"}
    return {"authed": _check_session(request), "reason": "cookie"}


class LoginIn(BaseModel):
    password: str


@app.post("/api/login")
def login(body: LoginIn, response: Response):
    """密码登录：成功写 cookie session token。ADMIN_PASSWORD 没设时永远返回 200（免登）。"""
    password = settings.admin_password
    if not password:
        return {"ok": True, "note": "未设置 ADMIN_PASSWORD，本地开发免登"}
    if not secrets.compare_digest(body.password, password):
        raise HTTPException(401, "密码错误")
    token = secrets.token_urlsafe(32)
    _save_session(token)
    response.set_cookie("ai_video_session", token, httponly=True, samesite="lax",
                        max_age=SESSION_TTL)
    return {"ok": True}


@app.post("/api/logout")
def logout(response: Response):
    """登出：删 cookie + session.json。"""
    response.delete_cookie("ai_video_session")
    try:
        if _SESSION_FILE.exists():
            _SESSION_FILE.unlink()
    except Exception:  # noqa: BLE001
        pass
    return {"ok": True}


@app.get("/api/projects")
def projects():
    """项目列表（首页卡片）。"""
    return [_meta(p) for p in list_projects()]


@app.post("/api/projects", status_code=201)
def create_project(body: ProjectIn):
    """新建项目：vendor 的 project_tool.py init + EP001 骨架 + 实景目录。"""
    root = settings.projects_root / body.id
    try:
        p = Project.init(root, title=body.title, aspect=body.aspect, target_seconds=body.target_seconds)
        p.scaffold_episode("EP001", title=body.title)
        (p.input_dir() / "实景").mkdir(exist_ok=True)
    except FileExistsError:
        raise HTTPException(409, "项目已存在")
    except Exception as e:  # noqa: BLE001 —— init 失败原因（多为目录权限/名称非法）原样透出
        raise HTTPException(500, str(e))
    return _meta(p)


@app.get("/api/projects/{pid}")
def project_detail(pid: str):
    """单个项目概要（项目页头 / 步骤条状态）。"""
    return _meta(_project(pid))


@app.get("/api/projects/{pid}/docs/{name}")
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


@app.put("/api/projects/{pid}/docs/{name}")
def write_doc(pid: str, name: str, body: DocIn, ep: str = "EP001"):
    """整篇覆盖写回（用户手工编辑卖点/场景登记/分镜微调都走这里）。"""
    p = _project(pid)
    f = _doc_path(p, name, ep)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(body.content, encoding="utf-8")
    return {"ok": True, "name": name, "size": f.stat().st_size}


@app.get("/api/projects/{pid}/assets")
def list_assets(pid: str):
    """实景照片清单（输入/实景/ 下的文件）。"""
    p = _project(pid)
    d = p.input_dir() / "实景"
    if not d.exists():
        return []
    return [{"name": f.name, "size": f.stat().st_size, "url": f"/api/projects/{pid}/assets/{f.name}"}
            for f in sorted(d.iterdir()) if f.is_file()]


@app.get("/api/projects/{pid}/assets/{name}")
def get_asset(pid: str, name: str):
    """按文件名取一张实景照片。"""
    p = _project(pid)
    f = p.input_dir() / "实景" / name
    if not f.exists() or not f.is_file():
        raise HTTPException(404, "素材不存在")
    return FileResponse(f)


@app.post("/api/projects/{pid}/assets", status_code=201)
async def upload_assets(pid: str, files: list[UploadFile] = File(...)):
    """批量上传实景照片：格式白名单 + 单张大小上限；同名覆盖。"""
    p = _project(pid)
    d = p.input_dir() / "实景"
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


def _run_job(jid: str, pid: str, ep: str, stage: str):
    """后台线程体：真正跑阶段引擎。项目级互斥锁保证同一项目同时只有一个阶段在写文档。"""
    job = JOBS[jid]
    p = Project(settings.projects_root / pid)
    lock = _LOCKS.setdefault(str(p.root), threading.Lock())
    if not lock.acquire(blocking=False):
        job.update(status="error", error="该项目已有阶段在运行，请稍后再试", finished=time.time())
        return
    try:
        brief_file = p.resolve("输入/卖点.md")
        brief = brief_file.read_text(encoding="utf-8") if brief_file.exists() else ""
        r = run_stage(p, ep, stage, brief, marketing=True,
                      duration_range=(settings.video_duration_min, settings.video_duration_max)
                      if stage == "storyboard" else None)
        # 只回传最近 12 条日志给前端展示；完整日志在 CLI 模式才落 .engine-<stage>.log
        job.update(status="done", ok=r.ok, turns=r.turns, tokens=r.usage,
                   check_output=r.check_output, log=r.log[-12:], finished=time.time())
    except Exception as e:  # noqa: BLE001 —— 线程内异常必须落到 job，否则前端轮询永远 running
        job.update(status="error", error=f"{type(e).__name__}: {e}", finished=time.time())
    finally:
        lock.release()


@app.post("/api/projects/{pid}/run/{stage}", status_code=202)
def run_stage_api(pid: str, stage: str, ep: str = "EP001"):
    """提交一个阶段任务（后台线程跑），返回 jid 供前端轮询 /api/jobs/{jid}。"""
    if stage not in ORDER:
        raise HTTPException(400, f"未知阶段: {stage}")
    _project(pid)
    _prune_jobs()
    jid = uuid.uuid4().hex[:12]
    JOBS[jid] = {"id": jid, "stage": stage, "episode": ep, "status": "running",
                 "started": time.time(), "pid": pid}
    threading.Thread(target=_run_job, args=(jid, pid, ep, stage), daemon=True).start()
    return JOBS[jid]


@app.get("/api/jobs/{jid}")
def job_status(jid: str):
    """阶段任务轮询：运行中附 elapsed 秒数；结束后附 ok/turns/tokens/check_output。"""
    job = JOBS.get(jid)
    if not job:
        raise HTTPException(404, "任务不存在")
    out = dict(job)
    if job["status"] == "running":
        out["elapsed"] = round(time.time() - job["started"], 1)
    return out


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
def produce_preview(pid: str, ep: str = "EP001"):
    """花钱闸门 · 预览：逐镜清单 + 汇总（镜数/秒数/模型/单价/总额/缺图）。只读，不发起任何计费调用。"""
    p = _project(pid)
    try:
        plans = parse_shots(p.ep_dir(ep))
    except MediaError as e:
        raise HTTPException(400, str(e))
    model = (settings.minimax_video_model or "").strip()
    price = price_for(model)
    items = [{
        "shot": pl.shot, "title": pl.title, "seconds": pl.duration,
        "ref_file": pl.ref_path, "ref_pending": pl.ref_pending,
        "ref_exists": bool(pl.ref_path) and (p.root / pl.ref_path).is_file(),
        "ready": (not pl.ref_pending) and (not pl.ref_path or (p.root / pl.ref_path).is_file()) and pl.duration > 0,
    } for pl in plans]
    total_seconds = sum(i["seconds"] for i in items)
    return {
        "model": model or None,
        "resolution": settings.produce_resolution,
        "price_per_second": price,
        "price_note": "单价以平台实时报价为准（官方 768P 0.50 元/秒 · Lite 480P 0.16；未登记模型按 0 显示）",
        "shot_count": len(items),
        "total_seconds": total_seconds,
        "estimated_cost": round(price * total_seconds, 2),
        "shots": items,
        "ready": bool(items) and all(i["ready"] for i in items),
        "video_configured": bool(settings.minimax_configured and model),
    }


@app.post("/api/projects/{pid}/produce/run", status_code=202)
def produce_run(pid: str, body: ProduceIn, ep: str = "EP001"):
    """花钱闸门 · 确认生产单镜：confirm=false 直接 400；过闸后后台线程提交 H3 任务并轮询下载。"""
    if not body.confirm:
        raise HTTPException(400, "花钱闸门：必须显式 confirm=true 才会发起计费调用")
    p = _project(pid)
    if not (settings.minimax_configured and settings.minimax_video_model):
        raise HTTPException(400, "MINIMAX_API_KEY / MINIMAX_VIDEO_MODEL 未配置")
    _prune_jobs()
    jid = uuid.uuid4().hex[:12]
    JOBS[jid] = {"id": jid, "kind": "produce", "stage": "produce", "episode": ep,
                 "status": "running", "started": time.time(), "pid": pid, "shot": body.shot}
    threading.Thread(target=_produce_job, args=(jid, pid, ep, body.shot, None), daemon=True).start()
    return JOBS[jid]


@app.post("/api/projects/{pid}/produce/run-batch", status_code=202)
def produce_run_batch(pid: str, ep: str = "EP001", confirm: bool = False,
                      only_missing: bool = True):
    """花钱闸门 · 批量生产：一次 confirm 后顺序跑整集未出片的镜头。
    only_missing=true（默认）只生产 status!=succeeded 的镜头；false 强制重抽全部。
    返回 batch job + 将要生产的 shots 清单 + 预估总额（只读预览里已算过，这里复算一次避免前后不一致）。"""
    if not confirm:
        raise HTTPException(400, "花钱闸门：必须显式 confirm=true 才会发起计费调用")
    p = _project(pid)
    if not (settings.minimax_configured and settings.minimax_video_model):
        raise HTTPException(400, "MINIMAX_API_KEY / MINIMAX_VIDEO_MODEL 未配置")
    _prune_jobs()

    try:
        plans = parse_shots(p.ep_dir(ep))
    except MediaError as e:
        raise HTTPException(400, str(e))
    model = (settings.minimax_video_model or "").strip()
    price = price_for(model)

    # 已成功的镜头 → 跳过（only_missing=true 时）
    from .media import list_jobs as _lj
    existing_jobs = {}
    for j in _lj(p.root.name):
        if j["ep"] == ep and j["status"] in ("succeeded", "collected"):
            existing_jobs[j["shot"]] = j

    to_run = []
    total_cost = 0.0
    for plan in plans:
        if plan.ref_pending:
            continue   # 待补参考图的跳过（之前单镜已拦）
        if only_missing and plan.shot in existing_jobs:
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
        "resolution": settings.produce_resolution.strip().upper(),
    }
    threading.Thread(target=_batch_produce_job,
                     args=(batch_jid, pid, ep, [s["shot"] for s in to_run]),
                     daemon=True).start()
    return JOBS[batch_jid]


def _batch_produce_job(batch_jid: str, pid: str, ep: str, shots: list[str]) -> None:
    """批量后台线程：顺序生产，每完成一个镜头更新 batch job 的 done 计数。"""
    job = JOBS[batch_jid]
    lock = _LOCKS.setdefault(pid + ":" + ep, threading.Lock())
    if not lock.acquire(blocking=False):
        job["status"] = "blocked"
        job["error"] = "同一项目已有生产任务在跑，稍后再试"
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
                res = run_shot(p, ep=ep, shot=shot)
                JOBS[sub_jid]["status"] = res["status"]
                JOBS[sub_jid]["output_path"] = res.get("output_path")
            except MediaError as e:
                JOBS[sub_jid]["status"] = "failed"
                JOBS[sub_jid]["error"] = str(e)
            finally:
                JOBS[sub_jid]["finished"] = time.time()
                job["done"] = i + 1
                # 简化：batch job 里只记 done/total，不存 shots_status（轮询看 done 即可）
        job["status"] = "done"
        job["finished"] = time.time()
    finally:
        lock.release()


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
def media_jobs(pid: str | None = None):
    """媒体任务列表（= 成本流水）：模型/秒数/单价/金额/状态/远端任务号。"""
    return list_jobs(pid)


@app.post("/api/media/jobs/{jid}/collect", status_code=202)
def media_collect(jid: str):
    """断点续跑：凭远端任务号只查询/下载既有结果，绝不重新提交（不重复扣费）。"""
    if not get_job(jid):
        raise HTTPException(404, "任务不存在")
    _prune_jobs()
    jid2 = uuid.uuid4().hex[:12]
    JOBS[jid2] = {"id": jid2, "kind": "collect", "stage": "collect", "status": "running",
                  "started": time.time(), "media_job_id": jid}
    threading.Thread(target=_collect_job, args=(jid2, jid), daemon=True).start()
    return JOBS[jid2]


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
def get_output(pid: str, name: str):
    """取一个视频 mp4（前端播放 / 下载）：先找单镜目录再找成片目录。"""
    p = _project(pid)
    ep = _meta(p)["episode"]
    for sub in ("视频", "成片"):
        f = p.ep_dir(ep) / "制作成果" / sub / name
        if f.is_file():
            return FileResponse(f, media_type="video/mp4")
    raise HTTPException(404, "视频不存在")


def _produce_job(jid: str, pid: str, ep: str, shot: str, resolution: str | None):
    """后台线程体：跑 media.run_shot。项目级互斥锁与阶段引擎共用（同一项目串行）。"""
    job = JOBS[jid]
    p = Project(settings.projects_root / pid)
    lock = _LOCKS.setdefault(str(p.root), threading.Lock())
    if not lock.acquire(blocking=False):
        job.update(status="error", error="该项目已有任务在运行，请稍后再试", finished=time.time())
        return
    try:
        r = run_shot(p, ep=ep, shot=shot, resolution=resolution)
        job.update(status="done", ok=r["status"] in ("succeeded", "collected"),
                   media_job=r, finished=time.time())
    except MediaError as e:
        job.update(status="error", error=str(e), submitted=e.submitted, finished=time.time())
    except Exception as e:  # noqa: BLE001 —— 线程内异常必须落到 job，否则前端轮询永远 running
        job.update(status="error", error=f"{type(e).__name__}: {e}", finished=time.time())
    finally:
        lock.release()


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
    lock = _LOCKS.setdefault(str(p.root), threading.Lock())
    if not lock.acquire(blocking=False):
        job.update(status="error", error="该项目已有任务在运行，请稍后再试", finished=time.time())
        return
    try:
        r = edit_render(p, ep)
        job.update(status="done", ok=True, edit=r, finished=time.time())
    except MediaError as e:
        job.update(status="error", error=str(e), finished=time.time())
    except Exception as e:  # noqa: BLE001
        job.update(status="error", error=f"{type(e).__name__}: {e}", finished=time.time())
    finally:
        lock.release()


@app.get("/legacy")
def legacy():
    """仓库根的原型页（未注入适配层，仅供对照）。"""
    return FileResponse(LEGACY, media_type="text/html")


# 前端静态资源挂在根路径（index.html 用相对路径引 styles.css / app.js）；
# 显式 API 路由在上面注册，优先匹配。Basic 认证中间件对静态资源同样生效。
app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
