"""漫剧新流程①分集规划（系统确定性计算，零模型调用、零费用）。

混合拆集口径（用户 2026-12-21 确认）：以章节/场次为界，单集超
15 分钟在场次/段落/台词边界自动再拆，过短（<3 分钟）相邻合并，
按台词量估时长，用户在分集清单里勾选 1–2 集确认。

估时口径与商品短剧 pd_duration 同源：台词说话时长 =
Σ(字数/情绪语速 + 句末停顿 0.3s)，再 ×1.35 动作反应；
无台词的叙述文字按 15 字/秒折算旁白/动作（估算，页面明示）。
台词识别复用 pd_segments.extract_script_dialogues（剧本格式），
小说引号对白（“…”/「…」/『…』）另行计入，不重复计数：
同一文本两种口径取台词字数较大者。
"""
from __future__ import annotations

import re

from .pd_duration import SPEECH_RATES, dialogue_emotion
from .pd_segments import extract_script_dialogues, normalize_dialogue

MAX_EPISODE_SECONDS = 900.0     # 单集上限 15 分钟，超限自动再拆
MIN_EPISODE_SECONDS = 180.0     # 过短阈值 3 分钟，相邻合并
TARGET_EPISODE_SECONDS = 480.0  # 场次打包目标约 8 分钟（结果可 3–15 分钟）
NARRATION_CHARS_PER_SECOND = 15.0
ACTION_FACTOR = 1.35

_CHAPTER_RE = re.compile(
    r"^\s{0,3}#{0,4}\s*("
    r"第\s*[0-9一二三四五六七八九十百千两]+\s*[章节回集幕][^\n]{0,60}"
    r"|(?:Chapter|CHAPTER|Episode|EPISODE)\s+\d+[^\n]{0,60}"
    r"|序章[^\n]{0,40}|楔子[^\n]{0,40}|尾声[^\n]{0,40}|番外[^\n]{0,40}"
    r")\s*$")
_SCENE_RE = re.compile(
    r"^\s{0,3}#{0,4}\s*("
    r"第\s*\d+\s*场[^\n]{0,60}|场\s*\d+[^\n]{0,60}"
    r"|场景\s*[0-9一二三四五六七八九十]+[^\n]{0,60}"
    r"|(?:INT\.|EXT\.|内景|外景)[^\n]{0,60}"
    r")\s*$")
_QUOTE_RE = re.compile(r"[“「『]([^”」』]{2,})[”」』]")


def _dialogue_stats(text: str) -> dict:
    """台词句数/字数/说话秒数。剧本格式与引号对白取字数大者防重复。"""
    script_lines = extract_script_dialogues(text)
    script_chars = sum(len(x["normalized"]) for x in script_lines)
    script_speak = sum(
        len(x["normalized"]) / SPEECH_RATES[x["emotion"]] + 0.3
        for x in script_lines)
    quotes = [normalize_dialogue(q) for q in _QUOTE_RE.findall(text)]
    quotes = [q for q in quotes if len(q) >= 2]
    quote_chars = sum(len(q) for q in quotes)
    if script_chars >= quote_chars:
        return {"lines": len(script_lines), "chars": script_chars,
                "speak_seconds": script_speak, "kind": "剧本台词"}
    speak = sum(len(q) / SPEECH_RATES[dialogue_emotion(q)] + 0.3
                for q in quotes)
    return {"lines": len(quotes), "chars": quote_chars,
            "speak_seconds": speak, "kind": "引号对白"}


def estimate_seconds(text: str) -> dict:
    """一段原文的预估时长（秒）与构成，口径见模块 docstring。"""
    stats = _dialogue_stats(text)
    total_chars = len(re.sub(r"\s+", "", text or ""))
    narration_chars = max(0, total_chars - stats["chars"])
    est = (stats["speak_seconds"] * ACTION_FACTOR
           + narration_chars / NARRATION_CHARS_PER_SECOND)
    return {"estimated_seconds": round(est, 1),
            "dialogue_lines": stats["lines"],
            "dialogue_chars": stats["chars"],
            "dialogue_kind": stats["kind"],
            "narration_chars": narration_chars,
            "total_chars": total_chars}


def _units(text: str) -> tuple[list[dict], str]:
    """按章节/场次标题切最小单元。返回 (units, 来源说明)。

    unit: title/chapter/start_line/end_line/text。章内有场次时单元=场次
    （带所属章），只有章节时单元=章，只有场次时单元=场，
    无标题时整篇一个单元（后续按段落回落拆分并标注）。
    """
    lines = (text or "").splitlines()
    marks = []  # (line_idx, kind, title)
    for i, raw in enumerate(lines):
        line = raw.strip()
        if not line:
            continue
        m = _SCENE_RE.match(line)
        if m:
            marks.append((i, "scene", m.group(1).strip()))
            continue
        m = _CHAPTER_RE.match(line)
        if m:
            marks.append((i, "chapter", m.group(1).strip()))
    if not marks:
        return ([{"title": "", "chapter": "", "start_line": 1,
                  "end_line": len(lines), "text": text or ""}],
                "无章节/场次标题，按段落与台词量回落拆分")
    units = []
    chapter = ""
    # 首个标题前的引言单独成单元（不丢内容），标题标注来源
    first = marks[0][0]
    if first > 0 and "".join(lines[:first]).strip():
        units.append({"title": "开头（首个标题前）", "chapter": "",
                      "start_line": 1, "end_line": first,
                      "text": "\n".join(lines[:first])})
    has_chapter = any(k == "chapter" for _, k, _ in marks)
    has_scene = any(k == "scene" for _, k, _ in marks)
    for idx, (start, kind, title) in enumerate(marks):
        end = marks[idx + 1][0] if idx + 1 < len(marks) else len(lines)
        if kind == "chapter":
            chapter = title
            # 章内紧跟场次时，章标题行本身不单独成集，并入下一场
            nxt = marks[idx + 1] if idx + 1 < len(marks) else None
            body = "\n".join(lines[start + 1:end]).strip()
            if nxt and nxt[1] == "scene" and not body:
                continue
            units.append({"title": title, "chapter": title,
                          "start_line": start + 1, "end_line": end,
                          "text": "\n".join(lines[start:end])})
        else:
            units.append({"title": title, "chapter": chapter,
                          "start_line": start + 1, "end_line": end,
                          "text": "\n".join(lines[start:end])})
    if has_chapter and has_scene:
        src = "按章节/场次标题拆分"
    elif has_chapter:
        src = "按章节标题拆分"
    else:
        src = "按场次标题拆分"
    return units, src


def _split_oversize(unit: dict) -> list[dict]:
    """超 15 分钟的单元在段落边界再拆；单段仍超限按句再拆。"""
    est = unit["estimated_seconds"]
    if est <= MAX_EPISODE_SECONDS:
        return [unit]
    paras = [p for p in re.split(r"\n\s*\n", unit["text"]) if p.strip()]
    if len(paras) <= 1:
        paras = [ln for ln in unit["text"].splitlines() if ln.strip()]
    if len(paras) <= 1:
        paras = [s for s in re.split(r"(?<=[。！？!?])", unit["text"])
                 if s.strip()]
    n = max(2, -(-int(est) // int(MAX_EPISODE_SECONDS)))
    target = est / n
    chunks, cur, cur_est = [], [], 0.0
    for p in paras:
        p_est = estimate_seconds(p)["estimated_seconds"]
        if cur and cur_est + p_est > MAX_EPISODE_SECONDS:
            chunks.append(cur)
            cur, cur_est = [], 0.0
        cur.append(p)
        cur_est += p_est
        if cur_est >= target and len(chunks) < n - 1:
            chunks.append(cur)
            cur, cur_est = [], 0.0
    if cur:
        chunks.append(cur)
    out = []
    for i, chunk in enumerate(chunks, 1):
        text = "\n\n".join(chunk)
        stats = estimate_seconds(text)
        out.append({**unit, "title": f"{unit['title'] or '原文'}（{i}/{len(chunks)}）",
                    "text": text, "split_part": f"{i}/{len(chunks)}",
                    **stats})
    return out


def plan_episodes(text: str) -> dict:
    """混合拆集主入口：返回分集清单 + 口径说明（不含原文全文）。"""
    text = text or ""
    units, source = _units(text)
    sized = []
    for u in units:
        sized.extend(_split_oversize({**u, **estimate_seconds(u["text"])}))
    # 打包成集：章界优先（当前集≥3分钟即在章界收集），
    # 章内场次打包到约8分钟收集，任何情况不超15分钟（单单元除外）。
    episodes: list[list[dict]] = []
    cur: list[dict] = []
    cur_est = 0.0
    for i, u in enumerate(sized):
        if cur and cur_est >= MIN_EPISODE_SECONDS and (
                cur_est + u["estimated_seconds"] > MAX_EPISODE_SECONDS
                or (cur_est >= TARGET_EPISODE_SECONDS * 0.75
                    and cur_est + u["estimated_seconds"]
                    > TARGET_EPISODE_SECONDS
                    and u["chapter"] == cur[-1]["chapter"])):
            episodes.append(cur)
            cur, cur_est = [], 0.0
        cur.append(u)
        cur_est += u["estimated_seconds"]
        nxt = sized[i + 1] if i + 1 < len(sized) else None
        chapter_break = nxt is not None and nxt["chapter"] != u["chapter"] \
            and bool(nxt["chapter"] or u["chapter"])
        if nxt is not None and (cur_est >= TARGET_EPISODE_SECONDS
                                or (chapter_break
                                    and cur_est >= MIN_EPISODE_SECONDS)):
            episodes.append(cur)
            cur, cur_est = [], 0.0
    if cur:
        episodes.append(cur)
    # 末集过短并入前一集（合并后不超15分钟才并，否则保留并标注）
    if len(episodes) >= 2:
        last_est = sum(u["estimated_seconds"] for u in episodes[-1])
        prev_est = sum(u["estimated_seconds"] for u in episodes[-2])
        if last_est < MIN_EPISODE_SECONDS \
                and prev_est + last_est <= MAX_EPISODE_SECONDS:
            episodes[-2].extend(episodes.pop())
    out = []
    for i, group in enumerate(episodes, 1):
        est = round(sum(u["estimated_seconds"] for u in group), 1)
        titles = [u["title"] for u in group if u["title"]]
        chapters = []
        for u in group:
            if u["chapter"] and u["chapter"] not in chapters:
                chapters.append(u["chapter"])
        notes = []
        if est > MAX_EPISODE_SECONDS:
            notes.append("单集超15分钟：原文无可拆边界，保留整集")
        elif est < MIN_EPISODE_SECONDS:
            notes.append("短于3分钟：相邻合并会超15分钟或无相邻集，保留")
        if any(u.get("split_part") for u in group):
            notes.append("由超15分钟单元在段落/台词边界再拆")
        if len(chapters) > 1:
            notes.append("跨章合并（单章过短）")
        out.append({
            "episode": i,
            "ep_id": f"EP{i:03d}",
            "title": titles[0] if titles else f"第{i}集",
            "unit_titles": titles,
            "chapters": chapters,
            "estimated_seconds": est,
            "dialogue_lines": sum(u["dialogue_lines"] for u in group),
            "dialogue_chars": sum(u["dialogue_chars"] for u in group),
            "start_line": group[0]["start_line"],
            "end_line": group[-1]["end_line"],
            "source_range": (f"原文第{group[0]['start_line']}–"
                             f"{group[-1]['end_line']}行"),
            # 本集原文切片（②改编输入；保存分集规划 JSON 时剥离，
            # 需要时按原文确定性重算，避免规划文件重复存全文）
            "slice_text": "\n\n".join(u["text"] for u in group),
            "notes": notes,
        })
    total = round(sum(e["estimated_seconds"] for e in out), 1)
    return {
        "episodes": out,
        "episode_count": len(out),
        "total_estimated_seconds": total,
        "total_dialogue_lines": sum(e["dialogue_lines"] for e in out),
        "source": source,
        "rules": {
            "max_episode_seconds": MAX_EPISODE_SECONDS,
            "min_episode_seconds": MIN_EPISODE_SECONDS,
            "target_episode_seconds": TARGET_EPISODE_SECONDS,
            "estimate_note": (
                "系统确定性估算、零费用、无模型调用：台词按情绪语速"
                "（平静叙事5.6字/秒）+句末停顿0.3s，再×1.35动作反应；"
                "无台词叙述按15字/秒折算。单集超15分钟自动再拆，"
                "短于3分钟相邻合并，章内场次打包约8分钟一集。"),
        },
    }
