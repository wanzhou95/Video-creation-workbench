"""项目/阶段/produce router（架构拆分第 6c 步自 main.py 逐字搬出）：项目 CRUD/
回收站/文档读写/资产场景/jobs 流/费用看板/阶段运行/运行锁/produce 预览批量/
配音生图锚点/edit/media jobs，民宿/漫剧/商品共用。main 在原注册位置
include_router，路由顺序不变；公共助手从 web_common import，_node_call 亦在
web_common。付费确认闸门逻辑零改动。"""
from __future__ import annotations

import json
import re
import shutil
import threading
import time
import uuid
from datetime import date, datetime
from pathlib import Path

from fastapi import APIRouter, Body, File, HTTPException, Request, UploadFile
from fastapi.responses import FileResponse, StreamingResponse
from pydantic import BaseModel

from .checker import run_check
from .config import settings
from .edit import edit_preview, edit_render
from .engine import run_stage
from .jobs import JOBS
from .skills import STAGES
from .media import (MediaError, active_model, active_provider, collect_shot,
                    get_job, list_jobs, parse_shots, price_for, provider_ready,
                    run_image, run_shot, run_voice)
from .project import Project, list_projects, parse_scene_registry, unregistered_photos
from . import nodes as node_layer
from . import styles
from . import pd_common, pd_segments  # 拆分7a/7b直引
from . import manju_season
from .web_common import (ALLOWED_FORMS, ALLOWED_IMAGE_EXT, CANCEL_FORCE_SEC,
    LEGACY_MANJU_FORMS,
    DocIn, MAX_UPLOAD_BYTES, PD_MODEL, PD_RESOLUTION, ProduceIn, ProjectIn,
    ProjectPatch, _COMIC_KEYS, _JOB_CANCEL, _MANJU_NEW_KEYS, _PRODUCT_KEYS,
    _TERMINAL,
    _acquire_lock, _auth_user, _can_access, _doc_path, _download_name,
    _lock_busy_error, _lock_holder, _meta, _node_call, _paid_allowed, _project,
    _project_lock_key, _prune_jobs, _release_lock, _require_paid, _visible_pids)

router = APIRouter()


@router.get("/api/projects")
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
        "manju" if any(k in f for k in _COMIC_KEYS + _MANJU_NEW_KEYS) else "minsu"
    base = f"{prefix}_{date.today():%Y%m%d}"
    taken = {d.name for d in settings.projects_root.iterdir()} \
        if settings.projects_root.exists() else set()
    n = 1
    while f"{base}_{n}" in taken:
        n += 1
    return f"{base}_{n}"


@router.get("/api/projects/suggest-id")
def suggest_project_id(form: str = ""):
    """新建项目表单预填的默认 ID（可改）；只建议不占位，提交时再校验防重。"""
    return {"id": _suggest_project_id(form)}


@router.post("/api/projects", status_code=201)
def create_project(body: ProjectIn, request: Request):
    """新建项目：vendor 的 project_tool.py init + EP001 骨架 + 实景目录。"""
    pid = body.id.strip()
    if (body.form or "") in LEGACY_MANJU_FORMS:
        raise HTTPException(400, "旧漫剧流程已下线：漫剧现在只有新五步，请用「漫剧新流程」类型新建")
    if body.form and body.form not in ALLOWED_FORMS:
        raise HTTPException(400, f"未知 form: {body.form}")
    if not _PROJECT_ID_RE.match(pid):
        raise HTTPException(400, "项目 ID 只能用英文/数字/下划线/短横线，且不能以符号开头")
    if (settings.projects_root / pid).exists():
        raise HTTPException(409, f"项目 ID「{pid}」已存在，换一个")
    # 漫剧第二季关联：建目录前先校验来源（不存在/非 manju10/
    # 他人项目明确报错，不建半成品）；不选 = 普通新建零变化
    inherit_id = (body.inherit_from_project_id or "").strip()
    inherit_src = None
    creator = _auth_user(request) or {}
    if inherit_id:
        if not any(k in (body.form or "") for k in _MANJU_NEW_KEYS):
            raise HTTPException(
                400, "关联原项目（第二季）只适用于漫剧新流程项目，"
                     "请先把工作室类型选为「漫剧新流程」")
        if inherit_id == pid:
            raise HTTPException(400, "不能关联自己作为原项目，未新建项目")
        src_root = settings.projects_root / inherit_id
        inherit_src = (Project(src_root)
                       if _PROJECT_ID_RE.match(inherit_id)
                       and (src_root / "short-drama.json").exists()
                       else None)
        try:
            manju_season.validate_source(
                inherit_src, username=creator.get("username") or "",
                role=creator.get("role") or "", source_id=inherit_id)
        except manju_season.SeasonError as e:
            raise HTTPException(400, str(e))
    root = settings.projects_root / pid
    created = False
    try:
        p = Project.init(root, title=body.title, aspect=body.aspect, target_seconds=body.target_seconds)
        created = True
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
        if any(k in (body.form or "") for k in _MANJU_NEW_KEYS):
            # 漫剧新项目进新五步；
            # 手动时长默认空，留空按选中集实际（分集清单估算），不设默认秒数
            manju_cfg = {"flow": "manju10",
                         "target_seconds": body.target_seconds or None,
                         "target_seconds_manual": bool(body.target_seconds),
                         "selected_episodes": []}
            if inherit_src is not None:
                # 继承复制人物表/设定图/画风/世界观文档并记来源；
                # 原文版本窗口空起步（默认不带剧本），失败整体回滚
                manju_cfg.update(manju_season.inherit(inherit_src, p))
            p.set_manju_drama(manju_cfg)
    except FileExistsError:
        raise HTTPException(409, "项目已存在")
    except manju_season.SeasonError as e:
        if created and root.exists():
            shutil.rmtree(root, ignore_errors=True)
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001 —— init 失败原因（多为目录权限/名称非法）原样透出
        if inherit_src is not None and created and root.exists():
            # 关联新建任一步失败回滚新建目录，不留残项目
            shutil.rmtree(root, ignore_errors=True)
        raise HTTPException(500, str(e))
    return _meta(p)


@router.patch("/api/projects/{pid}")
def patch_project(pid: str, body: ProjectPatch):
    """改项目基础信息：标题 / 画幅 / 目标时长 / 备注 / 工作室类型(form)。"""
    p = _project(pid)
    if body.form is not None and body.form not in ALLOWED_FORMS \
            and body.form != p.form():
        # 存量旧 form 原样保留可改标题等；改成旧 form 或未知 form 一律拒绝
        if body.form in LEGACY_MANJU_FORMS:
            raise HTTPException(400, "旧漫剧流程已下线：不能改成旧漫剧类型，漫剧请用「漫剧新流程」")
        raise HTTPException(400, f"未知 form: {body.form}")
    # 显式传 target_seconds=null = 清空目标时长；未传该字段则保持不变
    p.update_basic(title=body.title, aspect=body.aspect, target_seconds=body.target_seconds,
                   note=body.note, form=body.form,
                   clear_target_seconds=("target_seconds" in body.model_fields_set
                                         and body.target_seconds is None))
    if body.form and any(k in body.form for k in _MANJU_NEW_KEYS) \
            and (p.manju_drama() or {}).get("flow") != "manju10":
        # 显式把类型改成漫剧新流程才写新流程标识
        p.set_manju_drama({"flow": "manju10", "selected_episodes": []})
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
    mj_cfg = cfg.get("manju_drama") if isinstance(cfg.get("manju_drama"), dict) else {}
    return {"trash_id": d.name, "id": pid,
            "form": str(cfg.get("form") or ""),
            "flow": str(pd_cfg.get("flow") or mj_cfg.get("flow") or ""),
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


@router.post("/api/projects/{pid}/delete")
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
    children = manju_season.linked_children(
        list_projects(), pid, username=user.get("username") or "",
        role=user.get("role") or "")
    return {"ok": True, "id": pid, "trash_id": dest.name,
            "recoverable": True, "linked_seasons": children,
            "delete_impact": manju_season.delete_impact_text(children)}


@router.get("/api/project-trash")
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


@router.post("/api/project-trash/{trash_id}/restore")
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


@router.post("/api/project-trash/{trash_id}/purge")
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


@router.get("/api/projects/{pid}")
def project_detail(pid: str):
    """单个项目概要（项目页头 / 步骤条状态 / form）。"""
    meta = _meta(_project(pid))
    meta["form"] = _project(pid).form()
    return meta


@router.put("/api/projects/{pid}/form")
def set_project_form(pid: str, form: str):
    """设置项目 form（实拍 / 商品短剧 / 漫剧新流程 等）。旧漫剧 form 已下线。"""
    p = _project(pid)
    if form in LEGACY_MANJU_FORMS:
        raise HTTPException(400, "旧漫剧流程已下线：漫剧现在只有新五步，请用「漫剧新流程」")
    if form not in ALLOWED_FORMS:
        raise HTTPException(400, f"未知 form: {form}（合法值: {', '.join(ALLOWED_FORMS)}）")
    p.set_form(form)
    is_comic = any(cf in form for cf in _COMIC_KEYS)
    is_product = any(pf in form for pf in _PRODUCT_KEYS)
    return {"pid": pid, "form": form, "is_comic": is_comic, "is_product": is_product}


@router.get("/api/projects/{pid}/docs/{name:path}")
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


@router.put("/api/projects/{pid}/docs/{name:path}")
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
        _old_n = len(pd_segments.parse_segment_prompts(
            f.read_text(encoding="utf-8", errors="replace"))["segments"])
        _new_n = len(pd_segments.parse_segment_prompts(
            body.content)["segments"])
        if _old_n and (_new_n == 0 or _new_n * 2 < _old_n):
            raise HTTPException(
                400, f"保存已拦截：③现行 {_old_n} 段，新内容只解析出 "
                     f"{_new_n} 段，疑似内容残缺，覆盖会让⑤已生成段对不上。"
                     "请刷新页面确认③全文后再保存；确要换整篇请走③上传导入。")
        pd_common._backup_doc_version(p, f)
    f.write_text(body.content, encoding="utf-8")
    return {"ok": True, "name": name, "size": f.stat().st_size,
            "mtime": int(f.stat().st_mtime), "note": "字段级写回（白名单）"}


@router.get("/api/projects/{pid}/assets")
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


@router.get("/api/projects/{pid}/scenes")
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


@router.get("/api/projects/{pid}/assets/{name}")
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


@router.post("/api/projects/{pid}/assets", status_code=201)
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
        _prefer = ((p.manju_drama() or {}).get("text_provider")
                   if stage in ("manju-adapt", "manju-segments")
                   else (p.product_drama() or {}).get("text_provider")) or None
        r = run_stage(p, ep, stage, brief, marketing=True,
                      client=_LLM.from_settings(settings, prefer=_prefer,
                                                account=p.owner()),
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
            if r.ok and stage == "manju-adapt":
                # ②完成即合并跨集共享人物表（新增/冲突明示落报告）
                try:
                    import re as _re
                    from . import manju_adapt as _ma
                    _ma.sync_shared_character_table(
                        p, int(_re.sub(r"\D", "", ep) or 0))
                except Exception:  # noqa: BLE001 合并失败不改生成结论，页面可手动合并
                    pass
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


@router.get("/api/jobs/{jid}/stream")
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


def _cost_environment(request: Request) -> str:
    """成本账本环境：APP_ENV 优先，未设按端口（8001 测试/8000 线上）。"""
    if settings.app_env in ("dev", "online"):
        return settings.app_env
    port = request.url.port
    return "dev" if port == 8001 else "online" if port == 8000 else ""


def _cost_scope_label(title: str, pid: str) -> str:
    """顶栏成本 label 带 ID，同名项目可区分（团2教训）。"""
    return f"本项目成本（{title}（{pid}））" if title != pid \
        else f"本项目成本（{pid}）"


@router.get("/api/costs")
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
        cfg = {}
        try:
            cfg = json.loads(real[pid].config_path.read_text(encoding="utf-8"))
            title = cfg.get("title") or pid
        except Exception:  # noqa: BLE001 标题读不到用 pid，不编造
            pass
        scope = {"type": "project", "pid": pid, "title": title,
                 "label": _cost_scope_label(title, pid)}
    else:
        pids = set(real) if visible is None else (set(real) & visible)
        scope = {"type": "all", "pid": None, "title": None,
                 "label": "全部项目成本合计"}
    agg = cost_ledger.project_costs(pids, days=days)
    env = _cost_environment(request)
    scope["environment"] = env
    notes = ["账本为提交时估算价，实际扣费以平台流水为准",
             "按项目累计（不滚动）；pending 不计入总价；"
             "文本按实际 token 估算（方舟 DeepSeek 高峰/空闲价，缓存命中按命中价、与未命中分开计）"]
    if env == "dev":
        notes.append("测试环境账本，与线上不互通（快照只同步项目文件，"
                     "不复制账本；此处数字不是线上成本）")
    if pid and agg["categories"]["video"]["count"]:
        # ③坏/0段时视频费是历史累计：明示上下文，不隐藏不清零
        try:
            _form = str((cfg.get("creator_authority") or {})
                        .get("production_profile", {})
                        .get("choices", {}).get("form") or "")
            if cfg.get("product_drama") or "商品" in _form:
                _segs = pd_common.load_segments(
                    real[pid].root, "EP001")["segments"]
                if not _segs:
                    notes.append("现行③解析 0 段：视频费用为历史生成累计"
                                 "（含已保留/对不上段），不是当前⑤的费用")
        except Exception:  # noqa: BLE001 段解析失败不阻断成本显示
            pass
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

    if stage == "manju-adapt":
        if (p.manju_drama() or {}).get("flow") != "manju10":
            return "该项目不是漫剧新流程项目，②改编剧本只对漫剧新流程开放"
        import re as _re
        _episode = int(_re.sub(r"\D", "", ep) or 0)
        _selected = (p.manju_drama() or {}).get("selected_episodes") or []
        if _episode not in _selected:
            return (f"{ep} 未在①勾选（已勾选 {_selected or '无'}）："
                    "先回①分集清单勾选 1–2 集，再生成②")
        from . import manju_adapt as _ma
        try:
            _ma.prepare_episode(p, _episode)  # 切片落本集目录作生成输入
        except ValueError as e:
            return str(e)
        return None
    if stage == "manju-segments":
        import re as _re
        from . import manju_segments as _ms
        # ②未完成/未勾选/非新流程明确报错引导，不建任务不计费
        return _ms.adapt_gate_error(
            p, int(_re.sub(r"\D", "", ep) or 0))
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


@router.post("/api/projects/{pid}/run/{stage}", status_code=202)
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
                 "model": settings.text_model_label(
                     prefer=((p.manju_drama() or {}).get("text_provider")
                             if stage in ("manju-adapt", "manju-segments")
                             else (p.product_drama() or {}).get(
                                 "text_provider")) or None),
                 "suite": "api",
                 "started": time.time(), "pid": pid}
    threading.Thread(target=_run_job, args=(jid, pid, ep, stage, instruction), daemon=True).start()
    return JOBS[jid]


@router.get("/api/jobs/{jid}")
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


@router.get("/api/projects/{pid}/run-lock")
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


@router.post("/api/projects/{pid}/run-lock/cancel")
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


@router.post("/api/projects/{pid}/check")
def check_project(pid: str, ep: str = "EP001"):
    """真实软门禁：vendor 的 creator_markdown_check.py（--partial）+ 平台时长规则（4–15 整数秒）。"""
    p = _project(pid)
    ep_dir = p.ep_dir(ep)
    if not ep_dir.exists():
        raise HTTPException(404, "该集目录不存在，请先跑过剧本/分镜阶段")
    r = run_check(ep_dir, p.root, partial=True,
                  duration_range=(settings.video_duration_min, settings.video_duration_max))
    return {"ok": r.ok, "output": r.output, "errors": r.errors}


@router.get("/api/projects/{pid}/produce/preview")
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


@router.post("/api/projects/{pid}/produce/run", status_code=202)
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


@router.post("/api/projects/{pid}/produce/run-batch", status_code=202)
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


@router.post("/api/projects/{pid}/produce/voice", status_code=202)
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


@router.post("/api/projects/{pid}/produce/image", status_code=202)
def produce_image(pid: str, body: ImageIn, request: Request, ep: str = "EP001"):
    """单张出图（原配置套）。Muse 套走 /produce/anchors 建队列任务，不调计费 API。"""
    p = _project(pid)
    if node_layer.effective_suite(p, ep) == "muse":
        raise HTTPException(400, "当前是 Muse 套：锚点出图请走建 Muse 出图任务（巡检生成回写），不调付费生图 API")
    _require_paid(request)
    if not body.confirm:
        raise HTTPException(400, "花钱闸门：必须显式 confirm=true 才会发起计费调用")
    _img_prov = (body.provider or settings.image_provider or "volcengine").strip().lower()
    if _img_prov == "volcengine":
        from . import key_pool
        _global = (settings.ark_api_key
                   if settings.volcengine_image_configured else "")
        if not key_pool.configured(p.owner(), "ark", _global):
            raise HTTPException(400, "火山方舟 key 不可用：全局 ARK_API_KEY 未填"
                                     "且项目主人未指派方舟 key（或全局回落已关闭），"
                                     "请联系管理员指派")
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


@router.get("/api/projects/{pid}/produce/anchors")
def produce_anchors(pid: str, ep: str = "EP001"):
    """出图锚点清单：套件/画幅/登记与任务状态（生产页按钮数据源，只读）。"""
    return node_layer.anchor_status(_project(pid), ep)


@router.post("/api/projects/{pid}/produce/anchors", status_code=202)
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


@router.get("/api/projects/{pid}/edit/preview")
def edit_pre(pid: str, ep: str = "EP001"):
    """拼接预览（只读）：分镜顺序 × 镜头 mp4 现状 + 缺镜清单 + ffmpeg 可用性。"""
    p = _project(pid)
    try:
        return edit_preview(p, ep)
    except MediaError as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/edit/run", status_code=202)
def edit_run(pid: str, ep: str = "EP001"):
    """拼接成片（后台线程）：免费、无计费，但走同一把项目锁（同一项目串行）。"""
    p = _project(pid)
    _prune_jobs()
    jid = uuid.uuid4().hex[:12]
    JOBS[jid] = {"id": jid, "kind": "edit", "stage": "edit", "episode": ep,
                 "status": "running", "started": time.time(), "pid": pid}
    threading.Thread(target=_edit_job, args=(jid, pid, ep), daemon=True).start()
    return JOBS[jid]


@router.get("/api/media/jobs")
def media_jobs(request: Request, pid: str | None = None):
    """媒体任务列表（= 成本流水）：普通用户只看自己项目的。"""
    visible = _visible_pids(_auth_user(request) or {})
    if pid and visible is not None and pid not in visible:
        raise HTTPException(404, "项目不存在")
    rows = list_jobs(pid)
    if visible is not None:
        rows = [r for r in rows if r.get("pid") in visible]
    return rows


@router.post("/api/media/jobs/{jid}/collect", status_code=202)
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
