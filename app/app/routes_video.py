"""video/入口页 router（架构拆分第 6e 步自 main.py 逐字搬出）：项目产出清单 +
/video 项目化视频生成接口 + /short、/minsu、/video 单独入口页落地。main 在
原注册位置 include_router，路由顺序不变，静态 mount 仍留 main 最后；公共助手
从 web_common import，CIYUAN_ASPECTS 直引 pd_video。/video 段重启恢复线程仍在
main include 后启动（时机不变）。账号隔离与付费确认闸门逻辑零改动。"""
from __future__ import annotations

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import create_video
from . import video_page
from .pd_video import CIYUAN_ASPECTS
from .web_common import (MAX_UPLOAD_BYTES, WEB, _auth_user, _download_name, _meta,
    _paid_allowed, _project, _require_paid)

router = APIRouter()


@router.get("/api/projects/{pid}/outputs")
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


@router.get("/api/projects/{pid}/outputs/{name}")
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


@router.get("/api/video/models")
def video_models(request: Request):
    # /video 只用 Seedance 2.5（Ciyuan）；其他页面模型列表不受影响
    out = create_video.models_payload()
    out["models"] = {k: v for k, v in out["models"].items()
                     if k == video_page.MODEL}
    out["aspects"] = list(CIYUAN_ASPECTS)
    out["paid_allowed"] = _paid_allowed(_auth_user(request))
    return out


@router.get("/api/video/projects")
def video_projects(request: Request):
    return {"projects": video_page.list_projects(_auth_user(request) or {})}


@router.post("/api/video/projects", status_code=201)
def video_project_create(body: VideoProjectIn, request: Request):
    return _video_call(lambda: video_page.create_project(
        _auth_user(request) or {}, body.title, body.aspect))


@router.get("/api/video/projects/{pid}")
def video_project_detail(pid: str, request: Request):
    return _video_call(lambda: video_page.project_detail(
        _auth_user(request) or {}, pid))


@router.put("/api/video/projects/{pid}")
def video_project_update(pid: str, body: VideoProjectPatch, request: Request):
    return _video_call(lambda: video_page.update_project(
        _auth_user(request) or {}, pid, title=body.title,
        aspect=body.aspect))


@router.post("/api/video/projects/{pid}/delete")
def video_project_delete(pid: str, request: Request):
    return _video_call(lambda: video_page.delete_project(
        _auth_user(request) or {}, pid))


@router.post("/api/video/projects/{pid}/images", status_code=201)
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


@router.put("/api/video/projects/{pid}/images/{name}")
def video_image_rename(pid: str, name: str, body: dict, request: Request):
    return _video_call(lambda: video_page.rename_image(
        _auth_user(request) or {}, pid, name,
        str(body.get("new_name") or "")))


@router.delete("/api/video/projects/{pid}/images/{name}")
def video_image_delete(pid: str, name: str, request: Request):
    return _video_call(lambda: video_page.delete_image(
        _auth_user(request) or {}, pid, name))


@router.get("/api/video/projects/{pid}/images/{name}/file")
def video_image_file(pid: str, name: str, request: Request):
    f = _video_call(lambda: video_page.image_path(
        _auth_user(request) or {}, pid, name))
    return FileResponse(f)


@router.post("/api/video/projects/{pid}/segments/preview")
def video_segment_preview(pid: str, body: VideoSegmentIn, request: Request):
    user = _auth_user(request) or {}
    out = _video_call(lambda: video_page.preview(
        user, pid, prompt=body.prompt, model=body.model,
        duration=body.duration, resolution=body.resolution,
        aspect=body.aspect))
    out["paid_allowed"] = _paid_allowed(user)
    return out


@router.post("/api/video/projects/{pid}/segments", status_code=201)
def video_segment_create(pid: str, body: VideoSegmentIn, request: Request):
    return _video_call(lambda: video_page.create_segment(
        _auth_user(request) or {}, pid, prompt=body.prompt,
        title=body.title, model=body.model, duration=body.duration,
        resolution=body.resolution, aspect=body.aspect))


@router.put("/api/video/projects/{pid}/segments/{sid}")
def video_segment_update(pid: str, sid: str, body: VideoSegmentPatch,
                         request: Request):
    return _video_call(lambda: video_page.update_segment(
        _auth_user(request) or {}, pid, sid, prompt=body.prompt,
        title=body.title, model=body.model, duration=body.duration,
        resolution=body.resolution, aspect=body.aspect))


@router.delete("/api/video/projects/{pid}/segments/{sid}")
def video_segment_delete(pid: str, sid: str, request: Request):
    return _video_call(lambda: video_page.delete_segment(
        _auth_user(request) or {}, pid, sid))


@router.post("/api/video/projects/{pid}/segments/batch-parse")
def video_segments_batch(pid: str, body: VideoBatchIn, request: Request):
    return _video_call(lambda: video_page.batch_parse(
        _auth_user(request) or {}, pid, text=body.text, model=body.model,
        resolution=body.resolution, aspect=body.aspect))


@router.post("/api/video/projects/{pid}/segments/generate-all", status_code=202)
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


@router.post("/api/video/projects/{pid}/segments/{sid}/generate",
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


@router.post("/api/video/projects/{pid}/segments/{sid}/resolve-unknown")
def video_segment_resolve(pid: str, sid: str, request: Request):
    return _video_call(lambda: video_page.resolve_unknown(
        _auth_user(request) or {}, pid, sid))


@router.get("/api/video/projects/{pid}/segments/{sid}/file")
def video_segment_file(pid: str, sid: str, request: Request,
                       download: int = 0):
    f = _video_call(lambda: video_page.segment_file(
        _auth_user(request) or {}, pid, sid))
    return FileResponse(f, media_type="video/mp4",
                        filename=f.name if download else None)


@router.get("/short")
@router.get("/short/")
def short_page():
    """商品短剧独立路由：返回与主页面同一 index.html，前端按 pathname 进
    short 模式（只保留商品短剧工作室）。登录态/账号隔离与主页面共用，
    未登录时页面壳照常下发、API 401 弹应用内登录卡（与 / 一致）。"""
    return FileResponse(WEB / "index.html", media_type="text/html")


@router.get("/minsu")
@router.get("/minsu/")
def minsu_page():
    """民宿独立路由：返回与主页面同一 index.html，前端按 pathname 进
    minsu 模式（只保留民宿工作室）。登录态/账号隔离与主页面共用，
    未登录时页面壳照常下发、API 401 弹应用内登录卡（与 / 一致）。"""
    return FileResponse(WEB / "index.html", media_type="text/html")


@router.get("/manju")
@router.get("/manju/")
def manju_page():
    """漫剧独立路由：返回与主页面同一 index.html，前端按 pathname 进
    manju 模式（只保留漫剧新流程项目）。登录态/账号隔离与主页面共用，
    未登录时页面壳照常下发、API 401 弹应用内登录卡（与 / 一致）。"""
    return FileResponse(WEB / "index.html", media_type="text/html")


@router.get("/video")
@router.get("/video/")
def video_page_route():
    """/video 项目化视频生成独立路由：同一 index.html，前端按 pathname
    进 video 模式（只有项目列表+图片管理+逐段生成）。登录/隔离同主页面。"""
    return FileResponse(WEB / "index.html", media_type="text/html")
