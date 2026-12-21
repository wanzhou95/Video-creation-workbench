"""节点素材库层（架构拆分第5d步自 nodes.py 尾段逐字搬入）：素材库聚合/上传/音频/
素材引用推断与引用/草稿箱软删除恢复，及 Muse 回写视频登记。

nodes.py 保留转发层（16名，含 MATERIAL_UPLOAD_LIMITS 同一 dict 对象，
monkeypatch setitem 仍有效）。本模块对 nodes 残余（资产登记/段树/NodeError
等13名）只用函数内延迟 import 回引，顶层不互引、无循环；effective_suite/
register_asset 未搬、素材段亦未调用，其 patch 目标不变。
"""
from __future__ import annotations

import json
import shutil
import time
import uuid
from pathlib import Path

from . import media
from .project import Project


# ---- 第四期：素材库 / 音频聚合 / 草稿箱（软删除可恢复）----

_MEDIA_EXT = {".png": "image", ".jpg": "image", ".jpeg": "image", ".webp": "image",
              ".mp4": "video", ".mov": "video", ".webm": "video",
              ".mp3": "audio", ".wav": "audio", ".m4a": "audio"}


def _register_muse_video(p: Project, ep: str, t: dict) -> None:
    """Muse 回写视频确认选定后登记进段目录 v<n>（复制，源文件保留），并选定该版。"""
    from .nodes import _ensure_segments, _save_segments, _scan_versions
    node_id = (t.get("node") or {}).get("id", "")
    src = p.root / (t.get("target") or {}).get("path", "")
    if not src.is_file():
        return
    segs = _ensure_segments(p, ep)
    entry = next((s for s in segs if s["seg"] == node_id or node_id in s.get("shots", [])), None)
    if not entry:
        return
    if any(v.get("task_id") == t["task_id"] for v in entry.get("versions", [])):
        return
    version = max([v["version"] for v in _scan_versions(p, ep, entry)], default=0) + 1
    d = p.ep_dir(ep) / "视频" / entry["seg"]
    d.mkdir(parents=True, exist_ok=True)
    target = d / f"v{version}.mp4"
    if src.resolve() != target.resolve():
        shutil.copyfile(src, target)
    tail = media.extract_tail_frame(target)
    entry.setdefault("versions", []).append(
        {"version": version, "path": target.relative_to(p.root).as_posix(),
         "source": "muse", "suite": "muse", "task_id": t["task_id"],
         "tail_frame": tail.relative_to(p.root).as_posix() if tail else ""})
    entry["selected_version"] = version
    entry["stale"] = False
    for s in segs:
        if s.get("chain_prev") == entry["seg"]:
            s["stale"] = True
    _save_segments(p, ep, segs)
    t["segment_version"] = {"seg": entry["seg"], "version": version,
                            "path": target.relative_to(p.root).as_posix()}


def list_materials(p: Project) -> list[dict]:
    """素材库聚合：登记资产 + 各集制作成果/段版本文件（图片/视频/音频），可引用到节点。"""
    from .nodes import list_assets
    out, seen = [], set()
    for a in list_assets(p):
        out.append({**a, "kind": "image", "pid": p.root.name, "origin": "asset"})
        seen.add(a.get("path"))
    for base in [p.root / "素材库", p.root / "设定集", p.root / "剧集", p.root / "输入"]:
        if not base.exists():
            continue
        for f in sorted(base.rglob("*")):
            if not f.is_file() or f.suffix.lower() not in _MEDIA_EXT:
                continue
            rel = f.relative_to(p.root).as_posix()
            if rel in seen or ".muse-tasks" in rel or "_尾帧" in f.name \
                    or "参考视频" in rel:
                continue
            seen.add(rel)
            # 疑似错图标记（不删文件）：旧锚点按钮把 IMG-* 图出到制作成果/图片，
            # 未登记进设定集的这类文件多为修复前 MiniMax 误出，标注待用户处理。
            suspect = ("制作成果/图片/" in rel and f.stem.startswith("IMG-"))
            out.append({"kind": _MEDIA_EXT[f.suffix.lower()], "pid": p.root.name,
                        "name": f.stem, "path": rel,
                        "origin": "upload" if rel.startswith("素材库/") else "file",
                        "size": f.stat().st_size, "updated_at": f.stat().st_mtime,
                        "suspect": suspect,
                        "suspect_reason": "未登记的旧锚点出图（修复前误出可能），疑似错图待处理" if suspect else ""})
    return out


MATERIAL_UPLOAD_LIMITS = {"image": 30 * 1024 * 1024, "audio": 30 * 1024 * 1024,
                          "video": 200 * 1024 * 1024}
MATERIAL_UPLOAD_MAX_FILES = 100


def upload_materials(p: Project, files: list[tuple[str, bytes]]) -> dict:
    """素材库批量上传（只收图片）：落项目 素材库/ 目录，③清单出来后按同名/词干自动关联④。

    保留原文件名（只取 basename 防路径穿越，非法字符替换），重名自动
    加 _2/_3 后缀不覆盖。逐个校验类型/大小，单个失败不中断整批，
    saved/failed 分开返回；上传后 list_materials 立即可见（④素材库
    弹窗与节点素材库同源）。
    """
    from .nodes import NodeError
    if not files:
        raise NodeError("没有选择文件")
    if len(files) > MATERIAL_UPLOAD_MAX_FILES:
        raise NodeError(f"一次最多上传 {MATERIAL_UPLOAD_MAX_FILES} 个文件，"
                        f"本次 {len(files)} 个，请分批上传")
    d = p.root / "素材库"
    d.mkdir(parents=True, exist_ok=True)
    saved, failed = [], []
    for raw_name, data in files:
        name = Path(raw_name or "").name.strip()
        name = "".join(c if c not in '<>:"/\\|?*' and ord(c) >= 32 else "_"
                       for c in name)
        ext = Path(name).suffix.lower()
        kind = _MEDIA_EXT.get(ext)
        if not name or kind != "image":
            failed.append({"name": raw_name or "(无文件名)",
                           "error": "素材库只收图片（png/jpg/jpeg/webp），"
                                    "视频/音频不支持，已跳过"})
            continue
        if not data:
            failed.append({"name": name, "error": "文件为空"})
            continue
        limit = MATERIAL_UPLOAD_LIMITS[kind]
        if len(data) > limit:
            failed.append({"name": name,
                           "error": f"文件过大（{kind} 单文件上限 "
                                    f"{limit // 1024 // 1024}MB）"})
            continue
        stem, suffix = Path(name).stem or "素材", Path(name).suffix
        target, n = d / name, 2
        while target.exists():
            target = d / f"{stem}_{n}{suffix}"
            n += 1
        target.write_bytes(data)
        saved.append({"name": target.name, "kind": kind,
                      "path": target.relative_to(p.root).as_posix(),
                      "size": len(data), "renamed": target.name != name})
    return {"saved": saved, "failed": failed,
            "saved_count": len(saved), "failed_count": len(failed)}


def list_audio(p: Project) -> list[dict]:
    """音频聚合：配音产物文件 + media_jobs 配音记录（含版本/来源套），供试听。"""
    jobs = {}
    try:
        for j in media.list_jobs(p.root.name):
            if j.get("node_type") == "audio" or "speech" in (j.get("provider") or ""):
                jobs[str(j.get("output_path") or "")] = j
    except Exception:  # noqa: BLE001
        pass
    out = []
    for m in list_materials(p):
        if m["kind"] != "audio":
            continue
        j = jobs.get(str(p.root / m["path"]), {})
        out.append({**m, "version": j.get("version"), "suite": j.get("suite") or j.get("provider", ""),
                    "status": j.get("status", ""), "node_id": j.get("node_id", "")})
    return out


def infer_material_reference(source: Project, path: str) -> dict:
    """按来源推断引用登记类别/名称/槽位：已登记资产 > 设定集路径 > IMG 标签。
    人物图（IMG-CHAR/SHEET/EXPRESSIONS/CLOSEUP/OUTFIT）绝不默认成场景。"""
    from .nodes import list_assets
    stem = Path(path).stem
    for a in list_assets(source):
        if a.get("path") == path:
            return {"category": a["category"], "name": a["name"],
                    "character": a.get("character", ""), "look": a.get("look", ""),
                    "slot": a.get("slot", ""), "inferred_from": "已登记资产 " + a.get("ref", "")}
    parts = Path(path).parts
    if "人物" in parts:
        i = parts.index("人物")
        name = parts[i + 1] if i + 1 < len(parts) else stem
        slot = ("turnaround" if "SHEET" in stem else "expression" if "EXPRESSIONS" in stem
                else "closeup" if "CLOSEUP" in stem else "look" if "造型" in parts else "identity")
        return {"category": "character", "name": name, "character": "", "look": "",
                "slot": slot, "inferred_from": "设定集/人物 路径"}
    if "场景" in parts:
        i = parts.index("场景")
        return {"category": "scene", "name": parts[i + 1] if i + 1 < len(parts) else stem,
                "character": "", "look": "", "slot": "", "inferred_from": "设定集/场景 路径"}
    if "道具" in parts:
        i = parts.index("道具")
        return {"category": "prop", "name": parts[i + 1] if i + 1 < len(parts) else stem,
                "character": "", "look": "", "slot": "", "inferred_from": "设定集/道具 路径"}
    up = stem.upper()
    if "-CHAR-" in up or "SHEET" in up or "EXPRESSIONS" in up or "CLOSEUP" in up or "OUTFIT" in up:
        slot = ("turnaround" if "SHEET" in up else "expression" if "EXPRESSIONS" in up
                else "closeup" if "CLOSEUP" in up else "look" if "OUTFIT" in up else "identity")
        chars = [a["name"] for a in list_assets(source) if a["category"] == "character"]
        return {"category": "character", "name": chars[0] if len(set(chars)) == 1 else stem,
                "character": "", "look": "", "slot": slot,
                "inferred_from": "IMG 人物锚点标签"}
    if "-SCENE-" in up:
        return {"category": "scene", "name": stem, "character": "", "look": "",
                "slot": "", "inferred_from": "IMG 场景锚点标签"}
    if "-PROP-" in up:
        return {"category": "prop", "name": stem, "character": "", "look": "",
                "slot": "", "inferred_from": "IMG 道具锚点标签"}
    return {"category": "prop", "name": stem, "character": "", "look": "",
            "slot": "", "inferred_from": "无法推断，默认道具（可在确认框改）"}


def _reference_appears_in(category: str, locked: bool) -> list[str]:
    base = {"character": ["人物保存区", "图片创作（角色）"],
            "scene": ["图片创作（场景）"], "prop": ["图片创作（道具）"],
            "product": ["图片创作（商品）"]}.get(category, ["图片创作"])
    return base + (["分镜/视频生成提及人名时自动挂载（已锁定）"] if locked and category == "character"
                   else ["锁定后分镜/视频生成可自动挂载"] if category == "character"
                   else ["分镜参考图可选挂载"])


def preview_material_reference(p: Project, *, source: Project, path: str,
                               category: str = "", name: str = "", character: str = "",
                               look: str = "", slot: str = "", locked: bool = False) -> dict:
    """引用确认框预览：推断类别/登记名/REF 编号/去向，不落盘。"""
    from .nodes import ASSET_CATEGORIES, NodeError, _IMG_EXT, _REF_PREFIX, list_assets
    src = source.root / path
    if not src.is_file() or src.suffix.lower() not in _IMG_EXT:
        raise NodeError(f"素材不存在或不是图片: {path}")
    inf = infer_material_reference(source, path)
    cat = category or inf["category"]
    if cat not in ASSET_CATEGORIES:
        raise NodeError(f"未知资产类别: {cat}")
    nm = name or inf["name"]
    sl = slot or (inf["slot"] if cat == inf["category"] else "")
    assets = list_assets(p)
    existing = next((a for a in assets if (a["category"], a["name"], a.get("character", ""),
                     a.get("look", ""), a.get("slot", "")) ==
                     (cat, nm, character or inf["character"], look or inf["look"], sl)), None)
    ref = existing["ref"] if existing else \
        f"{_REF_PREFIX[cat]}-{sum(1 for a in assets if a['category'] == cat) + 1:02d}"
    return {"source_path": path, "category": cat, "name": nm, "slot": sl,
            "character": character or inf["character"], "look": look or inf["look"],
            "ref_preview": ref, "existing": bool(existing), "locked": locked,
            "inferred_from": inf["inferred_from"],
            "appears_in": _reference_appears_in(cat, locked)}


def reference_material(p: Project, *, source: Project, path: str, category: str = "",
                       name: str = "", character: str = "", look: str = "",
                       slot: str = "", locked: bool = False) -> dict:
    """把素材库图片引用登记为三层资产：类别缺省按来源推断（人物图不默认场景）。"""
    from .nodes import _save_registry, list_assets, upload_asset
    pv = preview_material_reference(p, source=source, path=path, category=category,
                                    name=name, character=character, look=look,
                                    slot=slot, locked=locked)
    src = source.root / path
    entry = upload_asset(p, src.read_bytes(), src.name, category=pv["category"],
                         name=pv["name"], character=pv["character"], look=pv["look"],
                         slot=pv["slot"])
    if locked and not entry.get("locked"):
        assets = list_assets(p)
        for a in assets:
            if a["ref"] == entry["ref"]:
                a["locked"] = True
                entry = a
        _save_registry(p, assets)
    return {**entry, "appears_in": pv["appears_in"], "source_path": path}


def _trash_registry(p: Project) -> Path:
    return p.root / ".trash" / "trash.json"


def list_trash(p: Project) -> list[dict]:
    f = _trash_registry(p)
    if not f.exists():
        return []
    try:
        return json.loads(f.read_text(encoding="utf-8")).get("items", [])
    except ValueError:
        return []


def _save_trash(p: Project, items: list[dict]) -> None:
    f = _trash_registry(p)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps({"items": items}, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def trash_delete(p: Project, *, kind: str, ep: str = "EP001", ref: str = "",
                 seg: str = "", version: int = 0) -> dict:
    """软删除进草稿箱：asset(按ref) / video_version(集段版本) / segment(整段)。文件移入 .trash 可恢复。"""
    from .nodes import NodeError, _find_seg, _save_registry, _save_segments, _scan_versions, list_assets
    tid = f"TR-{uuid.uuid4().hex[:8]}"
    store = p.root / ".trash" / "files" / tid
    store.mkdir(parents=True, exist_ok=True)
    item = {"id": tid, "kind": kind, "ep": ep, "ref": ref, "seg": seg,
            "version": version, "deleted_at": time.time(), "snapshot": {}}
    if kind == "asset":
        assets = list_assets(p)
        entry = next((a for a in assets if a["ref"] == ref), None)
        if not entry:
            raise NodeError(f"资产不存在: {ref}")
        src = p.root / entry["path"]
        if src.is_file():
            shutil.move(str(src), str(store / src.name))
            item["stored"] = (store / src.name).relative_to(p.root).as_posix()
        item["snapshot"] = {"asset": entry}
        _save_registry(p, [a for a in assets if a["ref"] != ref])
    elif kind == "video_version":
        segs, entry = _find_seg(p, ep, seg)
        ver = next((v for v in _scan_versions(p, ep, entry) if v["version"] == version), None)
        if not ver or not ver["exists"]:
            raise NodeError(f"版本不存在: {seg} v{version}")
        src = p.root / ver["path"]
        shutil.move(str(src), str(store / src.name))
        item["stored"] = (store / src.name).relative_to(p.root).as_posix()
        item["snapshot"] = {"version_rec": {k: ver[k] for k in
                            ("version", "path", "source", "suite") if k in ver},
                            "was_selected": entry.get("selected_version") == version}
        entry["versions"] = [v for v in entry.get("versions", []) if v["version"] != version]
        if entry.get("selected_version") == version:
            entry["selected_version"] = None
        _save_segments(p, ep, segs)
    elif kind == "segment":
        segs, entry = _find_seg(p, ep, seg)
        d = p.ep_dir(ep) / "视频" / seg
        if d.exists():
            shutil.move(str(d), str(store / seg))
            item["stored"] = (store / seg).relative_to(p.root).as_posix()
        item["snapshot"] = {"segment": entry}
        _save_segments(p, ep, [s for s in segs if s["seg"] != seg])
    else:
        raise NodeError(f"未知删除类型: {kind}")
    items = list_trash(p)
    items.append(item)
    _save_trash(p, items)
    return item


def trash_restore(p: Project, trash_id: str) -> dict:
    from .nodes import NodeError, _find_seg, _load_segments, _save_registry, _save_segments, _seg_sort_key, list_assets
    items = list_trash(p)
    item = next((i for i in items if i["id"] == trash_id), None)
    if not item:
        raise NodeError(f"草稿箱条目不存在: {trash_id}")
    stored = p.root / item["stored"] if item.get("stored") else None
    if item["kind"] == "asset":
        entry = item["snapshot"]["asset"]
        dest = p.root / entry["path"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        if stored and stored.is_file():
            shutil.move(str(stored), str(dest))
        assets = [a for a in list_assets(p) if a["ref"] != entry["ref"]]
        assets.append(entry)
        _save_registry(p, assets)
    elif item["kind"] == "video_version":
        segs, entry = _find_seg(p, item["ep"], item["seg"])
        rec = item["snapshot"]["version_rec"]
        dest = p.root / rec["path"]
        dest.parent.mkdir(parents=True, exist_ok=True)
        if stored and stored.is_file():
            shutil.move(str(stored), str(dest))
        if not any(v["version"] == rec["version"] for v in entry.get("versions", [])):
            entry.setdefault("versions", []).append(rec)
        if item["snapshot"].get("was_selected"):
            entry["selected_version"] = rec["version"]
        _save_segments(p, item["ep"], segs)
    elif item["kind"] == "segment":
        entry = item["snapshot"]["segment"]
        dest = p.ep_dir(item["ep"]) / "视频" / item["seg"]
        if stored and stored.exists() and not dest.exists():
            dest.parent.mkdir(parents=True, exist_ok=True)
            shutil.move(str(stored), str(dest))
        segs = _load_segments(p, item["ep"])
        if not any(s["seg"] == item["seg"] for s in segs):
            segs.append(entry)
            segs.sort(key=lambda s: _seg_sort_key(s["seg"]))
            _save_segments(p, item["ep"], segs)
    _save_trash(p, [i for i in items if i["id"] != trash_id])
    return {"ok": True, "restored": trash_id, "kind": item["kind"]}
