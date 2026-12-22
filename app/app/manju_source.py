"""漫剧①长剧情持续编辑窗口：原文版本历史 / 逐场 diff / 增量分集 / 续写。

定位：这是①原文的版本化编辑层，不是新步骤。增量新集进入①分集
清单，再按既有口径勾选 1–2 集走②–⑤；修改已制作集只标过期，
绝不静默覆盖已生成视频登记、绝不清⑤保留段、绝不自动清勾选。

落盘（项目内数据，不进 git 代码仓的口径与 projects/ 现有口径一致）：
- 输入/原著.md            当前版原文（②切片来源不变）
- 输入/原著版本/vNNN.md   每一版全文
- 输入/原著版本/索引.json 版本元数据（号/时间/来源/字数/台词句数）
- 输入/分集规划.json      分集清单（带 source_version 与每集来源）
- 输入/续写草稿.md/.json  Muse ¥0 续写回写草稿（确认追加前不进原文）

系统确定性部分（diff/分集/影响计数）零模型调用、零费用；续写付费
走既有文本通道（LLMClient，Ark/智谱与②③同口径），Muse ¥0 建
队列任务回写草稿，产出只追加尾部且必须经 diff 预览确认才写回。
"""
from __future__ import annotations

import difflib
import hashlib
import json
import re
import time
import uuid
from datetime import datetime, timezone
from pathlib import Path

from .manju_plan import _units, estimate_seconds, plan_episodes
from .pd_common import load_segments, resolve_asset_path, shared_asset_home

SOURCE_REL = "输入/原著.md"
PLAN_REL = "输入/分集规划.json"
VERSION_DIR_REL = "输入/原著版本"
VERSION_INDEX_REL = "输入/原著版本/索引.json"
DRAFT_REL = "输入/续写草稿.md"
DRAFT_META_REL = "输入/续写草稿.json"
CHARACTER_REL = "人物表.md"
MAX_SOURCE_CHARS = 2_000_000
CONTINUE_CONTEXT_CHARS = 12_000   # 续写只读原文结尾（明示，不假装全读）
CONTINUE_MIN_CHARS = 500
CONTINUE_MAX_CHARS = 30_000


def _now_iso() -> str:
    return datetime.now().isoformat(timespec="seconds")


def _hash(text: str) -> str:
    return hashlib.sha256((text or "").encode("utf-8")).hexdigest()


def read_source(p) -> str:
    f = p.resolve(SOURCE_REL)
    return f.read_text(encoding="utf-8", errors="replace") \
        if f.is_file() else ""


def read_plan(p) -> dict | None:
    f = p.resolve(PLAN_REL)
    if not f.is_file():
        return None
    try:
        val = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return None
    return val if isinstance(val, dict) else None


def _write_plan(p, plan: dict) -> dict:
    f = p.resolve(PLAN_REL)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n",
                 encoding="utf-8")
    return plan


def _plan_totals(plan: dict) -> None:
    eps = plan.get("episodes") or []
    plan["episode_count"] = len(eps)
    plan["total_estimated_seconds"] = round(
        sum(float(e.get("estimated_seconds") or 0) for e in eps), 1)
    plan["total_dialogue_lines"] = sum(
        int(e.get("dialogue_lines") or 0) for e in eps)


# ------------------------------------------------------------ 版本历史
def _version_file(p, version: int) -> Path:
    return p.resolve(VERSION_DIR_REL) / f"v{int(version):03d}.md"


def _read_index(p) -> dict | None:
    f = p.resolve(VERSION_INDEX_REL)
    if not f.is_file():
        return None
    try:
        val = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return None
    return val if isinstance(val, dict) and val.get("versions") else None


def _write_index(p, index: dict) -> None:
    f = p.resolve(VERSION_INDEX_REL)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(index, ensure_ascii=False, indent=2) + "\n",
                 encoding="utf-8")


def _version_meta(version: int, text: str, source: str, *,
                  filename: str = "", note: str = "",
                  rollback_of: int | None = None,
                  model: str = "", at: str = "") -> dict:
    stats = estimate_seconds(text)
    return {"version": version, "at": at or _now_iso(), "source": source,
            "filename": filename, "note": note,
            "rollback_of": rollback_of, "model": model,
            "chars": len(text),
            "dialogue_lines": stats["dialogue_lines"],
            "sha256": _hash(text)}


def _append_version(p, index: dict | None, text: str, source: str,
                    **kw) -> tuple[dict, dict]:
    versions = list((index or {}).get("versions") or [])
    version = (max(int(v["version"]) for v in versions) + 1) if versions else 1
    meta = _version_meta(version, text, source, **kw)
    f = _version_file(p, version)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    versions.append(meta)
    index = {"current_version": version, "versions": versions}
    _write_index(p, index)
    return index, meta


def version_text(p, version: int) -> str:
    f = _version_file(p, version)
    if not f.is_file():
        raise ValueError(f"原文版本 v{version} 不存在（可能已被手动删除）")
    return f.read_text(encoding="utf-8", errors="replace")


_ENSURE_CACHE: dict = {}


def ensure_history(p) -> dict:
    """存量迁移 + 外部编辑补记，返回 {index, current_version, migrated}。

    - 有原文无版本历史：当前原文自动为首版（来源标注存量）。
    - 原文与当前版不一致（节点工作台等外部路径改过）：补记新版本
      并按 diff 更新分集影响，不让历史缺一版、规划对不上原文。
    - 无原文：空历史（首版放入时再建 v1）。
    """
    # 状态查询高频调用：原文+索引 stat 未变时走缓存，避免每次全量
    # 读文哈希拖慢②③④⑤状态接口（外部编辑改 mtime/size 即失效）
    src_f = p.resolve(SOURCE_REL)
    idx_f = p.resolve(VERSION_INDEX_REL)
    cache_key = str(p.root)
    stamp = (
        (src_f.stat().st_mtime_ns, src_f.stat().st_size)
        if src_f.is_file() else None,
        (idx_f.stat().st_mtime_ns, idx_f.stat().st_size)
        if idx_f.is_file() else None)
    cached = _ENSURE_CACHE.get(cache_key)
    if cached and cached[0] == stamp and stamp[0] is not None \
            and stamp[1] is not None:
        return {**cached[1], "migrated": ""}
    result = _ensure_history_uncached(p)
    src_f = p.resolve(SOURCE_REL)
    idx_f = p.resolve(VERSION_INDEX_REL)
    stamp = (
        (src_f.stat().st_mtime_ns, src_f.stat().st_size)
        if src_f.is_file() else None,
        (idx_f.stat().st_mtime_ns, idx_f.stat().st_size)
        if idx_f.is_file() else None)
    if stamp[0] is not None and stamp[1] is not None:
        _ENSURE_CACHE[cache_key] = (stamp, result)
    return result


def _ensure_history_uncached(p) -> dict:
    text = read_source(p)
    index = _read_index(p)
    if not text.strip():
        return {"index": index, "current_version": 0, "migrated": ""}
    if index is None:
        f = p.resolve(SOURCE_REL)
        at = datetime.fromtimestamp(
            f.stat().st_mtime).isoformat(timespec="seconds") \
            if f.is_file() else _now_iso()
        index, meta = _append_version(
            p, None, text, "存量原文（版本历史启用前已保存，自动为首版）",
            filename=(p.manju_drama() or {}).get("source_filename") or "",
            at=at)
        plan = read_plan(p)
        if plan and not plan.get("source_version"):
            plan["source_version"] = meta["version"]
            for e in plan.get("episodes") or []:
                e.setdefault("origin", "初始规划（存量）")
                e.setdefault("duration_source",
                             "系统分集估算（台词量，存量规划）")
            _write_plan(p, plan)
        return {"index": index, "current_version": meta["version"],
                "migrated": "存量原文已自动记为 v1"}
    current = int(index.get("current_version") or 0)
    cur_meta = next((v for v in index["versions"]
                     if int(v["version"]) == current), None)
    if cur_meta and cur_meta.get("sha256") != _hash(text):
        old_text = ""
        try:
            old_text = version_text(p, current)
        except ValueError:
            old_text = ""
        index, meta = _append_version(
            p, index, text, "外部编辑补记（原文被其它入口修改）")
        _apply_plan(p, old_text, text, meta["version"])
        return {"index": index, "current_version": meta["version"],
                "migrated": f"检测到外部编辑，已补记为 v{meta['version']}"}
    return {"index": index, "current_version": current, "migrated": ""}


def history_payload(p) -> dict:
    state = ensure_history(p)
    index = state["index"] or {"current_version": 0, "versions": []}
    versions = []
    for v in index.get("versions") or []:
        versions.append({**v, "is_current":
                         int(v["version"]) == state["current_version"]})
    return {"current_version": state["current_version"],
            "versions": versions, "migrated": state["migrated"]}


# ------------------------------------------------------------ diff
def _unit_key(unit: dict) -> str:
    return re.sub(r"\s+", "", unit.get("text") or "")


def _scene_entry(change: str, old_u: dict | None,
                 new_u: dict | None) -> dict:
    def stats(u):
        if not u:
            return 0, 0
        return len(u["text"]), estimate_seconds(u["text"])["dialogue_lines"]
    oc, od = stats(old_u)
    nc, nd = stats(new_u)
    title = (new_u or old_u or {}).get("title") or "（无标题场次/段落）"
    snippet_src = (new_u or old_u or {}).get("text") or ""
    snippet = re.sub(r"\s+", " ", snippet_src).strip()[:80]
    return {"change": change,
            "change_label": {"added": "新增", "modified": "修改",
                             "deleted": "删除"}[change],
            "title": title,
            "old_title": (old_u or {}).get("title") or "",
            "chapter": (new_u or old_u or {}).get("chapter") or "",
            "chars_old": oc, "chars_new": nc,
            "dialogue_old": od, "dialogue_new": nd,
            "snippet": snippet}


def diff_source(old_text: str, new_text: str) -> dict:
    """逐场（章节/场次单元）diff + 台词句数变化。纯尾部追加明示。"""
    old_text = old_text or ""
    new_text = new_text or ""
    old_stats = estimate_seconds(old_text)
    new_stats = estimate_seconds(new_text)
    pure_append = bool(
        old_text.strip() and len(new_text) > len(old_text)
        and new_text.rstrip().startswith(old_text.rstrip())
        and new_text[len(old_text.rstrip()):].strip())
    unchanged = _hash(old_text) == _hash(new_text)
    old_units, _ = _units(old_text) if old_text.strip() else ([], "")
    new_units, _ = _units(new_text) if new_text.strip() else ([], "")
    scenes: list[dict] = []
    counts = {"added": 0, "modified": 0, "deleted": 0}
    matcher = difflib.SequenceMatcher(
        a=[_unit_key(u) for u in old_units],
        b=[_unit_key(u) for u in new_units], autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        olds, news = old_units[i1:i2], new_units[j1:j2]
        if tag == "replace":
            for k in range(max(len(olds), len(news))):
                o = olds[k] if k < len(olds) else None
                n = news[k] if k < len(news) else None
                change = "modified" if o and n else \
                    ("deleted" if o else "added")
                counts[change] += 1
                scenes.append(_scene_entry(change, o, n))
        elif tag == "delete":
            for o in olds:
                counts["deleted"] += 1
                scenes.append(_scene_entry("deleted", o, None))
        elif tag == "insert":
            for n in news:
                counts["added"] += 1
                scenes.append(_scene_entry("added", None, n))
    if unchanged:
        kind, kind_label = "unchanged", "无变化"
    elif not old_text.strip():
        kind, kind_label = "initial", "首版放入"
    elif pure_append:
        kind, kind_label = "pure_append", "纯增量（只在尾部追加）"
    elif counts["added"] and not counts["modified"] \
            and not counts["deleted"]:
        kind, kind_label = "insert", "中间插入（非纯增量）"
    else:
        kind, kind_label = "modified", "修改/删除已有内容（非纯增量）"
    return {
        "kind": kind, "kind_label": kind_label,
        "pure_append": pure_append, "unchanged": unchanged,
        "chars_old": len(old_text), "chars_new": len(new_text),
        "chars_delta": len(new_text) - len(old_text),
        "dialogue_old": old_stats["dialogue_lines"],
        "dialogue_new": new_stats["dialogue_lines"],
        "dialogue_delta": new_stats["dialogue_lines"]
        - old_stats["dialogue_lines"],
        "scenes_added": counts["added"],
        "scenes_modified": counts["modified"],
        "scenes_deleted": counts["deleted"],
        "scenes": scenes[:200],
        "scenes_truncated": max(0, len(scenes) - 200),
    }


def _appended_text(old_text: str, new_text: str) -> tuple[str, int]:
    """纯追加的新增部分与它在新原文中的起始行偏移（0-based 行数）。"""
    prefix = (old_text or "").rstrip()
    rest = (new_text or "")[len(prefix):]
    stripped = rest.lstrip()
    start_idx = len(prefix) + (len(rest) - len(stripped))
    line_offset = (new_text or "")[:start_idx].count("\n")
    return stripped.rstrip() + "\n", line_offset


def _increment_episodes(old_text: str, new_text: str, version: int,
                        start_episode: int) -> list[dict]:
    """只对新增部分分集规划，集号续排、来源标注增量版本。"""
    increment, line_offset = _appended_text(old_text, new_text)
    plan = plan_episodes(increment)
    out = []
    for i, e in enumerate(plan.get("episodes") or []):
        ep_no = start_episode + i
        entry = {k: v for k, v in e.items() if k != "slice_text"}
        entry["episode"] = ep_no
        entry["ep_id"] = f"EP{ep_no:03d}"
        if not entry.get("title") or entry["title"] == f"第{e['episode']}集":
            entry["title"] = f"增量续写（v{version}）"
        entry["start_line"] = int(e["start_line"]) + line_offset
        entry["end_line"] = int(e["end_line"]) + line_offset
        entry["source_range"] = (f"原文第{entry['start_line']}–"
                                 f"{entry['end_line']}行")
        entry["origin"] = f"增量v{version}"
        entry["added_in_version"] = version
        entry["duration_source"] = \
            f"增量v{version}新增部分系统估算（台词量）"
        entry["notes"] = list(entry.get("notes") or []) + [
            "纯增量追加：只对新增部分分集，已有集未重排"]
        out.append(entry)
    return out


# ------------------------------------------------------------ 影响范围
def _episode_products(p, episode: int) -> dict:
    """该集②③④⑤已有产物计数（单位明示，预览过期范围用）。"""
    ep = f"EP{int(episode):03d}"
    adapt_f = p.ep_dir(ep) / "改编剧本.md"
    parsed = load_segments(p.root, ep)
    segments = parsed.get("segments") or []
    home = shared_asset_home(p.root)
    ref_files = []
    for seg in segments:
        for ref in (seg.get("uploads") or seg.get("refs") or []):
            fname = ref.get("file") if isinstance(ref, dict) else ""
            if fname and fname not in ref_files:
                ref_files.append(fname)
    asset_ready = sum(1 for f in ref_files
                      if resolve_asset_path(home, f).is_file())
    versions_total = selected_total = 0
    reg_f = p.ep_dir(ep) / "段版本.json"
    if reg_f.is_file():
        try:
            reg = json.loads(reg_f.read_text(encoding="utf-8"))
            for entry in (reg or {}).values():
                if isinstance(entry, dict):
                    versions_total += len(entry.get("versions") or [])
                    if entry.get("selected"):
                        selected_total += 1
        except Exception:
            pass
    splice = any((p.ep_dir(ep) / "制作成果").glob("*.mp4")) \
        if (p.ep_dir(ep) / "制作成果").is_dir() else False
    return {"adapt_doc": 1 if adapt_f.is_file()
            and adapt_f.stat().st_size > 0 else 0,
            "segment_count": len(segments),
            "asset_ref_count": len(ref_files),
            "asset_ready_count": asset_ready,
            "video_versions": versions_total,
            "video_selected_segments": selected_total,
            "splice_exists": bool(splice)}


def _affected_episodes(p, old_text: str, new_text: str,
                       diff: dict) -> list[dict]:
    """非纯增量时受影响集：旧行范围与 diff 单元重叠/插入点归属。

    插入内容归到插入点之前一集（与规划重映射同口径）；纯追加与
    首版不影响已有集。"""
    plan = read_plan(p)
    episodes = (plan or {}).get("episodes") or []
    if not episodes or diff["kind"] in ("initial", "pure_append",
                                        "unchanged"):
        return []
    old_units, _ = _units(old_text)
    new_units, _ = _units(new_text)
    touched_old_lines: set[int] = set()
    insert_points: list[int] = []
    matcher = difflib.SequenceMatcher(
        a=[_unit_key(u) for u in old_units],
        b=[_unit_key(u) for u in new_units], autojunk=False)
    for tag, i1, i2, _j1, _j2 in matcher.get_opcodes():
        if tag == "equal":
            continue
        for u in old_units[i1:i2]:
            touched_old_lines.update(
                range(int(u["start_line"]), int(u["end_line"]) + 1))
        if tag == "insert":
            insert_points.append(
                int(old_units[i1 - 1]["end_line"]) if i1 > 0 else 1)
    selected = set((p.manju_drama() or {}).get("selected_episodes") or [])
    out = []
    for e in episodes:
        start, end = int(e.get("start_line") or 0), int(e.get("end_line") or 0)
        hit = any(start <= ln <= end for ln in touched_old_lines)
        if not hit:
            for pos in insert_points:
                owner = _insert_owner(episodes, pos)
                if owner == e.get("episode"):
                    hit = True
                    break
        if hit:
            out.append({"episode": e["episode"], "ep_id": e.get("ep_id"),
                        "title": e.get("title") or "",
                        "selected": e["episode"] in selected,
                        "products": _episode_products(p, e["episode"])})
    return out


def _insert_owner(episodes: list[dict], pos_line: int) -> int | None:
    """插入点（旧原文行号）归属集：所在集，否则之前最近一集。"""
    owner = None
    for e in episodes:
        if int(e.get("start_line") or 0) <= pos_line:
            owner = e.get("episode")
        if int(e.get("start_line") or 0) <= pos_line \
                <= int(e.get("end_line") or 0):
            return e.get("episode")
    return owner if owner is not None else (
        episodes[0].get("episode") if episodes else None)


def preview_change(p, new_text: str) -> dict:
    """保存前预览：diff + 影响范围 + 纯增量新集规划（不落盘）。"""
    state = ensure_history(p)
    old_text = read_source(p)
    diff = diff_source(old_text, new_text)
    plan = read_plan(p)
    episodes = (plan or {}).get("episodes") or []
    new_episodes = []
    if diff["pure_append"]:
        start = (max(int(e["episode"]) for e in episodes) + 1) \
            if episodes else 1
        new_episodes = _increment_episodes(
            old_text, new_text, state["current_version"] + 1, start)
    affected = _affected_episodes(p, old_text, new_text, diff)
    selected = (p.manju_drama() or {}).get("selected_episodes") or []
    return {"diff": diff, "affected_episodes": affected,
            "new_episodes": new_episodes,
            "current_version": state["current_version"],
            "selected_episodes": selected,
            "selection_note": (
                "已有勾选集保留不清除；受影响勾选集将标过期，"
                "引导回②重新改编" if selected else "尚无勾选集"),
            "plan_note": (
                "纯增量：只对新增部分分集规划并追加新集，已有集规划/"
                "勾选/②–⑤产物完全不动" if diff["pure_append"] else
                "首版：保存后系统分集规划，再勾选 1–2 集"
                if diff["kind"] == "initial" else
                "无变化：不会生成新版本" if diff["unchanged"] else
                "非纯增量：集号不重排，受影响集②③④⑤按原文版本"
                "标过期；已生成视频登记与⑤保留段不清除、勾选不清除")}


# ------------------------------------------------------------ 写回规划
def _initial_plan(p, text: str, version: int, origin: str) -> dict:
    plan = plan_episodes(text)
    for e in plan.get("episodes") or []:
        e.pop("slice_text", None)
        e["origin"] = origin
        e["added_in_version"] = version
        e["duration_source"] = "系统分集估算（台词量）"
    plan["planned_at"] = _now_iso()
    plan["source_chars"] = len(text)
    plan["source_version"] = version
    _plan_totals(plan)
    return _write_plan(p, plan)


def _remap_plan(p, old_text: str, new_text: str, version: int,
                affected_eps: set[int]) -> dict:
    """非纯增量：集号不重排，按行对齐重映射各集原文范围。

    新行归属：相同行继承旧集；插入/改写行归插入点之前一集；
    受影响集重估时长并打 source_changed 标记（②–⑤过期判定源），
    未受影响集只平移行号、不标过期（不假过期）。"""
    plan = read_plan(p)
    if not plan or not plan.get("episodes"):
        return _initial_plan(p, new_text, version, f"重新规划v{version}")
    episodes = plan["episodes"]
    old_lines = (old_text or "").splitlines()
    new_lines = (new_text or "").splitlines()

    def owner_of_old_line(idx0: int) -> int:
        line_no = idx0 + 1
        owner = int(episodes[0]["episode"])
        for e in episodes:
            if int(e.get("start_line") or 0) <= line_no:
                owner = int(e["episode"])
        return owner

    assigned: dict[int, list[int]] = {int(e["episode"]): []
                                      for e in episodes}
    matcher = difflib.SequenceMatcher(
        a=[ln.strip() for ln in old_lines],
        b=[ln.strip() for ln in new_lines], autojunk=False)
    for tag, i1, i2, j1, j2 in matcher.get_opcodes():
        if tag == "equal":
            for k in range(i2 - i1):
                assigned[owner_of_old_line(i1 + k)].append(j1 + k + 1)
        elif tag == "insert":
            owner = owner_of_old_line(i1 - 1) if i1 > 0 \
                else int(episodes[0]["episode"])
            for j in range(j1, j2):
                assigned[owner].append(j + 1)
        elif tag == "replace":
            # 改写块按相对位置映射回旧行归属，跨集改写不全塌进第一集
            span_old, span_new = max(i2 - i1, 1), max(j2 - j1, 1)
            for j in range(j1, j2):
                old_idx = i1 + min(span_old - 1,
                                   (j - j1) * span_old // span_new)
                assigned[owner_of_old_line(old_idx)].append(j + 1)
    changed_at = time.time()
    for e in episodes:
        ep_no = int(e["episode"])
        lines = sorted(assigned.get(ep_no) or [])
        if lines:
            e["start_line"], e["end_line"] = lines[0], lines[-1]
        else:
            # 本集原文被删空：保留集号与产物登记，范围塌缩并明示
            pos = min(max(int(e.get("start_line") or 1), 1),
                      max(len(new_lines), 1))
            e["start_line"], e["end_line"] = pos, pos - 1
        e["source_range"] = (f"原文第{e['start_line']}–{e['end_line']}行"
                             if lines else "原文已删除本集内容")
        if ep_no in affected_eps:
            slice_text = "\n".join(
                new_lines[e["start_line"] - 1:e["end_line"]]) \
                if lines else ""
            stats = estimate_seconds(slice_text)
            e["estimated_seconds"] = stats["estimated_seconds"]
            e["dialogue_lines"] = stats["dialogue_lines"]
            e["dialogue_chars"] = stats["dialogue_chars"]
            units, _ = _units(slice_text) if slice_text.strip() else ([], "")
            e["unit_titles"] = [u["title"] for u in units if u["title"]]
            chapters = []
            for u in units:
                if u["chapter"] and u["chapter"] not in chapters:
                    chapters.append(u["chapter"])
            e["chapters"] = chapters
            e["duration_source"] = f"原文v{version}修改后重估（台词量）"
            e["source_changed_in_version"] = version
            e["source_changed_at"] = changed_at
            notes = [n for n in (e.get("notes") or [])
                     if "原文v" not in n or "修改" not in n]
            notes.append(
                f"原文v{version}修改了本集：②③④⑤标过期，"
                "已生成产物保留不清除")
            if not lines:
                notes.append("本集原文已被删除/回滚移除，集号与产物保留")
            e["notes"] = notes
    plan["planned_at"] = _now_iso()
    plan["source_chars"] = len(new_text)
    plan["source_version"] = version
    _plan_totals(plan)
    return _write_plan(p, plan)


def _apply_plan(p, old_text: str, new_text: str, version: int) -> dict:
    diff = diff_source(old_text, new_text)
    plan = read_plan(p)
    episodes = (plan or {}).get("episodes") or []
    if diff["kind"] == "initial" or not episodes:
        return _initial_plan(
            p, new_text, version,
            "初始规划" if diff["kind"] == "initial"
            else f"重新规划v{version}")
    if diff["pure_append"]:
        start = max(int(e["episode"]) for e in episodes) + 1
        plan["episodes"] = episodes + _increment_episodes(
            old_text, new_text, version, start)
        plan["planned_at"] = _now_iso()
        plan["source_chars"] = len(new_text)
        plan["source_version"] = version
        _plan_totals(plan)
        return _write_plan(p, plan)
    affected = {int(a["episode"])
                for a in _affected_episodes(p, old_text, new_text, diff)}
    return _remap_plan(p, old_text, new_text, version, affected)


def apply_change(p, new_text: str, source: str, *, filename: str = "",
                 note: str = "", rollback_of: int | None = None,
                 model: str = "") -> dict:
    """确认后写回：留新版本 + 更新当前原文 + 增量/影响规划。

    勾选集永不在此清除；无变化不生成新版本。"""
    if not (new_text or "").strip():
        raise ValueError("原文为空：请粘贴剧本/小说全文，或上传 txt/md 文件")
    if len(new_text) > MAX_SOURCE_CHARS:
        raise ValueError(f"原文过长（{len(new_text)} 字，上限 "
                         f"{MAX_SOURCE_CHARS} 字），请分卷放入")
    state = ensure_history(p)
    old_text = read_source(p)
    diff = diff_source(old_text, new_text)
    if diff["unchanged"]:
        return {"changed": False, "diff": diff,
                "current_version": state["current_version"],
                "message": "原文无变化，未生成新版本、未改动分集清单"}
    preview = preview_change(p, new_text)
    index, meta = _append_version(
        p, state["index"], new_text, source, filename=filename,
        note=note, rollback_of=rollback_of, model=model)
    f = p.resolve(SOURCE_REL)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(new_text, encoding="utf-8")
    plan = _apply_plan(p, old_text, new_text, meta["version"])
    if filename:
        p.set_manju_drama({"source_filename": filename})
    new_eps = [e for e in plan.get("episodes") or []
               if e.get("added_in_version") == meta["version"]
               and diff["pure_append"]]
    affected = preview["affected_episodes"]
    if diff["kind"] == "initial":
        msg = (f"已保存首版原文 v{meta['version']}（{len(new_text)} 字），"
               f"系统分集 {plan['episode_count']} 集（零费用），"
               "请勾选 1–2 集")
    elif diff["pure_append"]:
        msg = (f"纯增量已追加为 v{meta['version']}：新增 "
               f"{diff['scenes_added']} 场、台词 {diff['dialogue_delta']} 句，"
               f"新集 {len(new_eps)} 集（集号续排），已有集与勾选不动")
    else:
        msg = (f"已保存为 v{meta['version']}：新增 {diff['scenes_added']} 场、"
               f"修改 {diff['scenes_modified']} 场、"
               f"删除 {diff['scenes_deleted']} 场；受影响集 "
               f"{[a['episode'] for a in affected] or '无'} 已标过期，"
               "勾选与已生成产物保留")
    return {"changed": True, "diff": diff, "version": meta,
            "current_version": meta["version"], "plan": plan,
            "new_episodes": new_eps, "affected_episodes": affected,
            "message": msg}


def replan(p) -> dict:
    """显式重新规划全剧（前端确认后才调用，勾选清理由路由层明示）。"""
    state = ensure_history(p)
    text = read_source(p)
    if not text.strip():
        raise ValueError("还没有原文：先在①粘贴或上传剧本/小说全文")
    return _initial_plan(p, text, state["current_version"],
                         f"重新规划v{state['current_version']}")


def source_changed_at(p, episode: int) -> tuple[float, int]:
    """该集原文最近修改标记（epoch, 版本号）；无修改返回 (0, 0)。"""
    plan = read_plan(p) or {}
    entry = next((e for e in plan.get("episodes") or []
                  if int(e.get("episode") or 0) == int(episode)), None)
    if not entry:
        return 0.0, 0
    return (float(entry.get("source_changed_at") or 0),
            int(entry.get("source_changed_in_version") or 0))


# ------------------------------------------------------------ 系统续写
def continue_instruction(p) -> str:
    return (p.manju_drama() or {}).get("continue_instruction") or ""


def set_continue_instruction(p, instruction: str) -> str:
    text = (instruction or "").strip()
    p.set_manju_drama({"continue_instruction": text})
    return text


def _target_chars(p, target_chars: int | None,
                  target_episodes: float | None) -> int:
    if target_episodes:
        plan = read_plan(p) or {}
        eps = plan.get("episodes") or []
        avg = (len(read_source(p)) / len(eps)) if eps else 8000
        chars = int(avg * float(target_episodes))
    else:
        chars = int(target_chars or 6000)
    return max(CONTINUE_MIN_CHARS, min(CONTINUE_MAX_CHARS, chars))


def continue_estimate(p, *, target_chars: int | None = None,
                      target_episodes: float | None = None) -> dict:
    state = ensure_history(p)
    text = read_source(p)
    if not text.strip():
        raise ValueError("还没有原文：先放入首版原文，再续写下一段剧情")
    chars = _target_chars(p, target_chars, target_episodes)
    context_chars = min(len(text), CONTINUE_CONTEXT_CHARS)
    char_table = ""
    cf = p.resolve(CHARACTER_REL)
    if cf.is_file():
        char_table = cf.read_text(encoding="utf-8", errors="replace")
    prompt_tokens = int((context_chars + len(char_table)) * 1.1) + 1500
    completion = int(chars * 1.1)
    cost_min = round(prompt_tokens * 0.02 / 1e6 + completion * 4 / 1e6, 2)
    cost_max = round(prompt_tokens / 1e6 + completion * 4 / 1e6, 2)
    return {"based_on_version": state["current_version"],
            "target_chars": chars,
            "target_episodes": target_episodes,
            "context_chars": context_chars,
            "source_chars": len(text),
            "character_table_chars": len(char_table),
            "prompt_tokens": prompt_tokens,
            "completion_tokens": completion,
            "cost_min_yuan": cost_min, "cost_max_yuan": cost_max,
            "fuse_warning": cost_max > 5 or prompt_tokens > 200_000,
            "note": "估算口径：输入按结尾上下文+人物表字数×1.1 token，"
                    "输出按目标字数×1.1；费用区间为缓存命中下限/"
                    "全未命中上限（方舟闲时价），实际扣费平台流水为准；"
                    "单阶段估算超¥5或单次输入超20万token费用熔断暂停明示"}


def build_continue_prompt(p, *, target_chars: int,
                          instruction: str = "") -> str:
    """续写提示词：衔接结尾、台词格式一致、人物表防改名、只写新增。"""
    text = read_source(p)
    tail = text[-CONTINUE_CONTEXT_CHARS:]
    plan = read_plan(p) or {}
    titles = "、".join(
        f"{e.get('ep_id')} {e.get('title') or ''}"
        for e in (plan.get("episodes") or [])[-6:])
    char_table = ""
    cf = p.resolve(CHARACTER_REL)
    if cf.is_file():
        char_table = cf.read_text(encoding="utf-8", errors="replace").strip()
    parts = [
        "你是漫剧长剧情续写作者。只输出续写的新增剧情正文，不要解释、"
        "不要重复已有原文、不要写「续写如下」之类前言。",
        f"目标长度约 {target_chars} 字（±20%），只在尾部延长剧情，"
        "不改写、不总结已有内容。",
        "必须紧接原文结尾的场景、时间、人物状态与悬念往下写；"
        "台词格式与原文保持一致（原文用「**人物名**：台词」就继续用，"
        "原文用引号对白就继续用引号对白），场次/章节标题格式与原文一致，"
        "新场次标题顺延原文编号。",
        "人物姓名、年龄、身份、造型、关系以人物表为准，禁止改名、"
        "禁止让已退场人物无交代复活；新人物出场须交代身份。",
    ]
    if titles:
        parts.append(f"已有分集（最近几集）：{titles}")
    if char_table:
        parts.append("人物表（全剧共享，防改名硬约束）：\n" + char_table)
    if instruction.strip():
        parts.append("修改意见（最高优先级硬约束）：\n" + instruction.strip())
    parts.append(f"原文结尾（最后 {len(tail)} 字，续写从这里之后开始）：\n"
                 + tail)
    return "\n\n".join(parts)


def _llm_client_factory(prefer: str | None):
    from .config import settings
    from .llm import LLMClient
    return LLMClient.from_settings(settings, prefer=prefer)


def generate_continuation_paid(p, *, provider: str, target_chars: int,
                               target_episodes: float | None = None,
                               instruction: str = "",
                               client=None) -> dict:
    """付费续写：直调文本通道，产出只回草稿文本不落原文。

    调用方（路由）负责付费权限闸门与 confirm/fuse 确认；本函数
    只生成，取消/不确认追加时原文与版本历史都不动。"""
    estimate = continue_estimate(
        p, target_chars=target_chars, target_episodes=target_episodes)
    prompt = build_continue_prompt(
        p, target_chars=estimate["target_chars"], instruction=instruction)
    if client is None:
        client = _llm_client_factory(provider)
    selected = (p.manju_drama() or {}).get("selected_episodes") or []
    ep = f"EP{int(selected[0]):03d}" if selected else "EP001"
    try:
        client.cost_context = (p.root.name, ep, "manju-continue")
    except Exception:  # noqa: BLE001
        pass
    reply = client.chat(
        [{"role": "system",
          "content": "你是漫剧长剧情续写作者，只输出新增剧情正文。"},
         {"role": "user", "content": prompt}], tools=[])
    draft = re.sub(r"^```(?:markdown|md)?\s*|\s*```$", "",
                   (reply.text or "").strip()).strip()
    if not draft:
        raise ValueError("文本模型返回的续写为空，未写入原文，可重试")
    model_label = getattr(client, "used_label", "") or provider
    new_text = read_source(p).rstrip() + "\n\n" + draft + "\n"
    return {"suite": "api", "provider": provider, "model": model_label,
            "draft_text": draft, "estimate": estimate,
            "usage": getattr(reply, "usage", {}) or {},
            "preview": preview_change(p, new_text)}


def create_continuation_task(p, *, target_chars: int,
                             target_episodes: float | None = None,
                             instruction: str = "") -> dict:
    """Muse ¥0 续写：建队列任务回写续写草稿，绝不自确认追加。

    任务清单与④差异化同形（kind=text + baseline 防预存误报）；
    巡检只写 输入/续写草稿.md，用户回①看 diff 预览确认后才追加。"""
    estimate = continue_estimate(
        p, target_chars=target_chars, target_episodes=target_episodes)
    prompt = build_continue_prompt(
        p, target_chars=estimate["target_chars"], instruction=instruction)
    selected = (p.manju_drama() or {}).get("selected_episodes") or []
    ep = f"EP{int(selected[0]):03d}" if selected else "EP001"
    # 同一草稿已有未终态任务则复用，不重复建
    task_dir = p.ep_dir(ep) / ".muse-tasks"
    if task_dir.is_dir():
        for f in sorted(task_dir.glob("*.json"), reverse=True):
            try:
                t = json.loads(f.read_text(encoding="utf-8"))
            except Exception:  # noqa: BLE001
                continue
            if t.get("mode") == "manju_continue" and t.get("status") in (
                    "pending", "claimed", "generating", "written_back",
                    "awaiting_confirm"):
                return {"suite": "muse", "status": "muse_task",
                        "task_id": t.get("task_id"), "created": False,
                        "estimate": estimate, "draft": draft_state(p)}
    task_id = f"MT-{datetime.now():%Y%m%d}-{uuid.uuid4().hex[:6]}"
    draft_f = p.resolve(DRAFT_REL)
    baseline = {"exists": draft_f.is_file(),
                "size": draft_f.stat().st_size if draft_f.is_file() else 0,
                "sha256": _hash(draft_f.read_text(
                    encoding="utf-8", errors="replace"))
                if draft_f.is_file() else ""}
    inputs = [{"path": SOURCE_REL, "role": "script", "label": "原著.md"}]
    if p.resolve(CHARACTER_REL).is_file():
        inputs.append({"path": CHARACTER_REL, "role": "script",
                       "label": "人物表.md"})
    manifest = {
        "task_id": task_id, "suite": "muse", "kind": "text",
        "mode": "manju_continue", "project": p.root.name, "episode": ep,
        "node": {"type": "manju_continue", "id": "续写下一段剧情",
                 "label": "漫剧①续写下一段剧情"},
        "asset": None,
        "prompt": (
            "你是 aivideo 的 Muse 半自动执行者。任务：漫剧①长剧情"
            "续写下一段剧情（只追加尾部）。\n" + prompt
            + f"\n\n把续写正文（只写新增部分，不要复制原文）写到 "
              f"{DRAFT_REL}（覆盖写入）。写完把本任务状态置 "
              "written_back，不要自行确认、不要直接改 输入/原著.md；"
              "用户回①看 diff 预览确认后系统才追加进原文并留版本。"),
        "negative_prompt": "",
        "params": {"manju_continue": True,
                   "based_on_version": estimate["based_on_version"],
                   "target_chars": estimate["target_chars"],
                   "instruction": instruction},
        "inputs": inputs, "references": [], "dialogue_voice": True,
        "chain_prev": "", "blocked_by": "", "stale": False, "history": [],
        "baseline": baseline,
        "target": {"path": DRAFT_REL, "version": 1},
        "status": "pending",
        "created_at": datetime.now(timezone.utc).astimezone()
        .isoformat(timespec="seconds"),
        "result": None}
    task_dir.mkdir(parents=True, exist_ok=True)
    (task_dir / f"{task_id}.json").write_text(
        json.dumps(manifest, ensure_ascii=False, indent=2) + "\n",
        encoding="utf-8")
    meta = {"task_id": task_id, "episode": ep,
            "based_on_version": estimate["based_on_version"],
            "target_chars": estimate["target_chars"],
            "instruction": instruction, "model": "Muse · ¥0",
            "created_at": manifest["created_at"], "status": "pending"}
    mf = p.resolve(DRAFT_META_REL)
    mf.parent.mkdir(parents=True, exist_ok=True)
    mf.write_text(json.dumps(meta, ensure_ascii=False, indent=2) + "\n",
                  encoding="utf-8")
    return {"suite": "muse", "status": "muse_task", "task_id": task_id,
            "created": True, "estimate": estimate, "draft": draft_state(p)}


def _draft_meta(p) -> dict:
    f = p.resolve(DRAFT_META_REL)
    if not f.is_file():
        return {}
    try:
        val = json.loads(f.read_text(encoding="utf-8"))
        return val if isinstance(val, dict) else {}
    except Exception:
        return {}


def _task_status(p, meta: dict) -> str:
    task_id = meta.get("task_id") or ""
    ep = meta.get("episode") or "EP001"
    f = p.ep_dir(ep) / ".muse-tasks" / f"{task_id}.json"
    if not task_id or not f.is_file():
        return meta.get("status") or ""
    try:
        return json.loads(f.read_text(encoding="utf-8")).get("status") or ""
    except Exception:
        return meta.get("status") or ""


def draft_state(p) -> dict:
    """续写草稿状态（不含全文，预览时再读）。"""
    meta = _draft_meta(p)
    f = p.resolve(DRAFT_REL)
    text = f.read_text(encoding="utf-8", errors="replace") \
        if f.is_file() else ""
    current = ensure_history(p)["current_version"]
    based = int(meta.get("based_on_version") or 0)
    return {"exists": bool(text.strip()), "chars": len(text),
            "task_id": meta.get("task_id") or "",
            "task_status": _task_status(p, meta),
            "based_on_version": based,
            "current_version": current,
            "based_on_stale": bool(based and current and based != current),
            "target_chars": meta.get("target_chars") or 0,
            "instruction": meta.get("instruction") or "",
            "model": meta.get("model") or "",
            "created_at": meta.get("created_at") or ""}


def draft_preview(p) -> dict:
    f = p.resolve(DRAFT_REL)
    draft = f.read_text(encoding="utf-8", errors="replace").strip() \
        if f.is_file() else ""
    if not draft:
        raise ValueError("续写草稿还没有回写：等 Muse 巡检生成后"
                         "刷新，或放弃草稿重新续写")
    new_text = read_source(p).rstrip() + "\n\n" + draft + "\n"
    return {"draft_text": draft, "draft": draft_state(p),
            "preview": preview_change(p, new_text)}


def _finish_draft_task(p, meta: dict, status: str, note: str) -> None:
    task_id = meta.get("task_id") or ""
    ep = meta.get("episode") or "EP001"
    f = p.ep_dir(ep) / ".muse-tasks" / f"{task_id}.json"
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


def apply_draft(p) -> dict:
    """用户在①确认后把 Muse 草稿追加进原文（留版本、清草稿）。"""
    meta = _draft_meta(p)
    f = p.resolve(DRAFT_REL)
    draft = f.read_text(encoding="utf-8", errors="replace").strip() \
        if f.is_file() else ""
    if not draft:
        raise ValueError("续写草稿为空，未追加原文")
    new_text = read_source(p).rstrip() + "\n\n" + draft + "\n"
    out = apply_change(p, new_text, "系统续写（Muse · ¥0）",
                       model="Muse · ¥0",
                       note=f"依据 v{meta.get('based_on_version') or '?'} 续写")
    _finish_draft_task(p, meta, "done", "用户在①diff 预览确认追加进原文")
    for rel in (DRAFT_REL, DRAFT_META_REL):
        target = p.resolve(rel)
        if target.is_file():
            target.unlink()
    return out


def discard_draft(p) -> dict:
    """放弃续写草稿：删草稿、任务标 cancelled，原文不动。"""
    meta = _draft_meta(p)
    existed = p.resolve(DRAFT_REL).is_file() or bool(meta)
    _finish_draft_task(p, meta, "cancelled", "用户在①放弃续写草稿")
    for rel in (DRAFT_REL, DRAFT_META_REL):
        target = p.resolve(rel)
        if target.is_file():
            target.unlink()
    return {"discarded": existed,
            "message": "续写草稿已放弃，原文与版本历史未改动"
            if existed else "没有续写草稿可放弃"}
