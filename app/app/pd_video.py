"""商品短剧⑤段版本登记/选版/状态与下载拼接层（拆分第5a步自 product_drama.py 搬出）。

段版本登记（_SEG_REGISTRY_LOCK/_ACTUAL_SEC_CACHE 单例随段搬，转发层
re-export 同一对象）、选版、segments_status（含保留段 orphan 状态层）、
下载命名/批量下载 zip/拼接，逐字搬运。模型注册表与通道运行留 5b，
故 model_spec/segment_price 与 asset_home/load_segments/resolve_asset_path
五名回引保留函数内延迟 import 防循环；顶层 import
pd_duration/pd_segments/pd_script/pd_assets 单向无循环。
product_drama.py 保留转发层 re-export 本模块全部名字，调用方零改动；
main/pd_auto 经模块属性访问 segments_status/splice_segments，
monkeypatch 转发层仍有效。
"""
from __future__ import annotations

import json
import re
import shutil
import subprocess
import tempfile
import threading
import time
import zipfile
from pathlib import Path

from .pd_assets import (
    asset_skip_files, assets_status, auto_repair_deterministic, optional_mounts,
)
from .pd_duration import (
    _duration_block_reason, _duration_range_block_reason,
    effective_target_seconds, platform_seconds,
)
from .pd_script import _ffmpeg_bin, _run, load_character_table
from .pd_segments import (
    asset_kind, load_script_text, segment_completeness, segment_mount_report,
    speech_rate_report, validate_segments,
)


# ------------------------------------------------------------ ⑤ 段生产
def _seg_registry_path(project_root: Path, ep: str) -> Path:
    return project_root / "剧集" / ep / "段版本.json"


def _load_seg_registry(project_root: Path, ep: str) -> dict:
    f = _seg_registry_path(project_root, ep)
    if not f.is_file():
        return {}
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_seg_registry(project_root: Path, ep: str, reg: dict) -> None:
    f = _seg_registry_path(project_root, ep)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(reg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


_SEG_REGISTRY_LOCK = threading.Lock()  # 并发完成登记串行，防版本表竞态丢版


def register_segment_version(p, ep: str, index: int, path: Path, *,
                             model: str = "", cost: float = 0.0,
                             source: str = "api", select: bool = True,
                             prompt: str = "", instruction: str = "") -> dict:
    with _SEG_REGISTRY_LOCK:
        return _register_segment_version_locked(
            p, ep, index, path, model=model, cost=cost,
            source=source, select=select, prompt=prompt,
            instruction=instruction)


def _register_segment_version_locked(p, ep: str, index: int, path: Path, *,
                                     model: str = "", cost: float = 0.0,
                                     source: str = "api",
                                     select: bool = True, prompt: str = "",
                                     instruction: str = "") -> dict:
    reg = _load_seg_registry(p.root, ep)
    key = str(index)
    entry = reg.setdefault(key, {"versions": [], "selected": 0})
    rel = path.relative_to(p.root).as_posix()
    if not any(v.get("path") == rel for v in entry["versions"]):
        version = len(entry["versions"]) + 1
        entry["versions"].append({"version": version, "path": rel, "model": model,
                                  "cost": cost, "source": source,
                                  "prompt": prompt,
                                  "instruction": (instruction or "").strip(),
                                  "created_at": time.strftime("%Y-%m-%d %H:%M:%S")})
        if select or not entry.get("selected"):
            entry["selected"] = version
    _save_seg_registry(p.root, ep, reg)
    return entry


def select_segment_version(p, ep: str, index: int, version: int) -> dict:
    with _SEG_REGISTRY_LOCK:
        return _select_segment_version_locked(p, ep, index, version)


def _select_segment_version_locked(p, ep: str, index: int,
                                   version: int) -> dict:
    reg = _load_seg_registry(p.root, ep)
    entry = reg.get(str(index))
    # 选版只认版本登记，不要求现行③里还有此段——③变更后保留段
    # 仍可手动选版；但版本文件必须真实存在，防止选到空登记。
    ver = next((v for v in (entry or {}).get("versions") or []
                if v.get("version") == version), None)
    if not entry or ver is None:
        raise ValueError(f"段{index} 没有版本 v{version}")
    if not ver.get("path") or not (p.root / str(ver["path"])).is_file():
        raise ValueError(f"段{index} 版本 v{version} 文件不存在，不能选定")
    entry["selected"] = version
    _save_seg_registry(p.root, ep, reg)
    return entry


_ACTUAL_SEC_CACHE: dict = {}


def _actual_seconds(path: Path) -> float | None:
    """成片实际时长（ffprobe，mtime+size 缓存；读不出返回 None 不阻断段卡）。"""
    try:
        st = path.stat()
    except OSError:
        return None
    key = (str(path), st.st_mtime_ns, st.st_size)
    if key in _ACTUAL_SEC_CACHE:
        return _ACTUAL_SEC_CACHE[key]
    val = None
    exe = shutil.which("ffprobe")
    if exe:
        try:
            r = subprocess.run(
                [exe, "-v", "error", "-show_entries", "format=duration",
                 "-of", "json", str(path)],
                capture_output=True, text=True, timeout=20,
                encoding="utf-8", errors="replace")
            dur = float((json.loads(r.stdout or "{}").get("format") or {})
                        .get("duration") or 0)
            val = round(dur, 2) if dur else None
        except Exception:
            val = None
    _ACTUAL_SEC_CACHE[key] = val
    return val


def segments_selected_done(p, ep: str = "EP001") -> bool:
    """⑤段是否全部选定（轻量判定）：只查段版本登记 selected 对应
    成片文件存在，不跑 segments_status（逐版本 ffprobe 读时长）。
    列表/步骤条/自动化完成判定用它；段卡详情仍走 segments_status。"""
    from .product_drama import load_segments  # 延迟 import 回引残余 IO 助手（拆分第5a步）
    parsed = load_segments(p.root, ep)
    segs = parsed["segments"]
    if not segs:
        return False
    reg = _load_seg_registry(p.root, ep)
    for seg in segs:
        entry = reg.get(str(seg["index"])) or {}
        sel = next((v for v in entry.get("versions") or []
                    if v.get("version") == entry.get("selected")), None)
        if not sel or not sel.get("path") \
                or not (p.root / str(sel["path"])).is_file():
            return False
    return True


def mount_text_description(seg: dict, ref: dict) -> dict:
    """段提示词里该挂载资产的文字描述原文（移除挂载确认框展示）。

    按资产名/文件名词干匹配提示词行；场景首帧泛称不算描述。
    有描述=移除后靠这段文字生成；没有=模型无依据须警告。
    """
    name = str(ref.get("name") or "").strip()
    stem = Path(str(ref.get("file") or "")).stem
    keys = []
    for k in (name, stem):
        k = re.sub(r"^(?:s\d+_|01_|\d+_)", "", k or "").strip()
        # 小牛_老金 这类复合名拆词匹配提示词里的「小牛」
        for part in re.split(r"[_\-·\s]+", k):
            if part and part not in ("场景首帧", "关键道具", "产品图") \
                    and len(part) >= 2 and part not in keys:
                keys.append(part)
    lines = []
    for ln in str(seg.get("prompt") or "").splitlines():
        t = ln.strip().strip("`")
        if not t or "上传素材" in t:
            continue
        if any(k in t for k in keys):
            # 只摘含关键词的句子，避免整段塞进确认框
            for sent in re.split(r"(?<=[。；])", t):
                if any(k in sent for k in keys) and sent.strip():
                    lines.append(sent.strip()[:160])
    lines = list(dict.fromkeys(lines))[:4]
    return {"has_text_description": bool(lines),
            "text_description": "；".join(lines)}


def segments_status(p, ep: str = "EP001", *, model: str | None = None,
                    resolution: str | None = None) -> dict:
    """段卡片数据源：提示词/按序图片/缺图/版本/选版/单段与总价预览。"""
    from .product_drama import (  # 延迟 import 回引残余（拆分第5a步，注册表5b搬入后改直引）
        asset_home, load_segments, model_spec, resolve_asset_path, segment_price)
    _auto = auto_repair_deterministic(p, ep)
    cfg = p.product_drama() or {}
    model = "seedance-2.5"  # 商品短剧固定，旧 target 回退
    spec = model_spec(model)
    resolution = "480P"  # 商品短剧固定档位，旧 720P 回退
    parsed = load_segments(p.root, ep)
    home = asset_home(p.root, ep)
    reg = _load_seg_registry(p.root, ep)
    # Muse 任务状态（段视频任务 node_id=SEG-NN）
    from . import nodes
    task_by_seg: dict[int, dict] = {}
    for t in nodes.list_muse_tasks(p, ep):
        nid = str((t.get("node") or {}).get("id") or "")
        m = re.match(r"SEG-(\d+)$", nid)
        if m and t.get("kind") == "video":
            task_by_seg[int(m.group(1))] = {"task_id": t.get("task_id"),
                                            "status": t.get("status")}
    segments, total = [], 0.0
    dl_selected, dl_missing = [], []
    from . import pd_looks as _looks
    characters = load_character_table(p.root, ep)["characters"]
    mount = segment_mount_report(parsed, characters, model)
    limits = mount["ref_limits"]
    _script = load_script_text(p.root, ep)
    _dur = effective_target_seconds(cfg, _script)
    _comp = segment_completeness(
        parsed, _dur["seconds"], model,
        characters=characters, script_text=_script, duration_source=_dur)
    _speech = speech_rate_report(parsed)
    _dup_indices = {i for g in _comp["duplicate_bodies"]["exact_groups"]
                    for i in g["indices"]}
    _dup_dlg = {i: g for g in _comp["duplicate_dialogues"]["exact_groups"]
                for i in g["indices"]}
    for s in parsed["segments"]:
        uploads = []
        for u in s["uploads"]:
            f = resolve_asset_path(home, u["file"])
            uploads.append({**u, "file": f.name if f.is_file() else u["file"],
                            "exists": f.is_file(),
                            "path": f.relative_to(p.root).as_posix() if f.is_file() else ""})
        # 实际传入参考图：人物换对应造型一张图（三视图+人脸同图锁脸锁服装），
        # 超通道上限按人物>场景>产品>道具舍弃并明确提示；
        # H3 只挂首帧场景图，人物一致性靠文字（卡面警告明示）
        resolved = _looks.resolve_segment_refs(
            s, home=home, project_root=p.root, characters=characters,
            asset_kind_fn=asset_kind,
            max_refs=limits["image"] if model != "h3" else 0)
        # 可选挂载降级：手动移除/④不生成/道具缺图默认降级为文字
        # 描述由视频模型自行生成，不阻断；人物/场景/产品缺图仍
        # 阻断（手动移除需前端风险确认）。移除后 refs 重编号，
        # prompt_submit 里被移除图号换成资产名文字，保留描述。
        _opt_manual = set(optional_mounts(p, ep).get(
            str(s["index"]), []))
        _skip_files = asset_skip_files(p, ep)
        _degraded = []
        _kept_refs = []
        for _r in resolved["refs"]:
            _reason = ""
            if _r["file"] in _opt_manual:
                _reason = "manual"
            elif _r["file"] in _skip_files:
                _reason = "skip_generate"
            elif not _r["exists"] and _r["kind"] == "prop":
                _reason = "prop_missing"
            _r = {**_r, **mount_text_description(s, _r)}
            if _reason:
                _degraded.append({**_r, "reason": _reason})
            else:
                _kept_refs.append(_r)
        for _i, _r in enumerate(_kept_refs, 1):
            _r["n"] = _i
        resolved["refs"] = _kept_refs
        missing = [r["file"] for r in _kept_refs if not r["exists"]]
        _prompt_submit = s.get("prompt") or ""
        for _r in _degraded:
            _label = _r.get("name") or Path(_r["file"]).stem
            _prompt_submit = re.sub(
                r"(?:参考|形象参考|场景参考)?\s*(?:图|图片)\s*"
                + str(_r.get("src_n") or _r.get("n") or "")
                + r"(?:\s*[（(][^）)]*[）)])?",
                _label, _prompt_submit)
        if _degraded:
            _prompt_submit = _prompt_submit.rstrip() + (
                "\n以下道具/素材无参考图，按文字描述自行生成："
                + "、".join((_r.get("name")
                             or Path(_r["file"]).stem)
                            for _r in _degraded) + "。")
        if model == "h3":
            scene_refs = [r for r in resolved["refs"] if r["kind"] == "scene"]
            missing = [r["file"] for r in scene_refs if not r["exists"]]
            if any(r["kind"] == "character" for r in resolved["refs"]):
                resolved["warnings"].append(
                    "H3 只支持首帧驱动：人物图不传入，"
                    "一致性靠提示词文字，换 Wan3/Seedance/Muse 可挂参考图锁脸")
        # 提交时长=③标注时长（小数向上取整，见 platform_seconds），
        # 无标注时长不回落12s：价格按0并在 errors 明示无法生成
        price = segment_price(model, s["duration"] or 0, resolution)
        # 段头/分镜不一致/单段超5–28s硬拦段不进预览总价
        # （批量跳过不扣费，总价口径与可生成段一致）
        if not missing and not _duration_block_reason(s) \
                and not _duration_range_block_reason(s):
            total += price["cost"]
        entry = reg.get(str(s["index"]), {"versions": [], "selected": 0})
        # 下载名按段序补零（EP001_段001_标题_v1.mp4），下载到同一文件夹
        # 按名称排序即播放顺序；内部落盘名 SEG-01_v1.mp4 不动（登记/尾帧引用它）
        versions = [{**v, "download_name": segment_download_name(
            ep, s, v.get("version") or 1,
            Path(str(v.get("path") or "")).suffix or ".mp4",
            total=len(parsed["segments"])),
            "actual_seconds": (_actual_seconds(p.root / str(v.get("path")))
                               if v.get("path") else None)}
            for v in entry["versions"]]
        sel = next((v for v in versions
                    if v["version"] == entry["selected"]), None)
        if sel and (p.root / sel["path"]).is_file():
            dl_selected.append(s["index"])
        else:
            dl_missing.append(s["index"])
        _m = mount["segments"].get(s["index"], {})
        segments.append({**s, "uploads": uploads, "missing": missing,
                         "missing_optional": _degraded,
                         "prompt_submit": _prompt_submit,
                         "duration_out_of_range": bool(
                             _duration_range_block_reason(s)),
                         "duration_range_reason":
                             _duration_range_block_reason(s),
                         "mount_missing": _m.get("missing") or [],
                         "speech": _speech["per_segment"].get(s["index"]),
                         "speech_issues": [x for x in _speech["issues"]
                                           if x["segment"] == s["index"]],
                         "dialogue_chars":
                             (_speech["per_segment"].get(s["index"]) or {})
                             .get("chars", 0),
                         "duplicate_body": s["index"] in _dup_indices,
                         "duplicate_dialogue": s["index"] in _dup_dlg,
                         "duplicate_dialogue_with": (
                             _dup_dlg[s["index"]]["segments"]
                             if s["index"] in _dup_dlg else []),
                         "submit_seconds": platform_seconds(
                             model, s["duration"] or 0),
                         "ref_over_limit": _m.get("over_limit"),
                         "ref_counts": _m.get("ref_counts") or {},
                         "ref_limits": limits,
                         "refs": resolved["refs"],
                         "dropped_refs": [d["file"]
                                          for d in resolved["dropped"]],
                         "ref_warnings": resolved["warnings"],
                         "price": price, "versions": versions,
                         "prompt_history": entry.get("prompt_history") or [],
                         "selected": entry["selected"],
                         "muse_task": task_by_seg.get(s["index"])})
    # ③变更/损坏后登记里有视频但现行③解析不到的段：保留显示，不消失。
    # 单独放 orphan_segments，不混入 segments——生成全部/拼接/批量下载
    # 只认现行③段，对不上段不会被静默提交或拼进成片。
    _parsed_idx = {s["index"] for s in parsed["segments"]}
    orphan_segments = []
    for _k in sorted(reg, key=lambda x: int(x) if str(x).isdigit() else 9999):
        if not str(_k).isdigit() or int(_k) in _parsed_idx:
            continue
        _entry = reg.get(_k) or {}
        _vers = [v for v in (_entry.get("versions") or [])
                 if v.get("path") and (p.root / str(v["path"])).is_file()]
        if not _vers:
            continue
        _idx = int(_k)
        _sel = next((v for v in _vers
                     if v.get("version") == _entry.get("selected")), _vers[-1])
        _fake = {"index": _idx, "title": _entry.get("title") or "已生成视频（③中已无此段）"}
        _versions = [{**v, "download_name": segment_download_name(
            ep, _fake, v.get("version") or 1,
            Path(str(v.get("path") or "")).suffix or ".mp4",
            total=max(len(parsed["segments"]), _idx)),
            "actual_seconds": _actual_seconds(p.root / str(v["path"]))}
            for v in _vers]
        orphan_segments.append({
            "index": _idx, "label": f"段{_idx}", "title": _fake["title"],
            "duration": (_sel.get("duration")
                         or next((v["actual_seconds"] for v in _versions
                                  if v.get("version") == _sel.get("version")),
                                 None) or 0),
            "uploads": [], "missing": [], "refs": [], "prompt": "",
            "prompt_history": _entry.get("prompt_history") or [],
            "versions": _versions, "selected": _entry.get("selected"),
            "orphan": True,
            "orphan_reason": "③已变更，现行③中解析不到此段，已生成视频保留显示",
            "price": {"cost": 0}, "muse_task": task_by_seg.get(_idx)})
    splice_file = (p.ep_dir(ep) / "制作成果" / "成片"
                   / f"{p.root.name}_{ep}_成片.mp4")
    return {"model": model, "model_label": spec["label"], "resolution": resolution,
            "negative": parsed["negative"], "segments": segments,
            "total_seconds": parsed["total_seconds"],
            "completeness": _comp,
            "duration_mismatches": _comp["duration_mismatches"],
            "mount_missing_count": mount["missing_count"],
            "mount_missing_items": mount["missing_items"],
            "ref_over_limit_segments": mount["over_limit_segments"],
            "ref_limits": limits,
            "errors": validate_segments(parsed, model,
                                        characters=characters,
                                        script_text=_script)
                      if segments else [],
            "auto_repaired": _auto,
            "preview_total_cost": round(total, 2),
            "price_estimated": spec["price_estimated"],
            "splice": ({"path": splice_file.relative_to(p.root).as_posix(),
                        "download_name": splice_download_name(p, ep)}
                       if splice_file.is_file() else None),
            "orphan_segments": orphan_segments,
            "orphan_warning": (
                f"③已变更：{len(orphan_segments)} 段已生成视频"
                f"（段{'、'.join(str(s['index']) for s in orphan_segments)}）"
                "与现行③对不上，已保留显示不会消失；请核对③或手动处理，"
                "对不上段已禁用重新生成、拼接不包含它们"
                if orphan_segments else ""),
            "download": {"selected": dl_selected, "missing": dl_missing}}


# ------------------------------------------------------------ 段视频下载命名/批量下载
def _safe_name_part(text: str, fallback: str = "", limit: int = 40) -> str:
    """文件名片段清洗：去非法字符，空白/分隔符折成下划线，限长。"""
    name = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "", str(text or ""))
    name = re.sub(r"[\s·・｜|]+", "_", name).strip("._- ")
    name = re.sub(r"_+", "_", name)[:limit].strip("._- ")
    return name or fallback


def segment_download_name(ep: str, seg: dict, version: int,
                          ext: str = ".mp4", total: int = 0) -> str:
    """段视频下载名：EP001_段001_城市路口_路口救人_v1.mp4。

    段号补零到至少 3 位（总段数更宽时同宽），同文件夹按名称排序即播放顺序，
    方便下载后直接拖进剪辑软件按序排列。只改下载名，不改内部落盘名。
    """
    width = max(3, len(str(total or seg.get("index") or 0)))
    title = _safe_name_part(seg.get("title") or seg.get("scene") or "")
    ext = ext if ext.startswith(".") else f".{ext}"
    parts = [_safe_name_part(ep, "EP001"),
             f"段{int(seg.get('index') or 0):0{width}d}"]
    if title:
        parts.append(title)
    parts.append(f"v{int(version or 1)}")
    return "_".join(parts) + ext.lower()


def _project_title(p) -> str:
    try:
        cfg = json.loads(p.config_path.read_text(encoding="utf-8"))
        return str(cfg.get("title") or "")
    except Exception:
        return ""


def splice_download_name(p, ep: str = "EP001") -> str:
    """成片下载名：<项目名>_EP001_成片.mp4，与段文件区分。"""
    title = _safe_name_part(_project_title(p), _safe_name_part(p.root.name, "项目"))
    return f"{title}_{_safe_name_part(ep, 'EP001')}_成片.mp4"


def selected_download_plan(p, ep: str = "EP001") -> dict:
    """批量下载清单：已选定版且文件在的段（按段序）+ 缺选定版的段号。"""
    status = segments_status(p, ep)
    items, missing = [], []
    for s in status["segments"]:
        sel = next((v for v in s["versions"]
                    if v["version"] == s["selected"]), None)
        f = p.root / sel["path"] if sel else None
        if sel and f.is_file():
            items.append({"index": s["index"], "title": s["title"],
                          "duration": s["duration"], "version": sel["version"],
                          "path": sel["path"], "file": f,
                          "download_name": sel["download_name"]})
        else:
            missing.append(s["index"])
    return {"items": items, "missing": missing,
            "total": len(status["segments"])}


def build_selected_zip(p, ep: str = "EP001") -> tuple[Path, str, dict]:
    """打包全部已选定版段视频为 zip（顺序命名 + 顺序清单.txt）。

    视频已压缩，zip 用 STORED 不再压；逐文件写入不全读进内存，
    临时文件由调用方在响应结束后清理。无选定版明确报错。
    """
    plan = selected_download_plan(p, ep)
    if not plan["total"]:
        raise ValueError("还缺③段提示词：先去③生成段提示词，再下载段视频")
    if not plan["items"]:
        raise ValueError("还没有选定版视频：先在⑤视频生成生成并选定版本，"
                         "再批量下载")
    title = _safe_name_part(_project_title(p), _safe_name_part(p.root.name, "项目"))
    zip_name = f"{title}_{_safe_name_part(ep, 'EP001')}_段视频_选定版.zip"
    lines = [f"{title} {ep} 段视频顺序清单（选定版）",
             f"共 {plan['total']} 段，本包 {len(plan['items'])} 段"
             + (f"，缺选定版段：{plan['missing']}" if plan["missing"] else ""),
             "按文件名排序即播放顺序。", "",
             "段号\t场景/标题\t时长(秒)\t版本\t文件名"]
    for it in plan["items"]:
        lines.append(f"{it['index']}\t{it['title']}\t{it['duration']}"
                     f"\tv{it['version']}\t{it['download_name']}")
    with tempfile.NamedTemporaryFile(
            prefix="aivideo-segs-", suffix=".zip", delete=False) as fh:
        tmp_path = Path(fh.name)
    try:
        with zipfile.ZipFile(tmp_path, "w",
                             compression=zipfile.ZIP_STORED) as zf:
            zf.writestr("顺序清单.txt",
                        ("\n".join(lines) + "\n").encode("utf-8-sig"))
            for it in plan["items"]:
                zf.write(it["file"], arcname=it["download_name"])
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    return tmp_path, zip_name, plan


def build_assets_zip(p, ep: str = "EP001") -> tuple[Path, str, dict]:
    """打包④全部已就绪设定图为 zip（zip 内文件名=卡片显示文件名）。

    附清单.txt（文件名/类别/名称/引用段 + 缺图名单）；缺图不进包。
    无已就绪图明确报错。临时文件由调用方在响应结束后清理。
    """
    status = assets_status(p, ep)
    kind_label = {"character": "人物", "scene": "场景首帧", "prop": "道具",
                  "product": "产品图（原图）", "product_use": "产品使用图"}
    items, missing, seen = [], [], set()
    for a in status["assets"]:
        f = p.root / a["path"] if a.get("path") else None
        if a.get("exists") and f is not None and f.is_file():
            if a["file"] not in seen:  # 同名多卡只打包一份
                seen.add(a["file"])
                items.append({"file": f, "name": a["file"],
                              "kind": kind_label.get(a.get("kind"), a.get("kind") or ""),
                              "label": a.get("group") or a.get("name") or "",
                              "segments": a.get("segments") or []})
        else:
            missing.append(a["file"])
    if not items:
        raise ValueError("还没有已就绪设定图：先在④生成或上传设定图，"
                         "再批量下载")
    title = _safe_name_part(_project_title(p), _safe_name_part(p.root.name, "项目"))
    zip_name = f"{title}_{_safe_name_part(ep, 'EP001')}_设定图.zip"
    lines = [f"{title} {ep} 设定图清单",
             f"共 {len(status['assets'])} 张，本包 {len(items)} 张"
             + (f"，缺图未打包：{'、'.join(missing)}" if missing else ""),
             "zip 内文件名与④卡片显示文件名一致，可按同名批量上传回项目。",
             "", "文件名\t类别\t名称\t引用段"]
    for it in items:
        lines.append(f"{it['name']}\t{it['kind']}\t{it['label']}\t"
                     + "、".join(str(s) for s in it["segments"]))
    with tempfile.NamedTemporaryFile(
            prefix="aivideo-assets-", suffix=".zip", delete=False) as fh:
        tmp_path = Path(fh.name)
    try:
        with zipfile.ZipFile(tmp_path, "w",
                             compression=zipfile.ZIP_STORED) as zf:
            zf.writestr("清单.txt",
                        ("\n".join(lines) + "\n").encode("utf-8-sig"))
            for it in items:
                zf.write(it["file"], arcname=it["name"])
    except Exception:
        tmp_path.unlink(missing_ok=True)
        raise
    plan = {"items": [it["name"] for it in items], "missing": missing,
            "total": len(status["assets"])}
    return tmp_path, zip_name, plan


def splice_segments(p, ep: str = "EP001", *, runner=None) -> dict:
    """按段序拼接选定版成片（统一转码归一化画幅，缺段报错不拼残片）。"""
    from . import nodes
    run = runner or _run
    status = segments_status(p, ep)
    if not status["segments"]:
        raise ValueError("还缺③段提示词：先去③生成段提示词，再拼接成片")
    clips = []
    for s in status["segments"]:
        sel = next((v for v in s["versions"] if v["version"] == s["selected"]), None)
        if not sel:
            raise ValueError(f"段{s['index']} 还没有选定版视频：先在⑤视频生成生成并选版，再拼接")
        f = p.root / sel["path"]
        if not f.is_file():
            raise ValueError(f"段{s['index']} 选定版文件不存在: {sel['path']}")
        clips.append(f)
    aspect = nodes.project_aspect(p)
    w, h = (720, 1280) if aspect == "9:16" else (1280, 720)
    out_dir = p.ep_dir(ep) / "制作成果" / "成片"
    out_dir.mkdir(parents=True, exist_ok=True)
    out = out_dir / f"{p.root.name}_{ep}_成片.mp4"
    inputs: list[str] = []
    filters = []
    for i, c in enumerate(clips):
        inputs += ["-i", str(c)]
        filters.append(
            f"[{i}:v]scale={w}:{h}:force_original_aspect_ratio=decrease,"
            f"pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,fps=30,format=yuv420p[v{i}];"
            f"[{i}:a]aresample=48000[a{i}]")
    concat = "".join(f"[v{i}][a{i}]" for i in range(len(clips)))
    filters.append(f"{concat}concat=n={len(clips)}:v=1:a=1[v][a]")
    r = run([_ffmpeg_bin("ffmpeg"), "-y", *inputs,
             "-filter_complex", ";".join(filters),
             "-map", "[v]", "-map", "[a]", "-c:v", "libx264", "-c:a", "aac",
             str(out)], timeout=1800)
    if r.returncode != 0 or not out.is_file():
        raise ValueError(f"拼接失败: {(r.stderr or '')[-400:]}")
    return {"path": out.relative_to(p.root).as_posix(), "segments": len(clips),
            "size": out.stat().st_size}
