"""Muse 设定图重生回写链路回归（2026-12-16 实测根因）。

用户 Muse 生成 5 张设定图：后 2 张（缺图新建）正常，先 3 张
（已有旧图重生）确认后不显示。根因：重生任务 target 是已存在的
正图，sync_muse_tasks 一建任务就误报 awaiting_confirm，巡检不
认领、Muse 根本没生成，用户确认的是旧图；正图随后缺失时④只认
正图判缺图，版本文件还在也看不见。
修复：建任务记目标基线，同步靠内容变化判回写；确认前正图缺失
从版本文件恢复、无图拒绝确认；assets_status 正图缺失自愈恢复。
"""
import json, sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import media, nodes, product_drama
from app.project import Project


def _proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    cfg = {"title": "demo", "generation_suite": "muse",
           "creator_authority": {"production_profile": {"choices": {"form": "商品短剧"}}},
           "product_drama": {"flow": "drama10", "target_model": "wan3",
                             "product": {"name": "湿巾"}}}
    (root / "short-drama.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    (root / "剧集" / "EP001" / "视频提示词.md").write_text(
        "## 段 1｜场 1｜客厅 · 开场\n\n"
        "**上传素材**：图 1 = `01_苏晚.jpg`（苏晚）\n\n"
        "```text\n分镜1（0-5s）：苏晚 图1\n```\n", encoding="utf-8")
    home = root / "剧集/EP001/设定图"
    home.mkdir(parents=True)
    return Project(root), home


def test_regen_task_not_awaiting_confirm_until_writeback(tmp_path, monkeypatch):
    p, home = _proj(tmp_path, monkeypatch)
    (home / "01_苏晚.jpg").write_bytes(b"old-image")
    out = product_drama.custom_asset(
        p, "EP001", kind="character", name="苏晚", file_id="01_苏晚.jpg",
        prompt="人物图：苏晚")
    tid = out["task_id"]
    # 旧图还在、巡检未生成：同步不能误报待确认，任务可认领
    tasks = {t["task_id"]: t for t in nodes.sync_muse_tasks(p, "EP001")}
    assert tasks[tid]["status"] == "pending"
    assert tasks[tid]["claimable"] is True
    # 巡检回写新图后才转待确认，确认后④显示新图
    (home / "01_苏晚.jpg").write_bytes(b"new-image")
    tasks = {t["task_id"]: t for t in nodes.sync_muse_tasks(p, "EP001")}
    assert tasks[tid]["status"] == "awaiting_confirm"
    done = nodes.muse_task_action(p, "EP001", tid, "confirm")
    assert done["status"] == "done"
    by_file = {a["file"]: a
               for a in product_drama.assets_status(p, "EP001")["assets"]}
    assert by_file["01_苏晚.jpg"]["exists"] is True
    assert (home / "01_苏晚.jpg").read_bytes() == b"new-image"


def test_assets_status_heals_missing_main_from_version(tmp_path, monkeypatch):
    p, home = _proj(tmp_path, monkeypatch)
    (home / "01_苏晚_v1.jpeg").write_bytes(b"v1")
    (home / "01_苏晚_v2.jpeg").write_bytes(b"v2-latest")
    by_file = {a["file"]: a
               for a in product_drama.assets_status(p, "EP001")["assets"]}
    assert by_file["01_苏晚.jpg"]["exists"] is True
    assert (home / "01_苏晚.jpg").read_bytes() == b"v2-latest"


def test_confirm_restores_main_from_version_file(tmp_path, monkeypatch):
    p, home = _proj(tmp_path, monkeypatch)
    out = product_drama.custom_asset(
        p, "EP001", kind="character", name="苏晚", file_id="01_苏晚.jpg",
        prompt="人物图：苏晚")
    tid = out["task_id"]
    # 回写只落版本文件、正图缺失：标记回写后确认应恢复正图
    (home / "01_苏晚_v1.jpeg").write_bytes(b"generated")
    task_file = p.root / "剧集/EP001/.muse-tasks" / f"{tid}.json"
    task = json.loads(task_file.read_text(encoding="utf-8"))
    task["status"] = "written_back"
    task_file.write_text(json.dumps(task, ensure_ascii=False),
                         encoding="utf-8")
    done = nodes.muse_task_action(p, "EP001", tid, "confirm")
    assert done["status"] == "done"
    assert (home / "01_苏晚.jpg").read_bytes() == b"generated"


def test_confirm_without_any_image_rejected(tmp_path, monkeypatch):
    p, home = _proj(tmp_path, monkeypatch)
    out = product_drama.custom_asset(
        p, "EP001", kind="character", name="苏晚", file_id="01_苏晚.jpg",
        prompt="人物图：苏晚")
    tid = out["task_id"]
    task_file = p.root / "剧集/EP001/.muse-tasks" / f"{tid}.json"
    task = json.loads(task_file.read_text(encoding="utf-8"))
    task["status"] = "written_back"
    task_file.write_text(json.dumps(task, ensure_ascii=False),
                         encoding="utf-8")
    with pytest.raises(nodes.NodeError, match="目标产物不存在"):
        nodes.muse_task_action(p, "EP001", tid, "confirm")
