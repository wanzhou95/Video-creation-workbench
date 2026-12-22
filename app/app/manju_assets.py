"""漫剧新流程④设定图：跨集共享资产汇总（复用 pd_assets，不复制逻辑）。

资产落项目级共享目录 设定图/（文件名=资产 ID，与商品④同口径供⑤
挂载），同一文件跨集只一张卡；选中集③合并解析汇总（段标注所属集），
主列表只显当前集③引用，其他选中集引用折叠单列不计数，未引用按
全部选中集判定可清理到备份。人物表用项目级共享 人物表.md 驱动
（②各集人物表打底、共享表优先），无产品图/产品使用图：③若引用
此类资产明确警告并排除。生成/双框/差异化/同脸/素材库/下载重试
全部走 pd_assets scope 参数化共用函数，商品默认行为零变化。
"""
from __future__ import annotations

from pathlib import Path

from . import manju_adapt as _ma
from . import manju_segments as _ms
from . import pd_assets, pd_script
from .pd_common import load_segments, shared_asset_home

ASSET_HOME_REL = "设定图"
EXCLUDE_KINDS = ("product", "product_use")
JOB_EP = "MANJU"  # ④ job 共享键：切集仍看同一批进度


def ep_id(episode: int) -> str:
    return _ma.ep_id(episode)


def selected_episodes(p) -> list[int]:
    cfg = p.manju_drama() or {}
    return [int(e) for e in (cfg.get("selected_episodes") or [])]


def resolve_episode(p, episode: int | None) -> int:
    """当前集：显式传入须在①勾选内；未传取勾选第一集。"""
    selected = selected_episodes(p)
    if not selected:
        raise ValueError("还没有勾选集：先回①保存原文、完成分集并勾选 "
                         "1–2 集，再进④设定图")
    if episode is None:
        return selected[0]
    episode = int(episode)
    if episode not in selected:
        raise ValueError(
            f"第 {episode} 集未在①勾选（已勾选 {selected}），"
            "先回①勾选再操作④设定图")
    return episode


def merged_parsed(p, selected: list[int]) -> dict:
    """选中集③合并解析：段重编唯一序号并标注 episode/ep_id/原段号。"""
    segments: list[dict] = []
    negative = ""
    total = 0.0
    for episode in selected:
        ep = ep_id(episode)
        parsed = load_segments(p.root, ep)
        negative = negative or (parsed.get("negative") or "")
        total += float(parsed.get("total_seconds") or 0)
        for seg in parsed.get("segments") or []:
            merged = dict(seg)
            merged["original_index"] = seg.get("index")
            merged["index"] = len(segments) + 1
            merged["episode"] = episode
            merged["ep_id"] = ep
            segments.append(merged)
    return {"negative": negative, "segments": segments,
            "total_seconds": total}


def shared_characters(p, selected: list[int]):
    """人物名册：各选中集②人物表打底，项目级共享 人物表.md 优先覆盖。

    返回 (characters, char_table, ct_view) 供 pd_assets scope。
    """
    merged: dict[str, dict] = {}
    sources: list[str] = []
    for episode in selected:
        ep = ep_id(episode)
        table = pd_script.parse_character_table(_ms.adapt_text(p, ep))
        if table:
            sources.append(f"{ep}②改编剧本")
            for name, info in table.items():
                merged[name] = {**info, "source": f"{ep}②改编剧本"}
    shared_f = p.resolve(_ma.CHARACTER_REL)
    shared_rows = 0
    if shared_f.is_file():
        table = pd_script.parse_character_table(
            shared_f.read_text(encoding="utf-8", errors="replace"))
        if table:
            sources.append(_ma.CHARACTER_REL)
            shared_rows = len({id(v) for v in table.values()})
            for name, info in table.items():
                merged[name] = {**info,
                                "source": "共享人物表.md（全剧共享）"}
    count = len({id(v) for v in merged.values()})
    char_table = {"found": bool(merged), "sources": sources}
    ct_view = {
        "found": bool(merged), "count": count,
        "source": _ma.CHARACTER_REL if shared_rows else "",
        "source_label": ("人物表.md（全剧共享，跨集复用）" if shared_rows
                         else "、".join(sources)),
        "parse_ok": bool(merged) or not shared_f.is_file(),
        "sources": sources,
    }
    return merged, char_table, ct_view


def _diff_docs(p, selected: list[int]) -> list[tuple[str, Path]]:
    docs: list[tuple[str, Path]] = []
    shared_f = p.resolve(_ma.CHARACTER_REL)
    if shared_f.is_file():
        docs.append((_ma.CHARACTER_REL, shared_f))
    for episode in selected:
        ep = ep_id(episode)
        for name in (_ma.ADAPT_NAME, _ms.DOC_NAME):
            f = p.ep_dir(ep) / name
            if f.is_file():
                docs.append((f"剧集/{ep}/{name}", f))
    return docs


def build_scope(p, episode: int) -> dict:
    selected = selected_episodes(p)
    characters, char_table, ct_view = shared_characters(p, selected)
    home = shared_asset_home(p.root)
    return {
        "home": home,
        "state_dir": home,
        "parsed": merged_parsed(p, selected),
        "characters": characters,
        "char_table": char_table,
        "ct_view": ct_view,
        "cfg": {},
        "exclude_kinds": EXCLUDE_KINDS,
        "current_episode": episode,
        "selected_episodes": selected,
        "diff_docs": _diff_docs(p, selected),
        "diff_target_rel": f"{ASSET_HOME_REL}/人物差异化提示词.json",
        "studio_label": "漫剧",
        "ledger_ep": ep_id(episode),
        "ledger_eps": [ep_id(e) for e in selected],
        "muse_ep": ep_id(episode),
    }


def episode_segment_state(p, episode: int) -> dict:
    """当前集③状态摘要（④空状态/未完成引导回③用）。"""
    try:
        st = _ms.episode_state(p, episode)
        return {"episode": episode, "ep_id": ep_id(episode),
                "status": st.get("status") or "",
                "segment_count": st.get("segment_count") or 0,
                "stale_reason": st.get("stale_reason") or ""}
    except Exception:  # noqa: BLE001 状态读不出不阻断④清单
        parsed = load_segments(p.root, ep_id(episode))
        return {"episode": episode, "ep_id": ep_id(episode),
                "status": "complete" if parsed["segments"] else "not_started",
                "segment_count": len(parsed["segments"]),
                "stale_reason": ""}


def assets_status(p, episode: int | None = None) -> dict:
    selected = selected_episodes(p)
    if not selected:
        return {
            "assets": [], "all_assets": [], "other_episode_assets": [],
            "other_episode_count": 0, "other_episode_missing_count": 0,
            "excluded_assets": [], "warnings": [],
            "missing": [], "missing_generatable": [],
            "missing_incomplete": [], "skipped_missing": [],
            "unreferenced": [], "unreferenced_count": 0,
            "unreferenced_file_count": 0,
            "character_table": {"found": False, "count": 0, "source": "",
                                "source_label": "", "parse_ok": True,
                                "sources": [], "names": []},
            "character_prompts": {"status": "missing", "note": ""},
            "ready": False, "segment_count": 0, "total_segment_count": 0,
            "episode_segment_counts": {},
            "shared_assets": True, "asset_home": ASSET_HOME_REL,
            "current_episode": None, "selected_episodes": [],
            "episode_state": None,
            "empty_reason": "还没有勾选集：先回①保存原文、完成分集并"
                            "勾选 1–2 集，再进④设定图",
            "image_provider": "", "image_model": "", "image_price": 0,
            "image_channels": [], "source_stale_reason": "",
        }
    episode = resolve_episode(p, episode)
    scope = build_scope(p, episode)
    out = pd_assets.assets_status(p, ep_id(episode), scope=scope)
    out["episode_state"] = episode_segment_state(p, episode)
    out["episode_states"] = [episode_segment_state(p, e)
                             for e in selected]
    # 原文修改过期：本集原文版本标记晚于③文档 → ④清单/图可能过期
    from . import manju_source as _msrc
    changed_at, changed_version = _msrc.source_changed_at(p, episode)
    seg_f = p.ep_dir(ep_id(episode)) / _ms.DOC_NAME
    out["source_stale_reason"] = ""
    if changed_at and seg_f.is_file() \
            and changed_at > seg_f.stat().st_mtime + 1:
        out["source_stale_reason"] = (
            f"原文 v{changed_version} 修改了本集，④设定图清单是旧"
            "③版本：先回②③更新后再核对设定图，已生成图保留不清除")
        out["warnings"] = list(out.get("warnings") or []) + [
            out["source_stale_reason"]]
    if not out["segment_count"]:
        out["empty_reason"] = (
            f"{ep_id(episode)} 还没有③段提示词：设定图清单来自③每段的"
            "上传素材清单，先回③生成/保存段提示词，再回④生成设定图"
            "（人物/场景/道具跨集共享，已生成的图不会丢）")
    elif out["episode_state"]["status"] not in ("complete", ""):
        out["empty_reason"] = ""
        out["warnings"] = list(out.get("warnings") or []) + [
            f"{ep_id(episode)}③段提示词未完成"
            f"（{out['episode_state']['status']}）：④清单按现有③汇总，"
            "③补齐后清单会更新、相关图可能标过期；建议先回③补齐"]
    else:
        out["empty_reason"] = ""
    return out
