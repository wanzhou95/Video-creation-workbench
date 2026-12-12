"""生产剪辑已出片重新生成：整集/单镜建新版本任务、去重、提示词刷新。tmp+mock，不计费。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import media, nodes
from app.project import Project


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps(
        {"title": "demo", "format": {"aspect_ratio": "9:16"}}), encoding="utf-8")
    (root / "剧集" / "EP001" / "分镜.md").write_text(
        "# 分镜\n\n## SHOT-EP001-01 · 外景\n- 时长：5\n- 起点：门外\n- 动作：走入\n- 终点：柜台\n\n"
        "## SHOT-EP001-02 · 柜台\n- 时长：5\n- 起点：柜台\n- 动作：抬头\n- 终点：对视\n",
        encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(media, "extract_tail_frame", lambda v: None)
    return Project(root)


def _done_episode(proj):
    nodes.video_tree(proj)
    for seg in ("1-1", "1-2"):
        nodes.import_video(proj, "EP001", seg, b"old-" + seg.encode(), "a.mp4")
        nodes.select_video_version(proj, "EP001", seg, 1)


def test_export_skips_selected_by_default_but_regenerate_creates(proj):
    _done_episode(proj)
    assert nodes.export_episode_muse(proj, "EP001")["created"] == []
    out = nodes.export_episode_muse(proj, "EP001", regenerate=True)
    assert len(out["created"]) == 2 and out["regenerate"] is True
    tasks = nodes.sync_muse_tasks(proj, "EP001")
    assert all(t["params"]["regenerate"] and t["params"]["previous_version"] == 1
               for t in tasks)
    # 旧片保留未动
    tree = nodes.video_tree(proj)
    assert all(s["selected_version"] == 1 for s in tree["episodes"][0]["segments"])


def test_regenerate_dedupes_in_progress(proj):
    _done_episode(proj)
    nodes.export_episode_muse(proj, "EP001", regenerate=True)
    out = nodes.export_episode_muse(proj, "EP001", regenerate=True)
    assert out["created"] == [] and len(out["skipped"]) == 2


def test_single_shot_regenerate_only_that_seg(proj):
    _done_episode(proj)
    out = nodes.export_episode_muse(proj, "EP001", regenerate=True,
                                    shots=["SHOT-EP001-02"])
    assert len(out["created"]) == 1
    task = nodes.sync_muse_tasks(proj, "EP001")[0]
    assert task["node"]["id"] == "1-2"


def test_regenerate_uses_fresh_video_prompt(proj):
    _done_episode(proj)
    (proj.ep_dir("EP001") / "视频提示词.md").write_text(
        "# 视频提示词\n\n## MOTION-EP001-01\n- 分镜：SHOT-EP001-01\n"
        "### 可复制提示词\n> NEW PROMPT ONE\n\n"
        "## MOTION-EP001-02\n- 分镜：SHOT-EP001-02\n"
        "### 可复制提示词\n> NEW PROMPT TWO\n", encoding="utf-8")
    nodes.export_episode_muse(proj, "EP001", regenerate=True)
    prompts = {t["node"]["id"]: t["prompt"]
               for t in nodes.sync_muse_tasks(proj, "EP001")}
    assert "NEW PROMPT ONE" in prompts["1-1"]
    assert "NEW PROMPT TWO" in prompts["1-2"]


def test_confirm_regenerate_registers_new_version_selected(proj):
    _done_episode(proj)
    out = nodes.export_episode_muse(proj, "EP001", regenerate=True,
                                    shots=["SHOT-EP001-01"])
    task = nodes.sync_muse_tasks(proj, "EP001")[0]
    target = proj.root / task["target"]["path"]
    target.parent.mkdir(parents=True, exist_ok=True)
    target.write_bytes(b"new-video")
    nodes.muse_task_action(proj, "EP001", out["created"][0], "confirm")
    seg = nodes.video_tree(proj)["episodes"][0]["segments"][0]
    assert seg["selected_version"] == 2 and seg["version_count"] == 2
    assert (proj.root / seg["versions"][0]["path"]).read_bytes() == b"old-1-1"


def test_frontend_always_has_produce_buttons():
    js = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(
        encoding="utf-8")
    assert "重新生成全部" in js and "重新生成本镜" in js
    assert "realBatchBtn" in js and "only_missing=${regen ? 'false' : 'true'}" in js
    assert "prompt_newer_count" in js and "新版本不覆盖旧片" in js
