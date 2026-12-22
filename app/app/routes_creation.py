"""创作页 router（架构拆分第 6e 步自 main.py 逐字搬出）：capabilities +
创作页独立视频/图片生成（Muse ¥0 / 付费模型，预览→确认计费）+ 作品挂项目。
main 在原注册位置 include_router，路由顺序不变；公共助手从 web_common import。
账号隔离与付费确认闸门逻辑零改动。"""
from __future__ import annotations

import json

from fastapi import APIRouter, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import create_video
from .project import list_projects
from .web_common import (MAX_UPLOAD_BYTES, _auth_user, _can_access, _paid_allowed,
    _project, _require_paid)

router = APIRouter()


@router.get("/api/capabilities")

def get_capabilities(request: Request):
    """供应商能力矩阵（前端下拉/灰化）：视频模式、图片/配音供应商与模型、单价。
    Seedream configured 按登录账号 key 池指派判断。"""
    from .media import capabilities
    _u = _auth_user(request) or {}
    return capabilities(_u.get("username"))


# ---- 创作页独立视频生成（Muse ¥0 / 付费模型，预览→确认计费）----
class CreatePreviewIn(BaseModel):
    prompt: str = ""
    model: str = "muse"
    mode: str = "text_to_video"
    duration: float = 10
    aspect: str = "16:9"
    resolution: str = ""
    image_count: int = 0


@router.get("/api/create-video/models")
def create_video_models(request: Request):
    _u = _auth_user(request) or {}
    return create_video.models_payload(_u.get("username"))


@router.post("/api/create-video/preview")
def create_video_preview(body: CreatePreviewIn, request: Request):
    try:
        out = create_video.preview(
            account=(_auth_user(request) or {}).get("username"),
            prompt=body.prompt, model=body.model, mode=body.mode,
                                   duration=body.duration, aspect=body.aspect,
                                   resolution=body.resolution,
                                   image_count=body.image_count)
    except ValueError as e:
        raise HTTPException(400, str(e))
    out["paid_allowed"] = _paid_allowed(_auth_user(request))
    return out


@router.get("/api/create-video/records")
def create_video_records(request: Request, kind: str = ""):
    return create_video.list_records(_auth_user(request) or {}, kind=kind)


@router.post("/api/create-video/records", status_code=201)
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


@router.post("/api/create-video/records/{rid}/confirm")
def create_video_confirm(rid: str, request: Request):
    _gate_creation_record(request, rid)
    try:
        return create_video.confirm_record(_auth_user(request) or {}, rid)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/create-video/records/{rid}/retry")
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


@router.post("/api/create-video/records/{rid}/regenerate")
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


@router.delete("/api/create-video/records/{rid}")
def create_video_delete(rid: str, request: Request):
    try:
        return create_video.delete_record(_auth_user(request) or {}, rid)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/create-video/records/{rid}/file")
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


@router.get("/api/create-image/models")
def create_image_models(request: Request):
    _u = _auth_user(request) or {}
    return create_video.image_models_payload(_u.get("username"))


@router.post("/api/create-image/preview")
def create_image_preview(body: CreateImagePreviewIn, request: Request):
    try:
        out = create_video.preview_image(
            account=(_auth_user(request) or {}).get("username"),
            prompt=body.prompt, model=body.model,
                                         mode=body.mode, aspect=body.aspect,
                                         image_count=body.image_count)
    except ValueError as e:
        raise HTTPException(400, str(e))
    out["paid_allowed"] = _paid_allowed(_auth_user(request))
    return out


@router.post("/api/create-image/records", status_code=201)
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


@router.get("/api/create/attach-options")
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


@router.post("/api/create-video/records/{rid}/attach")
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
