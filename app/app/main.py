"""FastAPI 入口：健康检查 + 项目/文档接口 + 阶段运行（后台任务）+ 前端页面。

当前进度（对照《开发计划.md》§8）：
- write / assets / storyboard 三阶段已接真实引擎（M0-0.4 通过）；
- 视频生产（M0-0.5 H3 单镜）尚未接入：/api/health 返回 video_enabled=False，
  前端据此把「生产」步锁住——全部接口都不会触发计费调用。
"""
from __future__ import annotations

import base64
import json
import secrets
import threading
import time
import uuid
from pathlib import Path

from fastapi import FastAPI, File, HTTPException, UploadFile
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel

from .checker import run_check
from .config import settings
from .engine import ORDER, run_stage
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

app = FastAPI(title="AI 视频与漫剧平台", version="0.2.0")


def _prune_jobs() -> None:
    """JOBS 只增不清理会随长期运行无限增长；每次提交新任务前清一次。"""
    now = time.time()
    for jid in [k for k, v in JOBS.items() if v.get("finished") and now - v["finished"] > JOB_TTL]:
        JOBS.pop(jid, None)
    while len(JOBS) > JOB_MAX:
        JOBS.pop(next(iter(JOBS)), None)


@app.middleware("http")
async def basic_auth(request, call_next):
    """Basic 认证：设置了 ADMIN_PASSWORD 才启用（对外暴露隧道/局域网时必须开）。"""
    password = settings.admin_password
    if not password:
        return await call_next(request)
    header = request.headers.get("authorization", "")
    if header.startswith("Basic "):
        try:
            raw = base64.b64decode(header[6:]).decode("utf-8", "replace")
            _user, _, given = raw.partition(":")
        except Exception:  # noqa: BLE001 —— 头部损坏按未认证处理
            given = ""
        if secrets.compare_digest(given, password):
            return await call_next(request)
    return Response(status_code=401, headers={"WWW-Authenticate": 'Basic realm="ai-video", charset="UTF-8"'})


class ProjectIn(BaseModel):
    """新建项目入参：id 即目录名（projects/<id>/），aspect 与目标时长写进 short-drama.json。"""
    id: str
    title: str
    aspect: str = "9:16"
    target_seconds: int | None = 22


class DocIn(BaseModel):
    """文档写回入参：整篇内容覆盖写。字段级白名单写回（起点/终点/运镜/台词 + mtime 比对）是 M1-1.4 计划。"""
    content: str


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
        "video_enabled": False,          # M0-0.5 未接；界面据此把生产步锁住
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


@app.get("/legacy")
def legacy():
    """仓库根的原型页（未注入适配层，仅供对照）。"""
    return FileResponse(LEGACY, media_type="text/html")


# 前端静态资源挂在根路径（index.html 用相对路径引 styles.css / app.js）；
# 显式 API 路由在上面注册，优先匹配。Basic 认证中间件对静态资源同样生效。
app.mount("/", StaticFiles(directory=WEB, html=True), name="web")
