"""漫剧新流程 router（第1a步：地基+①原著来源/分集规划）。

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
