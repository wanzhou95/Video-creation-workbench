"""漫剧剧本灵活改写（方案最后一项）：想法两级 + 四种改动方式。

定位：②页内的灵活改写层，不新增步骤。四种方式——整集重写
（②该集）、指定场重写、续写下一集（走长剧情增量追加，
manju_source 既有通道）、按建议局部修改（指定场最小改动）。
只改指定范围、其余逐字保留：场级改动由系统拼接（复用
pd_script.replace_script_scene），拼接后校验范围外前缀/后缀
哈希不变；模型越界（多场/错场/场外前言）拦截明示、不写回。

产出只回草稿：付费文本直调（与广告/续写同通道口径）或 Muse
¥0 建任务回写草稿文件，预览 diff（复用 manju_source.diff_source）
+ 影响计数（复用 manju_source._episode_products：③段数/④图数/
⑤已选定段数）后用户确认才写回，取消/放弃不落盘、不自确认。
确认写回留版本：②改编稿版本历史（剧集/EP/改编剧本版本/，
元数据口径与①原文版本统一：号/时间/来源/模型/字数/台词句数/
sha256），手动编辑与 AI 改动走同一 save_adapt_doc 留版本；
存量②文档自动记首版、外部生成补记，不缺版。

一致性：改写后过场次结构/人物表五列校验（复用
manju_adapt.validate_adapted），结构/人物表不合格拦截确认；
与原文台词覆盖差异单独标注口径（想法改剧情时台词可变，
差异明示不假装逐句保留，写回后②状态按既有覆盖闸门显示）。
共享人物表合并复用 manju_adapt.sync_shared_character_table，
同名冲突保留已有并明示。
"""
from __future__ import annotations

import hashlib
import json
import re
import uuid
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

from . import manju_adapt as ma
from . import manju_source as msrc
from . import pd_script
from .manju_ad import _estimate
from .pd_common import _backup_doc_version
from .pd_segments import extract_script_dialogues

MODES = {
    "episode": "整集重写",
    "scene": "指定场重写",
    "local": "按建议局部修改",
    "continue": "续写下一集",
}
DRAFT_NAME = "改写草稿.md"
DRAFT_META_NAME = "改写草稿.json"
VERSION_DIR_NAME = "改编剧本版本"
_SCENE_HEAD = re.compile(r"(?m)^#{1,4}\s*(?:第\s*(\d+)\s*场|场\s*(\d+))\b[^\n]*")


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _hash(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def doc_text(p, episode: int) -> str:
    f = p.ep_dir(ma.ep_id(episode)) / ma.ADAPT_NAME
    return f.read_text(encoding="utf-8", errors="replace") \
        if f.is_file() else ""


def scene_blocks(text: str) -> list[dict]:
    """②正文逐场块（场号/标题/起止偏移/全文），系统拼接的范围单位。"""
    heads = list(_SCENE_HEAD.finditer(text or ""))
    out = []
    for i, m in enumerate(heads):
        end = heads[i + 1].start() if i + 1 < len(heads) else len(text)
        out.append({"scene": int(m.group(1) or m.group(2)),
                    "title": m.group(0).strip().lstrip("#").strip(),
                    "start": m.start(), "end": end,
                    "text": text[m.start():end]})
    return out


def scope_label(mode: str, episode: int, scene=None) -> str:
    ep = ma.ep_id(episode)
    if mode == "episode":
        return f"{ep} 整集改编剧本（其它集与原文不动）"
    if mode in ("scene", "local"):
        return f"{ep} 第{int(scene)}场（本集其它场逐字保留）"
    if mode == "continue":
        return "原文尾部追加下一集剧情（已有集与已制作产物不动）"
    return mode


def _check_mode(mode: str, scene=None) -> None:
    if mode not in MODES:
        raise ValueError(f"未知改动方式: {mode}（可用 "
                         + "/".join(MODES) + "）")
    if mode in ("scene", "local") and not scene:
        raise ValueError(f"「{MODES[mode]}」须指定场号（scene），未生成")


# ------------------------------------------------------------ 范围拼接
def splice_draft(mode: str, episode: int, scene, current: str,
                 draft: str) -> tuple[str, dict]:
    """把模型草稿拼回②全文并校验范围外逐字不变。越界抛 ValueError。

    场级：草稿必须恰好一个场块、场号与指定一致、且以场标题开头
    （场外前言/解释算越界）；系统拼接后前缀/后缀哈希与原文一致。
    整集：范围即本集全文（其它集不在本文内，天然不动）。
    """
    _check_mode(mode, scene)
    draft = (draft or "").strip()
    if not draft:
        raise ValueError("改写草稿为空，未写回")
    if mode == "episode":
        return draft + "\n", {
            "scope": scope_label(mode, episode),
            "outside_unchanged": True,
            "outside_note": "整集为指定范围，其它集文档与原文未触碰"}
    if mode == "continue":
        raise ValueError("续写下一集走长剧情增量追加通道，不拼②文档")
    blocks = scene_blocks(current)
    target = next((b for b in blocks if b["scene"] == int(scene)), None)
    if target is None:
        have = "、".join(str(b["scene"]) for b in blocks) or "无"
        raise ValueError(f"{ma.ep_id(episode)} 改编稿没有第{int(scene)}场"
                         f"（现有场：{have}），未写回")
    heads = list(_SCENE_HEAD.finditer(draft))
    if len(heads) != 1:
        raise ValueError(
            f"模型越界拦截：指定只改第{int(scene)}场，草稿含 "
            f"{len(heads)} 个场标题（须恰好 1 个），未写回、原文保留")
    got_scene = int(heads[0].group(1) or heads[0].group(2))
    if got_scene != int(scene):
        raise ValueError(
            f"模型越界拦截：指定第{int(scene)}场，草稿写的是第{got_scene}场，"
            "未写回、原文保留")
    if heads[0].start() != 0:
        raise ValueError(
            "模型越界拦截：草稿在场标题前有场外文字（解释/前言），"
            "只接受指定场块本身，未写回、原文保留")
    new_text, _ = pd_script.replace_script_scene(current, draft)
    prefix, suffix = current[:target["start"]], current[target["end"]:]
    outside_ok = (new_text.startswith(prefix)
                  and (not suffix or new_text.endswith(suffix))
                  and _hash(new_text[:len(prefix)]) == _hash(prefix)
                  and _hash(new_text[len(new_text) - len(suffix):]
                            if suffix else "") == _hash(suffix))
    if not outside_ok:
        raise ValueError("系统拼接校验失败：指定场外内容哈希变化，"
                         "未写回、原文保留")
    return new_text, {
        "scope": scope_label(mode, episode, scene),
        "outside_unchanged": True,
        "outside_sha256": _hash(prefix + "\x00" + suffix),
        "outside_note": (f"第{int(scene)}场外 {len(prefix) + len(suffix)} 字"
                         "逐字保留（系统拼接+哈希校验通过）")}


# ------------------------------------------------------------ ②版本历史
def _version_dir(p, episode: int) -> Path:
    return p.ep_dir(ma.ep_id(episode)) / VERSION_DIR_NAME


def _read_index(p, episode: int) -> dict | None:
    f = _version_dir(p, episode) / "索引.json"
    if not f.is_file():
        return None
    try:
        val = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return None
    return val if isinstance(val, dict) and val.get("versions") else None


def _write_index(p, episode: int, index: dict) -> None:
    d = _version_dir(p, episode)
    d.mkdir(parents=True, exist_ok=True)
    (d / "索引.json").write_text(
        json.dumps(index, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")


def _append_version(p, episode: int, index: dict | None, text: str,
                    source: str, *, model: str = "", note: str = "",
                    rollback_of: int | None = None,
                    at: str = "") -> tuple[dict, dict]:
    versions = list((index or {}).get("versions") or [])
    version = (max(int(v["version"]) for v in versions) + 1) \
        if versions else 1
    meta = {"version": version, "at": at or _now_iso(), "source": source,
            "model": model, "note": note, "rollback_of": rollback_of,
            "chars": len(text),
            "dialogue_lines": len(extract_script_dialogues(text)),
            "sha256": _hash(text)}
    d = _version_dir(p, episode)
    d.mkdir(parents=True, exist_ok=True)
    (d / f"v{version:03d}.md").write_text(text, encoding="utf-8")
    versions.append(meta)
    index = {"current_version": version, "versions": versions}
    _write_index(p, episode, index)
    return index, meta


def ensure_adapt_history(p, episode: int) -> dict:
    """存量迁移+外部编辑补记（口径同①原文版本）：手动/AI/引擎
    生成写过的②都进同一版本历史，不缺版。"""
    text = doc_text(p, episode)
    index = _read_index(p, episode)
    if not text.strip():
        return {"index": index, "current_version": 0, "migrated": ""}
    if index is None:
        f = p.ep_dir(ma.ep_id(episode)) / ma.ADAPT_NAME
        at = datetime.fromtimestamp(f.stat().st_mtime).isoformat(
            timespec="seconds") if f.is_file() else _now_iso()
        index, meta = _append_version(
            p, episode, None, text,
            "存量改编稿（版本历史启用前已保存，自动为首版）", at=at)
        return {"index": index, "current_version": meta["version"],
                "migrated": "存量改编稿已自动记为 v1"}
    current = int(index.get("current_version") or 0)
    cur = next((v for v in index["versions"]
                if int(v["version"]) == current), None)
    if cur and cur.get("sha256") != _hash(text):
        index, meta = _append_version(
            p, episode, index, text, "外部编辑补记（②被生成/其它入口修改）")
        return {"index": index, "current_version": meta["version"],
                "migrated": f"检测到外部编辑，已补记为 v{meta['version']}"}
    return {"index": index, "current_version": current, "migrated": ""}


def history_payload(p, episode: int) -> dict:
    state = ensure_adapt_history(p, episode)
    index = state["index"] or {"current_version": 0, "versions": []}
    return {"current_version": state["current_version"],
            "versions": [{**v, "is_current":
                          int(v["version"]) == state["current_version"]}
                         for v in index.get("versions") or []],
            "migrated": state["migrated"]}


def version_text(p, episode: int, version: int) -> str:
    f = _version_dir(p, episode) / f"v{int(version):03d}.md"
    if not f.is_file():
        raise ValueError(f"{ma.ep_id(episode)} 改编稿版本 v{version} "
                         "不存在（可能已被手动删除）")
    return f.read_text(encoding="utf-8", errors="replace")


def record_adapt_version(p, episode: int, source: str, *,
                         model: str = "", note: str = "",
                         rollback_of: int | None = None) -> dict:
    """当前②文档留新版本（与当前版相同不重复留版）。"""
    text = doc_text(p, episode)
    index = _read_index(p, episode)
    if index:
        current = int(index.get("current_version") or 0)
        cur = next((v for v in index["versions"]
                    if int(v["version"]) == current), None)
        if cur and cur.get("sha256") == _hash(text):
            return {**cur, "unchanged": True}
    _index, meta = _append_version(
        p, episode, index, text, source, model=model, note=note,
        rollback_of=rollback_of)
    return meta


def save_adapt_doc(p, episode: int, text: str, source: str, *,
                   model: str = "", note: str = "",
                   rollback_of: int | None = None) -> dict:
    """手动编辑与 AI 改动统一写回：备份旧版→写文档→留版本→
    人物表合并进共享表（冲突明示）。调用方负责预览/闸门。"""
    ensure_adapt_history(p, episode)
    ep = ma.ep_id(episode)
    doc_f = p.ep_dir(ep) / ma.ADAPT_NAME
    doc_f.parent.mkdir(parents=True, exist_ok=True)
    if doc_f.exists():
        _backup_doc_version(p, doc_f)
    doc_f.write_text(text if text.endswith("\n") else text + "\n",
                     encoding="utf-8")
    meta = record_adapt_version(p, episode, source, model=model,
                                note=note, rollback_of=rollback_of)
    merge = ma.sync_shared_character_table(p, episode)
    return {"version": meta, "character_merge": merge.get("report") or {}}


# ------------------------------------------------------------ 预览/影响
def impact(p, episode: int) -> dict:
    """写回影响计数（复用长剧情影响口径）：③段/④图/⑤已选定段
    将标过期，产物保留不清除。"""
    products = msrc._episode_products(p, episode)
    return {**products,
            "note": ("确认写回后本集③段提示词、④设定图、⑤已选定段"
                     "按②更新时间标过期需重生/核对，已生成视频登记与"
                     "保留段不清除" if products["segment_count"] or
                     products["video_selected_segments"] else
                     "本集尚无③④⑤产物，写回不影响下游")}


def _dialogue_delta(old_text: str, new_text: str) -> dict:
    old = Counter(d["normalized"]
                  for d in extract_script_dialogues(old_text or ""))
    new = Counter(d["normalized"]
                  for d in extract_script_dialogues(new_text or ""))
    return {"dialogue_old": sum(old.values()),
            "dialogue_new": sum(new.values()),
            "dialogue_added": sum((new - old).values()),
            "dialogue_removed": sum((old - new).values())}


def preview(p, episode: int, mode: str, scene, draft: str) -> dict:
    """草稿预览（不落盘）：范围拼接校验 + diff + 影响 + 一致性。

    结构/人物表不合格进 blockers 拦截确认；与原文台词覆盖差异
    进 warnings 标注口径（想法改剧情时台词可变，差异明示）。
    """
    _check_mode(mode, scene)
    current = doc_text(p, episode)
    if mode != "episode" and not current.strip():
        raise ValueError(f"{ma.ep_id(episode)} 还没有改编剧本："
                         "先生成/保存②，再灵活改写")
    new_text, scope = splice_draft(mode, episode, scene, current, draft)
    try:
        source = ma.episode_slice(p, episode)["slice_text"]
    except ValueError:
        source = ""
    val = ma.validate_adapted(source, new_text)
    blockers = [e for e in val["errors"]
                if not e.startswith("台词未逐句保留")]
    warnings = []
    cov = val["coverage"]
    if cov.get("known") and cov.get("missing_count"):
        warnings.append(
            f"与原文差异口径：原文台词 {cov['total_lines']} 句，改写稿"
            f"覆盖 {cov['covered_lines']} 句、缺/改 {cov['missing_count']} 句"
            "（想法改剧情时台词可变，差异在此明示；写回后②按既有"
            "覆盖闸门显示状态，③以改写稿为准）")
    shared = ma.shared_character_table(p)
    _merged, merge_report = ma.merge_character_rows(
        shared["rows"], ma._character_rows(new_text))
    if merge_report["conflicts"]:
        warnings.append(
            "共享人物表同名冲突 " + "、".join(
                f"{c['name']}·{c['field']}"
                for c in merge_report["conflicts"])
            + "：写回合并时保留已有值不静默覆盖，需改请手动编辑共享表")
    return {"mode": mode, "mode_label": MODES[mode],
            "episode": episode, "ep_id": ma.ep_id(episode),
            "scene": int(scene) if scene else None,
            "scope": scope, "draft_text": draft,
            "diff": msrc.diff_source(current, new_text),
            **_dialogue_delta(current, new_text),
            "impact": impact(p, episode),
            "validation": {"ok": not blockers, "blockers": blockers,
                           "warnings": warnings,
                           "scenes": val["scenes"],
                           "coverage": {k: cov.get(k) for k in
                                        ("known", "total_lines",
                                         "covered_lines",
                                         "missing_count")}},
            "character_merge_preview": merge_report,
            "ideas": ma.idea_for(p, episode, scene),
            "current_version": ensure_adapt_history(
                p, episode)["current_version"]}


# ------------------------------------------------------------ 提示词/估算
def continue_instruction_text(p, episode: int) -> str:
    """续写下一集注入：两级想法 + 本集修改意见（同②口径）。"""
    parts = [ma.idea_prompt_block(p, episode)]
    cfg = p.manju_drama() or {}
    instruction = (cfg.get("instructions") or {}).get(
        ma.ep_id(episode), "")
    if instruction:
        parts.append("修改意见（最高优先级硬约束）：\n" + instruction)
    return "\n\n".join(x for x in parts if x)


def build_prompt(p, episode: int, mode: str, scene=None) -> str:
    _check_mode(mode, scene)
    if mode == "continue":
        raise ValueError("续写下一集提示词走 manju_source 续写通道")
    ep = ma.ep_id(episode)
    current = doc_text(p, episode)
    try:
        source = ma.episode_slice(p, episode)["slice_text"]
    except ValueError:
        source = ""
    shared = ma.shared_character_table(p)
    parts = [
        "你是漫剧剧本灵活改写作者。只输出改写产物正文，不要解释、"
        "不要前言、不要代码块围栏。",
        f"改动方式：{MODES[mode]}。指定范围："
        f"{scope_label(mode, episode, scene)}。"
        "只改指定范围，范围外内容由系统拼接保留，你不得输出范围外"
        "内容、不得改写范围外场次/集。",
    ]
    block = ma.idea_prompt_block(p, episode, scene)
    if block:
        parts.append(block + "\n想法与原文/旧稿冲突时以想法为准，"
                             "并在产物文件头或场内注明改动依据。")
    cfg = p.manju_drama() or {}
    instruction = (cfg.get("instructions") or {}).get(ep, "")
    if instruction:
        parts.append("修改意见（最高优先级硬约束）：\n" + instruction)
    if shared["text"].strip():
        parts.append("全剧共享人物表（同名人物年龄/身份/造型/性格沿用，"
                     "不得改写；新人物补进人物表五列）：\n"
                     + shared["text"].strip())
    if mode == "episode":
        parts.append(
            "输出本集完整改编剧本：文件头（集名/人物表五列）+ "
            "「#### 第N场｜场名 起:止–止:止」场标题带连续时间码、"
            "每场 **场景**｜… 与 **人物**｜… 两行、段落标"
            "【段落N｜Xs｜景别】、对白「**人物名**：（语气）台词」。"
            "无商品植入。未被想法要求改动的剧情/台词尽量逐字保留"
            "旧稿/原文原句；被想法要求改动的台词可改，差异由系统"
            "在预览中标注。")
        if source:
            parts.append(f"本集原文切片（改编依据）：\n{source}")
        if current.strip():
            parts.append(f"本集现有改编稿（重写底稿）：\n{current}")
    else:
        blocks = scene_blocks(current)
        target = next((b for b in blocks if b["scene"] == int(scene)),
                      None)
        if target is None:
            have = "、".join(str(b["scene"]) for b in blocks) or "无"
            raise ValueError(f"{ep} 改编稿没有第{int(scene)}场"
                             f"（现有场：{have}），未生成")
        titles = "；".join(b["title"] for b in blocks)
        parts.append(f"本集场次清单（仅供衔接参考，不得输出其它场）：{titles}")
        if mode == "scene":
            parts.append(
                f"只输出重写后的第{int(scene)}场整场块，以场标题行开头"
                f"「#### 第{int(scene)}场｜…」保留原时间码范围，紧跟 "
                "**场景**｜… 与 **人物**｜… 两行，段落/对白格式同旧稿。"
                "本场剧情按想法重写，未要求改动的台词尽量保留原句。")
        else:
            parts.append(
                f"只输出局部修改后的第{int(scene)}场整场块，以场标题行"
                f"开头「#### 第{int(scene)}场｜…」保留原时间码范围与 "
                "**场景**/**人物** 两行。最小改动：只改想法/建议涉及的"
                "句子与动作，本场其余文字逐字保留，不得顺手润色全场。")
        parts.append(f"第{int(scene)}场现有内容（唯一可改范围）：\n"
                     + target["text"].strip())
    return "\n\n".join(parts)


def estimate(p, episode: int, mode: str, scene=None, *,
             target_chars: int | None = None) -> dict:
    _check_mode(mode, scene)
    if mode == "continue":
        est = msrc.continue_estimate(p, target_chars=target_chars)
        return {**est, "input_chars": est["context_chars"],
                "inputs": ["原文结尾上下文", "共享人物表",
                           "全局/局部想法", "本集修改意见"],
                "scope": scope_label(mode, episode)}
    prompt = build_prompt(p, episode, mode, scene)
    current = doc_text(p, episode)
    if mode == "episode":
        completion = max(len(current), 2000)
    else:
        target = next((b for b in scene_blocks(current)
                       if b["scene"] == int(scene)), None)
        completion = len(target["text"]) if target else 1000
    return {**_estimate(len(prompt), completion),
            "input_chars": len(prompt),
            "inputs": (["本集原文切片", "现有改编稿", "共享人物表",
                        "全局/局部想法", "本集修改意见"]
                       if mode == "episode" else
                       [f"第{int(scene)}场现有内容", "场次清单",
                        "共享人物表", "全局/局部想法", "本集修改意见"]),
            "scope": scope_label(mode, episode, scene)}


# ------------------------------------------------------------ 草稿通道
def _draft_file(p, episode: int) -> Path:
    return p.ep_dir(ma.ep_id(episode)) / DRAFT_NAME


def _draft_meta(p, episode: int) -> dict:
    f = p.ep_dir(ma.ep_id(episode)) / DRAFT_META_NAME
    if not f.is_file():
        return {}
    try:
        val = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return {}
    return val if isinstance(val, dict) else {}


def _write_draft(p, episode: int, draft: str, meta: dict) -> dict:
    ep = ma.ep_id(episode)
    d = p.ep_dir(ep)
    d.mkdir(parents=True, exist_ok=True)
    _draft_file(p, episode).write_text(
        draft if draft.endswith("\n") else draft + "\n", encoding="utf-8")
    meta = {**meta, "episode": episode, "ep_id": ep,
            "based_on_sha256": _hash(doc_text(p, episode)),
            "based_on_version": ensure_adapt_history(
                p, episode)["current_version"],
            "created_at": _now_iso()}
    (d / DRAFT_META_NAME).write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    return meta


def _task_status(p, episode: int, meta: dict) -> str:
    task_id = meta.get("task_id") or ""
    f = p.ep_dir(ma.ep_id(episode)) / ".muse-tasks" / f"{task_id}.json"
    if not task_id or not f.is_file():
        return meta.get("status") or ""
    try:
        return json.loads(f.read_text(encoding="utf-8")).get("status") or ""
    except Exception:
        return meta.get("status") or ""


def draft_state(p, episode: int) -> dict:
    meta = _draft_meta(p, episode)
    f = _draft_file(p, episode)
    text = f.read_text(encoding="utf-8", errors="replace") \
        if f.is_file() else ""
    return {"exists": bool(text.strip()), "chars": len(text),
            "mode": meta.get("mode") or "",
            "mode_label": MODES.get(meta.get("mode") or "", ""),
            "scene": meta.get("scene"),
            "model": meta.get("model") or "",
            "task_id": meta.get("task_id") or "",
            "task_status": _task_status(p, episode, meta),
            "based_on_version": meta.get("based_on_version") or 0,
            "based_on_stale": bool(
                meta.get("based_on_sha256")
                and meta["based_on_sha256"] != _hash(doc_text(p, episode))),
            "created_at": meta.get("created_at") or ""}


def draft_preview(p, episode: int) -> dict:
    meta = _draft_meta(p, episode)
    f = _draft_file(p, episode)
    draft = f.read_text(encoding="utf-8", errors="replace").strip() \
        if f.is_file() else ""
    if not draft:
        raise ValueError("改写草稿还没有回写：等 Muse 巡检生成后刷新，"
                         "或放弃草稿重新改写")
    out = preview(p, episode, meta.get("mode") or "episode",
                  meta.get("scene"), draft)
    out["draft"] = draft_state(p, episode)
    if out["draft"]["based_on_stale"]:
        out["validation"]["warnings"].append(
            "草稿依据的②版本已变化（草稿生成后②又被修改），"
            "确认写回将被拦截，请核对后重新生成草稿")
    return out


def _finish_task(p, episode: int, meta: dict, status: str,
                 note: str) -> None:
    task_id = meta.get("task_id") or ""
    f = p.ep_dir(ma.ep_id(episode)) / ".muse-tasks" / f"{task_id}.json"
    if not task_id or not f.is_file():
        return
    try:
        t = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return
    t.setdefault("history", []).append(
        {"from": t.get("status"), "to": status, "at": _now_iso(),
         "note": note})
    t["status"] = status
    f.write_text(json.dumps(t, ensure_ascii=False, indent=2) + "\n",
                 encoding="utf-8")


def _clear_draft(p, episode: int) -> None:
    for name in (DRAFT_NAME, DRAFT_META_NAME):
        f = p.ep_dir(ma.ep_id(episode)) / name
        if f.is_file():
            f.unlink()


def apply_draft(p, episode: int) -> dict:
    """用户确认后写回草稿：拼接/一致性/依据版本全校验，留版本。"""
    meta = _draft_meta(p, episode)
    state = draft_state(p, episode)
    if state["based_on_stale"]:
        raise ValueError("草稿依据的②版本已变化（草稿生成后②又被"
                         "修改），未写回：请重新生成草稿再预览确认")
    out = draft_preview(p, episode)
    blockers = out["validation"]["blockers"]
    if blockers:
        raise ValueError("改写草稿一致性校验未过，未写回："
                         + "；".join(blockers))
    current = doc_text(p, episode)
    new_text, _scope = splice_draft(
        meta.get("mode") or "episode", episode, meta.get("scene"),
        current, out["draft_text"])
    model = meta.get("model") or ""
    saved = save_adapt_doc(
        p, episode, new_text,
        f"灵活改写·{MODES.get(meta.get('mode') or '', '')}"
        + (f"（{model}）" if model else ""),
        model=model,
        note=scope_label(meta.get("mode") or "episode", episode,
                         meta.get("scene")))
    _finish_task(p, episode, meta, "done", "用户在②diff 预览确认写回")
    _clear_draft(p, episode)
    return {"version": saved["version"],
            "character_merge": saved["character_merge"],
            "impact": out["impact"], "diff": out["diff"],
            "message": (f"{ma.ep_id(episode)} 改写已确认写回并留版本 "
                        f"v{saved['version']['version']}；"
                        + out["impact"]["note"])}


def discard_draft(p, episode: int) -> dict:
    meta = _draft_meta(p, episode)
    existed = _draft_file(p, episode).is_file() or bool(meta)
    _finish_task(p, episode, meta, "cancelled", "用户在②放弃改写草稿")
    _clear_draft(p, episode)
    return {"discarded": existed,
            "message": ("改写草稿已放弃，②改编稿与版本历史未改动"
                        if existed else "没有改写草稿可放弃")}


def rollback(p, episode: int, version: int) -> dict:
    """回滚到任一②版本：写回为新版本（历史不丢），影响明示。"""
    text = version_text(p, episode, version)
    saved = save_adapt_doc(p, episode, text,
                           f"回滚自改编稿 v{int(version)}",
                           rollback_of=int(version))
    return {"version": saved["version"],
            "character_merge": saved["character_merge"],
            "impact": impact(p, episode),
            "message": (f"{ma.ep_id(episode)} 已回滚到 v{int(version)} "
                        f"内容并留新版本 v{saved['version']['version']}"
                        "（历史不丢）；" + impact(p, episode)["note"])}


# ------------------------------------------------------------ 生成
def _llm_client_factory(prefer: str | None):
    from .config import settings
    from .llm import LLMClient
    return LLMClient.from_settings(settings, prefer=prefer)


def generate_paid(p, episode: int, mode: str, scene=None, *,
                  provider: str, client=None) -> dict:
    """付费改写：直调文本通道，产出只回草稿+预览不写②。

    越界草稿在落草稿前拦截明示；取消/不确认时②与版本不动。
    调用方（路由）负责付费权限/confirm/熔断闸门。"""
    prompt = build_prompt(p, episode, mode, scene)
    if client is None:
        client = _llm_client_factory(provider)
    try:
        client.cost_context = (p.root.name, ma.ep_id(episode),
                               "manju-rewrite")
    except Exception:  # noqa: BLE001
        pass
    reply = client.chat(
        [{"role": "system",
          "content": "你是漫剧剧本灵活改写作者，只输出指定范围产物。"},
         {"role": "user", "content": prompt}], tools=[])
    draft = re.sub(r"^```(?:markdown|md)?\s*|\s*```$",
                   "", (reply.text or "").strip()).strip()
    if not draft:
        raise ValueError("文本模型返回的改写为空，未写回，可重试")
    # 越界先拦截：不落草稿、不写②
    splice_draft(mode, episode, scene, doc_text(p, episode), draft)
    model_label = getattr(client, "used_label", "") or provider
    _write_draft(p, episode, draft,
                 {"mode": mode, "scene": int(scene) if scene else None,
                  "model": model_label, "status": "draft"})
    return {"suite": "api", "provider": provider, "model": model_label,
            "draft_text": draft,
            "preview": preview(p, episode, mode, scene, draft),
            "estimate": estimate(p, episode, mode, scene),
            "draft": draft_state(p, episode)}


def create_task(p, episode: int, mode: str, scene=None) -> dict:
    """Muse ¥0 改写：建队列任务回写改写草稿，绝不自确认。

    任务清单与广告/续写草稿通道同形（kind=text + baseline 防
    预存误报）；巡检只写 剧集/EP/改写草稿.md，用户回②看 diff
    预览确认后系统才拼接写回并留版本。"""
    prompt = build_prompt(p, episode, mode, scene)
    ep = ma.ep_id(episode)
    task_dir = p.ep_dir(ep) / ".muse-tasks"
    if task_dir.is_dir():
        for f in sorted(task_dir.glob("*.json"), reverse=True):
            try:
                t = json.loads(f.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            params = t.get("params") or {}
            if t.get("mode") == "manju_rewrite" and t.get("status") in (
                    "pending", "claimed", "generating", "written_back",
                    "awaiting_confirm") \
                    and params.get("rewrite_mode") == mode \
                    and params.get("scene") == (int(scene) if scene else None):
                return {"suite": "muse", "status": "muse_task",
                        "task_id": t.get("task_id"), "created": False,
                        "estimate": estimate(p, episode, mode, scene),
                        "draft": draft_state(p, episode)}
    task_id = f"MT-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:6]}"
    draft_f = _draft_file(p, episode)
    baseline = {"exists": draft_f.is_file(),
                "size": draft_f.stat().st_size if draft_f.is_file() else 0,
                "sha256": _hash(draft_f.read_text(
                    encoding="utf-8", errors="replace"))
                if draft_f.is_file() else ""}
    target_rel = f"剧集/{ep}/{DRAFT_NAME}"
    inputs = [{"path": f"剧集/{ep}/{ma.ADAPT_NAME}", "role": "script",
               "label": "改编剧本.md"}]
    if p.resolve(ma.CHARACTER_REL).is_file():
        inputs.append({"path": ma.CHARACTER_REL, "role": "script",
                       "label": "人物表.md"})
    manifest = {
        "task_id": task_id, "suite": "muse", "kind": "text",
        "mode": "manju_rewrite", "project": p.root.name, "episode": ep,
        "node": {"type": "manju_rewrite", "id": f"{ep}灵活改写",
                 "label": f"漫剧②灵活改写·{MODES[mode]}·{ep}"},
        "asset": None,
        "prompt": (
            "你是 aivideo 的 Muse 半自动执行者。任务：漫剧②剧本"
            f"灵活改写（{MODES[mode]}，范围："
            f"{scope_label(mode, episode, scene)}）。\n" + prompt
            + f"\n\n把改写产物（只写指定范围）写到 {target_rel}"
              "（覆盖写入）。写完把本任务状态置 written_back，"
              "不要自行确认、不要直接改改编剧本.md；用户回②看 diff "
              "预览确认后系统才拼接写回并留版本，越界产物会被拦截。"),
        "negative_prompt": "",
        "params": {"manju_rewrite": True, "rewrite_mode": mode,
                   "scene": int(scene) if scene else None,
                   "episode": episode},
        "inputs": inputs, "references": [], "dialogue_voice": True,
        "chain_prev": "", "blocked_by": "", "stale": False, "history": [],
        "baseline": baseline,
        "target": {"path": target_rel, "version": 1},
        "status": "pending",
        "created_at": datetime.now(timezone.utc).astimezone()
        .isoformat(timespec="seconds"),
        "result": None}
    task_dir.mkdir(parents=True, exist_ok=True)
    (task_dir / f"{task_id}.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    # 草稿元数据先落（依据版本绑定）；草稿正文由巡检回写，
    # 旧草稿正文清掉防误认新任务产物（baseline 已记录）
    if draft_f.is_file():
        draft_f.unlink()
    _write_draft_meta_only(p, episode,
                           {"mode": mode,
                            "scene": int(scene) if scene else None,
                            "model": "Muse · ¥0", "task_id": task_id,
                            "status": "pending"})
    return {"suite": "muse", "status": "muse_task", "task_id": task_id,
            "created": True,
            "estimate": estimate(p, episode, mode, scene),
            "draft": draft_state(p, episode)}


def _write_draft_meta_only(p, episode: int, meta: dict) -> dict:
    ep = ma.ep_id(episode)
    d = p.ep_dir(ep)
    d.mkdir(parents=True, exist_ok=True)
    meta = {**meta, "episode": episode, "ep_id": ep,
            "based_on_sha256": _hash(doc_text(p, episode)),
            "based_on_version": ensure_adapt_history(
                p, episode)["current_version"],
            "created_at": _now_iso()}
    (d / DRAFT_META_NAME).write_text(
        json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    return meta
