"""商品短剧⑤模型注册表/通道运行/段版本登记/状态与下载拼接层。

拆分第5a/5b步自 product_drama.py 搬出，逐字搬运：模型注册表+价格
（VIDEO_MODELS/segment_price，FY 拦截与价格派生随段）、通道运行
（dashscope/seedance/ciyuan payload、run/poll、run/resume_segment_api、
create_segment_muse_task，创作页与 /video 共用）、段版本登记
（_SEG_REGISTRY_LOCK/_ACTUAL_SEC_CACHE 单例随段搬，直引
同一对象）、选版、segments_status（含保留段 orphan 状态层）、下载
命名/批量下载 zip/拼接。IO 助手已归 pd_common（7b）顶层直引；
_apply_segment_prompt_override 已归 pd_doc_edit（7b），回引保留
函数内延迟直引防循环；顶层 import pd_duration/pd_segments/
pd_script/pd_assets/pd_common 单向无循环。转发层
product_drama.py 已于拆分7c删除，调用方与测试一律直引本模块；
main/pd_auto 经模块属性访问
run/resume_segment_api/segments_status/splice_segments，monkeypatch
须 patch 本模块；run_ciyuan_video/poll_ciyuan_video 为本模块内部裸名
调用，测试 patch 目标须指本模块。
"""
from __future__ import annotations

import base64
import json
import math
import re
import shutil
import subprocess
import tempfile
import threading
import time
import zipfile
from pathlib import Path

from . import provider_errors, video_concurrency
from .pd_assets import (
    asset_skip_files, assets_status, auto_repair_deterministic, optional_mounts,
)
from .pd_common import asset_home, load_segments, resolve_asset_path
from .pd_duration import (
    _duration_block_reason, _duration_range_block_reason,
    effective_target_seconds, platform_seconds,
)
from .pd_script import _ffmpeg_bin, _run, load_character_table
from .pd_segments import (
    SEGMENT_NEGATIVE_CN, asset_kind, load_script_text, segment_completeness,
    segment_mount_report, speech_rate_report, validate_segments,
)
from .pricing import VIDEO_PRICE_PER_SECOND


# ---------------------------------------------------------------- 模型注册表
# 参数/计价来源：2026-12-14 官方文档核实（百炼 Wan3/HappyWan、火山方舟 Seedance）。
# Seedance 按 token 计费，price_per_second 为官方公式换算估算值（16:9、输入不含视频），
# 预览时必须标注「估算」。
VIDEO_MODELS: dict[str, dict] = {
    "wan3": {
        "label": "Wan3.0（万相）", "provider": "dashscope",
        "model_id": "wan3.0-video", "prime_model_id": "wan3.0-video-prime",
        "duration_min": 2, "duration_max": 30, "segment_seconds": 12,
        "ref_image_max": 10, "ref_video_max": 5, "ref_audio_max": 5,
        "ref_word": "图", "native_audio": True,
        "resolutions": ["480P", "720P", "1080P"],
        "price_per_second": dict(VIDEO_PRICE_PER_SECOND["wan3"]),
        "price_estimated": False, "return_last_frame": False,
    },
    "happywan": {
        "label": "HappyWan", "provider": "dashscope",
        "model_id": "happywan", "prime_model_id": "happywan-prime",
        "duration_min": 2, "duration_max": 45, "segment_seconds": 12,
        "ref_image_max": 50, "ref_video_max": 5, "ref_audio_max": 5, "ref_word": "图", "native_audio": True,
        "resolutions": ["480P", "720P", "1080P"],
        "price_per_second": dict(VIDEO_PRICE_PER_SECOND["happywan"]),
        "price_estimated": False, "return_last_frame": True,
    },
    "seedance": {
        "label": "Seedance 2.0（火山方舟）", "provider": "ark",
        "model_id": "doubao-seedance-2-0-260128", "prime_model_id": "",
        "duration_min": 4, "duration_max": 15, "segment_seconds": 12,
        "ref_image_max": 9, "ref_video_max": 5, "ref_audio_max": 5, "ref_word": "图片", "native_audio": True,
        "resolutions": ["480P", "720P", "1080P"],
        "price_per_second": dict(VIDEO_PRICE_PER_SECOND["seedance"]),
        "price_estimated": True, "return_last_frame": True,
    },
    "h3": {
        "label": "MiniMax H3", "provider": "minimax",
        "model_id": "MiniMax-H3", "prime_model_id": "",
        "duration_min": 4, "duration_max": 15, "segment_seconds": 12,
        "ref_image_max": 1, "ref_video_max": 0, "ref_audio_max": 0, "ref_word": "图", "native_audio": True,
        "resolutions": ["480P", "720P", "1080P"],
        # H3 仅文生/首帧（能力矩阵已确认），段生产只挂图1场景首帧；
        # 单价按 media 登记值（Lite 480P 0.16 / H3 0.50）估算，预览标注估算。
        "price_per_second": dict(VIDEO_PRICE_PER_SECOND["h3"]),
        "price_estimated": True, "return_last_frame": False,
    },
    # Seedance 2.5 来源=Ciyuan 平台 RXMF-seedance2.5-flash（FY 已下线，2026-12-21 切换；
    # 方舟账号未开通）：4–30s、仅 480p/720p、参考图≤10、积分/秒 480P 0.17（720P 0.31 未核实，保留旧值）
    # （1 积分≈1 元；小数时长向上取整秒生成/计费，失败自动退）。
    "seedance-2.5": {
        "label": "Seedance 2.5（Ciyuan）", "provider": "ciyuan",
        "model_id": "RXMF-seedance2.5-flash", "prime_model_id": "",
        "duration_min": 4, "duration_max": 30, "segment_seconds": 12,
        "ref_image_max": 10, "ref_video_max": 5, "ref_audio_max": 5, "ref_word": "图片", "native_audio": True,
        "resolutions": ["480P", "720P"], "default_resolution": "480P",
        "price_per_second": dict(VIDEO_PRICE_PER_SECOND["seedance-2.5"]),
        "price_estimated": False, "return_last_frame": False,
        "price_note": "Ciyuan 积分≈元，按秒扣积分（失败自动退）；720P 单价未核实",
    },
}

UNIVERSAL_NEGATIVE = (
    "No face distortion, no face swapping, no extra fingers, no twisted limbs, "
    "no clipping artifacts, no subtitles, no watermark, no brand logos, "
    "no text in frame, no low clarity, no noise, no childish cartoon look, "
    "no game-CG look, no exaggerated expressions, no slow motion, "
    "no character position changes, no costume changes, no scale drift, "
    "no modern objects in period scenes, no wrong-era props"
)

# ③参考素材硬上限（2026-12-17 用户按接口截图定）：单段图片≤10、
# 视频≤5、音频≤5，生成时就限制，不能等视频接口报错。模型上限
# 更低时取交集（Seedance 2.0 图片 9、H3 首帧 1）；HappyWan 接口
# 虽支持 50 张，③口径仍封顶 10 张保生成稳定。
REF_IMAGE_HARD_MAX = 10
REF_VIDEO_HARD_MAX = 5
REF_AUDIO_HARD_MAX = 5


def ref_limits(model: str) -> dict:
    """单段参考素材上限：③硬上限与模型接口上限取交集。"""
    spec = model_spec(model)
    return {"image": min(REF_IMAGE_HARD_MAX, int(spec["ref_image_max"])),
            "video": min(REF_VIDEO_HARD_MAX,
                         int(spec.get("ref_video_max", REF_VIDEO_HARD_MAX))),
            "audio": min(REF_AUDIO_HARD_MAX,
                         int(spec.get("ref_audio_max", REF_AUDIO_HARD_MAX)))}


def prompt_with_negatives(prompt: str, universal: str = "") -> str:
    """⑤提交提示词必带负向：段内已有「负向：」行原样保留；
    缺失（旧文档）自动补中文每段负向，再拼文首英文通用负向。"""
    full = (prompt or "").strip()
    if not re.search(r"(?m)^\s*负向(?:清单)?\s*[:：]", full):
        full += f"\n负向：{SEGMENT_NEGATIVE_CN}"
    if universal and universal not in full:
        full += f"\n负向清单：{universal}"
    return full


def model_spec(model: str) -> dict:
    spec = VIDEO_MODELS.get((model or "").strip().lower())
    if not spec:
        raise ValueError(f"未知目标视频模型: {model}（可用: {', '.join(VIDEO_MODELS)}）")
    return spec


def default_resolution(model: str) -> str:
    """模型默认分辨率：Seedance 2.5 默认 480P 省积分，其余 720P。"""
    spec = model_spec(model)
    res = str(spec.get("default_resolution") or "720P").upper()
    return res if res in spec["resolutions"] else spec["resolutions"][0]


def segment_price(model: str, duration: float,
                  resolution: str | None = None) -> dict:
    spec = model_spec(model)
    res = (resolution or default_resolution(model)).upper()
    unit = spec["price_per_second"].get(res)
    if unit is None:
        raise ValueError(f"{spec['label']} 不支持分辨率 {resolution}（可用: {spec['resolutions']}）")
    plat = platform_seconds(model, duration)
    billed = plat if spec["provider"] == "ciyuan" else float(duration)
    raw = unit * billed
    # Ciyuan 按秒×单价向上取整到 0.01 积分；其余模型四舍五入到分
    cost = math.ceil(raw * 100 - 1e-9) / 100 if spec["provider"] == "ciyuan" \
        else round(raw, 2)
    note = ""
    if spec["provider"] == "ciyuan" and plat != float(duration):
        note = f"原{duration}s→按{plat:g}s生成/计费"
    return {"model": model, "resolution": res, "duration": duration,
            "platform_seconds": plat, "billed_seconds": billed,
            "duration_note": note,
            "unit_price_per_second": unit, "cost": cost,
            "estimated": spec["price_estimated"],
            "price_note": spec.get("price_note", "")}


# ------------------------------------------------------------ ⑤ 段生产
def _seg_registry_path(project_root: Path, ep: str, scope=None) -> Path:
    # 广告单元 scope unit_dir=广告/<AD>/：段版本登记独立，不进剧集/
    if scope and scope.get("unit_dir"):
        return Path(scope["unit_dir"]) / "段版本.json"
    return project_root / "剧集" / ep / "段版本.json"


def _unit_dir(p, ep: str, scope=None) -> Path:
    """段单元目录：默认剧集/<ep>；广告 scope 指向广告/<AD>。"""
    if scope and scope.get("unit_dir"):
        return Path(scope["unit_dir"])
    return p.ep_dir(ep)


def _load_parsed(p, ep: str, scope=None) -> dict:
    if scope and scope.get("unit_dir"):
        f = Path(scope["unit_dir"]) / "视频提示词.md"
        if not f.is_file():
            return {"negative": "", "segments": [], "total_seconds": 0.0}
        from .pd_segments import parse_segment_prompts
        return parse_segment_prompts(
            f.read_text(encoding="utf-8", errors="replace"))
    return load_segments(p.root, ep)


def _load_seg_registry(project_root: Path, ep: str, scope=None) -> dict:
    f = _seg_registry_path(project_root, ep, scope)
    if not f.is_file():
        return {}
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        return data if isinstance(data, dict) else {}
    except Exception:
        return {}


def _save_seg_registry(project_root: Path, ep: str, reg: dict,
                       scope=None) -> None:
    f = _seg_registry_path(project_root, ep, scope)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(reg, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


_SEG_REGISTRY_LOCK = threading.Lock()  # 并发完成登记串行，防版本表竞态丢版


def register_segment_version(p, ep: str, index: int, path: Path, *,
                             model: str = "", cost: float = 0.0,
                             source: str = "api", select: bool = True,
                             prompt: str = "", instruction: str = "",
                             tail_frame: str = "", scope=None) -> dict:
    with _SEG_REGISTRY_LOCK:
        return _register_segment_version_locked(
            p, ep, index, path, model=model, cost=cost,
            source=source, select=select, prompt=prompt,
            instruction=instruction, tail_frame=tail_frame, scope=scope)


def _register_segment_version_locked(p, ep: str, index: int, path: Path, *,
                                     model: str = "", cost: float = 0.0,
                                     source: str = "api",
                                     select: bool = True, prompt: str = "",
                                     instruction: str = "",
                                     tail_frame: str = "",
                                     scope=None) -> dict:
    reg = _load_seg_registry(p.root, ep, scope)
    key = str(index)
    entry = reg.setdefault(key, {"versions": [], "selected": 0})
    rel = path.relative_to(p.root).as_posix()
    if not any(v.get("path") == rel for v in entry["versions"]):
        version = len(entry["versions"]) + 1
        entry["versions"].append({"version": version, "path": rel, "model": model,
                                  "cost": cost, "source": source,
                                  "prompt": prompt, "tail_frame": tail_frame,
                                  "instruction": (instruction or "").strip(),
                                  "created_at": time.strftime("%Y-%m-%d %H:%M:%S")})
        if select or not entry.get("selected"):
            entry["selected"] = version
    _save_seg_registry(p.root, ep, reg, scope)
    return entry


def select_segment_version(p, ep: str, index: int, version: int,
                           scope=None) -> dict:
    with _SEG_REGISTRY_LOCK:
        return _select_segment_version_locked(p, ep, index, version, scope)


def _select_segment_version_locked(p, ep: str, index: int,
                                   version: int, scope=None) -> dict:
    reg = _load_seg_registry(p.root, ep, scope)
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
    _save_seg_registry(p.root, ep, reg, scope)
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


def segment_generate_todo(segments, *, only_missing: bool = True):
    """一键生成实际会跑的段：预览价与提交共用同一口径，防文案虚高。

    缺图/参考超限/正文台词重复/段时长超5–28s/段头不一致拦截段不跑；
    only_missing 时已有版本段不跑（后端 generate-all 默认口径）。
    """
    return [x for x in segments if not x.get("missing")
            and not (x.get("tail_frame") or {}).get("waiting")
            and not x.get("ref_over_limit")
            and not x.get("duplicate_body")
            and not x.get("duplicate_dialogue")
            and not x.get("duration_out_of_range")
            and not (x.get("duration_mismatch") or {}).get("blocking")
            and (not only_missing or not x.get("versions"))]


def segments_status(p, ep: str = "EP001", *, model: str | None = None,
                    resolution: str | None = None, scope=None) -> dict:
    """段卡片数据源：提示词/按序图片/缺图/版本/选版/单段与总价预览。

    scope=None 商品短剧默认（剧集/<ep>/设定图、②剧本.md、product_drama
    配置）零变化；漫剧⑤传 scope：home=项目级共享 设定图/、
    characters=共享人物表、script_text=本集②改编剧本、cfg={}、
    target_seconds=③实际总时长（总时长是结果不是配额）、
    assets_scope=④ scope（不生成清单在共享目录）、
    exclude_kinds=产品类排除、tail_frame=同场连续段尾帧衔接。
    """
    _scope = scope or {}
    # 广告插入校验只读正剧状态：no_auto_repair 时绝不写主线文档
    _auto = ({"repaired": False, "changes": []}
             if _scope.get("no_auto_repair") else
             auto_repair_deterministic(
                 p, ep, characters=_scope.get("characters"), scope=_scope))
    cfg = _scope["cfg"] if _scope.get("cfg") is not None \
        else (p.product_drama() or {})
    model = "seedance-2.5"  # 五步固定：旧 target 回退
    spec = model_spec(model)
    resolution = "480P"  # 五步固定档位，旧 720P 回退
    parsed = _load_parsed(p, ep, _scope)
    home = Path(_scope["home"]) if _scope.get("home") \
        else asset_home(p.root, ep)
    _extra_homes = [Path(x) for x in (_scope.get("extra_homes") or [])]
    reg = _load_seg_registry(p.root, ep, _scope)
    # Muse 任务状态（段视频任务 node_id=SEG-NN）
    from . import nodes
    task_by_seg: dict[int, dict] = {}
    for t in nodes.list_muse_tasks(
            p, ep, unit_dir=_scope.get("unit_dir")):
        nid = str((t.get("node") or {}).get("id") or "")
        m = re.match(r"SEG-(\d+)$", nid)
        if m and t.get("kind") == "video" and int(m.group(1)) not in task_by_seg:
            # list_muse_tasks 新→旧：每段只取最新任务状态
            task_by_seg[int(m.group(1))] = {"task_id": t.get("task_id"),
                                            "status": t.get("status")}
    segments, total = [], 0.0
    dl_selected, dl_missing = [], []
    from . import pd_looks as _looks
    characters = _scope["characters"] if _scope.get("characters") is not None \
        else load_character_table(p.root, ep)["characters"]
    mount = segment_mount_report(parsed, characters, model)
    limits = mount["ref_limits"]
    _script = _scope["script_text"] if _scope.get("script_text") is not None \
        else load_script_text(p.root, ep)
    _dur = ({"seconds": float(_scope["target_seconds"]),
             "source": "actual",
             "label": "③实际总时长（台词自然结果，不是配额）"}
            if _scope.get("target_seconds") is not None
            else effective_target_seconds(cfg, _script))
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
            if not f.is_file():
                for _eh in _extra_homes:
                    _cand = resolve_asset_path(_eh, u["file"])
                    if _cand.is_file():
                        f = _cand
                        break
            uploads.append({**u, "file": f.name if f.is_file() else u["file"],
                            "exists": f.is_file(),
                            "path": f.relative_to(p.root).as_posix() if f.is_file() else ""})
        # 实际传入参考图：人物换对应造型一张图（三视图+人脸同图锁脸锁服装），
        # 超通道上限按人物>场景>产品>道具舍弃并明确提示；
        # H3 只挂首帧场景图，人物一致性靠文字（卡面警告明示）
        resolved = _looks.resolve_segment_refs(
            s, home=home, project_root=p.root, characters=characters,
            asset_kind_fn=asset_kind,
            max_refs=limits["image"] if model != "h3" else 0,
            extra_homes=_extra_homes)
        # 可选挂载降级：手动移除/④不生成/道具缺图默认降级为文字
        # 描述由视频模型自行生成，不阻断；人物/场景/产品缺图仍
        # 阻断（手动移除需前端风险确认）。移除后 refs 重编号，
        # prompt_submit 里被移除图号换成资产名文字，保留描述。
        _opt_manual = set(optional_mounts(
            p, ep, _scope.get("assets_scope") or _scope).get(
            str(s["index"]), []))
        _skip_files = asset_skip_files(p, ep, _scope.get("assets_scope"))
        _excluded_kinds = set(_scope.get("exclude_kinds") or ())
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
        for _r in _kept_refs:
            if _r.get("kind") in _excluded_kinds:
                _r["excluded"] = True
                if _r["file"] not in missing:
                    missing.append(_r["file"])
                resolved["warnings"].append(
                    f"{_r['file']} 是产品类挂载，漫剧无产品图："
                    "回③改成人物/场景/道具或移除挂载后再生成")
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
    # 尾帧衔接（漫剧 scope 开启）：同场连续段用上一段选定版尾帧作
    # 首帧；上一段未选定/尾帧未抽出时明示等待，不进生成缺失口径，
    # 不拿未选定版或场景图冒充。商品默认不开启，行为零变化。
    if _scope.get("tail_frame"):
        for _i, _s in enumerate(segments):
            _prev = segments[_i - 1] if _i > 0 else None
            _cont = bool(_prev and _s.get("scene_no")
                         and _prev.get("scene_no") == _s.get("scene_no"))
            _tail_path = ""
            if _cont:
                _sel = next((v for v in _prev.get("versions") or []
                             if v.get("version") == _prev.get("selected")),
                            None)
                if _sel and _sel.get("path"):
                    _cand = _sel.get("tail_frame") or str(
                        Path(_sel["path"]).with_name(
                            Path(_sel["path"]).stem + "_尾帧.png"))
                    if (p.root / _cand).is_file():
                        _tail_path = _cand
                if not _tail_path:
                    # Muse 回写确认登记在节点段目录（视频/SEG-NN/v*.mp4
                    # + _尾帧.png），选定版尾帧同样可衔接
                    _tails = sorted(
                        (_unit_dir(p, ep, _scope) / "视频"
                         / f"SEG-{_prev['index']:02d}").glob("*_尾帧.png"),
                        key=lambda f: f.stat().st_mtime)
                    if _tails:
                        _tail_path = _tails[-1].relative_to(
                            p.root).as_posix()
            _s["tail_frame"] = {
                "continuous": _cont,
                "prev_index": _prev["index"] if _cont else None,
                "available": bool(_tail_path),
                "path": _tail_path,
                "waiting": bool(_cont and not _tail_path),
                "reason": (f"与段{_prev['index']}同场连续：等上一段生成并"
                           "选定版后抽尾帧作本段首帧，再生成本段"
                           if _cont and not _tail_path else
                           (f"与段{_prev['index']}同场连续：首帧用上一段"
                            "选定版尾帧衔接" if _cont else "")),
            }
    splice_file = (_unit_dir(p, ep, _scope) / "制作成果" / "成片"
                   / (_scope.get("splice_name")
                      or f"{p.root.name}_{ep}_成片.mp4"))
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
            # 生成全部实际只跑缺失段：预览价/段数按提交同一 todo 口径，
            # preview_total_cost 保留作全部可生成段对照，不再作按钮价
            "preview_missing_cost": round(sum(
                x["price"]["cost"]
                for x in segment_generate_todo(segments)), 2),
            "missing_count": len(segment_generate_todo(segments)),
            "preview_missing_indices": [
                x["index"] for x in segment_generate_todo(segments)],
            "price_estimated": spec["price_estimated"],
            "splice": ({"path": splice_file.relative_to(p.root).as_posix(),
                        "download_name": _scope.get("splice_download_name")
                        or splice_download_name(p, ep)}
                       if splice_file.is_file() else None),
            "orphan_segments": orphan_segments,
            "orphan_warning": (
                f"③已变更：{len(orphan_segments)} 段已生成视频"
                f"（段{'、'.join(str(s['index']) for s in orphan_segments)}）"
                "与现行③对不上，已保留显示不会消失；请核对③或手动处理，"
                "对不上段已禁用重新生成、拼接不包含它们"
                if orphan_segments else ""),
            "download": {"selected": dl_selected, "missing": dl_missing},
            "studio_label": _scope.get("studio_label") or "商品短剧",
            "shared_assets": bool(_scope.get("home")),
            "tail_waiting_segments": [
                s["index"] for s in segments
                if (s.get("tail_frame") or {}).get("waiting")]}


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


def selected_download_plan(p, ep: str = "EP001", scope=None) -> dict:
    """批量下载清单：已选定版且文件在的段（按段序）+ 缺选定版的段号。"""
    status = segments_status(p, ep, scope=scope)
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


def build_selected_zip(p, ep: str = "EP001",
                       scope=None) -> tuple[Path, str, dict]:
    """打包全部已选定版段视频为 zip（顺序命名 + 顺序清单.txt）。

    视频已压缩，zip 用 STORED 不再压；逐文件写入不全读进内存，
    临时文件由调用方在响应结束后清理。无选定版明确报错。
    """
    plan = selected_download_plan(p, ep, scope=scope)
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


def splice_clips(p, clips: list, out: Path, *, runner=None) -> dict:
    """任意选定版清单按序拼接（正剧/广告/含广告版共用，归一化不裁剪）。"""
    from . import nodes
    run = runner or _run
    if not clips:
        raise ValueError("没有可拼接的选定版视频")
    aspect = nodes.project_aspect(p)
    w, h = (720, 1280) if aspect == "9:16" else (1280, 720)
    out.parent.mkdir(parents=True, exist_ok=True)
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


def splice_segments(p, ep: str = "EP001", *, runner=None,
                    scope=None) -> dict:
    """按段序拼接选定版成片（统一转码归一化画幅，缺段报错不拼残片）。"""
    status = segments_status(p, ep, scope=scope)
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
    _scope = scope or {}
    out = (_unit_dir(p, ep, _scope) / "制作成果" / "成片"
           / (_scope.get("splice_name") or f"{p.root.name}_{ep}_成片.mp4"))
    return splice_clips(p, clips, out, runner=runner)


# ------------------------------------------------------------ ⑤ 段生产
def _data_uri(path: Path) -> str:
    mime = {".png": "image/png", ".jpg": "image/jpeg", ".jpeg": "image/jpeg",
            ".webp": "image/webp"}.get(path.suffix.lower(), "image/png")
    return f"data:{mime};base64," + base64.b64encode(path.read_bytes()).decode()


def dashscope_payload(model: str, prompt: str, image_paths: list[Path], *,
                      duration: float, ratio: str, resolution: str,
                      negative: str = "") -> dict:
    """Wan3/HappyWan 同构 payload：media reference_image 数组，负向拼进提示词。"""
    spec = model_spec(model)
    full = prompt_with_negatives(prompt, negative)
    return {
        "model": spec["model_id"],
        "input": {"prompt": full,
                  "media": [{"type": "reference_image", "url": _data_uri(p)}
                            for p in image_paths]},
        "parameters": {"duration": int(round(duration)), "resolution": resolution,
                       "ratio": ratio, "audio": True, "watermark": False,
                       **({"return_last_frame": True} if spec["return_last_frame"] else {})},
    }


def seedance_payload(model: str, prompt: str, image_paths: list[Path], *,
                     duration: float, ratio: str, resolution: str,
                     negative: str = "") -> dict:
    """Seedance payload：content 数组，图片 role=reference_image。"""
    spec = model_spec(model)
    full = prompt_with_negatives(prompt, negative)
    content = [{"type": "text", "text": full}]
    content += [{"type": "image_url", "image_url": {"url": _data_uri(p)},
                 "role": "reference_image"} for p in image_paths]
    return {"model": spec["model_id"], "content": content,
            "resolution": resolution.lower(), "ratio": ratio,
            "duration": int(round(duration)), "generate_audio": True,
            "watermark": False, "return_last_frame": True}


CIYUAN_ASPECTS = ("16:9", "4:3", "1:1", "3:4", "9:16")


def _ciyuan_image_uri(path: Path) -> str:
    """本地参考图 → Base64 Data URL；大图先压缩（请求体上限 64MB）。"""
    data = path.read_bytes()
    if len(data) > 6 * 1024 * 1024:
        try:
            import io
            from PIL import Image
            im = Image.open(io.BytesIO(data)).convert("RGB")
            im.thumbnail((2048, 2048))
            buf = io.BytesIO()
            im.save(buf, "JPEG", quality=88)
            return "data:image/jpeg;base64," + base64.b64encode(buf.getvalue()).decode()
        except Exception:
            pass
    return _data_uri(path)


def ciyuan_payload(prompt: str, image_paths: list[Path], *, duration: float,
                   ratio: str, resolution: str, negative: str = "",
                   first_frame: Path | None = None,
                   last_frame: Path | None = None, model_id: str = "") -> dict:
    """Ciyuan POST /v1/videos payload（RXMF-seedance2.5-flash）。

    参考图走 images（Base64 Data URL 保序，≤10）；首/尾帧单独字段不混进 images。
    """
    from .config import settings
    if ratio not in CIYUAN_ASPECTS:
        raise ValueError(f"Seedance 2.5（Ciyuan）不支持比例 {ratio}"
                         f"（可用: {'/'.join(CIYUAN_ASPECTS)}）")
    res = (resolution or "480P").lower()
    if res not in ("480p", "720p"):
        raise ValueError(f"Seedance 2.5（Ciyuan）不支持分辨率 {resolution}（可用: 480P/720P）")
    if len(image_paths) > 10:
        raise ValueError(f"Seedance 2.5（Ciyuan）参考图上限 10 张，当前 {len(image_paths)} 张")
    _model = model_id or settings.ciyuanart_seedance_model
    if str(_model).startswith("FY-"):
        raise ValueError(f"次元型号 {_model} 已下线（不在平台可调用列表），提交已拦截不扣费；"
                         "请把 app/.env 的 CIYUANART_SEEDANCE_MODEL 改为 RXMF-seedance2.5-flash 后重启")
    full = prompt_with_negatives(prompt, negative)
    body: dict = {"model": _model,
                  "prompt": full,
                  "seconds": float(math.ceil(float(duration) - 1e-9)),
                  "aspect_ratio": ratio, "resolution": res}
    if image_paths:
        body["images"] = [_ciyuan_image_uri(p) for p in image_paths]
    if first_frame is not None:
        body["first_frame"] = _ciyuan_image_uri(first_frame)
    if last_frame is not None:
        body["last_frame"] = _ciyuan_image_uri(last_frame)
    return body


class CiyuanTransientError(ValueError):
    """Ciyuan 提交期平台抖动（404/502/断连）：未拿到任务 id、未扣费，
    批次连续出现应熔断停批，避免整批无意义跑完。"""
    transient_submit = True

    def __init__(self, message, status_code=None):
        super().__init__(message)
        self.status_code = status_code


class CiyuanPollUnknownError(ValueError):
    """已提交已扣费，但轮询重试窗口内平台查询一直不可用：
    任务可能仍在生成/已完成，保留任务号拦截重生，可后续恢复下载。"""
    charged_unknown = True

    def __init__(self, message, task_id="", refunded=None):
        super().__init__(message)
        self.task_id = task_id
        self.refunded = refunded


def _call_with_key(fn, *args, _key_kw: dict, **kw):
    """内部调用兼容垫片：真实函数带 account/key_ref 参数；旧测试 fake
    签名没有时不传（mock 本就不取 key）。生产路径恒传，取 key 不跳过。"""
    import inspect
    try:
        params = inspect.signature(fn).parameters
        if any(p.kind == inspect.Parameter.VAR_KEYWORD for p in params.values()):
            kw.update(_key_kw)
        else:
            kw.update({k: v for k, v in _key_kw.items() if k in params})
    except (TypeError, ValueError):
        kw.update(_key_kw)
    return fn(*args, **kw)


def run_ciyuan_video(client, payload: dict, out: Path, progress_cb=None,
                     *, account: str | None = None,
                     key_ref: dict | None = None) -> dict:
    """Ciyuan 提交→轮询→下载。返回 {task_id, cost_points, remaining_points}。

    提交成功即扣积分，失败/被拒自动退——必须轮询到 failed 才触发退款，
    所以失败状态也走完轮询再抛错；429 按 Retry-After 退避重试提交。
    """
    import uuid
    from . import key_pool
    from .config import settings
    if str(payload.get("model") or "").startswith("FY-"):
        raise ValueError(f"次元型号 {payload.get('model')} 已下线（不在平台可调用列表），提交已拦截不扣费；"
                         "请把 app/.env 的 CIYUANART_SEEDANCE_MODEL 改为 RXMF-seedance2.5-flash 后重启")
    # key池批1：按项目主人/记录owner账号指派取次元key；key_ref 给定时
    # 按引用取同一把（恢复类调用）。未指派回落全局标 global，回落关拦截。
    try:
        _rk = (key_pool.resolve_ref(key_ref, "ciyuan", settings.ciyuanart_api_key)
               if key_ref is not None else
               key_pool.resolve(account or "", "ciyuan",
                                settings.ciyuanart_api_key))
    except key_pool.KeyPoolError as e:
        raise ValueError(str(e)) from e
    if not _rk.key:
        raise ValueError("CIYUANART_API_KEY 未配置（填 app/.env 后重启）")
    base = settings.ciyuanart_base_url.rstrip("/")
    headers = {"Authorization": f"Bearer {_rk.key}",
               "Content-Type": "application/json",
               "Idempotency-Key": uuid.uuid4().hex}
    cost_points = remaining = None
    task_id = ""
    if progress_cb:  # 提交前先落幂等键+账号/key标签：崩在提交响应前也有据可查
        progress_cb(phase="submitting", idempotency_key=headers["Idempotency-Key"],
                    **_rk.ref())
    for attempt in range(4):
        try:
            r = client.post(f"{base}/videos", headers=headers, json=payload)
        except Exception as e:  # noqa: BLE001 断连/SSL抖动：未拿到任务id未扣费
            raise CiyuanTransientError(
                f"Ciyuan 提交连接失败（未提交未扣费）: {type(e).__name__}: {e}") from e
        cost_points = r.headers.get("X-Vozeb-Pro-Points-Cost", cost_points)
        remaining = r.headers.get("X-Vozeb-Pro-Points-Remaining", remaining)
        if r.status_code == 429 and attempt < 3:
            wait = r.headers.get("Retry-After") or "10"
            time.sleep(min(float(wait) if str(wait).replace(".", "").isdigit() else 10, 60))
            continue
        if r.status_code >= 400:
            bal = provider_errors.friendly_error("Ciyuan", r.text[:300],
                                                 r.status_code)
            if bal:
                raise ValueError(bal)
            if r.status_code in (404, 429, 500, 502, 503, 504):
                raise CiyuanTransientError(
                    f"Ciyuan 提交失败 HTTP {r.status_code}（平台暂时不可用，"
                    f"未提交未扣费）: {r.text[:300]}", r.status_code)
            raise ValueError(f"Ciyuan 提交失败 HTTP {r.status_code}: {r.text[:300]}")
        task_id = str((r.json() or {}).get("id") or "")
        break
    if not task_id:
        raise ValueError("Ciyuan 未返回任务 id")
    print(f"[ciyuan] task={task_id} points_cost={cost_points} remaining={remaining}")
    if progress_cb:  # 平台任务 id 立即持久化（job 落库）：重启后靠它恢复轮询
        progress_cb(phase="polling", provider_task_id=task_id,
                    provider_status="queued", cost_points=cost_points,
                    remaining_points=remaining, charged=True)
    res = poll_ciyuan_video(
        client, task_id, out, progress_cb=progress_cb, key_ref=_rk.ref(),
        first_delay_sec=video_concurrency.CIYUAN_FIRST_POLL_DELAY_SECONDS)
    res.update(_rk.ref())
    res.update({"cost_points": cost_points, "remaining_points": remaining})
    return res


def poll_ciyuan_video(client, task_id: str, out: Path, progress_cb=None, *,
                      key_ref: dict | None = None,
                      retry_window_sec: float = 600,
                      interval_sec: float = video_concurrency.CIYUAN_POLL_INTERVAL_SECONDS,
                      first_delay_sec: float = 0,
                      timeout_sec: float = 1800,
                      _sleep=None, _now=None) -> dict:
    """只轮询已有 Ciyuan 任务（不提交、不重复扣费）：成功下载，
    失败抛错并带退款头信息。服务重启恢复与正常提交共用。
    官方口径（2026-12-16 文档）：每 10-30 秒查一次到 completed/failed；
    本地新提交先等 first_delay_sec（150 秒）再首查、之后 40 秒/次，
    每任务 40 秒/次（用户定版轮询不按 15 次/分额度节流，见 video_concurrency），
    提交错峰使各任务轮询天然错开；恢复轮询 first_delay_sec=0 立即查；
    404/502 重试窗口从首查失败起算，延迟不吃重试窗口；
    查询不计费；failed 自动退积分（响应头 X-Vozeb-Pro-Points-Refunded，
    重复轮询只退一次）；只有同一账户提交的任务能查，别人的返回 404；
    GET /v1/tasks/{任务号} 与 /v1/videos/{任务号} 等价；不轮询不触发退款，
    保留任务号可后续再查。实测终态还有 success、成片在 result 字段。
    平台抖动（404/502/断连）有限重试 retry_window_sec（默认 10 分钟，
    404 时交替试等价路径）；窗口内仍查不到标已扣费状态不明拦截重生，
    绝不标可重新生成——2026-12-16 实测任务在后台照常生成完。"""
    from . import key_pool
    from .config import settings
    sleep = _sleep or time.sleep
    now = _now or time.time
    # key池批1：轮询必须用提交时同一把key（平台只认提交账号）；
    # key_ref 空=批1前旧任务（当时只有全局key），用全局不拿当前指派查。
    # key已删/已换明示报错，不自动重生、不换key。
    try:
        _rk = key_pool.resolve_ref(key_ref, "ciyuan",
                                   settings.ciyuanart_api_key)
    except key_pool.KeyPoolError as e:
        raise ValueError(str(e)) from e
    base = settings.ciyuanart_base_url.rstrip("/")
    headers = {"Authorization": f"Bearer {_rk.key}"}
    deadline = now() + timeout_sec
    if first_delay_sec and first_delay_sec > 0:
        if progress_cb:
            progress_cb(
                phase="polling", provider_task_id=task_id,
                provider_status=(f"已提交·生成中（约"
                                 f"{max(1, round(first_delay_sec / 60))} 分钟后开始查询）"))
        sleep(first_delay_sec)
    transient_since = None
    attempt = 0
    last_err = ""
    while now() < deadline:
        # 404 时交替等价路径：videos -> tasks -> videos ...
        path = "tasks" if attempt % 2 == 1 else "videos"
        attempt += 1
        try:
            r = client.get(f"{base}/{path}/{task_id}", headers=headers)
        except Exception as e:  # noqa: BLE001 断连抖动重试，不放弃已扣费任务
            r = None
            last_err = f"{type(e).__name__}: {e}"
        if r is not None and r.status_code < 400:
            transient_since = None
            data = r.json() or {}
            refunded = r.headers.get("X-Vozeb-Pro-Points-Refunded")
            status = str(data.get("status") or "")
            if progress_cb:
                progress_cb(provider_task_id=task_id,
                            provider_status=status or "processing",
                            refunded=refunded)
            result_url = (data.get("result_url") or data.get("result")
                          or data.get("video_url") or "")
            if status in ("completed", "success", "succeeded") and result_url:
                try:
                    dl = client.get(result_url)
                except Exception as e:  # noqa: BLE001 下载抖动回轮询拿新地址
                    dl = None
                    last_err = f"下载连接失败 {type(e).__name__}: {e}"
                if dl is not None and dl.status_code < 400:
                    out.parent.mkdir(parents=True, exist_ok=True)
                    out.write_bytes(dl.content)
                    return {"task_id": task_id, "refunded": refunded}
                last_err = last_err or f"成片下载 HTTP {dl.status_code}"
                # 落到下方 transient 重试（重新轮询刷新成片地址）
            elif status in ("failed", "fail", "error", "cancelled", "canceled"):
                if progress_cb:
                    progress_cb(phase="failed", provider_task_id=task_id,
                                provider_status="failed", refunded=refunded)
                bal = provider_errors.friendly_error(
                    "Ciyuan", str(data.get("error") or data)[:300])
                if bal:
                    err = ValueError(bal + "（已扣积分自动退回）")
                else:
                    err = ValueError(
                        f"Ciyuan 视频任务失败（积分自动退 refunded={refunded}）: "
                        f"{str(data.get('error') or data)[:300]}")
                err.refunded = refunded  # 落库退款状态
                raise err
            else:
                sleep(interval_sec)
                continue
        elif r is not None:
            if r.status_code not in (404, 429, 500, 502, 503, 504):
                r.raise_for_status()
            last_err = f"HTTP {r.status_code}"
        # transient：404/502/断连/下载失败，有限重试
        if transient_since is None:
            transient_since = now()
        if progress_cb:
            progress_cb(phase="polling", provider_task_id=task_id,
                        provider_status=f"平台查询暂时不可用（{last_err}），重试中")
        if now() - transient_since >= retry_window_sec:
            if progress_cb:
                progress_cb(phase="unknown", provider_task_id=task_id,
                            provider_status="已扣费状态不明")
            raise CiyuanPollUnknownError(
                f"Ciyuan 已扣费状态不明：任务 {task_id} 轮询重试 "
                f"{int(retry_window_sec)} 秒仍查不到（{last_err}），任务可能"
                "仍在生成或已完成。不要重新生成（二次扣费），稍后点"
                "「按平台任务号恢复下载」再查（查询不计费；404 也可能是"
                "任务不属于当前账户）", task_id=task_id)
        sleep(interval_sec)
    if progress_cb:
        progress_cb(phase="unknown", provider_task_id=task_id,
                    provider_status="已扣费状态不明")
    raise CiyuanPollUnknownError(
        f"Ciyuan 已扣费状态不明：任务 {task_id} 轮询超时，任务可能仍在"
        "生成。不要重新生成，稍后按平台任务号恢复下载",
        task_id=task_id)

def dashscope_host() -> str:
    """百炼端点：填了 WorkspaceId 用专属域名，否则回退 WAN3_API_HOST。"""
    from .config import settings
    if settings.dashscope_workspace_id:
        return (f"https://{settings.dashscope_workspace_id}."
                f"{settings.dashscope_region}.maas.aliyuncs.com")
    return settings.wan3_api_host.rstrip("/")


def _poll_and_download(client, *, poll_url: str, headers: dict, out: Path,
                       extract_url, timeout: int = 1800, interval: int = 10,
                       provider: str = "", progress_cb=None,
                       provider_task_id: str = "") -> dict:
    deadline = time.time() + timeout
    while time.time() < deadline:
        r = client.get(poll_url, headers=headers)
        r.raise_for_status()
        data = r.json()
        status, url = extract_url(data)
        if progress_cb:
            progress_cb(phase="polling", provider_task_id=provider_task_id,
                        provider_status=str(status or "processing"))
        if status in ("SUCCEEDED", "succeeded") and url:
            dl = client.get(url)
            dl.raise_for_status()
            out.parent.mkdir(parents=True, exist_ok=True)
            out.write_bytes(dl.content)
            return data
        if status in ("FAILED", "failed", "CANCELED", "cancelled"):
            raw = json.dumps(data, ensure_ascii=False)[:400]
            bal = provider_errors.friendly_error(provider, raw) if provider else None
            if bal:
                raise ValueError(bal)
            raise ValueError(f"视频任务失败: {raw}")
        time.sleep(interval)
    raise ValueError("视频任务轮询超时")


def _duplicate_block_reason(seg: dict) -> str:
    """⑤重复硬拦文案（正文完全重复/台词完全重复超出段同口径）。"""
    if seg.get("duplicate_dialogue"):
        with_txt = "=".join(seg.get("duplicate_dialogue_with") or [])
        return (f"段{seg['index']} 台词与其它段完全重复"
                + (f"（{with_txt}）" if with_txt else "")
                + "，已拦截不提交不扣费：回③删段或用「重写指定段」"
                "重写本段后再生成")
    if seg.get("duplicate_body"):
        return (f"段{seg['index']} 正文与其它段完全重复"
                "（疑似复制凑时长），已拦截不提交不扣费："
                "回③删段或用「重写指定段」重写本段后再生成")
    return ""


def _tail_waiting_reason(seg: dict) -> str:
    tf = seg.get("tail_frame") or {}
    if tf.get("waiting"):
        return (f"段{seg['index']} 与段{tf.get('prev_index')}同场连续，"
                "尾帧衔接等待上一段选定版：先生成上一段并选定版本"
                "（抽尾帧作本段首帧），再生成本段；未提交不扣费")
    return ""


def _extract_tail_rel(p, out: Path) -> str:
    """成片落盘后抽尾帧供下一连续段衔接；抽不出返回空不阻断登记。"""
    try:
        from . import media
        tail = media.extract_tail_frame(out)
        if tail and Path(tail).is_file():
            return Path(tail).relative_to(p.root).as_posix()
    except Exception:  # noqa: BLE001 尾帧是衔接资产，失败不掩盖成片
        pass
    return ""


def run_segment_api(p, ep: str, index: int, *, model: str,
                    resolution: str | None = None,
                    instruction: str = "", prompt_override=None,
                    client=None, progress_cb=None, scope=None) -> dict:
    """API 套单段生成（调用方已过 confirm 门禁）：提交→轮询→下载→登记版本。"""
    _studio = (scope or {}).get("studio_label") or "商品短剧"
    import httpx
    from . import media, nodes
    from .pd_doc_edit import _apply_segment_prompt_override  # 延迟直引防循环（pd_doc_edit 顶层引本模块）
    from .config import settings
    # 五步只留 Seedance 2.5 480P：旧模型/720P 提交拦截不扣费
    # （resume_segment_api 恢复已提交旧任务不受此限）
    if model != "seedance-2.5":
        raise ValueError(f"{_studio}只支持 Muse ¥0 与 Seedance 2.5 480P"
                         f"（收到 {model}，提交已拦截不扣费）")
    if resolution and resolution.upper() != "480P":
        raise ValueError(f"{_studio}固定 480P，不支持 {resolution.upper()}"
                         "（720P 已移除，提交已拦截不扣费）")
    resolution = "480P"
    status = segments_status(p, ep, model=model, resolution=resolution,
                             scope=scope)
    seg = next((s for s in status["segments"] if s["index"] == index), None)
    # 重复硬拦：无改稿直接拦；带 prompt_override（前端确认框总会传，
    # 未改也传）先落改稿再按新提示词复检，仍重复照样拦——不能因
    # 传了 override 就绕过（旧口径 duplicate_body 可被绕过）。
    if seg and prompt_override is None and _duplicate_block_reason(seg):
        raise ValueError(_duplicate_block_reason(seg))
    if seg and prompt_override is None and _duration_block_reason(seg):
        raise ValueError(_duration_block_reason(seg))
    if seg and prompt_override is None \
            and _duration_range_block_reason(seg):
        raise ValueError(_duration_range_block_reason(seg))
    if not seg:
        raise ValueError(f"段{index} 不存在：还缺③段提示词，先去③生成段提示词")
    if seg.get("ref_over_limit"):
        raise ValueError(
            f"段{index} 参考素材超限 {seg.get('ref_counts')}，上限 "
            f"{seg.get('ref_limits')}（图片≤10/视频≤5/音频≤5），"
            "提交已拦截不扣费：回③拆段或减挂（优先主出镜人物+场景"
            "+产品，反应/背景人物与小道具先取舍）后再生成")
    if seg["missing"]:
        raise ValueError(f"段{index} 缺设定图 {seg['missing']}，先去④设定图补齐")
    # 重生改提示词：校验通过后才落盘为当前提示词（旧版备份+历史），
    # 再按新提示词重算挂载/缺图/超限，确认框素材口径不变
    if _apply_segment_prompt_override(p, ep, index, prompt_override,
                                      instruction, seg.get("prompt") or "",
                                      scope=scope):
        status = segments_status(p, ep, model=model, resolution=resolution,
                                 scope=scope)
        seg = next((x for x in status["segments"] if x["index"] == index), None)
        if not seg:
            raise ValueError(f"段{index} 不存在")
        if seg.get("ref_over_limit"):
            raise ValueError(
                f"段{index} 改后提示词参考素材超限 {seg.get('ref_counts')}，"
                "提交已拦截不扣费：回③拆段或减挂后再生成")
        if seg["missing"]:
            raise ValueError(f"段{index} 缺设定图 {seg['missing']}，先去④设定图补齐")
    if _duplicate_block_reason(seg):
        raise ValueError(_duplicate_block_reason(seg))
    # 确认框里改长分镜（如 15s 段头改到 28s）改稿已落盘保留，
    # 但提交秒数仍是段头：硬拦不扣费，先一键同步段头到 28s
    # 再确认生成（费用按新秒数重新确认），不静默按段头提交
    if _duration_block_reason(seg):
        raise ValueError(_duration_block_reason(seg))
    if _duration_range_block_reason(seg):
        raise ValueError(_duration_range_block_reason(seg))
    if _tail_waiting_reason(seg):
        raise ValueError(_tail_waiting_reason(seg))
    spec = model_spec(model)
    # key池批1：按项目主人账号解析本段实际用哪把key（管理员代点也用
    # 主人指派；漫剧 scope 复用本函数同样生效，不改漫剧文件）。
    from . import key_pool as _kp
    _channel = {"ciyuan": "ciyuan", "ark": "ark"}.get(spec["provider"])
    _rk = None
    if _channel:
        _global = (settings.ciyuanart_api_key if _channel == "ciyuan"
                   else settings.ark_api_key)
        try:
            _rk = _kp.resolve(p.owner(), _channel, _global)
        except _kp.KeyPoolError as e:
            raise ValueError(str(e)) from e
    _charged = {"charged": False, "provider_task_id": "", "refunded": None,
                "key_ref": _rk.ref() if _rk else {}}
    _orig_cb = progress_cb
    def progress_cb(**kw):  # noqa: F811 包装：捕获已扣费信号供失败入账
        if kw.get("charged"):
            _charged["charged"] = True
        if kw.get("provider_task_id"):
            _charged["provider_task_id"] = kw["provider_task_id"]
            _charged["charged"] = True
        if kw.get("refunded") not in (None, ""):
            _charged["refunded"] = kw["refunded"]
        if _orig_cb:
            _orig_cb(**kw)
    if progress_cb:
        # 提交前先落账号+key标签到 job（重启恢复靠它用同一把key轮询）
        progress_cb(phase="submitting", provider_status="",
                    **(_rk.ref() if _rk else {}))
    from . import styles as _styles
    _style = _styles.project_style(p, ep)
    if spec["provider"] == "minimax":
        # H3 段生产：首帧驱动（只挂图1），复用 media 适配器与计费登记
        prompt_h3 = _styles.apply_style_to_prompt(seg["prompt"], _style)
        if instruction.strip():
            from .checker import video_instruction_block
            prompt_h3 = video_instruction_block(instruction.strip()) + "\n" + prompt_h3
        prompt_h3 = prompt_with_negatives(prompt_h3, status["negative"])
        first = seg["uploads"][0]["path"] if seg["uploads"] else None
        vspec = media.VideoJobSpec(
            prompt=prompt_h3, duration=int(round(seg["duration"])),
            ratio=nodes.project_aspect(p), resolution=resolution,
            provider="minimax-h3",
            mode="first_frame" if first else "text_to_video",
            first_frame=first, node_id=f"SEG-{index:02d}")
        job = media.run_video_spec(p, vspec, ep=ep)
        out_h3 = Path(job["output_path"])
        entry = register_segment_version(
            p, ep, index, out_h3, model=job.get("model") or spec["model_id"],
            cost=job.get("cost") or segment_price(model, seg["duration"], resolution)["cost"],
            source="api", scope=scope)
        ver = entry["versions"][-1]["version"] if entry["versions"] else 1
        return {"index": index, "path": out_h3.relative_to(p.root).as_posix(),
                "version": ver, "cost": job.get("cost"), "entry": entry}
    # ⑤视频提示词带当前画风（段提示词已含风格块时 apply 内部不重复堆叠）；
    # 图号按实际传入参考图重写（超限舍弃后顺移，清单与传入一致）
    from . import pd_looks as _looks
    prompt = _looks.rewrite_ref_numbers(seg.get("prompt_submit") or seg["prompt"], seg.get("refs") or [],
                                        word=spec["ref_word"])
    prompt = _styles.apply_style_to_prompt(prompt, _style)
    if instruction.strip():
        from .checker import video_instruction_block
        prompt = video_instruction_block(instruction.strip()) + "\n" + prompt
    image_paths = [p.root / r["path"] for r in seg.get("refs") or []]
    _tf = seg.get("tail_frame") or {}
    first_frame = (p.root / _tf["path"]) if _tf.get("available") \
        and _tf.get("path") else None
    if first_frame is not None:
        prompt = (f"【首帧来源：尾帧接力】本段与段{_tf.get('prev_index')}"
                  "同场连续，以随附首帧（上一段选定版尾帧）为视频第一帧"
                  "衔接生成，人物/场景/光线保持连续。\n" + prompt)
    ratio = nodes.project_aspect(p)
    out_dir = _unit_dir(p, ep, scope) / "制作成果" / "视频"
    out, version = media.versioned_output_path(out_dir, f"SEG-{index:02d}", ".mp4")
    price = segment_price(model, seg["duration"], resolution)
    client = client or httpx.Client(timeout=120)
    try:
        return _run_segment_provider(p, ep, index, model=model, spec=spec,
                                     seg=seg, status=status, prompt=prompt,
                                     image_paths=image_paths, ratio=ratio,
                                     out=out, version=version, price=price,
                                     resolution=resolution,
                                     instruction=instruction, client=client,
                                     progress_cb=progress_cb, settings=settings,
                                     media=media, first_frame=first_frame, rk=_rk,
                                     scope=scope)
    except Exception as exc:  # noqa: BLE001 已扣费失败入账后原样抛出
        refunded = getattr(exc, "refunded", None)
        if refunded in (None, ""):
            refunded = _charged.get("refunded")
        charged = bool(_charged.get("charged")
                       or getattr(exc, "charged_unknown", False)
                       or getattr(exc, "task_id", ""))
        if charged:
            try:
                media._record_job(
                    id=f"SEG-{index:02d}-fail-{int(time.time() * 1000)}",
                    pid=p.root.name, ep=ep, shot=f"SEG-{index:02d}",
                    provider=model, model=spec["model_id"],
                    seconds=seg["duration"],
                    price=price["unit_price_per_second"], cost=price["cost"],
                    status="failed", suite="api", version=version,
                    node_type="segment", node_id=f"SEG-{index:02d}",
                    task_file="",
                    account=(_charged.get("key_ref") or {}).get("account"),
                    key_label=(_charged.get("key_ref") or {}).get("key_label"),
                    params_json=json.dumps(
                        {"resolution": resolution, "charged": True,
                         **((scope or {}).get("ledger") or {}),
                         "refunded": refunded,
                         **(_charged.get("key_ref") or {}),
                         "provider_task_id": (_charged.get("provider_task_id")
                                              or getattr(exc, "task_id", ""))},
                        ensure_ascii=False),
                    error=str(exc)[:300], created_at=time.time())
            except Exception:  # noqa: BLE001 入账失败不掩盖原错误
                pass
        raise


def _run_segment_provider(p, ep, index, *, model, spec, seg, status, prompt,
                          image_paths, ratio, out, version, price, resolution,
                          instruction, client, progress_cb, settings, media,
                          first_frame=None, rk=None, scope=None):
    if spec["provider"] == "dashscope":
        if not settings.wan3_configured:
            raise ValueError("DASHSCOPE_API_KEY 未配置（填 app/.env 后重启）")
        headers = {"Authorization": f"Bearer {settings.dashscope_api_key}",
                   "Content-Type": "application/json", "X-DashScope-Async": "enable"}
        payload = dashscope_payload(model, prompt, image_paths,
                                    duration=seg["duration"], ratio=ratio,
                                    resolution=resolution, negative=status["negative"])
        host = dashscope_host()
        r = client.post(f"{host}/api/v1/services/aigc/video-generation/video-synthesis",
                        headers=headers, json=payload)
        if getattr(r, "status_code", 200) >= 400:
            bal = provider_errors.friendly_error("百炼", r.text[:300],
                                                 r.status_code)
            if bal:
                raise ValueError(bal)
            raise ValueError(f"百炼提交失败 HTTP {r.status_code}: {r.text[:300]}")
        task_id = (r.json().get("output") or {}).get("task_id")
        if not task_id:
            raise ValueError(f"百炼未返回 task_id: {r.text[:300]}")
        _poll_and_download(
            client, poll_url=f"{host}/api/v1/tasks/{task_id}", headers=headers,
            out=out,
            extract_url=lambda d: ((d.get("output") or {}).get("task_status"),
                                   (d.get("output") or {}).get("video_url")),
            provider="百炼", progress_cb=progress_cb,
            provider_task_id=str(task_id))
    elif spec["provider"] == "ciyuan":
        payload = ciyuan_payload(prompt, image_paths, duration=seg["duration"],
                                 ratio=ratio, resolution=resolution,
                                 negative=status["negative"],
                                 first_frame=first_frame)
        res = _call_with_key(
            run_ciyuan_video, client, payload, out, progress_cb=progress_cb,
            _key_kw={"account": rk.account if rk else p.owner(),
                     "key_ref": rk.ref() if rk else None})
        if res.get("cost_points") not in (None, ""):
            try:
                price = {**price, "cost": float(res["cost_points"])}
            except (TypeError, ValueError):
                pass
    else:
        _ark_key = rk.key if rk else settings.ark_api_key
        if not _ark_key:
            raise ValueError("ARK_API_KEY 未配置（填 app/.env 后重启）")
        headers = {"Authorization": f"Bearer {_ark_key}",
                   "Content-Type": "application/json"}
        payload = seedance_payload(model, prompt, image_paths,
                                   duration=seg["duration"], ratio=ratio,
                                   resolution=resolution, negative=status["negative"])
        if model == "seedance" and settings.seedance_model:
            payload["model"] = settings.seedance_model
        base = settings.ark_base_url.rstrip("/")
        r = client.post(f"{base}/contents/generations/tasks",
                        headers=headers, json=payload)
        if getattr(r, "status_code", 200) >= 400:
            bal = provider_errors.friendly_error("火山方舟", r.text[:300],
                                                 r.status_code)
            if bal:
                raise ValueError(bal)
            raise ValueError(f"方舟提交失败 HTTP {r.status_code}: {r.text[:300]}")
        task_id = r.json().get("id")
        if not task_id:
            raise ValueError(f"方舟未返回任务 id: {r.text[:300]}")
        _poll_and_download(
            client, poll_url=f"{base}/contents/generations/tasks/{task_id}",
            headers=headers, out=out,
            extract_url=lambda d: (d.get("status"),
                                   (d.get("content") or {}).get("video_url")),
            provider="火山方舟", progress_cb=progress_cb,
            provider_task_id=str(task_id))
    actual_model = (settings.ciyuanart_seedance_model
                    if spec["provider"] == "ciyuan" else spec["model_id"])
    entry = register_segment_version(
        p, ep, index, out, model=actual_model,
        cost=price["cost"], source="api",
        prompt=seg.get("prompt") or "", instruction=instruction,
        tail_frame=_extract_tail_rel(p, out), scope=scope)
    try:
        media._record_job(id=f"SEG-{index:02d}-v{version}-{int(time.time())}",
                          pid=p.root.name, ep=ep, shot=f"SEG-{index:02d}",
                          provider=model, model=actual_model,
                          seconds=seg["duration"], price=price["unit_price_per_second"],
                          cost=price["cost"], status="succeeded", suite="api",
                          version=version, node_type="segment",
                          node_id=f"SEG-{index:02d}", task_file="",
                          account=rk.account if rk else None,
                          key_label=rk.label if rk else None,
                          params_json=json.dumps(
                              {"resolution": resolution,
                               "instruction": instruction,
                               **((scope or {}).get("ledger") or {}),
                               **(rk.ref() if rk else {})},
                              ensure_ascii=False),
                          output_path=str(out), created_at=time.time())
    except Exception:
        pass
    return {"index": index, "path": out.relative_to(p.root).as_posix(),
            "version": version, "cost": price["cost"], "entry": entry}


def resume_segment_api(p, ep: str, index: int, *, model: str,
                       provider_task_id: str, resolution: str | None = None,
                       client=None, progress_cb=None,
                       select_version: bool = True, scope=None,
                       key_ref: dict | None = None) -> dict:
    """服务重启恢复：只轮询已提交的平台任务并登记版本，绝不重新提交计费。"""
    import httpx
    from . import media
    from .config import settings
    if not provider_task_id:
        raise ValueError("无平台任务 id，无法恢复轮询（状态不明，勿重新生成）")
    resolution = (resolution or default_resolution(model)).upper()
    status = segments_status(p, ep, model=model, resolution=resolution,
                             scope=scope)
    seg = next((s for s in status["segments"] if s["index"] == index), None)
    if not seg:
        raise ValueError(f"段{index} 不存在，无法登记恢复的视频")
    spec = model_spec(model)
    out_dir = _unit_dir(p, ep, scope) / "制作成果" / "视频"
    out, version = media.versioned_output_path(out_dir, f"SEG-{index:02d}", ".mp4")
    price = segment_price(model, seg["duration"], resolution)
    client = client or httpx.Client(timeout=120)
    if progress_cb:
        progress_cb(phase="recovering", provider_task_id=provider_task_id,
                    provider_status="恢复轮询中")
    if spec["provider"] == "ciyuan":
        # key_ref=提交时落盘的账号/key标签；空=旧任务用全局key（见 poll）
        res = _call_with_key(poll_ciyuan_video, client, provider_task_id, out,
                             progress_cb=progress_cb,
                             _key_kw={"key_ref": key_ref})
        if res.get("cost_points") not in (None, ""):
            try:
                price = {**price, "cost": float(res["cost_points"])}
            except (TypeError, ValueError):
                pass
    elif spec["provider"] == "dashscope":
        headers = {"Authorization": f"Bearer {settings.dashscope_api_key}"}
        _poll_and_download(
            client, poll_url=f"{dashscope_host()}/api/v1/tasks/{provider_task_id}",
            headers=headers, out=out,
            extract_url=lambda d: ((d.get("output") or {}).get("task_status"),
                                   (d.get("output") or {}).get("video_url")),
            provider="百炼", progress_cb=progress_cb,
            provider_task_id=provider_task_id)
    elif spec["provider"] == "ark":
        from . import key_pool as _kp
        try:
            _rk = _kp.resolve_ref(key_ref, "ark", settings.ark_api_key)
        except _kp.KeyPoolError as e:
            raise ValueError(str(e)) from e
        headers = {"Authorization": f"Bearer {_rk.key}"}
        _poll_and_download(
            client,
            poll_url=f"{settings.ark_base_url.rstrip('/')}/contents/generations/tasks/{provider_task_id}",
            headers=headers, out=out,
            extract_url=lambda d: (d.get("status"),
                                   (d.get("content") or {}).get("video_url")),
            provider="火山方舟", progress_cb=progress_cb,
            provider_task_id=provider_task_id)
    else:
        raise ValueError(f"{spec['label']} 无平台任务恢复通道（状态不明，勿重新生成）")
    actual_model = (settings.ciyuanart_seedance_model
                    if spec["provider"] == "ciyuan" else spec["model_id"])
    entry = register_segment_version(
        p, ep, index, out, model=actual_model,
        cost=price["cost"], source="api", select=select_version,
        tail_frame=_extract_tail_rel(p, out), scope=scope)
    try:
        media._record_job(id=f"SEG-{index:02d}-v{version}-{int(time.time())}",
                          pid=p.root.name, ep=ep, shot=f"SEG-{index:02d}",
                          provider=model, model=actual_model,
                          seconds=seg["duration"],
                          price=price["unit_price_per_second"],
                          cost=price["cost"], status="succeeded", suite="api",
                          version=version, node_type="segment",
                          node_id=f"SEG-{index:02d}", task_file="",
                          account=(key_ref or {}).get("account"),
                          key_label=(key_ref or {}).get("key_label"),
                          params_json=json.dumps(
                              {"resolution": resolution, "recovered": True,
                               **((scope or {}).get("ledger") or {}),
                               **(key_ref or {}),
                               "provider_task_id": provider_task_id},
                              ensure_ascii=False),
                          output_path=str(out), created_at=time.time())
    except Exception:
        pass
    return {"index": index, "path": out.relative_to(p.root).as_posix(),
            "version": version, "cost": price["cost"], "entry": entry,
            "recovered": True}


def create_segment_muse_task(p, ep: str, index: int, *, instruction: str = "",
                             prompt_override=None, scope=None) -> dict:
    """Muse 套单段：建视频任务进队列（巡检生成回写，≤6 段/批由巡检控制）。"""
    from . import nodes
    from .pd_doc_edit import _apply_segment_prompt_override  # 延迟直引防循环（pd_doc_edit 顶层引本模块）
    status = segments_status(p, ep, scope=scope)
    seg = next((s for s in status["segments"] if s["index"] == index), None)
    if not seg:
        raise ValueError(f"段{index} 不存在：还缺③段提示词，先去③生成段提示词")
    if prompt_override is None and _duplicate_block_reason(seg):
        raise ValueError(_duplicate_block_reason(seg)
                         .replace("已拦截不提交不扣费", "建任务已拦截"))
    if prompt_override is None and _duration_block_reason(seg):
        raise ValueError(_duration_block_reason(seg)
                         .replace("⑤已拦截不提交不扣费", "建任务已拦截"))
    if prompt_override is None and _duration_range_block_reason(seg):
        raise ValueError(_duration_range_block_reason(seg)
                         .replace("⑤已拦截不提交不扣费", "建任务已拦截"))
    if seg.get("ref_over_limit"):
        raise ValueError(
            f"段{index} 参考素材超限 {seg.get('ref_counts')}，上限 "
            f"{seg.get('ref_limits')}（图片≤10/视频≤5/音频≤5），"
            "建任务已拦截：回③拆段或减挂后再生成")
    if seg["missing"]:
        raise ValueError(f"段{index} 缺设定图 {seg['missing']}，先去④设定图补齐")
    if _apply_segment_prompt_override(p, ep, index, prompt_override,
                                      instruction, seg.get("prompt") or "",
                                      scope=scope):
        status = segments_status(p, ep, scope=scope)
        seg = next((x for x in status["segments"] if x["index"] == index), None)
        if not seg or seg["missing"] or seg.get("ref_over_limit"):
            raise ValueError(f"段{index} 改后提示词缺图或参考素材超限，建任务已拦截")
    if _duplicate_block_reason(seg):
        raise ValueError(_duplicate_block_reason(seg)
                         .replace("已拦截不提交不扣费", "建任务已拦截"))
    if _duration_block_reason(seg):
        raise ValueError(_duration_block_reason(seg)
                         .replace("⑤已拦截不提交不扣费", "建任务已拦截"))
    if _duration_range_block_reason(seg):
        raise ValueError(_duration_range_block_reason(seg)
                         .replace("⑤已拦截不提交不扣费", "建任务已拦截"))
    if _tail_waiting_reason(seg):
        raise ValueError(_tail_waiting_reason(seg)
                         .replace("未提交不扣费", "建任务已拦截"))
    from . import pd_looks as _looks
    prompt = _looks.rewrite_ref_numbers(seg.get("prompt_submit") or seg["prompt"], seg.get("refs") or [],
                                        word="图")
    prompt = prompt_with_negatives(prompt, status["negative"])
    refs = [{"path": r["path"], "role": "reference_image",
             "label": f"图{r['n']} {r['name']}{r.get('role_label') or ''}"}
            for r in seg.get("refs") or []]
    _tf = seg.get("tail_frame") or {}
    _params = {"duration": int(platform_seconds("seedance-2.5", seg["duration"])),
               "user_instruction": instruction,
               "prompt_edited": prompt_override is not None,
               "segment_prompt": seg["prompt"],
               **((scope or {}).get("ledger") or {})}
    if _tf.get("available") and _tf.get("path"):
        refs.insert(0, {"path": _tf["path"], "role": "first_frame",
                        "label": f"段{_tf.get('prev_index')}选定版尾帧",
                        "source": "tail_frame"})
        _params.update({"chain_prev": f"SEG-{_tf['prev_index']:02d}",
                        "first_frame": _tf["path"],
                        "first_frame_source": "tail_frame",
                        "continuous_with_prev": True})
    return nodes.generate(p, ep=ep, suite="muse", kind="video",
                          mode="reference_to_video", prompt=prompt,
                          node_type="segment", node_id=f"SEG-{index:02d}",
                          label=f"段{index} {seg['title']}",
                          params=_params,
                          references=refs,
                          unit_dir=(scope or {}).get("unit_dir"))
