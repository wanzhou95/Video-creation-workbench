"""漫剧新流程②改编剧本：切片/台词覆盖/人物表合并/画风推荐/简报。

生成本身复用 engine 阶段引擎（stage=manju-adapt）与 Muse 队列，
本模块只做系统确定性部分：选中集原文切片、产出闸门校验
（场次结构复用 pd_script.script_structure_errors、人物表五列
复用 pd_script.parse_character_table、台词提取复用
pd_segments.extract_script_dialogues），不复制商品逻辑。
台词逐句保留：原文台词（剧本格式或引号对白，取字数大者防重复，
与①估时同口径）须按顺序逐句出现在改编稿台词里，缺句/改句
不标完成，缺失清单明示、续写只补缺失不整集重开。
"""
from __future__ import annotations

import json
import re
from datetime import datetime
from pathlib import Path

from . import pd_script, styles
from .manju_plan import plan_episodes
from .pd_segments import extract_script_dialogues, normalize_dialogue

SOURCE_REL = "输入/原著.md"
PLAN_REL = "输入/分集规划.json"
SLICE_NAME = "原文切片.md"
ADAPT_NAME = "改编剧本.md"
CHARACTER_REL = "人物表.md"                 # 项目级跨集共享人物表
MERGE_REPORT_REL = "输入/人物表合并.json"
_QUOTE_RE = re.compile(r"[“「『]([^”」』]{2,})[”」』]")
_FILLER_LOOKS = ("普通服装", "日常打扮", "穿着得体", "普通打扮")


def ep_id(episode: int) -> str:
    return f"EP{int(episode):03d}"


def read_plan(p) -> dict | None:
    f = p.resolve(PLAN_REL)
    if not f.exists():
        return None
    try:
        val = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return None
    return val if isinstance(val, dict) else None


def episode_slice(p, episode: int) -> dict:
    """选中集原文切片：按原文确定性重算分集，与已保存规划核对一致。

    返回规划集条目 + slice_text。规划与原文对不上（原文改过未重规划）
    明确报错，不拿错集原文生成。
    """
    src_f = p.resolve(SOURCE_REL)
    text = src_f.read_text(encoding="utf-8") if src_f.exists() else ""
    if not text.strip():
        raise ValueError("还没有原文：先回①粘贴/上传剧本或小说并完成分集")
    plan = read_plan(p)
    if not plan or not plan.get("episodes"):
        raise ValueError("还没有分集清单：先回①保存原文生成分集规划")
    saved = next((e for e in plan["episodes"]
                  if e.get("episode") == int(episode)), None)
    if saved is None:
        raise ValueError(f"分集清单里没有第 {episode} 集")
    if plan.get("source_version"):
        # 版本化规划（增量新集/修改重映射）：按规划行范围切原文，
        # 不用整剧重算覆盖增量集号；原文与当前版不一致才报错。
        from . import manju_source as _msrc
        state = _msrc.ensure_history(p)
        if int(plan["source_version"]) != state["current_version"]:
            raise ValueError("原文与分集规划对不上（原文改过未更新规划）："
                             "先回①保存新版原文完成增量识别，再生成②")
        start = int(saved.get("start_line") or 0)
        end = int(saved.get("end_line") or 0)
        lines = text.splitlines()
        slice_text = "\n".join(lines[start - 1:end]) \
            if 1 <= start <= end else ""
        if not slice_text.strip():
            raise ValueError(
                f"第 {episode} 集原文已被删除/回滚移除（集号与产物保留）："
                "先回①查看版本历史，恢复原文或改勾其它集")
        return {**saved, "slice_text": slice_text}
    fresh = plan_episodes(text)
    cur = next((e for e in fresh["episodes"]
                if e.get("episode") == int(episode)), None)
    if cur is None or fresh["episode_count"] != plan.get("episode_count") \
            or cur.get("start_line") != saved.get("start_line") \
            or cur.get("end_line") != saved.get("end_line"):
        raise ValueError("原文与分集规划对不上（原文改过未重新规划）："
                         "先回①重新规划并重新勾选，再生成②")
    return {**saved, "slice_text": cur.get("slice_text") or ""}


def prepare_episode(p, episode: int) -> dict:
    """把选中集原文切片落到 剧集/EP00X/原文切片.md（②生成输入）。

    只写本集目录，两集互不覆盖；切片带来源标注，模型只读本集切片。
    """
    info = episode_slice(p, episode)
    ep = ep_id(episode)
    d = p.ep_dir(ep)
    d.mkdir(parents=True, exist_ok=True)
    head = (f"# {ep} 原文切片（系统按分集规划切出，勿改）\n\n"
            f"- 来源：{info.get('source_range') or ''} · {info.get('title') or ''}\n"
            f"- 预估时长：{round(float(info.get('estimated_seconds') or 0))} 秒"
            f"（台词 {info.get('dialogue_lines') or 0} 句，①估时口径）\n\n---\n\n")
    f = d / SLICE_NAME
    f.write_text(head + info["slice_text"].strip() + "\n", encoding="utf-8")
    return {**info, "ep_id": ep, "slice_rel": f"剧集/{ep}/{SLICE_NAME}",
            "slice_chars": len(info["slice_text"])}


def source_dialogues(text: str) -> list[dict]:
    """原文台词清单：剧本格式与引号对白取字数大者（与①估时同口径）。"""
    script = extract_script_dialogues(text or "")
    script_chars = sum(len(x["normalized"]) for x in script)
    quotes = []
    for q in _QUOTE_RE.findall(text or ""):
        q = q.strip()
        n = normalize_dialogue(q)
        if len(n) >= 2:
            quotes.append({"speaker": "", "text": q, "normalized": n})
    quote_chars = sum(len(x["normalized"]) for x in quotes)
    return script if script_chars >= quote_chars else quotes


def dialogue_coverage(source_text: str, adapted_text: str) -> dict:
    """原文台词 → 改编稿逐句覆盖（按顺序消费，重复句按次数）。

    改编稿台词只认剧本格式对白行（③同口径提取），散文里抄一遍
    台词不算覆盖。原文提取不到台词时 known=False 不误判。
    """
    src = source_dialogues(source_text)
    if not src:
        return {"known": False, "total_lines": 0, "covered_lines": 0,
                "missing": [], "missing_count": 0,
                "note": "原文提取不到台词（纯叙述/格式未认），覆盖无法校验"}
    joined = "".join(d["normalized"]
                     for d in extract_script_dialogues(adapted_text or ""))
    pos, missing = 0, []
    for ln in src:
        idx = joined.find(ln["normalized"], pos)
        if idx >= 0:
            pos = idx + len(ln["normalized"])
        else:
            missing.append({"speaker": ln.get("speaker") or "",
                            "text": ln["text"]})
    return {"known": True, "total_lines": len(src),
            "covered_lines": len(src) - len(missing),
            "missing": missing, "missing_count": len(missing),
            "note": "台词逐句保留：缺句/改句都算未覆盖"}


def _character_rows(text: str) -> list[dict]:
    table = pd_script.parse_character_table(text or "")
    rows = [{k: info.get(k, "") for k in
             ("name", "age", "identity", "look", "personality")}
            for info in {id(v): v for v in table.values()}.values()]
    return rows


def validate_adapted(source_text: str, adapted_text: str) -> dict:
    """②产出闸门：结构/人物表五列/台词覆盖。errors 空才算完成。"""
    text = adapted_text or ""
    errors: list[str] = []
    if not text.strip():
        return {"ok": False, "errors": ["改编剧本为空"], "scenes": [],
                "characters": [], "coverage": dialogue_coverage(
                    source_text, text)}
    errors.extend(pd_script.script_structure_errors(text, 0))
    rows = _character_rows(text)
    for r in rows:
        lack = [label for label, key in
                (("年龄", "age"), ("身份", "identity"),
                 ("造型", "look"), ("性格/功能", "personality"))
                if not str(r.get(key) or "").strip()]
        if lack:
            errors.append(f"人物表「{r['name']}」缺{'/'.join(lack)}列"
                          "（五列须完整：人物|年龄|身份|造型|性格/功能）")
        if any(w in str(r.get("look") or "") for w in _FILLER_LOOKS):
            errors.append(f"人物表「{r['name']}」造型是空话"
                          "（普通服装/日常打扮类），须写服装款式颜色材质、"
                          "发型、妆容、鞋与标志物等常态细节")
    cov = dialogue_coverage(source_text, text)
    if cov["missing_count"]:
        miss = "；".join(
            (f"{m['speaker']}：" if m["speaker"] else "") + m["text"][:40]
            for m in cov["missing"][:10])
        errors.append(
            f"台词未逐句保留：原文 {cov['total_lines']} 句，改编稿覆盖 "
            f"{cov['covered_lines']} 句，缺 {cov['missing_count']} 句"
            f"（缺句/改句都算未覆盖）：{miss}"
            + ("；……" if cov["missing_count"] > 10 else "")
            + "。续写只补缺失台词所在场次/段落，已有内容保留，"
              "不要整集重写")
    return {"ok": not errors, "errors": errors,
            "scenes": pd_script.script_scene_numbers(text),
            "characters": rows, "coverage": cov}


def parse_preview(text: str, source_text: str = "") -> dict:
    """手动保存前解析预览：场次/台词/人物表计数 + 明确不可保存原因。"""
    text = text or ""
    scenes = pd_script.script_scene_numbers(text)
    rows = _character_rows(text)
    dialogues = extract_script_dialogues(text)
    blockers = []
    if not text.strip():
        blockers.append("文档为空")
    if text.strip() and not scenes:
        blockers.append("解析不到场次：场标题须用「#### 第1场｜场名 0:00–1:10」"
                        "格式，否则③无法拆段")
    if text.strip() and not rows:
        blockers.append("解析不到五列人物表（人物|年龄|身份|造型|性格/功能），"
                        "④人物图无依据")
    val = validate_adapted(source_text, text) if source_text else None
    return {"scenes": len(scenes), "scene_numbers": scenes,
            "dialogue_lines": len(dialogues),
            "characters": len(rows),
            "character_names": [r["name"] for r in rows],
            "has_character_table": bool(rows),
            "blockers": blockers,
            "validation_ok": bool(val and val["ok"]),
            "errors": (val or {}).get("errors") or []}


# ------------------------------------------------------------ 人物表合并
def merge_character_rows(existing_rows: list[dict],
                         new_rows: list[dict]) -> tuple[list[dict], dict]:
    """跨集合并：新增追加、同名只补空字段、冲突保留已有并明示。

    第二集生成不得静默覆盖第一集人物：同名字段两边都有且不同 →
    保留已有值，冲突进报告，用户在共享人物表手动改。
    """
    merged = [dict(r) for r in existing_rows]
    by_name = {r["name"]: r for r in merged}
    added, filled, conflicts = [], [], []
    for nr in new_rows:
        name = nr.get("name") or ""
        if not name:
            continue
        if name not in by_name:
            row = {k: nr.get(k, "") for k in
                   ("name", "age", "identity", "look", "personality")}
            merged.append(row)
            by_name[name] = row
            added.append(name)
            continue
        cur = by_name[name]
        for key, label in (("age", "年龄"), ("identity", "身份"),
                           ("look", "造型"), ("personality", "性格/功能")):
            old = str(cur.get(key) or "").strip()
            new = str(nr.get(key) or "").strip()
            if new and not old:
                cur[key] = new
                filled.append(f"{name}·{label}")
            elif new and old and new != old:
                conflicts.append({"name": name, "field": label,
                                  "kept": old, "incoming": new})
    return merged, {"added": added, "filled": filled,
                    "conflicts": conflicts}


def shared_character_table(p) -> dict:
    f = p.resolve(CHARACTER_REL)
    text = f.read_text(encoding="utf-8") if f.exists() else ""
    report = {}
    rf = p.resolve(MERGE_REPORT_REL)
    if rf.exists():
        try:
            report = json.loads(rf.read_text(encoding="utf-8"))
        except Exception:
            report = {}
    return {"exists": bool(text.strip()), "text": text,
            "rows": _character_rows(text), "merge_report": report}


def sync_shared_character_table(p, episode: int) -> dict:
    """把本集改编稿人物表合并进项目级共享人物表，报告落盘明示。"""
    ep = ep_id(episode)
    doc = p.ep_dir(ep) / ADAPT_NAME
    if not doc.exists():
        return {"ok": False, "error": f"{ep} 还没有改编剧本"}
    new_rows = _character_rows(doc.read_text(encoding="utf-8",
                                             errors="replace"))
    if not new_rows:
        return {"ok": False, "error": f"{ep} 改编稿解析不到人物表，未合并"}
    cur = shared_character_table(p)
    merged, report = merge_character_rows(cur["rows"], new_rows)
    text = ("# 人物表（全剧共享，跨集复用）\n\n"
            + pd_script.render_character_table(merged))
    f = p.resolve(CHARACTER_REL)
    f.write_text(text, encoding="utf-8")
    report = {**report, "episode": ep,
              "at": datetime.now().isoformat(timespec="seconds"),
              "total": len(merged)}
    rf = p.resolve(MERGE_REPORT_REL)
    rf.parent.mkdir(parents=True, exist_ok=True)
    rf.write_text(json.dumps(report, ensure_ascii=False, indent=2) + "\n",
                  encoding="utf-8")
    return {"ok": True, "report": report, "rows": merged, "text": text}


# ------------------------------------------------------------ 画风推荐
_STYLE_RULES = (
    ("ink", ("武侠", "江湖", "水墨", "剑客", "门派", "侠客"),
     "武侠/江湖题材关键词"),
    ("guoman3d", ("玄幻", "修真", "修仙", "异世界", "系统", "重生",
                  "穿越", "末世", "机甲", "灵气", "宗门", "斗气",
                  "魔法", "龙族", "妖兽"),
     "玄幻/系统/异世界题材关键词"),
    ("anime", ("校园", "青春", "少女", "学园", "轻小说", "同桌"),
     "校园青春题材关键词"),
    ("cyberpunk", ("赛博", "未来都市", "机器人", "人工智能", "星际",
                   "太空", "霓虹"),
     "科幻未来题材关键词"),
    ("watercolor", ("童话", "治愈", "绘本", "小动物", "萌宠"),
     "治愈童话题材关键词"),
    ("photoreal_drama", ("都市", "职场", "家庭", "农村", "年代",
                         "婆媳", "创业", "工厂", "县城", "乡村"),
     "都市现实题材关键词"),
)


def recommend_style(source_text: str, title: str = "") -> dict:
    """按题材关键词规则推荐画风（明示规则匹配，不是模型判断）。"""
    hay = (title or "") + "\n" + (source_text or "")[:20000]
    for style_id, keywords, why in _STYLE_RULES:
        hits = [k for k in keywords if k in hay]
        if hits:
            preset = next(s for s in styles.STYLE_PRESETS
                          if s["id"] == style_id)
            return {"style_id": style_id, "style_name": preset["name"],
                    "name": preset["name"],
                    "desc": preset["desc"], "matched": hits[:5],
                    "reason": f"规则匹配：原文含{why}「{'、'.join(hits[:5])}」",
                    "source": "规则匹配（题材关键词），非模型判断"}
    preset = next(s for s in styles.STYLE_PRESETS if s["id"] == "guoman3d")
    return {"style_id": "guoman3d", "style_name": preset["name"],
            "name": preset["name"],
            "desc": preset["desc"], "matched": [],
            "reason": "规则匹配：无明确题材关键词，默认漫剧主力国漫3D半写实",
            "source": "规则匹配（题材关键词），非模型判断"}


# ------------------------------------------------------------ 简报/估算
def build_brief(p, ep: str) -> str:
    """②生成简报（付费引擎与 Muse 队列同源注入）。"""
    try:
        episode = int(re.sub(r"\D", "", ep) or 0)
    except ValueError:
        episode = 0
    cfg = p.manju_drama() or {}
    if cfg.get("flow") != "manju10" or not episode:
        return ""
    try:
        info = prepare_episode(p, episode)
    except ValueError as e:
        return f"【漫剧②改编】{e}"
    shared = shared_character_table(p)
    shared_note = ""
    if shared["rows"]:
        names = "、".join(r["name"] for r in shared["rows"])
        shared_note = (f"\n已有全剧共享人物表（{CHARACTER_REL}，"
                       f"{len(shared['rows'])} 人：{names}）：同名人物"
                       "沿用已有年龄/身份/造型/性格，不得改写；"
                       "本集新人物补进本集人物表，系统合并时新增明示、"
                       "冲突保留已有。")
    est = round(float(info.get("estimated_seconds") or 0))
    return (
        f"【漫剧②改编剧本 · {ep}】\n"
        f"输入：只读本集原文切片 `剧集/{ep}/{SLICE_NAME}`"
        f"（{info.get('source_range') or ''}，{info['slice_chars']} 字，"
        f"台词 {info.get('dialogue_lines') or 0} 句，预估 {est} 秒）"
        "与项目级共享人物表（若有）。不要读其它集切片，不要写其它集文档。\n"
        "任务：把本集原文改编为可拍剧本，写入本集《改编剧本.md》：\n"
        "·台词逐句保留原文原句（顺序不变、不删不改不合并，"
        "引号对白改成对白行时台词文字逐字不变）；叙述改成动作/画面描写。\n"
        "·场次结构用③可识别格式：文件头（集名/预估时长/人物表）+ "
        "「#### 第N场｜场名 起:止–止:止」场标题带连续时间码"
        f"（全集约 {est} 秒按各场台词量分配）、每场 **场景**｜… 与 "
        "**人物**｜… 两行、段落标【段落N｜Xs｜景别】、"
        "对白「**人物名**：（语气）台词」。\n"
        "·无商品植入、无广告段落，不新增原文没有的剧情/人物/台词。\n"
        + pd_script.CHARACTER_TABLE_RULE.replace(
            "功能关联产品植入", "功能关联剧情推进")
        + shared_note
        + ("\n" + idea_prompt_block(p, episode)
           if idea_prompt_block(p, episode) else "")
        + "\n修改意见（若简报上方有）与想法（全局/局部）是最高优先级"
          "硬约束，与台词逐句保留冲突时以修改意见/想法为准并在文件头注明。")


# ------------------------------------------------------------ 想法两级
# 剧本灵活改写：全局想法（全剧走向/人物关系/结局）与局部想法
# （指定集/指定场）按项目持久化在 manju_drama.rewrite_ideas，
# 页面可见、可编辑/清空（清空明示），生成时最高优先级硬约束注入
# ②简报与灵活改写提示词（同一注入源，不复制两份）。
IDEA_MAX_CHARS = 20000


def ideas_state(p) -> dict:
    cfg = p.manju_drama() or {}
    raw = cfg.get("rewrite_ideas") or {}
    local = raw.get("local") or {}
    return {"global": str(raw.get("global") or ""),
            "local": {str(k): str(v) for k, v in local.items()
                      if str(v or "").strip()}}


def _idea_key(scope: str, episode=None, scene=None) -> str:
    if scope == "global":
        return "global"
    if scope not in ("episode", "scene"):
        raise ValueError(f"未知想法范围: {scope}（可用 global/episode/scene）")
    if not episode:
        raise ValueError("局部想法须指定集（episode），未保存")
    if scope == "scene":
        if not scene:
            raise ValueError("局部想法指定场时须给场号（scene），未保存")
        return f"{ep_id(int(episode))}:{int(scene)}"
    return ep_id(int(episode))


def set_idea(p, scope: str, text: str, episode=None, scene=None) -> dict:
    """保存/清空一档想法。空文本=清空，明示已清空且不再注入。"""
    key = _idea_key(scope, episode, scene)
    value = (text or "").strip()
    if len(value) > IDEA_MAX_CHARS:
        raise ValueError(f"想法过长（{len(value)} 字，上限 "
                         f"{IDEA_MAX_CHARS} 字），未保存")
    state = ideas_state(p)
    label = {"global": "全局想法（全剧走向/人物关系/结局）"}.get(key) or (
        f"局部想法（{key.replace(':', ' 第')}场）" if ":" in key
        else f"局部想法（{key} 本集）")
    if key == "global":
        state["global"] = value
    elif value:
        state["local"][key] = value
    else:
        state["local"].pop(key, None)
    p.set_manju_drama({"rewrite_ideas": state})
    return {"ideas": state, "scope": scope, "key": key,
            "cleared": not value,
            "message": (f"{label}已清空，后续改写不再注入这一档想法"
                        if not value else
                        f"{label}已保存，改写时最高优先级硬约束注入")}


def idea_for(p, episode=None, scene=None) -> dict:
    state = ideas_state(p)
    local_ep = local_scene = ""
    if episode:
        local_ep = state["local"].get(ep_id(int(episode)), "")
        if scene:
            local_scene = state["local"].get(
                f"{ep_id(int(episode))}:{int(scene)}", "")
    return {"global": state["global"], "local_episode": local_ep,
            "local_scene": local_scene}


def idea_prompt_block(p, episode=None, scene=None) -> str:
    """两级想法注入块（最高优先级硬约束，范围逐档明示）。"""
    got = idea_for(p, episode, scene)
    lines = []
    if got["global"]:
        lines.append("【全局想法（全剧走向/人物关系/结局，最高优先级"
                     "硬约束）】\n" + got["global"])
    if got["local_episode"]:
        lines.append(f"【局部想法（{ep_id(int(episode))} 本集，最高"
                     "优先级硬约束）】\n" + got["local_episode"])
    if got["local_scene"]:
        lines.append(f"【局部想法（{ep_id(int(episode))} 第{int(scene)}场，"
                     "最高优先级硬约束）】\n" + got["local_scene"])
    return "\n\n".join(lines)
