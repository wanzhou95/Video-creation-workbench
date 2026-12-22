"""漫剧新流程 router（①原著来源/分集规划、②改编剧本、③段提示词、④设定图、⑤逐段生成）。

新流程标识 manju_drama.flow="manju10"（仿商品短剧 product_drama），
旧漫剧项目无此标记、原样走旧七步，本步不删旧项目/旧流程。
①含长剧情持续编辑窗口（manju_source）：原文版本历史、逐场 diff
预览确认写回、纯增量只追加新集、修改已制作集标过期不清勾选/
不清⑤登记、系统续写（付费文本/Muse ¥0 草稿）只追加尾部。
账号隔离由 main 中间件按 /api/projects/{pid}/ 统一校验。
原文落 输入/原著.md，分集规划落 输入/分集规划.json，
勾选集落 manju_drama.selected_episodes（1–2 集，逐集独立制作）。
"""
from __future__ import annotations

import json
from datetime import datetime

from fastapi import APIRouter, HTTPException, Request
from pydantic import BaseModel

from . import manju_season as _mseason
from . import manju_source as _msrc
from .project import list_projects as _list_projects
from .config import settings as _cfg_settings
from .web_common import _auth_user, _paid_allowed, _project, _require_paid

router = APIRouter()

SOURCE_REL = _msrc.SOURCE_REL
PLAN_REL = _msrc.PLAN_REL
MAX_SOURCE_CHARS = _msrc.MAX_SOURCE_CHARS


def _manju_project(pid: str):
    p = _project(pid)
    if (p.manju_drama() or {}).get("flow") != "manju10":
        raise HTTPException(
            400, "该项目不是漫剧新流程项目（旧漫剧项目请在旧流程打开，"
                 "新流程请新建「漫剧新流程」项目）")
    return p


def _read_source(p) -> str:
    return _msrc.read_source(p)


def _read_plan(p) -> dict | None:
    return _msrc.read_plan(p)


def _payload(p, request=None) -> dict:
    cfg = p.manju_drama() or {}
    text = _read_source(p)
    history = _msrc.history_payload(p)
    src_f = p.resolve(SOURCE_REL)
    suite = ""
    try:
        from . import nodes as _nodes
        suite = _nodes.effective_suite(p, "EP001")
    except Exception:
        pass
    return {
        "flow": "manju10",
        "source_exists": bool(text.strip()),
        "source_chars": len(text),
        "source_filename": cfg.get("source_filename") or "",
        "source_text": text,
        "source_version": history["current_version"],
        "source_versions": history["versions"],
        "source_migrated": history["migrated"],
        "source_mtime": int(src_f.stat().st_mtime)
        if src_f.is_file() else 0,
        "plan": _read_plan(p),
        "selected_episodes": cfg.get("selected_episodes") or [],
        "manual_seconds": (cfg.get("target_seconds")
                           if cfg.get("target_seconds_manual") is True
                           else None),
        # 续写入口状态：模型标注与②③同口径（Ark/智谱/Muse ¥0）
        "continue_instruction": _msrc.continue_instruction(p),
        "continue_draft": _msrc.draft_state(p),
        "text_models": _cfg_settings.text_channel_options(),
        "text_provider": cfg.get("text_provider") or "ark",
        "suite": suite,
        "llm_model": _cfg_settings.text_model_label(
            prefer=cfg.get("text_provider") or None),
        "paid_allowed": _paid_allowed(_auth_user(request))
        if request is not None else True,
        # 第二季关联：季数/来源/继承清单（①明示原文空起步不带剧本）
        "season": _mseason.season_of(cfg),
        "season_label": _mseason.season_label(cfg),
        "season_source": _mseason.season_source(cfg),
    }


def _check_expected(p, expected_version, expected_mtime) -> None:
    """编辑绑定项目+期望版本/mtime 防串写：冲突 409 明示刷新。"""
    current = _msrc.ensure_history(p)["current_version"]
    if expected_version is not None and int(expected_version) != current:
        raise HTTPException(
            409, f"原文已更新到 v{current}（你编辑的是 "
                 f"v{expected_version}），请刷新①后重新预览，"
                 "未覆盖任何内容")
    src_f = p.resolve(SOURCE_REL)
    if expected_mtime is not None and src_f.is_file() \
            and int(src_f.stat().st_mtime) != int(expected_mtime):
        raise HTTPException(
            409, "原文已被其它窗口/生成更新，请刷新①后重新预览"
                 "（未覆盖）")


@router.get("/api/manju/season-sources")
def manju_season_sources(request: Request):
    """新建漫剧可选的关联原项目：仅同账号自己的 manju10 项目
    （名称（ID）+季数）；admin 不跨账号列他人项目作来源。"""
    user = _auth_user(request) or {}
    return {"items": [_mseason.source_option(p)
                      for p in _list_projects()
                      if _mseason.own_manju10(
                          p, user.get("username") or "",
                          user.get("role") or "")]}


@router.get("/api/projects/{pid}/manju/season-links")
def manju_season_links(pid: str, request: Request):
    """本项目季数/来源 + 关联自本项目的后续季清单与删除影响
    （删除原项目确认前明示；继承副本独立，删原不影响已继承资产）。"""
    p = _project(pid)
    user = _auth_user(request) or {}
    cfg = p.manju_drama() or {}
    children = _mseason.linked_children(
        _list_projects(), pid, username=user.get("username") or "",
        role=user.get("role") or "")
    return {"id": pid, "season": _mseason.season_of(cfg),
            "season_label": _mseason.season_label(cfg),
            "season_source": _mseason.season_source(cfg),
            "linked_seasons": children,
            "delete_impact": _mseason.delete_impact_text(children)}


@router.get("/api/projects/{pid}/manju/source")
def manju_source_get(pid: str, request: Request):
    """①状态：原文 + 版本历史 + 分集清单 + 已勾选集 + 续写草稿状态。"""
    return _payload(_manju_project(pid), request)


class ManjuSourceIn(BaseModel):
    text: str = ""
    filename: str = ""
    confirm_overwrite: bool = False


@router.put("/api/projects/{pid}/manju/source")
def manju_source_put(pid: str, body: ManjuSourceIn, request: Request):
    """保存原文（兼容旧入口）：走版本化写回，留版本、增量识别。

    已有勾选时未带 confirm_overwrite 回 409（旧口径保留）；确认后
    也不再清勾选——纯增量只追加新集，修改已制作集只标过期。
    页面主路径是 preview → 确认 → apply，本入口供旧调用兼容。
    """
    p = _manju_project(pid)
    selected = (p.manju_drama() or {}).get("selected_episodes") or []
    if selected and not body.confirm_overwrite:
        raise HTTPException(
            409, f"已有勾选集 {selected}，保存新版原文前请先看 diff "
                 "与影响预览并确认；确认后勾选保留、受影响集标过期")
    try:
        out = _msrc.apply_change(
            p, body.text or "",
            "上传新版" if body.filename else "手动编辑",
            filename=body.filename or "")
    except ValueError as e:
        raise HTTPException(400, str(e))
    payload = _payload(p, request)
    payload.update({"message": out["message"], "diff": out["diff"],
                    "new_episodes": out.get("new_episodes") or [],
                    "affected_episodes":
                    out.get("affected_episodes") or []})
    return payload


class ManjuSourcePreviewIn(BaseModel):
    text: str = ""
    append_text: str = ""
    rollback_of: int | None = None
    expected_version: int | None = None
    expected_mtime: int | None = None


@router.post("/api/projects/{pid}/manju/source/preview")
def manju_source_preview(pid: str, body: ManjuSourcePreviewIn):
    """保存前预览（不落盘）：逐场 diff + 影响范围 + 增量新集规划。"""
    p = _manju_project(pid)
    _check_expected(p, body.expected_version, body.expected_mtime)
    try:
        if body.rollback_of is not None:
            new_text = _msrc.version_text(p, int(body.rollback_of))
        elif body.append_text:
            new_text = _read_source(p).rstrip() + "\n\n" \
                + body.append_text.strip() + "\n"
        else:
            new_text = body.text or ""
        if not new_text.strip():
            raise ValueError("原文为空：请粘贴剧本/小说全文，"
                             "或上传 txt/md 文件")
        if len(new_text) > MAX_SOURCE_CHARS:
            raise ValueError(f"原文过长（{len(new_text)} 字，上限 "
                             f"{MAX_SOURCE_CHARS} 字），请分卷放入")
        return _msrc.preview_change(p, new_text)
    except ValueError as e:
        raise HTTPException(400, str(e))


class ManjuSourceApplyIn(BaseModel):
    text: str = ""
    append_text: str = ""
    append_draft: bool = False
    filename: str = ""
    source_kind: str = "手动编辑"
    model_label: str = ""
    rollback_of: int | None = None
    expected_version: int | None = None
    expected_mtime: int | None = None
    confirm: bool = False


@router.post("/api/projects/{pid}/manju/source/apply")
def manju_source_apply(pid: str, body: ManjuSourceApplyIn,
                       request: Request):
    """diff 预览确认后写回：留新版本，勾选/⑤登记永不清除。"""
    p = _manju_project(pid)
    if not body.confirm:
        raise HTTPException(
            400, "写回闸门：必须先预览 diff 与影响范围并显式 "
                 "confirm=true，未写入原文")
    _check_expected(p, body.expected_version, body.expected_mtime)
    try:
        if body.append_draft:
            out = _msrc.apply_draft(p)
        elif body.rollback_of is not None:
            out = _msrc.apply_change(
                p, _msrc.version_text(p, int(body.rollback_of)),
                f"回滚到 v{int(body.rollback_of)}",
                rollback_of=int(body.rollback_of))
        elif body.append_text:
            source = body.source_kind or "系统续写"
            if body.model_label:
                source = f"{source}（{body.model_label}）"
            new_text = _read_source(p).rstrip() + "\n\n" \
                + body.append_text.strip() + "\n"
            out = _msrc.apply_change(p, new_text, source,
                                     model=body.model_label or "")
        else:
            out = _msrc.apply_change(
                p, body.text or "", body.source_kind or "手动编辑",
                filename=body.filename or "")
    except ValueError as e:
        raise HTTPException(400, str(e))
    payload = _payload(p, request)
    payload.update({"message": out["message"], "diff": out["diff"],
                    "changed": out["changed"],
                    "new_episodes": out.get("new_episodes") or [],
                    "affected_episodes":
                    out.get("affected_episodes") or []})
    return payload


@router.get("/api/projects/{pid}/manju/source/versions/{version}")
def manju_source_version_get(pid: str, version: int):
    """查看任一版全文（不改当前版）。"""
    p = _manju_project(pid)
    _msrc.ensure_history(p)
    try:
        text = _msrc.version_text(p, version)
    except ValueError as e:
        raise HTTPException(400, str(e))
    history = _msrc.history_payload(p)
    meta = next((v for v in history["versions"]
                 if int(v["version"]) == int(version)), {})
    return {"version": version, "text": text, "meta": meta,
            "current_version": history["current_version"]}


class ManjuPlanIn(BaseModel):
    confirm_overwrite: bool = False


@router.post("/api/projects/{pid}/manju/plan")
def manju_plan_post(pid: str, body: ManjuPlanIn, request: Request):
    """对当前原文整剧重新规划；已有勾选时需确认（确认后清勾选，
    与增量写回不同：这是用户显式整剧重排，页面明示）。"""
    p = _manju_project(pid)
    if not _read_source(p).strip():
        raise HTTPException(400, "还没有原文：先在①粘贴或上传剧本/小说全文")
    selected = (p.manju_drama() or {}).get("selected_episodes") or []
    if selected and not body.confirm_overwrite:
        raise HTTPException(
            409, f"已有勾选集 {selected}，整剧重新规划将清掉勾选；"
                 "确认后带 confirm_overwrite 重发（增量追加请用"
                 "保存新版原文，不清勾选）")
    try:
        plan = _msrc.replan(p)
    except ValueError as e:
        raise HTTPException(400, str(e))
    p.set_manju_drama({"selected_episodes": []})
    out = _payload(p, request)
    out["plan"] = plan
    out["message"] = f"已整剧重新规划 {plan['episode_count']} 集（零费用），请勾选 1–2 集"
    return out


class ManjuSelectionIn(BaseModel):
    episodes: list[int] = []


@router.put("/api/projects/{pid}/manju/selection")
def manju_selection_put(pid: str, body: ManjuSelectionIn,
                        request: Request):
    """勾选本次制作的 1–2 集并持久化；未选集不生成段、不显示段。"""
    p = _manju_project(pid)
    plan = _read_plan(p)
    if not plan or not plan.get("episodes"):
        raise HTTPException(400, "还没有分集清单：先保存原文生成分集规划")
    eps = sorted(set(int(e) for e in (body.episodes or [])))
    if not 1 <= len(eps) <= 2:
        raise HTTPException(
            400, f"一次勾选 1–2 集制作（收到 {len(eps)} 集）；"
                 "勾新集前请先取消一集")
    valid = {e["episode"] for e in plan["episodes"]}
    bad = [e for e in eps if e not in valid]
    if bad:
        raise HTTPException(400, f"分集清单里没有第 {bad} 集，未保存勾选")
    p.set_manju_drama({"selected_episodes": eps})
    out = _payload(p, request)
    out["message"] = (f"已勾选第 {'、'.join(str(e) for e in eps)} 集"
                      "（逐集独立制作、人物共享；未选集不进入后续步骤）")
    return out


class ManjuInstructionIn(BaseModel):
    instruction: str = ""


# ------------------------------------------------- ①系统续写下一段
class ManjuContinueIn(BaseModel):
    target_chars: int | None = None
    target_episodes: float | None = None
    instruction: str = ""
    text_provider: str = ""
    confirm: bool = False
    confirm_fuse: bool = False


def _continue_provider(p, body: ManjuContinueIn) -> str:
    provider = (body.text_provider or "").strip().lower()
    if provider in ("ark", "zhipu", "muse"):
        return provider
    try:
        from . import nodes as _nodes
        if _nodes.effective_suite(p, "EP001") == "muse":
            return "muse"
    except Exception:
        pass
    cfg = p.manju_drama() or {}
    return cfg.get("text_provider") or "ark"


@router.put("/api/projects/{pid}/manju/source/continue/instruction")
def manju_continue_instruction_put(pid: str, body: ManjuInstructionIn):
    """续写修改意见按项目持久化（页面可见，硬约束注入提示词）。"""
    p = _manju_project(pid)
    return {"instruction": _msrc.set_continue_instruction(
        p, body.instruction)}


@router.post("/api/projects/{pid}/manju/source/continue/preview")
def manju_continue_preview(pid: str, body: ManjuContinueIn,
                           request: Request):
    """续写确认框估算（不调用模型、不落盘）：依据版本/目标/费用。"""
    p = _manju_project(pid)
    provider = _continue_provider(p, body)
    try:
        estimate = _msrc.continue_estimate(
            p, target_chars=body.target_chars,
            target_episodes=body.target_episodes)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"provider": provider,
            "model": "Muse · ¥0（半自动队列）" if provider == "muse"
            else _cfg_settings.text_model_label(prefer=provider),
            "estimate": estimate,
            "instruction": body.instruction
            or _msrc.continue_instruction(p),
            "paid_allowed": _paid_allowed(_auth_user(request))}


@router.post("/api/projects/{pid}/manju/source/continue/generate")
def manju_continue_generate(pid: str, body: ManjuContinueIn,
                            request: Request):
    """续写下一段剧情：付费直调回草稿 / Muse ¥0 建任务回写草稿。

    产出只追加尾部且先回 diff 预览，确认追加走 source/apply；
    取消不落盘。付费闸门 403、confirm 闸门、费用熔断明示。"""
    p = _manju_project(pid)
    provider = _continue_provider(p, body)
    instruction = (body.instruction or "").strip() \
        or _msrc.continue_instruction(p)
    if body.instruction:
        _msrc.set_continue_instruction(p, body.instruction)
    try:
        estimate = _msrc.continue_estimate(
            p, target_chars=body.target_chars,
            target_episodes=body.target_episodes)
    except ValueError as e:
        raise HTTPException(400, str(e))
    if provider == "muse":
        if not body.confirm:
            raise HTTPException(
                400, "建 Muse 续写任务前请先确认（依据版本/目标字数"
                     "见预览），未建任务")
        try:
            return _msrc.create_continuation_task(
                p, target_chars=estimate["target_chars"],
                instruction=instruction)
        except ValueError as e:
            raise HTTPException(400, str(e))
    _require_paid(request)
    if not body.confirm:
        raise HTTPException(
            400, "花钱闸门：付费续写必须显式 confirm=true 才会调用"
                 "文本模型；先 preview 看模型与费用区间")
    if estimate["fuse_warning"] and not body.confirm_fuse:
        raise HTTPException(
            409, "费用熔断：本次续写估算超¥5或单次输入超20万token"
                 f"（预估输入 {estimate['prompt_tokens']} token、"
                 f"费用上限 ¥{estimate['cost_max_yuan']}），"
                 "确认后带 confirm_fuse=true 重发，未调用模型")
    try:
        return _msrc.generate_continuation_paid(
            p, provider=provider,
            target_chars=estimate["target_chars"],
            instruction=instruction)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001 通道错误明示不静默
        raise HTTPException(400, f"续写生成失败（未写入原文）：{e}")


@router.post("/api/projects/{pid}/manju/source/continue/draft/preview")
def manju_continue_draft_preview(pid: str):
    """Muse 草稿追加预览（不落盘）：diff + 影响范围。"""
    p = _manju_project(pid)
    try:
        return _msrc.draft_preview(p)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/manju/source/continue/draft/discard")
def manju_continue_draft_discard(pid: str, request: Request):
    """放弃 Muse 续写草稿：原文不动。"""
    p = _manju_project(pid)
    out = _msrc.discard_draft(p)
    payload = _payload(p, request)
    payload["message"] = out["message"]
    return payload


# ------------------------------------------------------------ ②改编剧本
from fastapi import Request as _Request  # noqa: E402

from . import manju_adapt as _ma  # noqa: E402
from . import manju_rewrite as _mr  # noqa: E402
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
    changed_at, changed_version = _msrc.source_changed_at(p, episode)
    doc_mtime_val = int(doc_f.stat().st_mtime) if doc_f.exists() else 0
    stale_reason = ""
    if doc.strip() and changed_at > doc_mtime_val + 1:
        stale_reason = (f"原文 v{changed_version} 修改了本集，②改编稿"
                        "是旧原文版本，请重新生成/手动保存②后再进③")
    status = ("missing" if not doc.strip()
              else "stale" if stale_reason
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
                         "stale": "已过期（原文已修改）",
                         "incomplete": "未完成（校验未过）"}[status],
        "stale_reason": stale_reason,
        "source_changed_in_version": changed_version,
        "validation": ({"ok": val["ok"], "errors": val["errors"],
                        "scenes": val["scenes"],
                        "coverage": {k: val["coverage"][k] for k in
                                     ("known", "total_lines",
                                      "covered_lines", "missing_count")},
                        "missing": val["coverage"]["missing"][:20]}
                       if val else None),
        "instruction": (cfg.get("instructions") or {}).get(ep, ""),
        # 灵活改写：场清单（局部想法/指定场选择）+ 草稿状态 +
        # ②版本历史（手动/AI 统一）+ 写回影响计数
        "scenes": [{"scene": b["scene"], "title": b["title"]}
                   for b in _mr.scene_blocks(doc)],
        "ideas": _ma.idea_for(p, episode),
        "rewrite_draft": _mr.draft_state(p, episode),
        "adapt_versions": _mr.history_payload(p, episode),
        "impact": _mr.impact(p, episode),
    }


@router.get("/api/projects/{pid}/manju/adapt")
def manju_adapt_get(pid: str, request: Request):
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
        # 想法两级（全局可见可清）+ 续写下一集草稿状态（①同通道）
        "ideas": _ma.ideas_state(p),
        "continue_draft": _msrc.draft_state(p),
        "paid_allowed": _paid_allowed(_auth_user(request)),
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
    # 手动编辑与 AI 改动统一版本：同一 save_adapt_doc 留版本
    saved = _mr.save_adapt_doc(p, episode, text, "手动编辑")
    state = _adapt_episode_state(p, episode)
    return {"episode_state": state, "preview": preview,
            "version": saved["version"],
            "character_merge": saved["character_merge"],
            "message": (f"{ep} 改编剧本已保存：{preview['scenes']} 场、"
                        f"台词 {preview['dialogue_lines']} 句、人物 "
                        f"{preview['characters']} 人；"
                        + ("校验通过，已完成" if state["status"] == "done"
                           else "校验未过，状态未完成（缺失见清单）"))}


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



# ------------------------------------------------- ②剧本灵活改写
class ManjuIdeaIn(BaseModel):
    scope: str = "global"          # global / episode / scene
    episode: int | None = None
    scene: int | None = None
    text: str = ""


@router.put("/api/projects/{pid}/manju/ideas")
def manju_idea_put(pid: str, body: ManjuIdeaIn):
    """想法两级保存/清空：全局（全剧）与局部（指定集/场），
    持久化页面可见，空文本=清空并明示不再注入。"""
    p = _manju_project(pid)
    try:
        return _ma.set_idea(p, body.scope, body.text,
                            episode=body.episode, scene=body.scene)
    except ValueError as e:
        raise HTTPException(400, str(e))


class ManjuRewriteIn(BaseModel):
    mode: str = "episode"          # episode/scene/local/continue
    scene: int | None = None
    text_provider: str = ""
    target_chars: int | None = None
    confirm: bool = False
    confirm_fuse: bool = False
    append_text: str = ""          # 续写付费草稿确认追加时回传
    model_label: str = ""


def _rewrite_selected(p, episode: int) -> None:
    selected = (p.manju_drama() or {}).get("selected_episodes") or []
    if episode not in selected:
        raise HTTPException(400, f"第 {episode} 集未在①勾选，"
                                 "先回①勾选再灵活改写")


def _rewrite_gate(request, provider: str, body: ManjuRewriteIn,
                  estimate: dict) -> None:
    if provider == "muse":
        if not body.confirm:
            raise HTTPException(
                400, "建 Muse 改写任务前请先确认（¥0，巡检回写草稿，"
                     "回②预览确认后才写回），未建任务")
        return
    _require_paid(request)
    if not body.confirm:
        raise HTTPException(
            400, "花钱闸门：付费改写必须显式 confirm=true 才会调用"
                 "文本模型；先看确认框模型/输入/费用区间")
    if estimate.get("fuse_warning") and not body.confirm_fuse:
        raise HTTPException(
            409, "费用熔断：本次改写估算超¥5或单次输入超20万token"
                 f"（预估输入 {estimate['prompt_tokens']} token、"
                 f"费用上限 ¥{estimate['cost_max_yuan']}），"
                 "确认后带 confirm_fuse=true 重发，未调用模型")


@router.post("/api/projects/{pid}/manju/adapt/{episode}/rewrite/estimate")
def manju_rewrite_estimate(pid: str, episode: int, body: ManjuRewriteIn,
                           request: Request):
    """改写确认框估算（不调用模型、不落盘）：范围/输入/模型/费用。"""
    p = _manju_project(pid)
    _rewrite_selected(p, episode)
    provider = _continue_provider(p, body)
    try:
        estimate = _mr.estimate(p, episode, body.mode, body.scene,
                                target_chars=body.target_chars)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return {"provider": provider,
            "model": "Muse · ¥0（半自动队列）" if provider == "muse"
            else _settings.text_model_label(prefer=provider),
            "estimate": estimate,
            "mode": body.mode,
            "mode_label": _mr.MODES.get(body.mode, body.mode),
            "scope": estimate.get("scope") or "",
            "ideas": _ma.idea_for(p, episode, body.scene),
            "paid_allowed": _paid_allowed(_auth_user(request))}


@router.post("/api/projects/{pid}/manju/adapt/{episode}/rewrite/generate")
def manju_rewrite_generate(pid: str, episode: int, body: ManjuRewriteIn,
                           request: Request):
    """四种改动生成草稿：整集/指定场/局部走改写草稿通道，
    续写下一集走长剧情增量追加通道（只追加尾部）。
    产出只回草稿+diff 预览，确认写回走 draft/apply，取消不落盘。"""
    p = _manju_project(pid)
    _rewrite_selected(p, episode)
    provider = _continue_provider(p, body)
    try:
        estimate = _mr.estimate(p, episode, body.mode, body.scene,
                                target_chars=body.target_chars)
    except ValueError as e:
        raise HTTPException(400, str(e))
    _rewrite_gate(request, provider, body, estimate)
    try:
        if body.mode == "continue":
            instruction = _mr.continue_instruction_text(p, episode)
            if provider == "muse":
                out = _msrc.create_continuation_task(
                    p, target_chars=estimate["target_chars"],
                    instruction=instruction)
            else:
                out = _msrc.generate_continuation_paid(
                    p, provider=provider,
                    target_chars=estimate["target_chars"],
                    instruction=instruction)
            return {**out, "mode": "continue",
                    "mode_label": _mr.MODES["continue"]}
        if provider == "muse":
            out = _mr.create_task(p, episode, body.mode, body.scene)
        else:
            out = _mr.generate_paid(p, episode, body.mode, body.scene,
                                    provider=provider)
        return {**out, "mode": body.mode,
                "mode_label": _mr.MODES[body.mode]}
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001 通道错误明示不静默
        raise HTTPException(400, f"改写生成失败（未写回）：{e}")


@router.post("/api/projects/{pid}/manju/adapt/{episode}/rewrite/draft/preview")
def manju_rewrite_draft_preview(pid: str, episode: int,
                                body: ManjuRewriteIn):
    """草稿 diff 预览（不落盘）：新增/修改/删除场与台词句数+影响。"""
    p = _manju_project(pid)
    _rewrite_selected(p, episode)
    try:
        if body.mode == "continue":
            out = _msrc.draft_preview(p)
            return {"mode": "continue",
                    "mode_label": _mr.MODES["continue"],
                    "draft_text": out["draft_text"],
                    "draft": out["draft"], "preview": out["preview"]}
        return _mr.draft_preview(p, episode)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/manju/adapt/{episode}/rewrite/draft/apply")
def manju_rewrite_draft_apply(pid: str, episode: int,
                              body: ManjuRewriteIn):
    """确认写回草稿并留版本（不自确认）：场级系统拼接、范围外
    逐字保留；续写走增量追加留原文新版本。"""
    p = _manju_project(pid)
    _rewrite_selected(p, episode)
    if not body.confirm:
        raise HTTPException(400, "草稿写回闸门：预览 diff 确认后带 "
                                 "confirm=true，未写回")
    try:
        if body.mode == "continue":
            if body.append_text.strip():
                new_text = _msrc.read_source(p).rstrip() + "\n\n" \
                    + body.append_text.strip() + "\n"
                out = _msrc.apply_change(
                    p, new_text, "灵活改写·续写下一集",
                    model=body.model_label or "")
            else:
                out = _msrc.apply_draft(p)
            return {"mode": "continue", "source": out,
                    "message": out.get("message") or "续写已追加"}
        out = _mr.apply_draft(p, episode)
        out["episode_state"] = _adapt_episode_state(p, episode)
        return out
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/manju/adapt/{episode}/rewrite/draft/discard")
def manju_rewrite_draft_discard(pid: str, episode: int,
                                body: ManjuRewriteIn):
    """放弃草稿：②/原文与版本历史不动。"""
    p = _manju_project(pid)
    _rewrite_selected(p, episode)
    if body.mode == "continue":
        return _msrc.discard_draft(p)
    return _mr.discard_draft(p, episode)


@router.get("/api/projects/{pid}/manju/adapt/{episode}/versions/{version}")
def manju_adapt_version_get(pid: str, episode: int, version: int):
    """②改编稿版本全文（只读查看，手动/AI 统一历史）。"""
    p = _manju_project(pid)
    try:
        return {"episode": episode, "ep_id": _ma.ep_id(episode),
                "version": version,
                "text": _mr.version_text(p, episode, version)}
    except ValueError as e:
        raise HTTPException(400, str(e))


class ManjuRollbackIn(BaseModel):
    confirm: bool = False


@router.post("/api/projects/{pid}/manju/adapt/{episode}/versions/{version}/rollback")
def manju_adapt_version_rollback(pid: str, episode: int, version: int,
                                 body: ManjuRollbackIn):
    """回滚②到任一版本：确认后写回为新版本，历史不丢、影响明示。"""
    p = _manju_project(pid)
    _rewrite_selected(p, episode)
    if not body.confirm:
        raise HTTPException(400, "回滚闸门：确认影响后带 confirm=true，"
                                 "未写回")
    try:
        out = _mr.rollback(p, episode, version)
        out["episode_state"] = _adapt_episode_state(p, episode)
        return out
    except ValueError as e:
        raise HTTPException(400, str(e))


class ManjuStyleIn(BaseModel):
    style_id: str = ""


@router.put("/api/projects/{pid}/manju/style")
def manju_style_put(pid: str, body: ManjuStyleIn):
    """②画风确认/改选：复用 styles 预设与持久化，贯穿③④⑤。

    切换后已有③④按 style_changed_at 标过期（⑤未开放不标假过期），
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
                       "已有③④将标过期提示按新画风重新生成，"
                       "⑤尚未开放、无产物可标过期，"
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


# ------------------------------------------------------------ ④设定图
# 跨集共享：资产落项目级 设定图/，选中集③合并汇总、主列表只显
# 当前集引用；生成/job/确认/取消复用 routes_pd 机制 + pd_assets
# scope，通道只 Seedream ¥0.12 + Muse ¥0，无产品图/产品使用图。
from fastapi import File as _File, UploadFile as _UploadFile  # noqa: E402

from . import manju_assets as _massets  # noqa: E402
from . import nodes as _nodes_assets  # noqa: E402
from . import pd_assets as _pd_assets  # noqa: E402
from . import routes_pd as _rpd  # noqa: E402
from .web_common import _auth_user as _auth_user_assets  # noqa: E402
from .web_common import _paid_allowed as _paid_allowed_assets  # noqa: E402


def _assets_ctx(pid: str, episode: int | None):
    p = _manju_project(pid)
    try:
        ep_no = _massets.resolve_episode(p, episode)
    except ValueError as e:   # 未勾选/未勾选集操作明确 400，不 500
        raise HTTPException(400, str(e))
    return p, ep_no, _massets.ep_id(ep_no), _massets.build_scope(p, ep_no)


def _assets_400(fn):
    try:
        return fn()
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/projects/{pid}/manju/assets")
def manju_assets_get(pid: str, episode: int | None = None,
                     request: _Request = None):
    """④状态：当前集主列表 + 其他选中集折叠 + 未引用 + 排除警告。

    未勾选集返回空状态引导回①；当前集无③引导回③。账号隔离由
    中间件按 pid 校验 + _manju_project 流程校验。
    """
    p = _manju_project(pid)
    try:
        out = _massets.assets_status(p, episode)
    except ValueError as e:
        raise HTTPException(400, str(e))
    out = _rpd._attach_asset_jobs(out, pid, _massets.JOB_EP)
    by_file, _batch = _rpd._asset_jobs(pid, _massets.JOB_EP)
    for a in out.get("other_episode_assets") or []:
        a["job"] = by_file.get(a.get("file"))
    out["paid_allowed"] = _paid_allowed_assets(
        _auth_user_assets(request)) if request is not None else True
    return out


@router.put("/api/projects/{pid}/manju/assets/prompt-manual")
def manju_asset_prompt_manual(pid: str,
                              body: _rpd.ProductAssetPromptManualIn,
                              episode: int | None = None):
    """卡片差异框编辑保存（共享资产，免费）。"""
    p, _no, ep, scope = _assets_ctx(pid, episode)
    return _assets_400(lambda: _pd_assets.save_manual_asset_prompt(
        p, ep, body.file, body.variable, scope=scope))


@router.post("/api/projects/{pid}/manju/assets/prompt-manual/clear")
def manju_asset_prompt_manual_clear(pid: str,
                                    body: _rpd.ProductAssetPromptManualIn,
                                    episode: int | None = None):
    """恢复系统汇总：清除手动锁定。免费。"""
    p, _no, ep, scope = _assets_ctx(pid, episode)
    return _assets_400(lambda: _pd_assets.clear_manual_asset_prompt(
        p, ep, body.file, scope=scope))


@router.put("/api/projects/{pid}/manju/assets/skip")
def manju_asset_skip(pid: str, body: _rpd.ProductAssetSkipIn,
                     episode: int | None = None):
    """④卡片「不生成/恢复生成」开关（共享清单，批量跳过不扣费）。"""
    p, _no, ep, scope = _assets_ctx(pid, episode)
    return _assets_400(lambda: _pd_assets.set_asset_skip(
        p, ep, body.file, body.skip, scope=scope))


@router.post("/api/projects/{pid}/manju/assets/delete")
def manju_asset_delete(pid: str, body: _rpd.ProductAssetSkipIn,
                       episode: int | None = None):
    """④删除/取消选定图片：移入共享设定图/历史备份可恢复。免费。"""
    p, _no, ep, scope = _assets_ctx(pid, episode)
    return _assets_400(lambda: _pd_assets.delete_asset_image(
        p, ep, body.file, scope=scope))


@router.post("/api/projects/{pid}/manju/assets/cleanup-unreferenced")
def manju_assets_cleanup(pid: str, body: _rpd.ProductAssetsCleanupIn,
                         episode: int | None = None):
    """清理未引用旧图：按全部选中集③判定，整组移入备份不抹除；
    其他选中集在用的共享图拒绝清理。免费。"""
    p, _no, ep, scope = _assets_ctx(pid, episode)
    return _assets_400(lambda: _pd_assets.cleanup_unreferenced_assets(
        p, ep, files=body.files, cleanup_all=body.all, scope=scope))


@router.get("/api/projects/{pid}/manju/assets/character-prompts")
def manju_character_prompts(pid: str, episode: int | None = None):
    """差异化提示词缓存状态+内容（共享缓存）。免费。"""
    p, _no, ep, scope = _assets_ctx(pid, episode)
    return _pd_assets.character_prompt_cache(p, ep, scope=scope)


@router.put("/api/projects/{pid}/manju/assets/character-prompts")
def manju_character_prompts_save(pid: str,
                                 body: _rpd.CharacterPromptsSaveIn,
                                 episode: int | None = None):
    """编辑保存差异化提示词，保存即按当前剧本生效。免费。"""
    p, _no, ep, scope = _assets_ctx(pid, episode)
    return _assets_400(lambda: _pd_assets.save_character_prompts(
        p, ep, style_dna=body.style_dna, prompts=body.prompts, scope=scope))


@router.post("/api/projects/{pid}/manju/assets/character-prompts/generate")
def manju_character_prompts_generate(pid: str, body: _rpd.CharacterPromptsIn,
                                     request: _Request,
                                     episode: int | None = None):
    """生成差异化提示词：Muse¥0队列；付费文本 preview/confirm，
    付费禁用拦截（同商品闸门）。"""
    p, _no, ep, scope = _assets_ctx(pid, episode)
    if not body.preview and \
            _nodes_assets.effective_suite(p, ep, body.suite) != "muse":
        _require_paid(request)
    try:
        out = _pd_assets.generate_character_prompts(
            p, ep, suite=body.suite, confirm=body.confirm,
            preview=body.preview, scope=scope)
        if isinstance(out, dict):
            out.setdefault("paid_allowed",
                           _paid_allowed_assets(_auth_user_assets(request)))
        return out
    except HTTPException:
        raise
    except Exception as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/manju/assets/generate", status_code=202)
def manju_assets_generate(pid: str, body: _rpd.ProductAssetsIn,
                          request: _Request,
                          episode: int | None = None):
    """批量生成当前集缺图（共享资产）：确认后后台逐张生成落 job
    进度（切集同进度、可取消未开始）；Muse 逐张建队列任务。"""
    p, ep_no, ep, scope = _assets_ctx(pid, episode)
    suite = _nodes_assets.effective_suite(p, ep, body.suite)
    _rpd._require_studio_image_channel(
        body.scene or "manju", suite, body.provider, body.model,
        label="漫剧工作室")
    try:
        status = _massets.assets_status(p, ep_no)
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, str(e))
    todo = [a for a in status["missing"]
            if not body.files or a["file"] in body.files]
    if not status["segment_count"] and not body.files:
        raise HTTPException(
            400, f"还缺{ep}③段提示词：先去③生成段提示词，再生成设定图")
    if not todo:
        raise HTTPException(
            400, "没有缺图需要生成（本集设定图已齐或所选文件已就绪；"
                 "其他选中集缺图切到该集生成）")
    billable = [a for a in todo if not a.get("prompt_incomplete")]
    skipped = [a["file"] for a in todo if a.get("prompt_incomplete")]
    if suite != "muse" and billable:
        _require_paid(request)
        if not body.confirm:
            raise HTTPException(
                400, "花钱闸门：必须显式 confirm=true 才会发起计费调用")
        from . import media as _media
        try:
            provider, model = _media.validate_image_channel(
                body.provider, body.model)
        except ValueError as e:
            raise HTTPException(400, str(e))
    else:
        provider, model = body.provider, body.model
    active = _rpd._active_asset_job(pid, _massets.JOB_EP)
    if active:
        raise HTTPException(
            409, f"已有设定图在生成中（job {active['id']}，"
                 f"{active.get('model_label') or ''}），不要重复提交以免"
                 "重复扣费，等④进度面板更新")
    job = _rpd._start_asset_batch(
        pid, _massets.JOB_EP, todo, suite=suite, provider=provider,
        model=model, confirm=body.confirm, status=status,
        prompt_overrides=body.prompt_overrides,
        prompt_variable_overrides=body.prompt_variable_overrides,
        generate_fn=lambda proj, file, cp_auto: _pd_assets.generate_assets(
            proj, ep, suite=suite, confirm=body.confirm, files=[file],
            provider=provider, model=model,
            prompt_overrides=body.prompt_overrides,
            prompt_variable_overrides=body.prompt_variable_overrides,
            character_prompts_auto=cp_auto,
            scope=_massets.build_scope(proj, ep_no)))
    return {**job, "suite": suite, "total": len(todo),
            "billable": len(billable), "skipped_incomplete": skipped,
            "episode": ep_no}


@router.post("/api/projects/{pid}/manju/assets/generate/cancel")
def manju_assets_generate_cancel(pid: str, body: _rpd.ProductAssetsCancelIn):
    """取消批量设定图生成：未开始的不再生成未计费；正在生成的那张
    已提交无法撤回，结果保留。"""
    _manju_project(pid)
    return _rpd._cancel_asset_batch(pid, _massets.JOB_EP, body.job_id)


@router.post("/api/projects/{pid}/manju/assets/custom")
def manju_asset_custom(pid: str, body: _rpd.ProductCustomAssetIn,
                       request: _Request, episode: int | None = None):
    """单张设定图生成：预览同步返回；其余确认后后台生成落 job，
    卡片显示排队/生成中/失败，刷新可恢复。无产品图/产品使用图。"""
    p, ep_no, ep, scope = _assets_ctx(pid, episode)
    if body.kind in _massets.EXCLUDE_KINDS:
        raise HTTPException(
            400, f"漫剧④无产品图/产品使用图：{body.kind} 类资产已被"
                 "排除，请回③改成人物/场景/道具或删掉该挂载")
    suite = _nodes_assets.effective_suite(p, ep, body.suite)
    _rpd._require_studio_image_channel(
        body.scene or "manju", suite, body.provider, body.model,
        label="漫剧工作室")
    if not body.preview and suite != "muse":
        _require_paid(request)
        if not body.confirm:
            raise HTTPException(
                400, "花钱闸门：必须显式 confirm=true 才会发起计费调用")

    def _custom(proj, preview):
        return _pd_assets.custom_asset(
            proj, ep, kind=body.kind, name=body.name,
            file_id=body.file_id, prompt=body.prompt,
            prompt_variable=body.prompt_variable,
            instruction=body.instruction, suite=body.suite,
            confirm=body.confirm, provider=body.provider, model=body.model,
            aspect=body.aspect, reference_path=body.reference_path,
            preview=preview, allow_incomplete=body.allow_incomplete,
            scope=_massets.build_scope(proj, ep_no))

    if body.preview:
        try:
            out = _custom(p, True)
            if isinstance(out, dict):
                out.setdefault(
                    "paid_allowed",
                    _paid_allowed_assets(_auth_user_assets(request)))
            return out
        except HTTPException:
            raise
        except Exception as e:
            raise HTTPException(400, str(e))
    fname = _pd_assets._safe_asset_file(body.file_id, body.name)
    try:
        status = _massets.assets_status(p, ep_no)
    except Exception:  # noqa: BLE001 通道元信息读不出不阻断生成
        status = {}
    out = _rpd._start_asset_custom_job(
        pid, _massets.JOB_EP, fname=fname, name=body.name, kind=body.kind,
        suite=suite, status=status, provider=body.provider,
        model=body.model, custom_fn=lambda proj: _custom(proj, False))
    return {**out, "paid_allowed": _paid_allowed_assets(
        _auth_user_assets(request))}


@router.post("/api/projects/{pid}/manju/assets/redownload")
def manju_asset_redownload(pid: str, body: _rpd.ProductAssetRedownloadIn,
                           episode: int | None = None):
    """重新下载已生成待下载的设定图：零生成调用、不重复扣费。"""
    p, _no, ep, scope = _assets_ctx(pid, episode)
    try:
        return _pd_assets.redownload_asset(
            p, ep, kind=body.kind, name=body.name, file_id=body.file_id,
            scope=scope)
    except Exception as e:
        raise HTTPException(400, str(e))


@router.post("/api/projects/{pid}/manju/assets/upload", status_code=201)
async def manju_asset_upload(pid: str, file: _UploadFile = _File(...),
                             kind: str = "prop", name: str = "",
                             file_id: str = "",
                             episode: int | None = None):
    """④上传/替换共享设定图（任意文件名按资产名落盘，旧图备份）。"""
    p, _no, ep, scope = _assets_ctx(pid, episode)
    data = await file.read()
    return _assets_400(lambda: _pd_assets.upload_custom_asset(
        p, ep, data, file.filename or "asset.png", kind=kind, name=name,
        file_id=file_id, scope=scope))


@router.post("/api/projects/{pid}/manju/assets/from-library",
             status_code=201)
def manju_asset_from_library(pid: str, body: _rpd.ProductAssetLibraryIn,
                             episode: int | None = None):
    """④从素材库选择共享设定图：复制落盘，源素材保留。免费。"""
    p, _no, ep, scope = _assets_ctx(pid, episode)
    return _assets_400(lambda: _pd_assets.pick_asset_from_library(
        p, ep, kind=body.kind, name=body.name, file_id=body.file_id,
        source_path=body.path, scope=scope))


# ------------------------------------------------------------ ⑤逐段生成
from . import manju_video as _mvideo  # noqa: E402


def _video_ctx(pid: str, episode: int | None):
    """⑤上下文：未勾选/未勾选集写操作明确 400，不 500。"""
    p = _manju_project(pid)
    try:
        ep_no = _massets.resolve_episode(p, episode)
    except ValueError as e:
        raise HTTPException(400, str(e))
    return p, ep_no, _massets.ep_id(ep_no), _mvideo.build_scope(p, ep_no)


@router.get("/api/projects/{pid}/manju/video/segments")
def manju_segments_get(pid: str, episode: int | None = None,
                       request: _Request = None):
    """⑤段卡状态：逐集独立、挂载共享设定图、尾帧衔接、过期标注。

    未勾选返回空状态引导回①；无③引导回③。job 状态/生成缺失预览
    口径与商品⑤同源（状态不明段排除明示）。账号隔离中间件按 pid
    校验 + _manju_project 流程校验。
    """
    p = _manju_project(pid)
    try:
        out = _mvideo.segments_status(p, episode)
    except ValueError as e:
        raise HTTPException(400, str(e))
    ep = _massets.ep_id(out["current_episode"]) \
        if out.get("current_episode") else "EP001"
    out = _rpd._segments_status_impl(
        pid, ep, scope=None, flow="manju10", status_override=out)
    out["paid_allowed"] = _paid_allowed_assets(
        _auth_user_assets(request)) if request is not None else True
    return out


@router.get("/api/projects/{pid}/manju/video/segments/download-zip")
def manju_segments_download_zip(pid: str, episode: int | None = None):
    """批量下载当前集已选定版段视频 zip（顺序命名+清单）。不计费。"""
    _p, _no, ep, scope = _video_ctx(pid, episode)
    return _rpd._segments_download_zip_impl(pid, ep, scope=scope,
                                            flow="manju10")


@router.post("/api/projects/{pid}/manju/video/segments/{index}/generate",
             status_code=202)
def manju_segment_generate(pid: str, index: int,
                           body: _rpd.SegmentGenerateIn,
                           request: _Request,
                           episode: int | None = None):
    """单段生成：Muse ¥0 建任务；Seedance 2.5 480P confirm 后后台
    生成（付费闸门/缺图/尾帧等待/状态不明拦截同商品⑤）。"""
    _p, _no, ep, scope = _video_ctx(pid, episode)
    return _rpd._segment_generate_impl(pid, index, body, request, ep,
                                       scope=scope, flow="manju10")


@router.post("/api/projects/{pid}/manju/video/segments/generate-all",
             status_code=202)
def manju_segments_generate_all(pid: str, body: _rpd.SegmentGenerateIn,
                                request: _Request,
                                episode: int | None = None):
    """生成缺失N段：预览与提交同 todo 口径只算缺失，缺图/重复/
    超限/尾帧等待/状态不明段排除并明示；并发10、提交12/分钟。"""
    _p, _no, ep, scope = _video_ctx(pid, episode)
    return _rpd._segments_generate_all_impl(pid, body, request, ep,
                                            scope=scope, flow="manju10")


@router.post("/api/projects/{pid}/manju/video/segments/generate-all/cancel")
def manju_segments_generate_all_cancel(pid: str,
                                       episode: int | None = None):
    """取消批次：排队未提交取消未计费，在途已扣费不强杀不回滚。"""
    _p, _no, ep, scope = _video_ctx(pid, episode)
    return _rpd._segments_generate_all_cancel_impl(
        pid, ep, scope=scope, flow="manju10")


@router.post("/api/projects/{pid}/manju/video/segments/{index}/resolve-unknown")
def manju_segment_resolve_unknown(pid: str, index: int,
                                  body: _rpd.SegmentResolveUnknownIn,
                                  episode: int | None = None):
    """状态不明段人工核对平台后解除拦截（不自动生成）。"""
    _p, _no, ep, scope = _video_ctx(pid, episode)
    return _rpd._segment_resolve_unknown_impl(
        pid, index, body, ep, scope=scope, flow="manju10")


@router.post("/api/projects/{pid}/manju/video/segments/{index}/recover-provider",
             status_code=202)
def manju_segment_recover_provider(pid: str, index: int,
                                   episode: int | None = None):
    """按平台任务号恢复下载：只查已有任务，不提交不重复扣费。"""
    _p, _no, ep, scope = _video_ctx(pid, episode)
    return _rpd._segment_recover_provider_impl(
        pid, index, ep, scope=scope, flow="manju10")


@router.put("/api/projects/{pid}/manju/video/segments/{index}/mount-optional")
def manju_segment_mount_optional(pid: str, index: int,
                                 body: _rpd.SegmentMountOptionalIn,
                                 episode: int | None = None):
    """段卡移除/恢复挂载：道具缺图降级文字确认口径，免费。"""
    _p, _no, ep, scope = _video_ctx(pid, episode)
    return _rpd._segment_mount_optional_impl(
        pid, index, body, ep, scope=scope, flow="manju10")


@router.post("/api/projects/{pid}/manju/video/segments/{index}/select")
def manju_segment_select(pid: str, index: int,
                         body: _rpd.SegmentSelectIn,
                         episode: int | None = None):
    """选定版（逐集独立，保留段也可手动选版）。免费。"""
    _p, _no, ep, scope = _video_ctx(pid, episode)
    return _rpd._segment_select_impl(pid, index, body, ep,
                                     scope=scope, flow="manju10")


@router.post("/api/projects/{pid}/manju/video/splice")
def manju_splice(pid: str, episode: int | None = None):
    """拼接当前集选定版成片（scale+pad 归一不裁剪，缺段不拼残片）。"""
    _p, _no, ep, scope = _video_ctx(pid, episode)
    return _rpd._splice_impl(pid, ep, scope=scope, flow="manju10")


# ------------------------------------------------------------ 剧内独立广告
# 独立区：广告/<AD>/ 段组，不进分集清单、不冒充步骤、不改主线；
# 文案/段提示词文本通道同②③（Ark/智谱/Muse ¥0、确认/闸门/熔断），
# 段生成复用⑤机制（pd_video scope unit_dir），费用单独统计。
from . import manju_ad as _mad  # noqa: E402


def _ad_ctx(pid: str, ad_id: str):
    p = _manju_project(pid)
    try:
        meta = _mad.load_meta(p, ad_id)
    except ValueError as e:
        raise HTTPException(404, str(e))
    return p, meta


def _ad_400(fn):
    try:
        return fn()
    except HTTPException:
        raise
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.get("/api/projects/{pid}/manju/ads")
def manju_ads_get(pid: str, request: _Request = None):
    """广告独立区状态：列表/详情/人物候选/模型标注/空状态引导。"""
    p = _manju_project(pid)
    out = _mad.ads_payload(p, request)
    out["paid_allowed"] = _paid_allowed_assets(
        _auth_user_assets(request)) if request is not None else True
    return out


class ManjuAdIn(BaseModel):
    name: str = ""
    product: str = ""
    selling_points: str = ""
    price_text: str = ""
    target_seconds: float | None = None
    characters: list = []


@router.post("/api/projects/{pid}/manju/ads", status_code=201)
def manju_ad_create(pid: str, body: ManjuAdIn):
    p = _manju_project(pid)
    meta = _ad_400(lambda: _mad.create_ad(
        p, name=body.name, product=body.product,
        selling_points=body.selling_points, price_text=body.price_text,
        target_seconds=body.target_seconds, characters=body.characters))
    return {"ad": _mad.ad_state(p, meta),
            "message": f"广告单元 {meta['id']}「{meta['name']}」已建"
                       "（独立段组，不进分集清单、不改主线）"}


@router.put("/api/projects/{pid}/manju/ads/{ad_id}")
def manju_ad_update(pid: str, ad_id: str, body: ManjuAdIn):
    p, _meta = _ad_ctx(pid, ad_id)
    meta = _ad_400(lambda: _mad.update_ad(p, ad_id, {
        "name": body.name, "product": body.product,
        "selling_points": body.selling_points,
        "price_text": body.price_text,
        "target_seconds": body.target_seconds,
        "characters": body.characters}))
    return {"ad": _mad.ad_state(p, meta), "message": "广告设置已保存"}


@router.get("/api/projects/{pid}/manju/ads/{ad_id}/delete-impact")
def manju_ad_delete_impact(pid: str, ad_id: str):
    p, _meta = _ad_ctx(pid, ad_id)
    return _ad_400(lambda: _mad.delete_impact(p, ad_id))


class ManjuAdDeleteIn(BaseModel):
    confirm: bool = False


@router.post("/api/projects/{pid}/manju/ads/{ad_id}/delete")
def manju_ad_delete(pid: str, ad_id: str, body: ManjuAdDeleteIn):
    p, _meta = _ad_ctx(pid, ad_id)
    return _ad_400(lambda: _mad.delete_ad(p, ad_id, confirm=body.confirm))


@router.post("/api/projects/{pid}/manju/ads/{ad_id}/image", status_code=201)
async def manju_ad_image(pid: str, ad_id: str,
                         file: _UploadFile = _File(...),
                         kind: str = "product",
                         confirm_overwrite: bool = False):
    """产品图/场景图上传原图（包装绝不 AI 重绘，覆盖先备份提醒）。"""
    p, _meta = _ad_ctx(pid, ad_id)
    data = await file.read()
    try:
        return _mad.upload_image(
            p, ad_id, data, file.filename or "image.png", kind=kind,
            confirm_overwrite=confirm_overwrite)
    except ValueError as e:
        raise HTTPException(409 if "confirm_overwrite" in str(e) else 400,
                            str(e))


class ManjuAdCopyIn(BaseModel):
    text: str = ""
    expected_mtime: int | None = None
    source: str = "手动编辑"


@router.post("/api/projects/{pid}/manju/ads/{ad_id}/copy/preview")
def manju_ad_copy_preview(pid: str, ad_id: str, body: ManjuAdCopyIn):
    _ad_ctx(pid, ad_id)
    return _mad.copy_preview(body.text or "")


@router.put("/api/projects/{pid}/manju/ads/{ad_id}/copy")
def manju_ad_copy_put(pid: str, ad_id: str, body: ManjuAdCopyIn):
    p, _meta = _ad_ctx(pid, ad_id)
    return _ad_400(lambda: _mad.save_copy(
        p, ad_id, body.text or "", source=body.source or "手动编辑",
        expected_mtime=body.expected_mtime))


class ManjuAdGenIn(BaseModel):
    inspiration: str = ""
    text_provider: str = ""
    confirm: bool = False
    confirm_fuse: bool = False


def _ad_provider(p, body: ManjuAdGenIn) -> str:
    provider = (body.text_provider or "").strip().lower()
    if provider in ("ark", "zhipu", "muse"):
        return provider
    try:
        if _nodes_assets.effective_suite(p, "EP001") == "muse":
            return "muse"
    except Exception:  # noqa: BLE001
        pass
    return (p.manju_drama() or {}).get("text_provider") or "ark"


def _ad_gen_gate(request, provider: str, body: ManjuAdGenIn,
                 estimate: dict, what: str) -> None:
    if provider == "muse":
        if not body.confirm:
            raise HTTPException(
                400, f"建 Muse {what}任务前请先确认（¥0，巡检回写草稿，"
                     "回广告区预览确认后才生效），未建任务")
        return
    _require_paid(request)
    if not body.confirm:
        raise HTTPException(
            400, f"花钱闸门：付费{what}必须显式 confirm=true 才会调用"
                 "文本模型；先看确认框模型/输入/费用区间")
    if estimate.get("fuse_warning") and not body.confirm_fuse:
        raise HTTPException(
            409, "费用熔断：本次估算超¥5或单次输入超20万token"
                 f"（预估输入 {estimate['prompt_tokens']} token、"
                 f"费用上限 ¥{estimate['cost_max_yuan']}），"
                 "确认后带 confirm_fuse=true 重发，未调用模型")


@router.post("/api/projects/{pid}/manju/ads/{ad_id}/copy/estimate")
def manju_ad_copy_estimate(pid: str, ad_id: str, body: ManjuAdGenIn,
                           request: _Request):
    p, meta = _ad_ctx(pid, ad_id)
    provider = _ad_provider(p, body)
    return {"provider": provider,
            "model": "Muse · ¥0（半自动队列）" if provider == "muse"
            else _settings.text_model_label(prefer=provider),
            "estimate": _mad.copy_estimate(p, meta, body.inspiration),
            "paid_allowed": _paid_allowed_assets(_auth_user_assets(request))}


@router.post("/api/projects/{pid}/manju/ads/{ad_id}/copy/generate")
def manju_ad_copy_generate(pid: str, ad_id: str, body: ManjuAdGenIn,
                           request: _Request):
    """灵感生成文案：付费直调回草稿 / Muse ¥0 建任务回写草稿。"""
    p, meta = _ad_ctx(pid, ad_id)
    provider = _ad_provider(p, body)
    estimate = _mad.copy_estimate(p, meta, body.inspiration)
    _ad_gen_gate(request, provider, body, estimate, "广告文案生成")
    if provider == "muse":
        return _ad_400(lambda: _mad.create_copy_task(
            p, ad_id, body.inspiration))
    try:
        return _mad.generate_copy_paid(
            p, ad_id, provider=provider, inspiration=body.inspiration)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001 通道错误明示不静默
        raise HTTPException(400, f"广告文案生成失败（未落盘）：{e}")


@router.post("/api/projects/{pid}/manju/ads/{ad_id}/segments/preview")
def manju_ad_segments_preview(pid: str, ad_id: str, body: ManjuAdCopyIn):
    p, _meta = _ad_ctx(pid, ad_id)
    return _ad_400(lambda: _mad.segments_preview(p, ad_id, body.text or ""))


@router.put("/api/projects/{pid}/manju/ads/{ad_id}/segments/doc")
def manju_ad_segments_doc_put(pid: str, ad_id: str, body: ManjuAdCopyIn):
    p, _meta = _ad_ctx(pid, ad_id)
    preview = _ad_400(lambda: _mad.save_segments(
        p, ad_id, body.text or "", expected_mtime=body.expected_mtime))
    return {"preview": preview,
            "message": f"广告段提示词已保存：{preview['segment_count']} 段、"
                       f"{preview['total_seconds']:g} 秒；已生成广告段保留"}


@router.post("/api/projects/{pid}/manju/ads/{ad_id}/segments/estimate")
def manju_ad_segments_estimate(pid: str, ad_id: str, body: ManjuAdGenIn,
                               request: _Request):
    p, meta = _ad_ctx(pid, ad_id)
    provider = _ad_provider(p, body)
    return {"provider": provider,
            "model": "Muse · ¥0（半自动队列）" if provider == "muse"
            else _settings.text_model_label(prefer=provider),
            "estimate": _ad_400(lambda: _mad.segments_estimate(p, meta)),
            "paid_allowed": _paid_allowed_assets(_auth_user_assets(request))}


@router.post("/api/projects/{pid}/manju/ads/{ad_id}/segments/generate")
def manju_ad_segments_generate(pid: str, ad_id: str, body: ManjuAdGenIn,
                               request: _Request):
    """生成广告段提示词（系统规划+③校验，草稿确认后保存）。"""
    p, meta = _ad_ctx(pid, ad_id)
    provider = _ad_provider(p, body)
    estimate = _ad_400(lambda: _mad.segments_estimate(p, meta))
    _ad_gen_gate(request, provider, body, estimate, "广告段提示词生成")
    if provider == "muse":
        return _ad_400(lambda: _mad.create_segments_task(p, ad_id))
    try:
        return _mad.generate_segments_paid(p, ad_id, provider=provider)
    except ValueError as e:
        raise HTTPException(400, str(e))
    except Exception as e:  # noqa: BLE001
        raise HTTPException(400, f"广告段提示词生成失败（未落盘）：{e}")


class ManjuAdDraftIn(BaseModel):
    kind: str = "copy"
    confirm: bool = False


@router.post("/api/projects/{pid}/manju/ads/{ad_id}/draft/apply")
def manju_ad_draft_apply(pid: str, ad_id: str, body: ManjuAdDraftIn):
    """Muse 草稿确认生效：校验通过才保存，不自确认。"""
    p, _meta = _ad_ctx(pid, ad_id)
    if not body.confirm:
        raise HTTPException(400, "草稿生效闸门：预览确认后带 confirm=true")
    draft = _mad.draft_state(p, ad_id, body.kind)
    if not draft["exists"]:
        raise HTTPException(400, "草稿还没有回写：等 Muse 巡检生成后刷新")
    if body.kind == "copy":
        return _ad_400(lambda: _mad.save_copy(
            p, ad_id, draft["text"], source="Muse · ¥0"))
    return _ad_400(lambda: {
        "preview": _mad.save_segments(p, ad_id, draft["text"]),
        "message": "Muse 段提示词草稿已确认保存"})


@router.get("/api/projects/{pid}/manju/ads/{ad_id}/muse-tasks")
def manju_ad_muse_tasks(pid: str, ad_id: str):
    p, _meta = _ad_ctx(pid, ad_id)
    return _nodes_assets.sync_muse_tasks(
        p, ad_id, unit_dir=str(_mad.ad_dir(p, ad_id)))


@router.post("/api/projects/{pid}/manju/ads/{ad_id}/muse-tasks/{task_id}/{action}")
def manju_ad_muse_task_action(pid: str, ad_id: str, task_id: str,
                              action: str):
    p, _meta = _ad_ctx(pid, ad_id)
    try:
        return _nodes_assets.muse_task_action(
            p, ad_id, task_id, action,
            unit_dir=str(_mad.ad_dir(p, ad_id)))
    except Exception as e:  # noqa: BLE001 NodeError 明示
        raise HTTPException(400, str(e))


def _ad_video_ctx(pid: str, ad_id: str):
    p, _meta = _ad_ctx(pid, ad_id)
    return p, _mad.build_scope(p, ad_id)


@router.get("/api/projects/{pid}/manju/ads/{ad_id}/video/segments")
def manju_ad_segments_get(pid: str, ad_id: str, request: _Request = None):
    """广告段卡：生成缺失预览=todo、job/状态不明排除同⑤，费用广告口径。"""
    p, scope = _ad_video_ctx(pid, ad_id)
    out = _mad.segments_status(p, ad_id)
    out = _rpd._segments_status_impl(
        pid, ad_id, scope=scope, flow="manju-ad", status_override=out)
    out["paid_allowed"] = _paid_allowed_assets(
        _auth_user_assets(request)) if request is not None else True
    out["cost_scope"] = "广告段（单独统计，不混正剧；估算，平台流水为准）"
    return out


@router.get("/api/projects/{pid}/manju/ads/{ad_id}/video/segments/download-zip")
def manju_ad_segments_download_zip(pid: str, ad_id: str):
    _p, scope = _ad_video_ctx(pid, ad_id)
    return _rpd._segments_download_zip_impl(
        pid, ad_id, scope=scope, flow="manju-ad")


@router.post("/api/projects/{pid}/manju/ads/{ad_id}/video/segments/{index}/generate",
             status_code=202)
def manju_ad_segment_generate(pid: str, ad_id: str, index: int,
                              body: _rpd.SegmentGenerateIn,
                              request: _Request):
    _p, scope = _ad_video_ctx(pid, ad_id)
    return _rpd._segment_generate_impl(
        pid, index, body, request, ad_id, scope=scope, flow="manju-ad")


@router.post("/api/projects/{pid}/manju/ads/{ad_id}/video/segments/generate-all",
             status_code=202)
def manju_ad_segments_generate_all(pid: str, ad_id: str,
                                   body: _rpd.SegmentGenerateIn,
                                   request: _Request):
    _p, scope = _ad_video_ctx(pid, ad_id)
    return _rpd._segments_generate_all_impl(
        pid, body, request, ad_id, scope=scope, flow="manju-ad")


@router.post("/api/projects/{pid}/manju/ads/{ad_id}/video/segments/generate-all/cancel")
def manju_ad_segments_generate_all_cancel(pid: str, ad_id: str):
    _p, scope = _ad_video_ctx(pid, ad_id)
    return _rpd._segments_generate_all_cancel_impl(
        pid, ad_id, scope=scope, flow="manju-ad")


@router.post("/api/projects/{pid}/manju/ads/{ad_id}/video/segments/{index}/resolve-unknown")
def manju_ad_segment_resolve_unknown(pid: str, ad_id: str, index: int,
                                     body: _rpd.SegmentResolveUnknownIn):
    _p, scope = _ad_video_ctx(pid, ad_id)
    return _rpd._segment_resolve_unknown_impl(
        pid, index, body, ad_id, scope=scope, flow="manju-ad")


@router.post("/api/projects/{pid}/manju/ads/{ad_id}/video/segments/{index}/recover-provider",
             status_code=202)
def manju_ad_segment_recover_provider(pid: str, ad_id: str, index: int):
    _p, scope = _ad_video_ctx(pid, ad_id)
    return _rpd._segment_recover_provider_impl(
        pid, index, ad_id, scope=scope, flow="manju-ad")


@router.put("/api/projects/{pid}/manju/ads/{ad_id}/video/segments/{index}/mount-optional")
def manju_ad_segment_mount_optional(pid: str, ad_id: str, index: int,
                                    body: _rpd.SegmentMountOptionalIn):
    _p, scope = _ad_video_ctx(pid, ad_id)
    return _rpd._segment_mount_optional_impl(
        pid, index, body, ad_id, scope=scope, flow="manju-ad")


@router.post("/api/projects/{pid}/manju/ads/{ad_id}/video/segments/{index}/select")
def manju_ad_segment_select(pid: str, ad_id: str, index: int,
                            body: _rpd.SegmentSelectIn):
    _p, scope = _ad_video_ctx(pid, ad_id)
    return _rpd._segment_select_impl(
        pid, index, body, ad_id, scope=scope, flow="manju-ad")


@router.post("/api/projects/{pid}/manju/ads/{ad_id}/video/splice")
def manju_ad_splice(pid: str, ad_id: str):
    """单独导出广告成片（不含正剧）。"""
    _p, scope = _ad_video_ctx(pid, ad_id)
    out = _rpd._splice_impl(pid, ad_id, scope=scope, flow="manju-ad")
    out["message"] = "广告成片已单独导出（不含正剧）"
    return out


class ManjuAdInsertIn(BaseModel):
    episode: int | None = None
    after_segment: int | None = None


@router.put("/api/projects/{pid}/manju/ads/{ad_id}/insert")
def manju_ad_insert_put(pid: str, ad_id: str, body: ManjuAdInsertIn):
    p, _meta = _ad_ctx(pid, ad_id)
    return _ad_400(lambda: _mad.set_insert(
        p, ad_id, body.episode, body.after_segment))


@router.post("/api/projects/{pid}/manju/ads/{ad_id}/splice-with-ad")
def manju_ad_splice_with_ad(pid: str, ad_id: str):
    """含广告成片单独文件（明示含广告版，不覆盖正剧成片）。"""
    p, _meta = _ad_ctx(pid, ad_id)
    return _ad_400(lambda: _mad.splice_with_ad(p, ad_id))
