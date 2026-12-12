"""场景登记图进 Muse 视频任务：新格式分镜解析 / 重新生成带首帧图 / 队列缩略图。tmp+mock，不计费。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import media, nodes
from app.project import Project

SLOPE = "输入/实景/9238ded642d459fd3226b7f720b166c0.jpg"
TERRACE = "输入/实景/fd9f5fc3ada4d4c808043925d76c97a1.jpg"


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "输入" / "实景").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps(
        {"title": "demo", "format": {"aspect_ratio": "9:16"}}), encoding="utf-8")
    for rel in (SLOPE, TERRACE):
        (root / rel).write_bytes(b"jpg")
    (root / "输入" / "场景登记.md").write_text(
        "# 场景登记\n\n"
        "## REF-SCENE-04 · 海边坡道\n"
        f"- 地点：海边坡道\n- 文件：{SLOPE}\n- 描述：坡道通向海边\n- 锚点：坡道朝向\n\n"
        "## REF-SCENE-06 · 民宿观海露台\n"
        f"- 地点：民宿观海露台\n- 文件：{TERRACE}\n- 描述：露台望海\n- 锚点：栏杆与海面\n",
        encoding="utf-8")
    (root / "剧集" / "EP001" / "分镜.md").write_text(
        "# 分镜\n\n"
        "## SHOT-EP001-01 · 坡道外景\n- 时长：5\n- 运镜：推镜\n- 起点：坡道下\n"
        "- 动作：走上坡道\n- 终点：坡道顶\n"
        f"- **输入参考图**：REF-SCENE-04（用途：起始帧，控制：坡道朝向与海面位置；不得控制：换建筑）｜照片：{SLOPE}\n\n"
        "## SHOT-EP001-02 · 露台\n- 时长：5\n- 运镜：固定\n- 起点：露台\n"
        "- 动作：望海\n- 终点：回头\n- 连续：SHOT-EP001-01\n"
        f"- **输入参考图**：REF-SCENE-06（用途：起始帧，控制：露台构图） {TERRACE}\n",
        encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(media, "extract_tail_frame", lambda v: None)
    return Project(root)


def test_parse_new_scene_ref_format(proj):
    plans = media.parse_shots(proj.ep_dir("EP001"))
    assert plans[0].refs == [{"ref": "REF-SCENE-04", "path": SLOPE,
                              "role": "scene", "usage": "first_frame"}]
    assert plans[0].ref_path == SLOPE and plans[0].ref_pending is False
    assert "坡道朝向" in plans[0].control_text
    # 无「照片：」字段、路径在行内也能解析
    assert plans[1].refs[0]["ref"] == "REF-SCENE-06"
    assert plans[1].ref_path == TERRACE


def test_parse_old_and_multi_ref_not_lost(proj):
    board = proj.ep_dir("EP001") / "分镜.md"
    board.write_text(
        "# 分镜\n\n## SHOT-EP001-01 · 客栈\n- 时长：5\n- 起点：门外\n- 动作：走入\n- 终点：柜台\n"
        "- 输入参考图：REF-CHAR-01（顺序：1）· 设定集/人物/江临/身份/REF-CHAR-01_v1.png；"
        f"REF-SCENE-04（用途：起始帧，控制：坡道）｜照片：{SLOPE}\n", encoding="utf-8")
    plan = media.parse_shots(proj.ep_dir("EP001"))[0]
    assert [(r["ref"], r["role"]) for r in plan.refs] == [
        ("REF-CHAR-01", "character"), ("REF-SCENE-04", "scene")]
    assert plan.refs[0]["path"] == "设定集/人物/江临/身份/REF-CHAR-01_v1.png"
    assert plan.ref_path == SLOPE  # 实景首帧优先


def test_regenerate_export_carries_scene_first_frame(proj):
    nodes.video_tree(proj)
    for seg in ("1-1", "1-2"):
        nodes.import_video(proj, "EP001", seg, b"old-" + seg.encode(), "a.mp4")
        nodes.select_video_version(proj, "EP001", seg, 1)
    out = nodes.export_episode_muse(proj, "EP001", regenerate=True)
    assert len(out["created"]) == 2
    tasks = {t["node"]["id"]: t for t in nodes.sync_muse_tasks(proj, "EP001")}
    t1 = tasks["1-1"]
    assert t1["mode"] == "first_frame"
    assert t1["references"][0] == {"path": SLOPE, "role": "first_frame",
                                   "ref": "REF-SCENE-04", "name": "海边坡道",
                                   "source": "scene_registry"}
    assert "【首帧来源：场景登记】" in t1["prompt"] and "禁止纯文生视频" in t1["prompt"]
    assert "以该图为视频首帧做图生视频" in t1["prompt"]
    assert t1["generation_instruction"] and t1["generation_instruction"] in t1["prompt"]
    # 连贯镜头：上一段已选定但尾帧未生成 → blocked 等待，场景图只作参考不冒充首帧
    t2 = tasks["1-2"]
    assert t2["mode"] == "first_frame" and t2["chain_prev"] == "1-1"
    assert t2["first_frame_source"] == "tail_frame_pending"
    assert t2["blocked_by"] and t2["claimable"] is False
    assert not any(r["role"] == "first_frame" for r in t2["references"])
    assert t2["references"][0]["path"] == TERRACE
    assert t2["references"][0]["role"] == "scene_reference"
    assert "首帧来源：尾帧接力" in t2["prompt"] and "禁止" in t2["prompt"]


def test_single_shot_regenerate_and_node_generate_benefit(proj):
    nodes.video_tree(proj)
    nodes.import_video(proj, "EP001", "1-1", b"old", "a.mp4")
    nodes.select_video_version(proj, "EP001", "1-1", 1)
    out = nodes.export_episode_muse(proj, "EP001", regenerate=True,
                                    shots=["SHOT-EP001-01"])
    assert len(out["created"]) == 1
    task = nodes.sync_muse_tasks(proj, "EP001")[0]
    assert task["references"][0]["role"] == "first_frame"
    # 节点单镜生成：只给 scene_reference 也提升首帧 + 硬指令（通用层）
    r = nodes.generate(proj, ep="EP001", suite="muse", kind="video",
                       mode="text_to_video", prompt="露台望海", node_type="shot",
                       node_id="SHOT-EP001-02",
                       references=[{"path": TERRACE, "role": "scene_reference",
                                    "ref": "REF-SCENE-06", "name": "民宿观海露台"}])
    t = r["task"]
    assert t["mode"] == "first_frame"
    assert t["references"][0]["role"] == "first_frame"
    assert "【首帧来源：场景登记】" in t["prompt"] and "禁止纯文生视频" in t["prompt"]


def test_queue_card_shows_reference_thumbnail():
    js = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(
        encoding="utf-8")
    assert "所用参考图：" in js and "⚠ 无参考图（纯文生）" in js
    assert "首帧来源：" in js and "尾帧接力（上一段选定版尾帧）" in js
    assert "场景登记图" in js and "未涉及登记场景且非连贯" in js
    assert "refFirst" in js and "object-fit:contain" in js
    assert "/nodes/asset/file?path=' +\n        encodeURIComponent(refFirst.path)" in js
    assert "点击打开参考图原图" in js
