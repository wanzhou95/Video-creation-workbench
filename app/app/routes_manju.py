"""漫剧新流程 router（①原著来源/分集规划、②改编剧本、③段提示词）。

新流程标识 manju_drama.flow="manju10"（仿商品短剧 product_drama），
旧漫剧项目无此标记、原样走旧七步，本步不删旧项目/旧流程。
①全程系统确定性计算（manju_plan），无模型调用、零费用；
账号隔离由 main 中间件按 /api/projects/{pid}/ 统一校验。
原文落 输入/原著.md，分集规划落 输入/分集规划.json，
勾选集落 manju_drama.selected_episodes（1–2 集，逐集独立制作）。
"""
from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, HTTPException
from pydantic import BaseModel

from .manju_plan import plan_episodes
from .web_common import _project

router = APIRouter()

SOURCE_REL = "输入/原著.md"
PLAN_REL = "输入/分集规划.json"
MAX_SOURCE_CHARS = 2_000_000


def _manju_project(pid: str):
    p = _project(pid)
    if (p.manju_drama() or {}).get("flow") != "manju10":
        raise HTTPException(
            400, "该项目不是漫剧新流程项目（旧漫剧项目请在旧流程打开，"
                 "新流程请新建「漫剧新流程」项目）")
    return p


def _read_source(p) -> str:
    f = p.resolve(SOURCE_REL)
    return f.read_text(encoding="utf-8") if f.exists() else ""


def _read_plan(p) -> dict | None:
    f = p.resolve(PLAN_REL)
    if not f.exists():
        return None
    try:
        val = json.loads(f.read_text(encoding="utf-8"))
    except Exception:
        return None
    return val if isinstance(val, dict) else None


def _payload(p) -> dict:
    cfg = p.manju_drama() or {}
    text = _read_source(p)
    return {
        "flow": "manju10",
        "source_exists": bool(text.strip()),
        "source_chars": len(text),
        "source_filename": cfg.get("source_filename") or "",
        "source_text": text,
        "plan": _read_plan(p),
        "selected_episodes": cfg.get("selected_episodes") or [],
        "manual_seconds": (cfg.get("target_seconds")
                           if cfg.get("target_seconds_manual") is True
                           else None),
    }


def _save_plan(p, text: str) -> dict:
    plan = plan_episodes(text)
    for e in plan.get("episodes") or []:
        e.pop("slice_text", None)  # 切片按原文重算，不重复存进规划 JSON
    plan["planned_at"] = datetime.now().isoformat(timespec="seconds")
    plan["source_chars"] = len(text)
    f = p.resolve(PLAN_REL)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(plan, ensure_ascii=False, indent=2) + "\n",
                 encoding="utf-8")
    return plan


@router.get("/api/projects/{pid}/manju/source")
def manju_source_get(pid: str):
    """①状态：原文 + 分集清单 + 已勾选集（未选集不进入后续步骤）。"""
    return _payload(_manju_project(pid))


class ManjuSourceIn(BaseModel):
    text: str = ""
    filename: str = ""
    confirm_overwrite: bool = False


@router.put("/api/projects/{pid}/manju/source")
def manju_source_put(pid: str, body: ManjuSourceIn):
    """保存原文并立即系统分集规划（零费用）。

    已有勾选时覆盖原文会清掉勾选：未带 confirm_overwrite 回 409，
    前端弹确认后带 true 重发，不静默覆盖已有选择。
    """
    p = _manju_project(pid)
    text = body.text or ""
    if not text.strip():
        raise HTTPException(400, "原文为空：请粘贴剧本/小说全文，或上传 txt/md 文件")
    if len(text) > MAX_SOURCE_CHARS:
        raise HTTPException(400, f"原文过长（{len(text)} 字，上限 "
                                 f"{MAX_SOURCE_CHARS} 字），请分卷放入")
    selected = (p.manju_drama() or {}).get("selected_episodes") or []
    if selected and not body.confirm_overwrite:
        raise HTTPException(
            409, f"已有勾选集 {selected}，覆盖原文将重新分集并清掉勾选；"
                 "确认后带 confirm_overwrite 重发")
    f = p.resolve(SOURCE_REL)
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(text, encoding="utf-8")
    plan = _save_plan(p, text)
    p.set_manju_drama({"source_filename": body.filename or "粘贴文本",
                       "selected_episodes": []})
    out = _payload(p)
    out["plan"] = plan
    out["message"] = (f"已保存原文 {len(text)} 字，系统分集 "
                      f"{plan['episode_count']} 集（零费用），请勾选 1–2 集")
    return out


class ManjuPlanIn(BaseModel):
    confirm_overwrite: bool = False


@router.post("/api/projects/{pid}/manju/plan")
def manju_plan_post(pid: str, body: ManjuPlanIn):
    """对已保存原文重新规划；已有勾选时同样需确认覆盖。"""
    p = _manju_project(pid)
    text = _read_source(p)
    if not text.strip():
        raise HTTPException(400, "还没有原文：先在①粘贴或上传剧本/小说全文")
    selected = (p.manju_drama() or {}).get("selected_episodes") or []
    if selected and not body.confirm_overwrite:
        raise HTTPException(
            409, f"已有勾选集 {selected}，重新规划将清掉勾选；"
                 "确认后带 confirm_overwrite 重发")
    plan = _save_plan(p, text)
    p.set_manju_drama({"selected_episodes": []})
    out = _payload(p)
    out["plan"] = plan
    out["message"] = f"已重新规划 {plan['episode_count']} 集（零费用），请勾选 1–2 集"
    return out


class ManjuSelectionIn(BaseModel):
    episodes: list[int] = []


@router.put("/api/projects/{pid}/manju/selection")
def manju_selection_put(pid: str, body: ManjuSelectionIn):
    """勾选本次制作的 1–2 集并持久化；未选集不生成段、不显示段。"""
    p = _manju_project(pid)
    plan = _read_plan(p)
    if not plan or not plan.get("episodes"):
        raise HTTPException(400, "还没有分集清单：先保存原文生成分集规划")
    eps = sorted(set(int(e) for e in (body.episodes or [])))
    if not 1 <= len(eps) <= 2:
        raise HTTPException(400, f"一次勾选 1–2 集制作（收到 {len(eps)} 集）")
    valid = {e["episode"] for e in plan["episodes"]}
    bad = [e for e in eps if e not in valid]
    if bad:
        raise HTTPException(400, f"分集清单里没有第 {bad} 集，未保存勾选")
    p.set_manju_drama({"selected_episodes": eps})
    out = _payload(p)
    out["message"] = (f"已勾选第 {'、'.join(str(e) for e in eps)} 集"
                      "（逐集独立制作、人物共享；未选集不进入后续步骤）")
    return out


# ------------------------------------------------------------ ②改编剧本
from fastapi import Request as _Request  # noqa: E402

from . import manju_adapt as _ma  # noqa: E402
from . import styles as _styles  # noqa: E402
from .config import settings as _settings  # noqa: E402
from .web_common import _require_paid  # noqa: E402


def _adapt_episode_state(p, episode: int) -> dict:
    ep = _ma.ep_id(episode)
    plan = _read_plan(p) or {}
    entry = next((e for e in plan.get("episodes") or []
                  if e.get("episode") == episode), {})
    doc_f = p.ep_dir(ep) / _ma.ADAPT_NAME
    doc = doc_f.read_text(encoding="utf-8", errors="replace") \
        if doc_f.exists() else ""
    try:
        info = _ma.episode_slice(p, episode)
        slice_text, slice_err = info["slice_text"], ""
    except ValueError as e:
        slice_text, slice_err = "", str(e)
    val = _ma.validate_adapted(slice_text, doc) if doc.strip() else None
    status = ("missing" if not doc.strip()
              else "done" if val and val["ok"] else "incomplete")
    # 确认框估算：输入=切片+简报约数，输出约切片 0.9 倍；费用两档
    # （缓存命中下限/全未命中上限，方舟闲时价口径，平台流水为准）
    prompt_tokens = int(len(slice_text) * 1.1) + 2500
    completion = int(len(slice_text) * 0.9)
    estimate = {
        "input_chars": len(slice_text),
        "dialogue_lines": entry.get("dialogue_lines") or 0,
        "prompt_tokens": prompt_tokens,
        "completion_tokens": completion,
        "cost_min_yuan": round(prompt_tokens * 0.02 / 1e6
                               + completion * 4 / 1e6, 2),
        "cost_max_yuan": round(prompt_tokens / 1e6
                               + completion * 4 / 1e6, 2),
        "fuse_warning": prompt_tokens > 200_000,
        "note": "估算口径：多轮工具往返另计，单阶段估算超¥5或单次"
                "输入超20万token费用熔断暂停明示；实际扣费平台流水为准",
    }
    cfg = p.manju_drama() or {}
    return {
        "episode": episode, "ep_id": ep,
        "title": entry.get("title") or f"第{episode}集",
        "estimated_seconds": entry.get("estimated_seconds") or 0,
        "source_range": entry.get("source_range") or "",
        "slice_error": slice_err, "estimate": estimate,
        "doc_exists": bool(doc.strip()), "doc_text": doc,
        "doc_mtime": int(doc_f.stat().st_mtime) if doc_f.exists() else 0,
        "status": status,
        "status_label": {"missing": "未生成", "done": "已完成（校验通过）",
                         "incomplete": "未完成（校验未过）"}[status],
        "validation": ({"ok": val["ok"], "errors": val["errors"],
                        "scenes": val["scenes"],
                        "coverage": {k: val["coverage"][k] for k in
                                     ("known", "total_lines",
                                      "covered_lines", "missing_count")},
                        "missing": val["coverage"]["missing"][:20]}
                       if val else None),
        "instruction": (cfg.get("instructions") or {}).get(ep, ""),
    }


@router.get("/api/projects/{pid}/manju/adapt")
def manju_adapt_get(pid: str):
    """②状态：选中集逐集状态/校验/估算 + 画风推荐与定版 + 文本模型
    + 跨集共享人物表。未选集时 episodes 空，前端引导回①。"""
    p = _manju_project(pid)
    cfg = p.manju_drama() or {}
    selected = cfg.get("selected_episodes") or []
    source = _read_source(p)
    title = ""
    try:
        import json as _json
        title = _json.loads(p.config_path.read_text(
            encoding="utf-8")).get("title") or ""
    except Exception:
        pass
    suite = ""
    try:
        from . import nodes as _nodes
        suite = _nodes.effective_suite(p, "EP001")
    except Exception:
        pass
    return {
        "selected_episodes": selected,
        "episodes": [_adapt_episode_state(p, int(e)) for e in selected],
        "style": _styles.style_payload(p),
        "style_recommendation": _ma.recommend_style(source, title),
        "text_models": _settings.text_channel_options(),
        "text_provider": cfg.get("text_provider") or "ark",
        "suite": suite,
        "llm_model": _settings.text_model_label(
            prefer=cfg.get("text_provider") or None),
        "character_table": _ma.shared_character_table(p),
    }


class ManjuAdaptDocIn(BaseModel):
    text: str = ""
    expected_mtime: int | None = None


@router.post("/api/projects/{pid}/manju/adapt/{episode}/preview")
def manju_adapt_preview(pid: str, episode: int, body: ManjuAdaptDocIn):
    """保存前解析预览（不落盘）：场次/台词/人物表计数与不可保存原因。"""
    p = _manju_project(pid)
    try:
        source = _ma.episode_slice(p, episode)["slice_text"]
    except ValueError:
        source = ""
    return _ma.parse_preview(body.text or "", source)


@router.put("/api/projects/{pid}/manju/adapt/{episode}/doc")
def manju_adapt_doc_put(pid: str, episode: int, body: ManjuAdaptDocIn):
    """手动保存②文档（查看/编辑/粘贴/上传同路，免费）。

    解析不到场次/人物表明确拒绝不落盘（不强制保存出空下游）；
    台词缺句可存草稿但状态未完成、缺失清单明示。覆盖前备份历史。
    保存后人物表合并进共享表（新增/冲突明示）。
    """
    p = _manju_project(pid)
    selected = (p.manju_drama() or {}).get("selected_episodes") or []
    if episode not in selected:
        raise HTTPException(400, f"第 {episode} 集未在①勾选，先回①勾选再编辑②")
    text = body.text or ""
    try:
        source = _ma.episode_slice(p, episode)["slice_text"]
    except ValueError as e:
        raise HTTPException(400, str(e))
    preview = _ma.parse_preview(text, source)
    if preview["blockers"]:
        raise HTTPException(400, "解析预览不合格，未保存："
                            + "；".join(preview["blockers"]))
    ep = _ma.ep_id(episode)
    doc_f = p.ep_dir(ep) / _ma.ADAPT_NAME
    if body.expected_mtime is not None and doc_f.exists() \
            and int(doc_f.stat().st_mtime) != body.expected_mtime:
        raise HTTPException(409, "文档已被其它窗口/生成更新，请刷新后再保存"
                                 "（未覆盖）")
    doc_f.parent.mkdir(parents=True, exist_ok=True)
    if doc_f.exists():
        from . import pd_common as _pd
        _pd._backup_doc_version(p, doc_f)
    doc_f.write_text(text if text.endswith("\n") else text + "\n",
                     encoding="utf-8")
    merge = _ma.sync_shared_character_table(p, episode)
    state = _adapt_episode_state(p, episode)
    return {"episode_state": state, "preview": preview,
            "character_merge": merge.get("report") or {},
            "message": (f"{ep} 改编剧本已保存：{preview['scenes']} 场、"
                        f"台词 {preview['dialogue_lines']} 句、人物 "
                        f"{preview['characters']} 人；"
                        + ("校验通过，已完成" if state["status"] == "done"
                           else "校验未过，状态未完成（缺失见清单）"))}


class ManjuInstructionIn(BaseModel):
    instruction: str = ""


@router.put("/api/projects/{pid}/manju/adapt/{episode}/instruction")
def manju_adapt_instruction_put(pid: str, episode: int,
                                body: ManjuInstructionIn):
    """修改意见按集持久化（页面可见，生成时最高优先级硬约束注入）。"""
    p = _manju_project(pid)
    cfg = p.manju_drama() or {}
    instructions = dict(cfg.get("instructions") or {})
    instructions[_ma.ep_id(episode)] = (body.instruction or "").strip()
    p.set_manju_drama({"instructions": instructions})
    return {"episode": episode, "ep_id": _ma.ep_id(episode),
            "instruction": instructions[_ma.ep_id(episode)]}


class ManjuStyleIn(BaseModel):
    style_id: str = ""


@router.put("/api/projects/{pid}/manju/style")
def manju_style_put(pid: str, body: ManjuStyleIn):
    """②画风确认/改选：复用 styles 预设与持久化，贯穿③④⑤。

    切换后已有③按 style_changed_at 标过期（④⑤未开放不标假过期），
    已有②不回滚。
    """
    p = _manju_project(pid)
    try:
        style = _styles.set_project_style(p, style_id=body.style_id)
    except _styles.StyleError as e:
        raise HTTPException(400, str(e))
    return {"style": _styles.style_payload(p),
            "message": f"画风已定版「{style.get('name') or body.style_id}」，"
                       "贯穿③段提示词/④设定图/⑤逐段生成；"
                       "已有③将标过期提示按新画风重新生成，"
                       "④⑤尚未开放、无产物可标过期，"
                       "已有②改编稿不回滚"}


class ManjuSettingsIn(BaseModel):
    text_provider: str = ""


@router.put("/api/projects/{pid}/manju/settings")
def manju_settings_put(pid: str, body: ManjuSettingsIn,
                       request: _Request):
    """②文本模型选择：ark/zhipu 付费通道（付费权限闸门）/ muse ¥0 队列。"""
    p = _manju_project(pid)
    tp = (body.text_provider or "").strip().lower()
    if tp not in ("ark", "zhipu", "muse"):
        raise HTTPException(400, f"未知文本模型: {tp}（可用 ark/zhipu/muse）")
    from . import nodes as _nodes
    if tp == "muse":
        _nodes.set_project_suite(p, "muse")
    else:
        _require_paid(request)
        _nodes.set_project_suite(p, "api")
        p.set_manju_drama({"text_provider": tp})
    return {"text_provider": tp,
            "suite": _nodes.effective_suite(p, "EP001"),
            "llm_model": _settings.text_model_label(
                prefer=tp if tp != "muse" else None),
            "message": ("文本模型已切 Muse ¥0（建任务巡检回写）"
                        if tp == "muse" else
                        "文本模型已切换，②生成按所选通道走、失败自动切兜底并明示")}


class ManjuCharacterTableIn(BaseModel):
    text: str = ""


@router.put("/api/projects/{pid}/manju/character-table")
def manju_character_table_put(pid: str, body: ManjuCharacterTableIn):
    """共享人物表手动编辑保存（免费）：解析不到五列行拒绝不落盘。"""
    p = _manju_project(pid)
    rows = _ma._character_rows(body.text or "")
    if not rows:
        raise HTTPException(400, "解析不到五列人物表行"
                                 "（人物|年龄|身份|造型|性格/功能），未保存")
    f = p.resolve(_ma.CHARACTER_REL)
    if f.exists():
        from . import pd_common as _pd
        _pd._backup_doc_version(p, f)
    text = body.text if body.text.endswith("\n") else body.text + "\n"
    if "人物表" not in text.splitlines()[0]:
        text = "# 人物表（全剧共享，跨集复用）\n\n" + text
    f.write_text(text, encoding="utf-8")
    return {"character_table": _ma.shared_character_table(p),
            "message": f"共享人物表已保存（{len(rows)} 人，跨集复用）"}


# ------------------------------------------------------------ ③段提示词
from . import manju_segments as _ms  # noqa: E402


def _segments_selected(p, episode: int) -> None:
    selected = (p.manju_drama() or {}).get("selected_episodes") or []
    if episode not in selected:
        raise HTTPException(
            400, f"第 {episode} 集未在①勾选（已勾选 {selected or '无'}），"
                 "先回①勾选再操作③段提示词")


@router.get("/api/projects/{pid}/manju/segments")
def manju_segments_get(pid: str):
    """③状态：选中集逐集状态/覆盖/规划/警告。未选集不出现。"""
    p = _manju_project(pid)
    selected = (p.manju_drama() or {}).get("selected_episodes") or []
    return {"selected_episodes": selected,
            "episodes": [_ms.episode_state(p, int(e)) for e in selected]}


class ManjuSegmentsDocIn(BaseModel):
    text: str = ""
    expected_mtime: int | None = None


@router.post("/api/projects/{pid}/manju/segments/{episode}/preview")
def manju_segments_preview(pid: str, episode: int,
                           body: ManjuSegmentsDocIn):
    """保存前解析预览（不落盘）：段数/时长/台词覆盖/警告错误/诊断。"""
    p = _manju_project(pid)
    _segments_selected(p, episode)
    return _ms.preview(p, episode, body.text or "")


@router.put("/api/projects/{pid}/manju/segments/{episode}/doc")
def manju_segments_doc_put(pid: str, episode: int,
                           body: ManjuSegmentsDocIn):
    """手动保存③文档（查看/编辑/粘贴/上传同路，免费）。

    保存闸门：解析 0 段拒绝并给格式诊断、不足现有半数拒绝
    （防粘贴不全/串集）、expected_mtime 防串写、覆盖前备份历史。
    台词缺句可存草稿（status=incomplete、缺失清单明示）。
    返回该集 state。
    """
    p = _manju_project(pid)
    _segments_selected(p, episode)
    preview = _ms.preview(p, episode, body.text or "")
    if not preview["can_save"]:
        raise HTTPException(400, "解析预览不合格，未保存："
                            + "；".join(preview["errors"][:3])
                            + (f"。{preview['diagnosis']}"
                               if preview["diagnosis"] else ""))
    ep = _ms.ep_id(episode)
    doc_f = p.ep_dir(ep) / _ms.DOC_NAME
    if body.expected_mtime is not None and doc_f.exists() \
            and int(doc_f.stat().st_mtime) != body.expected_mtime:
        raise HTTPException(409, "文档已被其它窗口/生成更新，请刷新后再保存"
                                 "（未覆盖）")
    doc_f.parent.mkdir(parents=True, exist_ok=True)
    if doc_f.exists():
        from . import pd_common as _pd
        _pd._backup_doc_version(p, doc_f)
    text = body.text or ""
    doc_f.write_text(text if text.endswith("\n") else text + "\n",
                     encoding="utf-8")
    return _ms.episode_state(p, episode)


@router.put("/api/projects/{pid}/manju/segments/{episode}/instruction")
def manju_segments_instruction_put(pid: str, episode: int,
                                   body: ManjuInstructionIn):
    """③修改意见按集持久化（存法对齐②，独立键不覆盖②意见；
    页面可见，生成时最高优先级硬约束注入简报）。"""
    p = _manju_project(pid)
    _segments_selected(p, episode)
    cfg = p.manju_drama() or {}
    instructions = dict(cfg.get("segment_instructions") or {})
    instructions[_ms.ep_id(episode)] = (body.instruction or "").strip()
    p.set_manju_drama({"segment_instructions": instructions})
    return {"episode": episode,
            "instruction": instructions[_ms.ep_id(episode)]}
