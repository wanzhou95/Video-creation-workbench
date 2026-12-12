"""参考图逻辑：涉及登记场景才带场景图；连贯镜头尾帧接力优先、未选定 blocked。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import media, nodes
from app.project import Project

SLOPE = "输入/实景/slope.jpg"
CHAR = "设定集/人物/阿青/身份/REF-CHAR-01_v1.png"

@pytest.fixture()
def proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "输入" / "实景").mkdir(parents=True)
    (root / "设定集" / "人物" / "阿青" / "身份").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps(
        {"title": "demo", "format": {"aspect_ratio": "9:16"}}), encoding="utf-8")
    (root / SLOPE).write_bytes(b"jpg")
    (root / CHAR).write_bytes(b"png")
    (root / "输入" / "场景登记.md").write_text(
        "# 场景登记\n\n## REF-SCENE-04 · 海边坡道\n"
        f"- 地点：海边坡道\n- 文件：{SLOPE}\n- 描述：坡道通向海边\n- 锚点：坡道朝向\n",
        encoding="utf-8")
    (root / "剧集" / "EP001" / "分镜.md").write_text(
        "# 分镜\n\n"
        "## SHOT-EP001-01 · 坡道外景\n- 时长：5\n- 起点：坡道下\n- 动作：走上坡道\n- 终点：坡道顶\n"
        "- continuous_with_prev: false\n"
        f"- 输入参考图：REF-SCENE-04（用途：起始帧，控制：坡道朝向）｜照片：{SLOPE}\n\n"
        "## SHOT-EP001-02 · 坡道连续推进\n- 时长：5\n- 起点：坡道顶\n- 动作：继续前行\n- 终点：海边\n"
        "- continuous_with_prev: true\n"
        f"- 输入参考图：REF-SCENE-04（用途：起始帧，控制：坡道朝向）｜照片：{SLOPE}\n\n"
        "## SHOT-EP001-03 · 室内特写\n- 时长：5\n- 起点：室内\n- 动作：抬头\n- 终点：微笑\n"
        "- continuous_with_prev: false\n"
        f"- 输入参考图：REF-CHAR-01（顺序：1）· {CHAR}\n",
        encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(media, "extract_tail_frame", lambda v: None)
    return Project(root)

def test_parse_continuity(proj):
    plans = media.parse_shots(proj.ep_dir("EP001"))
    assert [p.continuous_with_prev for p in plans] == [False, True, False]
    assert plans[1].chain_prev == "SHOT-EP001-01"

def test_three_shot_types(proj):
    nodes.video_tree(proj)
    out = nodes.export_episode_muse(proj, "EP001")
    assert len(out["created"]) == 3
    tasks = {t["node"]["id"]: t for t in nodes.sync_muse_tasks(proj, "EP001")}
    # 1) 涉及登记场景、非连贯 → 场景图首帧
    t1 = tasks["1-1"]
    assert t1["first_frame_source"] == "scene_registry"
    assert t1["references"][0]["path"] == SLOPE
    assert t1["references"][0]["role"] == "first_frame"
    assert "首帧来源：场景登记" in t1["prompt"]
    # 2) 连贯、上一段未选定 → blocked 等待尾帧，场景图只作参考
    t2 = tasks["1-2"]
    assert t2["continuous_with_prev"] is True and t2["chain_prev"] == "1-1"
    assert t2["first_frame_source"] == "tail_frame_pending"
    assert t2["blocked_by"] and t2["claimable"] is False
    assert not any(r["role"] == "first_frame" for r in t2["references"])
    assert t2["references"][0]["role"] == "scene_reference"
    assert "不用场景图冒充首帧" in t2["prompt"] or "禁止冒充首帧" in t2["prompt"]
    # 3) 未涉及登记场景 → 不强行带场景图，只带人物参考
    t3 = tasks["1-3"]
    assert t3["first_frame_source"] == "none"
    assert [r["path"] for r in t3["references"]] == [CHAR]
    assert not any("REF-SCENE" in str(r.get("ref", "")) for r in t3["references"])
    assert "首帧来源：无" in t3["prompt"]

def test_continuous_uses_selected_tail_and_sync_resolves(proj):
    nodes.video_tree(proj)
    nodes.export_episode_muse(proj, "EP001")
    # 上一段导入并选定，尾帧落盘后同步应自动注入尾帧解阻塞
    nodes.import_video(proj, "EP001", "1-1", b"old", "a.mp4")
    nodes.select_video_version(proj, "EP001", "1-1", 1)
    tail = proj.ep_dir("EP001") / "视频" / "1-1" / "v1_尾帧.png"
    tail.write_bytes(b"png")
    tasks = {t["node"]["id"]: t for t in nodes.sync_muse_tasks(proj, "EP001")}
    t2 = tasks["1-2"]
    assert t2["first_frame_source"] == "tail_frame"
    assert t2["blocked_by"] == "" and t2["claimable"] is True
    assert t2["references"][0]["role"] == "first_frame"
    assert t2["references"][0]["source"] == "tail_frame"
    assert t2["references"][0]["path"].endswith("v1_尾帧.png")
    scene = [r for r in t2["references"] if r.get("ref") == "REF-SCENE-04"]
    assert scene and scene[0]["role"] == "scene_reference"
    assert "首帧来源：尾帧接力" in t2["prompt"]

def test_stage_prompt_carries_binding_and_continuity_rules(proj):
    out = nodes.create_stage_task(proj, ep="EP001", stage="storyboard")
    prompt = out["task"]["prompt"]
    assert "不是所有分镜都要用场景登记图" in prompt
    assert "continuous_with_prev: true" in prompt
    assert "continuous_with_prev: false" in prompt
    assert "优先于场景登记图" in prompt
