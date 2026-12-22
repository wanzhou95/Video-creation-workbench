"""Muse 自动运行开关状态：app/data/muse_auto.json（不入库）。

巡检 agent 约每 1 分钟读一次 enabled：关闭时不处理队列；开启时认领
pending 任务生成回写，并把 last_check/last_result 写回本文件（或经
PUT /api/muse-auto 管理员接口更新）。默认关闭，用户在页面手动开启。
"""
from __future__ import annotations

import json
from pathlib import Path

from .config import settings

INTERVAL_MINUTES = 1
_DEFAULT = {"enabled": False, "last_check": None, "last_result": ""}


def state_path() -> Path:
    return settings.app_data_dir / "muse_auto.json"


def load_state() -> dict:
    state = dict(_DEFAULT)
    try:
        data = json.loads(state_path().read_text(encoding="utf-8"))
        if isinstance(data, dict):
            state.update({k: data[k] for k in _DEFAULT if k in data})
    except Exception:  # noqa: BLE001 文件不存在/损坏都回默认关闭，绝不误开
        pass
    state["enabled"] = bool(state.get("enabled"))
    state["interval_minutes"] = INTERVAL_MINUTES
    return state


def save_state(state: dict) -> dict:
    out = {k: state.get(k, _DEFAULT[k]) for k in _DEFAULT}
    out["enabled"] = bool(out["enabled"])
    f = state_path()
    f.parent.mkdir(parents=True, exist_ok=True)
    f.write_text(json.dumps(out, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")
    return load_state()


def update_state(*, enabled=None, last_check=None, last_result=None) -> dict:
    state = load_state()
    if enabled is not None:
        state["enabled"] = bool(enabled)
    if last_check is not None:
        state["last_check"] = last_check
    if last_result is not None:
        state["last_result"] = str(last_result)
    return save_state(state)


_STAGE_LABELS = {"product-analyze": "商品剧情分析", "novel-analyze": "原著分析",
                 "develop": "分集大纲", "write": "剧本", "assets": "视觉设定",
                 "storyboard": "分镜", "image-prompts": "图片提示词",
                 "video-prompts": "视频提示词"}
_KIND_LABELS = {"text": "文本", "image": "图片", "video": "视频", "voice": "配音"}


def _task_label(t: dict) -> str:
    stage = (t.get("params") or {}).get("stage", "")
    if t.get("kind") == "text" and stage:
        return "文本阶段·" + _STAGE_LABELS.get(stage, stage)
    node = t.get("node") or {}
    return (_KIND_LABELS.get(t.get("kind", ""), t.get("kind", "任务"))
            + ("·" + str(node.get("label") or node.get("id")) if node.get("label") or node.get("id") else ""))


def scan_queue(visible_pids: set[str] | None) -> dict:
    """扫可见项目全部集的 .muse-tasks 清单：待处理数 + 最近已回写/完成列表。

    只读扫描不做状态同步（同步回写状态仍走各项目队列接口），避免开关页
    打开就改用户任务文件。visible_pids=None 表示管理员看全部。
    """
    pending = awaiting = 0
    recent = []
    root = settings.projects_root
    if not root.exists():
        return {"pending_count": 0, "awaiting_confirm_count": 0, "recent_completed": []}
    for proj in sorted(root.iterdir()):
        if not proj.is_dir() or (visible_pids is not None and proj.name not in visible_pids):
            continue
        for f in list(proj.glob("剧集/*/.muse-tasks/*.json")) + \
                list(proj.glob("广告/*/.muse-tasks/*.json")):
            try:
                t = json.loads(f.read_text(encoding="utf-8"))
            except (ValueError, OSError):
                continue
            st = t.get("status", "")
            # 场景自动填写回写即完成，不计待确认（存量 awaiting 同步时自动收尾）
            if st in ("written_back", "awaiting_confirm") and (
                    t.get("mode") in ("scene_autofill", "style_detect")
                    or (t.get("params") or {}).get("scene_autofill")
                    or (t.get("params") or {}).get("style_detect")):
                st = "done"
            if st in ("pending", "claimed", "generating"):
                pending += 1
            elif st in ("written_back", "awaiting_confirm"):
                awaiting += 1
            if st in ("written_back", "awaiting_confirm", "done"):
                hist = t.get("history") or []
                at = (hist[-1].get("at") if hist else "") or t.get("created_at", "")
                recent.append({"task_id": t.get("task_id", ""), "project": proj.name,
                               "episode": t.get("episode", ""), "label": _task_label(t),
                               "status": st, "at": at,
                               "target": (t.get("target") or {}).get("path", "")})
    recent.sort(key=lambda r: r["at"], reverse=True)
    return {"pending_count": pending, "awaiting_confirm_count": awaiting,
            "recent_completed": recent[:10]}
