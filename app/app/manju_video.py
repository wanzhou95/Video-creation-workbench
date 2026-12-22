"""漫剧新流程⑤逐段生成：逐集段卡 + 共享设定图挂载（复用 pd_video）。

段版本/选版/成片按集隔离（剧集/EP00X/段版本.json、制作成果/），
设定图挂载走项目级共享 设定图/（④同目录，文件名=资产 ID），
同一张图跨集复用不重复计费。通道只 Muse ¥0 + Seedance 2.5 480P，
生成缺失口径/确认/并发/轮询/task 持久化/下载重试/拼接全部走
pd_video + routes_pd 段 job 机制（scope 参数化，商品默认零变化）。
同场连续段尾帧衔接：上一段选定版尾帧作首帧，未选定明示等待。
无产品图/产品使用图：③引用此类挂载在段卡明示拦截。
"""
from __future__ import annotations

from . import manju_assets as _massets
from . import manju_segments as _ms
from . import pd_video, styles
from .pd_common import load_segments, shared_asset_home

MODEL = "seedance-2.5"
RESOLUTION = "480P"


def ep_id(episode: int) -> str:
    return _massets.ep_id(episode)


def build_scope(p, episode: int) -> dict:
    """pd_video scope：共享设定图 + 共享人物表 + 本集②/③口径。"""
    selected = _massets.selected_episodes(p)
    characters, _ct, _view = _massets.shared_characters(p, selected)
    ep = ep_id(episode)
    parsed = load_segments(p.root, ep)
    return {
        "home": shared_asset_home(p.root),
        "characters": characters,
        "script_text": _ms.adapt_text(p, ep),
        "cfg": {},
        # 总时长是台词自然结果：完整性对照用③实际总时长，不设配额
        "target_seconds": float(parsed.get("total_seconds") or 0),
        "assets_scope": _massets.build_scope(p, episode),
        "exclude_kinds": _massets.EXCLUDE_KINDS,
        "studio_label": "漫剧",
        "tail_frame": True,
    }


def _stale_info(p, episode: int, out: dict) -> tuple[str, list[dict]]:
    """⑤过期双向：成片存在且③/画风晚于成片才标过期；无成片是
    未完成不是过期。逐段：选定版之后设定图被重生/替换（图比成片
    新）标该段图已更新，建议单段重生；图未变不假过期。"""
    ep = ep_id(episode)
    reasons: list[str] = []
    splice = out.get("splice") or {}
    if splice.get("path"):
        sp = p.root / splice["path"]
        if sp.is_file():
            sp_mtime = sp.stat().st_mtime
            prompts = p.ep_dir(ep) / _ms.DOC_NAME
            if prompts.is_file() and prompts.stat().st_mtime > sp_mtime + 1:
                reasons.append("③段提示词比成片新，成片仍是旧提示词版本")
            if styles.style_changed_at(p) > sp_mtime + 1:
                reasons.append("画风已切换，成片是旧画风产物")
            from . import manju_source as _msrc
            changed_at, changed_version = _msrc.source_changed_at(
                p, episode)
            if changed_at > sp_mtime + 1:
                reasons.append(
                    f"原文 v{changed_version} 修改了本集，成片是旧"
                    "原文版本（视频登记保留，不静默覆盖）")
    seg_stale: list[dict] = []
    for seg in out.get("segments") or []:
        sel = next((v for v in seg.get("versions") or []
                    if v.get("version") == seg.get("selected")), None)
        if not sel or not sel.get("path"):
            continue
        vf = p.root / sel["path"]
        if not vf.is_file():
            continue
        newer = []
        for ref in seg.get("refs") or []:
            if not ref.get("exists") or not ref.get("path"):
                continue
            rf = p.root / ref["path"]
            if rf.is_file() and rf.stat().st_mtime > vf.stat().st_mtime + 1:
                newer.append(ref["file"])
        if newer:
            seg["stale_refs"] = newer
            seg_stale.append({"index": seg["index"], "files": newer})
    from . import manju_source as _msrc
    changed_at, changed_version = _msrc.source_changed_at(p, episode)
    if changed_at:
        for seg in out.get("segments") or []:
            sel = next((v for v in seg.get("versions") or []
                        if v.get("version") == seg.get("selected")), None)
            if not sel or not sel.get("path"):
                continue
            vf = p.root / sel["path"]
            if vf.is_file() and changed_at > vf.stat().st_mtime + 1:
                seg["source_stale"] = True
                seg["source_stale_reason"] = (
                    f"原文 v{changed_version} 已修改本集，"
                    "本段成片是旧原文版本（保留段不清除）")
    return "；".join(reasons), seg_stale


def segments_status(p, episode: int | None = None) -> dict:
    """⑤段卡状态：未勾选返回空状态引导回①；无③引导回③；
    ③未完成明示但按现有③出卡（生成闸门同商品口径拦截）。"""
    selected = _massets.selected_episodes(p)
    if not selected:
        return {
            "segments": [], "orphan_segments": [], "orphan_warning": "",
            "model": MODEL, "model_label": "Seedance 2.5（Ciyuan）",
            "resolution": RESOLUTION, "total_seconds": 0,
            "missing_count": 0, "preview_missing_cost": 0,
            "preview_total_cost": 0, "preview_missing_indices": [],
            "errors": [], "splice": None, "batch_job": None,
            "running_segments": [], "unknown_segments": [],
            "tail_waiting_segments": [], "stale_reason": "",
            "stale_segments": [], "shared_assets": True,
            "asset_home": _massets.ASSET_HOME_REL,
            "current_episode": None, "selected_episodes": [],
            "episode_state": None, "episode_states": [],
            "empty_reason": "还没有勾选集：先回①保存原文、完成分集并"
                            "勾选 1–2 集，再进⑤逐段生成",
        }
    episode = _massets.resolve_episode(p, episode)
    ep = ep_id(episode)
    out = pd_video.segments_status(p, ep, scope=build_scope(p, episode))
    out["current_episode"] = episode
    out["selected_episodes"] = selected
    out["asset_home"] = _massets.ASSET_HOME_REL
    out["episode_state"] = _massets.episode_segment_state(p, episode)
    out["episode_states"] = [
        _massets.episode_segment_state(p, e) for e in selected]
    stale_reason, stale_segments = _stale_info(p, episode, out)
    out["stale_reason"] = stale_reason
    out["stale_segments"] = stale_segments
    warnings: list[str] = []
    if stale_reason:
        warnings.append("⑤已过期：" + stale_reason
                        + "；重新生成相关段并重新拼接后过期消失")
    if stale_segments:
        warnings.append(
            "段" + "、".join(str(s["index"]) for s in stale_segments)
            + " 的设定图在选定版成片之后已更新（"
            + "、".join(sorted({f for s in stale_segments
                                for f in s["files"]}))
            + "），成片仍是旧图版本；需要时单段重新生成")
    if out.get("tail_waiting_segments"):
        warnings.append(
            "段" + "、".join(str(i) for i in out["tail_waiting_segments"])
            + " 与上一段同场连续，尾帧衔接等待上一段选定版："
            "先生成上一段并选定，再生成这些段（不进生成缺失口径）")
    out["warnings"] = warnings
    if not out["segments"] and not out.get("orphan_segments"):
        out["empty_reason"] = (
            f"{ep} 还没有③段提示词：段卡来自③每段，先回③生成/保存"
            "段提示词，再回④补齐设定图，最后回⑤逐段生成")
    elif out["episode_state"]["status"] not in ("complete", ""):
        out["empty_reason"] = ""
        out["warnings"] = warnings + [
            f"{ep}③段提示词未完成（{out['episode_state']['status']}）："
            "⑤段卡按现有③显示，缺句/重复/超限段生成会被拦截，"
            "建议先回③补齐"]
    else:
        out["empty_reason"] = ""
    return out
