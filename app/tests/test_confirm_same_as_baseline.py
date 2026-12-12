"""回归：重生内容与建任务基线完全相同（已对齐）不得误判未回写拦截确认。

实证案例：三沙 EP001 图片提示词任务 MT-20261213-8888c1，巡检已回写置
written_back，但内容与基线 sha256 完全相同，页面确认报「未检测到回写」。
回写证据靠任务状态（written_back/awaiting_confirm），不靠哈希必须变化；
pending/claimed 未回写、目标缺失/空仍拦截。
"""
import json

import pytest

from app import nodes
from app.project import Project

CONTENT = "# EP001 图片提示词\n\n## IMG-SCENE-01 · 石阶小巷\n\n纯空镜，巷口正对海湾。\n"


def _proj(tmp_path, name="minsu_x"):
    root = tmp_path / name
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "short-drama.json").write_text(
        '{"form":"实拍","studio":"minsu","episode":"EP001"}', encoding="utf-8")
    (root / "剧集" / "EP001" / "图片提示词.md").write_text(CONTENT, encoding="utf-8")
    return Project(root), root


def _set_status(root, task_id, status):
    f = root / "剧集" / "EP001" / ".muse-tasks" / f"{task_id}.json"
    t = json.loads(f.read_text(encoding="utf-8"))
    t["status"] = status
    f.write_text(json.dumps(t, ensure_ascii=False, indent=2) + "\n", encoding="utf-8")


def test_same_as_baseline_written_back_can_confirm(tmp_path):
    p, root = _proj(tmp_path)
    # 目标文档预存（上一版已按同一分镜生成），基线即当前内容
    t = nodes.create_stage_task(p, ep="EP001", stage="image-prompts")["task"]
    assert t["baseline"]["exists"]
    # pending 时同步不误报待确认（基线未变、无回写证据）
    tasks = {x["task_id"]: x for x in nodes.sync_muse_tasks(p, "EP001")}
    assert tasks[t["task_id"]]["status"] == "pending"
    # 巡检认领后重生，内容与基线完全相同，显式标记回写
    nodes.muse_task_action(p, "EP001", t["task_id"], "claim")
    (root / "剧集" / "EP001" / "图片提示词.md").write_text(CONTENT, encoding="utf-8")
    out = nodes.muse_task_action(p, "EP001", t["task_id"], "written_back")
    assert out["status"] in ("written_back", "awaiting_confirm")
    done = nodes.muse_task_action(p, "EP001", t["task_id"], "confirm")
    assert done["status"] == "done"


def test_same_as_baseline_patrol_marked_json_syncs_and_confirms(tmp_path):
    """巡检直接改任务 JSON 置 written_back（真实案例路径）：同步应转待确认并可确认。"""
    p, root = _proj(tmp_path)
    t = nodes.create_stage_task(p, ep="EP001", stage="image-prompts")["task"]
    _set_status(root, t["task_id"], "written_back")
    tasks = {x["task_id"]: x for x in nodes.sync_muse_tasks(p, "EP001")}
    assert tasks[t["task_id"]]["status"] == "awaiting_confirm"
    done = nodes.muse_task_action(p, "EP001", t["task_id"], "confirm")
    assert done["status"] == "done"


def test_pending_and_claimed_still_blocked(tmp_path):
    p, root = _proj(tmp_path)
    t = nodes.create_stage_task(p, ep="EP001", stage="image-prompts")["task"]
    with pytest.raises(nodes.NodeError, match="尚未回写"):
        nodes.muse_task_action(p, "EP001", t["task_id"], "confirm")
    nodes.muse_task_action(p, "EP001", t["task_id"], "claim")
    with pytest.raises(nodes.NodeError, match="尚未回写"):
        nodes.muse_task_action(p, "EP001", t["task_id"], "confirm")


def test_missing_or_empty_target_still_blocked(tmp_path):
    p, root = _proj(tmp_path)
    t = nodes.create_stage_task(p, ep="EP001", stage="image-prompts")["task"]
    _set_status(root, t["task_id"], "written_back")
    target = root / "剧集" / "EP001" / "图片提示词.md"
    target.unlink()
    with pytest.raises(nodes.NodeError, match="不存在或为空"):
        nodes.muse_task_action(p, "EP001", t["task_id"], "confirm")
    target.write_text("", encoding="utf-8")
    with pytest.raises(nodes.NodeError, match="不存在或为空"):
        nodes.muse_task_action(p, "EP001", t["task_id"], "confirm")
