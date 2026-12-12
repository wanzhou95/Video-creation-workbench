"""2.0 第三期：视频工作树/段版本/导入/台词轨/整集导出/剪辑取版。tmp+mock，不计费。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import checker, edit, media, nodes
from app.project import Project


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps(
        {"title": "demo", "format": {"aspect_ratio": "9:16"}}), encoding="utf-8")
    (root / "剧集" / "EP001" / "分镜.md").write_text(
        "# 分镜\n\n## SHOT-EP001-01 · 外景\n- 时长：5\n- 起点：门外\n- 动作：走入\n- 终点：柜台\n- 台词：有人吗\n\n"
        "## SHOT-EP001-02 · 柜台\n- 时长：5\n- 起点：柜台\n- 动作：抬头\n- 终点：对视\n- 台词：客官\n- 连续：SHOT-EP001-01\n",
        encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(media, "extract_tail_frame", lambda v: None)
    return Project(root)


def test_tree_auto_segments_and_import_select(proj):
    tree = nodes.video_tree(proj)
    segs = tree["episodes"][0]["segments"]
    assert [s["seg"] for s in segs] == ["1-1", "1-2"]
    assert segs[1]["chain_prev"] == "1-1" and segs[0]["status"] == "未生成"
    v1 = nodes.import_video(proj, "EP001", "1-1", b"fake-mp4", "a.mp4")
    v2 = nodes.import_video(proj, "EP001", "1-1", b"fake-mp4-2", "b.mp4")
    assert (v1["version"], v2["version"]) == (1, 2)
    nodes.select_video_version(proj, "EP001", "1-1", 2)
    tree = nodes.video_tree(proj)
    s1, s2 = tree["episodes"][0]["segments"]
    assert s1["status"] == "已选定" and s1["version_count"] == 2
    assert s2["stale"] is True and s2["status"] == "首帧过期"
    assert tree["episodes"][0]["playable"] == ["剧集/EP001/视频/1-1/v2.mp4"]
    assert nodes.selected_clip_path(proj, "EP001", "SHOT-EP001-01").name == "v2.mp4"


def test_create_segment_insert_renumber(proj):
    nodes.video_tree(proj)
    nodes.import_video(proj, "EP001", "1-2", b"x", "a.mp4")
    nodes.create_segment(proj, "EP001", "1-2", prompt="插入段", insert=True)
    tree = nodes.video_tree(proj)
    segs = tree["episodes"][0]["segments"]
    assert [s["seg"] for s in segs] == ["1-1", "1-2", "1-3"]
    assert segs[2]["version_count"] == 1  # 原 1-2 版本随目录改名到 1-3
    with pytest.raises(nodes.NodeError):
        nodes.create_segment(proj, "EP001", "1-2")


def test_episode_suite_and_export_muse_batches(proj):
    nodes.set_episode_suite(proj, "EP001", "muse")
    assert nodes.effective_suite(proj, "EP001") == "muse"
    out = nodes.export_episode_muse(proj, "EP001")
    assert len(out["created"]) == 2 and len(out["batches"]) == 1
    tasks = sorted(nodes.sync_muse_tasks(proj, "EP001"), key=lambda t: t["node"]["id"])
    assert tasks[0]["claimable"] is True
    assert tasks[1]["blocked_by"] == tasks[0]["task_id"] and tasks[1]["claimable"] is False


def test_dialogue_track_overflow_and_dubbing(proj):
    nodes.video_tree(proj)
    track = nodes.save_dialogue(proj, "EP001", "1-1", [
        {"speaker": "江临", "text": "有人吗", "start": 0.5, "end": 2.0, "emotion": "平静"},
        {"speaker": "掌柜", "text": "客官里面请", "start": 2.0, "end": 6.5, "emotion": "热情"}])
    assert track["overflow"] is True and track["total_seconds"] == 6.0
    errs = checker._dialogue_track_errors(proj.ep_dir("EP001"))
    assert any("超段时长" in e for e in errs)
    out = nodes.export_dubbing(proj, "EP001", "1-1")
    assert len(out["tasks"]) == 2 and all(t["task_id"] for t in out["tasks"])


def test_keyframe_flow_gates_video(proj):
    nodes.video_tree(proj)
    with pytest.raises(nodes.NodeError):
        nodes.keyframe_action(proj, "EP001", "1-1", "video")
    r = nodes.keyframe_action(proj, "EP001", "1-1", "generate", suite="muse", prompt="客栈外景关键帧")
    assert r["keyframe"]["status"] == "awaiting_confirm"
    nodes.keyframe_action(proj, "EP001", "1-1", "confirm")
    out = nodes.keyframe_action(proj, "EP001", "1-1", "video", suite="muse")
    assert out["task"]["mode"] == "first_frame"


def test_edit_preview_uses_selected_version(proj, monkeypatch):
    nodes.video_tree(proj)
    nodes.import_video(proj, "EP001", "1-1", b"x", "a.mp4")
    nodes.select_video_version(proj, "EP001", "1-1", 1)
    monkeypatch.setattr(edit, "_probe", lambda p: {"duration": 5.0, "codec": "h264", "width": 720, "height": 1280})
    pv = edit.edit_preview(proj, "EP001")
    assert pv["clips"][0]["path"].endswith("视频/1-1/v1.mp4")
    assert pv["clips"][0]["exists"] is True and pv["missing"] == ["SHOT-EP001-02"]


def _legacy(proj, name, data=b"legacy-mp4"):
    d = proj.ep_dir("EP001") / "制作成果" / "视频"
    d.mkdir(parents=True, exist_ok=True)
    (d / name).write_bytes(data)
    return d / name


def test_legacy_videos_auto_registered(proj):
    _legacy(proj, "SHOT-EP001-01.mp4")
    _legacy(proj, "SHOT-EP001-02.mp4", b"legacy-2")
    _legacy(proj, "EP001.mp4", b"full-episode")
    tree = nodes.video_tree(proj)
    s1, s2 = tree["episodes"][0]["segments"]
    assert s1["status"] == "已选定" and s1["selected_version"] == 1
    assert s1["versions"][0]["source"] == "legacy"
    assert s1["versions"][0]["source_path"].endswith("制作成果/视频/SHOT-EP001-01.mp4")
    assert (proj.root / s1["versions"][0]["path"]).read_bytes() == b"legacy-mp4"
    assert s2["status"] == "已选定"
    assert len(tree["episodes"][0]["playable"]) == 2
    assert (proj.ep_dir("EP001") / "制作成果" / "视频" / "SHOT-EP001-01.mp4").exists()


def test_legacy_registration_idempotent(proj):
    _legacy(proj, "SHOT-EP001-01.mp4")
    nodes.video_tree(proj)
    tree = nodes.video_tree(proj)
    s1 = tree["episodes"][0]["segments"][0]
    assert s1["version_count"] == 1 and s1["selected_version"] == 1


def test_legacy_does_not_override_selected(proj):
    nodes.video_tree(proj)
    nodes.import_video(proj, "EP001", "1-1", b"newer", "a.mp4")
    nodes.select_video_version(proj, "EP001", "1-1", 1)
    _legacy(proj, "SHOT-EP001-01.mp4")
    tree = nodes.video_tree(proj)
    s1 = tree["episodes"][0]["segments"][0]
    assert s1["version_count"] == 2 and s1["selected_version"] == 1
    assert s1["versions"][1]["source"] == "legacy"
