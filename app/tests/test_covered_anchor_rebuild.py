"""实景覆盖场景锚点无需出图 + 已选定旧版过期自动重生建单。tmp+mock，不计费。"""
import json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import media, nodes
from app.project import Project
from app.tests._adapter_src import adapter_source

IMG_DOC = """# 图片提示词
## IMG-CHAR-01-QIXU-SHEET · 戚许三视图设定图
- 对应设定：人物「戚许」；登记槽位 REF-CHAR-01
### 可复制提示词
> character sheet
## IMG-SCENE-01 · 海边坡道场景空镜
### 可复制提示词
> empty seaside slope
## IMG-SCENE-09 · 未登记天台场景空镜
- 对应设定：地点「未登记天台」；登记槽位 REF-SCENE-09
### 可复制提示词
> empty rooftop
"""
BOARD = """# 分镜
## SHOT-EP001-01 · 坡道
- 时长：5
- 起点：坡道高处
- 动作：镜头缓推
- 终点：海湾
- 输入参考图：REF-SCENE-01（顺序：1）· 输入/实景/slope.jpg《海边坡道》（用途：起始帧；控制：坡道与海湾；不得控制：人物）
### 首帧提示词
> seaside slope
## SHOT-EP001-02 · 天台
- 时长：5
- 起点：天台
- 动作：镜头横移
- 终点：远山
- 输入参考图：无（待补参考图：《未登记天台锚点图》（用途：场景锚点，控制：天台动线，不得控制：人物））
### 首帧提示词
> rooftop
"""


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "输入" / "实景").mkdir(parents=True)
    (root / "输入" / "实景" / "slope.jpg").write_bytes(b"jpg")
    (root / "输入" / "场景登记.md").write_text(
        "# 场景登记\n\n## REF-SCENE-01 · 海边坡道\n"
        "- 文件：输入/实景/slope.jpg\n- 地点：海边坡道\n"
        "- 描述：临海坡道，白色护栏\n- 锚点：坡道走向与海湾\n", encoding="utf-8")
    (root / "short-drama.json").write_text(json.dumps(
        {"title": "demo", "generation_suite": "muse",
         "format": {"aspect_ratio": "16:9"}}), encoding="utf-8")
    (root / "剧集" / "EP001" / "图片提示词.md").write_text(IMG_DOC, encoding="utf-8")
    (root / "剧集" / "EP001" / "分镜.md").write_text(BOARD, encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(media, "extract_tail_frame", lambda v: None)
    return Project(root)


def test_covered_scene_anchor_marked_and_skipped(proj):
    st = {a["label"]: a for a in nodes.anchor_status(proj, "EP001")["anchors"]}
    cov = st["IMG-SCENE-01"]
    assert cov["covered"] is True and cov["covered_ref"] == "REF-SCENE-01"
    assert cov["covered_path"] == "输入/实景/slope.jpg"
    assert st["IMG-SCENE-09"]["covered"] is False       # 未覆盖场景仍可出图
    assert st["IMG-CHAR-01-QIXU-SHEET"]["covered"] is False  # 人物锚点不受影响
    out = nodes.create_anchor_image_tasks(proj, "EP001")
    created = {c["label"] for c in out["created"]}
    assert created == {"IMG-CHAR-01-QIXU-SHEET", "IMG-SCENE-09"}
    assert out["skipped"][0]["label"] == "IMG-SCENE-01"
    assert out["skipped"][0]["reason"] == "已有实景图·无需出图"
    single = nodes.create_anchor_image_tasks(proj, "EP001", ["IMG-SCENE-01"])
    assert single["created"] == [] and "无需出图" in single["skipped"][0]["reason"]


def _done_episode(proj):
    nodes.video_tree(proj)
    for seg in ("1-1", "1-2"):
        nodes.import_video(proj, "EP001", seg, b"old-" + seg.encode(), "a.mp4")
        nodes.select_video_version(proj, "EP001", seg, 1)


def test_selected_fresh_skipped_with_reason(proj):
    _done_episode(proj)
    old = time.time() - 3600
    for name in ("分镜.md", "视频提示词.md"):
        f = proj.ep_dir("EP001") / name
        if not f.exists():
            f.write_text("# 视频提示词\n", encoding="utf-8")
        os.utime(f, (old, old))
    out = nodes.export_episode_muse(proj, "EP001")
    assert out["created"] == []
    assert len(out["skipped"]) == 2
    assert all("已选定且分镜/提示词未更新" in s["reason"] for s in out["skipped"])


def test_selected_stale_prompt_rebuilds_all_shots(proj):
    _done_episode(proj)
    f = proj.ep_dir("EP001") / "视频提示词.md"
    f.write_text("# 视频提示词\n\n## MOTION-EP001-01\n- 分镜：SHOT-EP001-01\n"
                 "### 可复制提示词\n> NEW ONE\n\n## MOTION-EP001-02\n"
                 "- 分镜：SHOT-EP001-02\n### 可复制提示词\n> NEW TWO\n",
                 encoding="utf-8")
    future = time.time() + 3600
    os.utime(f, (future, future))
    out = nodes.export_episode_muse(proj, "EP001")  # 非 regenerate 也应建重生任务
    assert len(out["created"]) == 2
    tasks = nodes.sync_muse_tasks(proj, "EP001")
    assert all(t["params"]["regenerate"] and t["params"]["stale_rebuild"]
               and t["params"]["previous_version"] == 1 for t in tasks)
    # 首镜带实景首帧
    t1 = next(t for t in tasks if t["node"]["id"] == "1-1")
    assert any(r["path"] == "输入/实景/slope.jpg" and r["role"] == "first_frame"
               for r in t1["references"])
    again = nodes.export_episode_muse(proj, "EP001")
    assert again["created"] == [] and len(again["skipped"]) == 2  # 进行中去重


def test_historical_segment_not_rebuilt(proj):
    _done_episode(proj)
    # 历史段 1-3：分镜已改成 2 镜，旧段镜头不在当前分镜
    segs = nodes._load_segments(proj, "EP001")
    segs.append({"seg": "1-3", "shots": ["SHOT-EP001-03"], "prompt": "old",
                 "duration": 5, "chain_prev": "", "selected_version": 1,
                 "stale": True, "keyframe": None, "versions": []})
    nodes._save_segments(proj, "EP001", segs)
    d = proj.ep_dir("EP001") / "视频" / "1-3"
    d.mkdir(parents=True, exist_ok=True)
    (d / "v1.mp4").write_bytes(b"old-1-3")
    f = proj.ep_dir("EP001") / "视频提示词.md"
    f.write_text("# 视频提示词\n", encoding="utf-8")
    future = time.time() + 3600
    os.utime(f, (future, future))
    out = nodes.export_episode_muse(proj, "EP001")
    assert len(out["created"]) == 2  # 只建当前 2 镜
    hist = [s for s in out["skipped"] if s["seg"] == "1-3"]
    assert hist and "历史段" in hist[0]["reason"]


def test_preview_counts_current_shots_only(proj, tmp_path, monkeypatch):
    _done_episode(proj)
    # 历史产物一堆 SHOT 文件也不该把已出片计数撑过总镜数
    legacy = proj.ep_dir("EP001") / "制作成果" / "视频"
    legacy.mkdir(parents=True, exist_ok=True)
    for i in range(1, 19):
        (legacy / f"SHOT-EP001-{i:02d}.mp4").write_bytes(b"x")
    f = proj.ep_dir("EP001") / "视频提示词.md"
    f.write_text("# 视频提示词\n", encoding="utf-8")
    future = time.time() + 3600
    os.utime(f, (future, future))
    from app import main
    from app.config import settings
    monkeypatch.setattr(settings, "projects_root", tmp_path)
    pv = main.produce_preview("demo", "EP001")
    assert pv["shot_count"] == 2 and pv["produced_count"] == 2
    assert pv["produced_count"] <= pv["shot_count"]
    assert pv["prompt_newer_count"] == 2 and pv["to_build_count"] == 2
    assert all(i["needs_build"] and i["prompt_newer"] for i in pv["shots"])


def test_frontend_covered_and_rebuild_copy():
    root = Path(__file__).resolve().parents[2]
    js = adapter_source()
    assert "已有实景图·无需出图" in js
    assert "按新提示词重新生成" in js and "needs_build" in js
    assert "produced_count" in js
    assert "未新建任务：跳过" in js
    assert "批量生产完成：${j.status === 'done' ? `${j.done}/${j.total} 镜`" in js
