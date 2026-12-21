"""节点/canvas/素材 router（架构拆分第 6d 步自 main.py 逐字搬出）：节点工作台/
Muse 队列/阶段任务/场景 autofill/画风（router）+ 无限画布/Muse 自动开关/
人物保存区/视频工作树/素材库/草稿箱（canvas_router）。两块在 main 中不连续，
main 在各自原注册位置 include_router，路由顺序不变；公共助手从 web_common
import。节点独立操作、队列语义与付费确认闸门逻辑零改动。"""
from __future__ import annotations

import uuid
from pathlib import Path

from fastapi import APIRouter, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse
from pydantic import BaseModel

from . import canvas as canvas_layer
from . import muse_auto
from . import nodes as node_layer
from . import styles
from .project import list_projects
from .skills import STAGES
from .web_common import (ALLOWED_IMAGE_EXT, MAX_UPLOAD_BYTES, _apply_studio_model,
    _auth_user, _can_access, _download_name, _node_call, _paid_allowed, _project,
    _require_paid, _visible_pids)

router = APIRouter()
canvas_router = APIRouter()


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


@router.get("/api/projects/{pid}/nodes")
def get_nodes(pid: str, ep: str = "EP001", request: Request = None):
    """节点聚合：文本/分镜/参考图资产/Muse 任务 + 当前生效双套。"""
    out = node_layer.aggregate(_project(pid), ep)
    out["paid_allowed"] = _paid_allowed(_auth_user(request)) \
        if request is not None else True
    return out


@router.put("/api/projects/{pid}/nodes/text")
def put_node_text(pid: str, body: NodeTextIn, ep: str = "EP001"):
    return _node_call(lambda: node_layer.save_text(_project(pid), ep, body.name, body.content, body.expected_mtime))


@router.put("/api/projects/{pid}/nodes/shot")
def put_node_shot(pid: str, body: NodeShotIn, ep: str = "EP001"):
    return _node_call(lambda: node_layer.save_shot(_project(pid), ep, body.shot, body.fields, body.expected_mtime))


@router.put("/api/projects/{pid}/nodes/suite")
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


@router.post("/api/projects/{pid}/nodes/asset/upload", status_code=201)
async def upload_node_asset(pid: str, file: UploadFile = File(...), category: str = "character",
                            name: str = "", character: str = "", look: str = "", slot: str = ""):
    """参考图节点上传/替换：三层资产落位 + assets.json 登记 REF 与版本。"""
    data = await file.read()
    return _node_call(lambda: node_layer.upload_asset(
        _project(pid), data, file.filename or "upload.png",
        category=category, name=name or Path(file.filename or "asset").stem,
        character=character, look=look, slot=slot))


@router.get("/api/projects/{pid}/nodes/asset/file")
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


@router.post("/api/projects/{pid}/nodes/generate")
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


@router.get("/api/projects/{pid}/muse-tasks")
def get_muse_tasks(pid: str, ep: str = "EP001"):
    """Muse 队列：同步回写状态后返回（含 claimable/blocked_by/stale）。"""
    return node_layer.sync_muse_tasks(_project(pid), ep)


@router.get("/api/projects/{pid}/muse-tasks/next-batch")
def get_muse_next_batch(pid: str, ep: str = "EP001", limit: int = 6):
    return node_layer.next_muse_batch(_project(pid), ep, limit)


@router.get("/api/projects/{pid}/muse-tasks/{task_id}")
def get_muse_task(pid: str, task_id: str, ep: str = "EP001"):
    """单任务清单详情（旁聊 agent 读清单生成；含输入/技能规则/期望输出）。"""
    for t in node_layer.sync_muse_tasks(_project(pid), ep):
        if t["task_id"] == task_id:
            return t
    raise HTTPException(404, f"Muse 任务不存在: {task_id}")


@router.get("/api/projects/{pid}/stage-task/{stage}")
def get_stage_task(pid: str, stage: str, ep: str = "EP001"):
    """某文本阶段最新 Muse 任务状态（阶段页状态条）；无任务返回 task=null。"""
    if stage not in STAGES:
        raise HTTPException(400, f"未知阶段: {stage}")
    return {"stage": stage, "stage_label": node_layer.STAGE_LABELS.get(stage, stage),
            "task": node_layer.stage_task_status(_project(pid), ep, stage)}


@router.post("/api/projects/{pid}/muse-tasks/{task_id}/{action}")
def muse_task_action(pid: str, task_id: str, action: str, ep: str = "EP001",
                     regen_downstream: bool | None = None):
    """队列动作 claim/generating/written_back/release/retry/cancel/fail/confirm。

    confirm 文本阶段时 regen_downstream：true=一键重生下游（建下一阶段任务链），
    false=只确认不重生（下游标记过期），不传=旧行为 auto_next。
    """
    return _node_call(lambda: node_layer.muse_task_action(
        _project(pid), ep, task_id, action, regen_downstream=regen_downstream))


@router.post("/api/projects/{pid}/stages/{stage}/regen-downstream")
def regen_downstream(pid: str, stage: str, ep: str = "EP001"):
    """上游改后一键重生下游：Muse 套建任务链，原配置套返回清单走原流程。"""
    if stage not in STAGES:
        raise HTTPException(400, f"未知阶段: {stage}")
    return _node_call(lambda: node_layer.regen_downstream(_project(pid), ep, stage))


class SceneAutofillIn(BaseModel):
    file: str


@router.post("/api/projects/{pid}/scenes/autofill")
def post_scene_autofill(pid: str, body: SceneAutofillIn):
    """场景登记自动填写：Muse 套建看图任务（巡检回写 JSON 后弹窗自动填入，不自动登记）。"""
    return _node_call(lambda: node_layer.create_scene_autofill(_project(pid), body.file))


@router.get("/api/projects/{pid}/scenes/autofill")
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


@router.get("/api/projects/{pid}/style")
def get_project_style(pid: str, ep: str = "EP001"):
    """画风定版数据源：预设库 + 当前定版（未定版时兼容识别视觉设定已有风格）。"""
    return styles.style_payload(_project(pid), ep)


@router.put("/api/projects/{pid}/style")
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


@router.post("/api/projects/{pid}/style/detect")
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


@router.get("/api/projects/{pid}/style/detect")
def get_style_detect(pid: str, file: str):
    """查画风识别状态：ready 带风格名/提示词块/负面/色彩光影/线条质感。"""
    return _node_call(lambda: node_layer.style_detect_status(_project(pid), file))


# ---- 3.0 无限画布（布局持久化 + 节点生成，数据与节点工作台同源）----
@canvas_router.get("/api/projects/{pid}/canvas")
def get_canvas(pid: str, ep: str = "EP001"):
    return canvas_layer.canvas_data(_project(pid), ep)


class CanvasLayoutIn(BaseModel):
    positions: dict = {}
    edges: list = []
    free_nodes: list = []
    groups: list = []
    viewport: dict = {}


@canvas_router.put("/api/projects/{pid}/canvas/layout")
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


@canvas_router.post("/api/projects/{pid}/canvas/generate")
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


@canvas_router.get("/api/muse-auto")
def get_muse_auto(request: Request):
    """Muse 自动运行开关状态（默认关闭）：开关/巡检间隔/上次巡检/待处理数/最近完成。"""
    return _muse_auto_payload(_auth_user(request) or {})


@canvas_router.put("/api/muse-auto")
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


@canvas_router.get("/api/projects/{pid}/nodes/characters")
def get_characters(pid: str):
    """人物保存区：人物列表（圣经字段/设定图槽位/造型/锁定版），数据在 设定集/人物/。"""
    return node_layer.list_characters(_project(pid))


@canvas_router.put("/api/projects/{pid}/nodes/characters")
def put_character(pid: str, body: CharacterIn):
    """新建/保存人物圣经（识别标记/不变特征/提示词块/固定音色）。"""
    return _node_call(lambda: node_layer.save_character(_project(pid), body.name, body.fields))


@canvas_router.post("/api/projects/{pid}/nodes/asset/lock")
def lock_node_asset(pid: str, ref: str, locked: bool = True):
    """选定锁定/解锁资产；锁定的人物设定图会被分镜/视频生成自动引用。"""
    return _node_call(lambda: node_layer.lock_asset(_project(pid), ref, locked))


@canvas_router.post("/api/projects/{pid}/nodes/select-version")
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


@canvas_router.post("/api/projects/{pid}/nodes/asset/regenerate")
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

@canvas_router.get("/api/projects/{pid}/video-tree")
def get_video_tree(pid: str):
    return node_layer.video_tree(_project(pid))

@canvas_router.post("/api/projects/{pid}/video-tree/segments", status_code=201)
def create_video_segment(pid: str, body: SegmentIn):
    return _node_call(lambda: node_layer.create_segment(
        _project(pid), body.ep, body.seg, body.shots, body.prompt, body.duration, body.insert))

@canvas_router.post("/api/projects/{pid}/video-tree/import", status_code=201)
async def import_video_segment(pid: str, file: UploadFile = File(...), ep: str = "EP001", seg: str = ""):
    data = await file.read()
    return _node_call(lambda: node_layer.import_video(_project(pid), ep, seg, data, file.filename or "import.mp4"))

@canvas_router.post("/api/projects/{pid}/video-tree/select")
def select_video_segment(pid: str, ep: str = "EP001", seg: str = "", version: int = 1):
    return _node_call(lambda: node_layer.select_video_version(_project(pid), ep, seg, version))

@canvas_router.put("/api/projects/{pid}/video-tree/episode-suite")
def put_episode_suite(pid: str, ep: str = "EP001", suite: str = "api"):
    return _node_call(lambda: node_layer.set_episode_suite(_project(pid), ep, suite))

@canvas_router.post("/api/projects/{pid}/video-tree/export-muse")
def export_episode_muse(pid: str, ep: str = "EP001", regenerate: bool = False):
    return _node_call(lambda: node_layer.export_episode_muse(
        _project(pid), ep, regenerate=regenerate))

@canvas_router.post("/api/projects/{pid}/video-tree/keyframe")
def keyframe_segment(pid: str, request: Request, ep: str = "EP001", seg: str = "",
                     action: str = "generate", prompt: str = "",
                     suite: str | None = None, confirm: bool = False):
    p = _project(pid)
    if action in ("generate", "video") and \
            node_layer.effective_suite(p, ep, suite) != "muse":
        _require_paid(request)
    return _node_call(lambda: node_layer.keyframe_action(
        p, ep, seg, action, prompt=prompt, suite=suite, confirm=confirm))

@canvas_router.get("/api/projects/{pid}/video-tree/dialogue")
def get_dialogue_track(pid: str, ep: str = "EP001", seg: str = ""):
    return node_layer.get_dialogue(_project(pid), ep, seg)

@canvas_router.put("/api/projects/{pid}/video-tree/dialogue")
def put_dialogue_track(pid: str, body: DialogueIn):
    return _node_call(lambda: node_layer.save_dialogue(_project(pid), body.ep, body.seg, body.lines))

@canvas_router.post("/api/projects/{pid}/video-tree/dubbing")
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

@canvas_router.get("/api/materials")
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

@canvas_router.get("/api/projects/{pid}/materials")
def get_materials(pid: str):
    return {"materials": node_layer.list_materials(_project(pid)),
            "audio": node_layer.list_audio(_project(pid))}

@canvas_router.post("/api/projects/{pid}/materials/upload", status_code=201)
async def upload_materials(pid: str, files: list[UploadFile] = File(...)):
    """素材库批量上传：落本项目 素材库/ 后聚合可见，③清单同名/词干自动关联④。

    账号隔离由中间件统一校验 pid 归属（他人项目 404）；逐个失败
    不中断整批，saved/failed 分开返回。"""
    payload = [(f.filename or "", await f.read()) for f in files]
    return _node_call(lambda: node_layer.upload_materials(_project(pid), payload))


@canvas_router.post("/api/projects/{pid}/materials/reference", status_code=201)
def reference_material(pid: str, body: MaterialRefIn, request: Request):
    """素材引用到任意节点（跨项目复制登记为三层资产）；源项目无权则 404。"""
    if body.source_pid and not _can_access(_auth_user(request) or {}, body.source_pid):
        raise HTTPException(404, "项目不存在")
    src = _project(body.source_pid) if body.source_pid else _project(pid)
    return _node_call(lambda: node_layer.reference_material(
        _project(pid), source=src, path=body.path, category=body.category,
        name=body.name, character=body.character, look=body.look,
        slot=body.slot, locked=body.locked))

@canvas_router.post("/api/projects/{pid}/materials/reference/preview")
def preview_reference_material(pid: str, body: MaterialRefIn, request: Request):
    """引用确认框预览：推断类别/登记名/REF/去向，不落盘。"""
    if body.source_pid and not _can_access(_auth_user(request) or {}, body.source_pid):
        raise HTTPException(404, "项目不存在")
    src = _project(body.source_pid) if body.source_pid else _project(pid)
    return _node_call(lambda: node_layer.preview_material_reference(
        _project(pid), source=src, path=body.path, category=body.category,
        name=body.name, character=body.character, look=body.look,
        slot=body.slot, locked=body.locked))

@canvas_router.get("/api/projects/{pid}/trash")
def get_trash(pid: str):
    return {"items": node_layer.list_trash(_project(pid))}

@canvas_router.post("/api/projects/{pid}/trash/delete")
def delete_to_trash(pid: str, body: TrashIn):
    return _node_call(lambda: node_layer.trash_delete(
        _project(pid), kind=body.kind, ep=body.ep, ref=body.ref,
        seg=body.seg, version=body.version))

@canvas_router.post("/api/projects/{pid}/trash/{trash_id}/restore")
def restore_trash(pid: str, trash_id: str):
    return _node_call(lambda: node_layer.trash_restore(_project(pid), trash_id))
