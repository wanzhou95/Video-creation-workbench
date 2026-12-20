"""生产页镜头状态以段版本登记为准：选定新版已出片/旧版待重生/待确认/生成中。tmp+mock，不计费。"""
import json, os, sys, time
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import media, nodes
from app.project import Project
from app.tests._adapter_src import adapter_source

BOARD = """# 分镜
## SHOT-EP001-01 · 坡道
- 时长：5
- 起点：坡道高处
- 动作：镜头缓推
- 终点：海湾
- 输入参考图：REF-SCENE-01（顺序：1）· 输入/实景/slope.jpg《海边坡道》（用途：起始帧；控制：坡道与海湾；不得控制：人物）
### 首帧提示词
> seaside slope
## SHOT-EP001-02 · 露台
- 时长：5
- 起点：露台
- 动作：镜头横移
- 终点：远山
- 输入参考图：REF-SCENE-01（顺序：1）· 输入/实景/slope.jpg《海边坡道》（用途：起始帧；控制：坡道与海湾；不得控制：人物）
### 首帧提示词
> terrace
"""


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "输入" / "实景").mkdir(parents=True)
    (root / "输入" / "实景" / "slope.jpg").write_bytes(b"jpg")
    (root / "short-drama.json").write_text(json.dumps(
        {"title": "demo", "generation_suite": "muse",
         "format": {"aspect_ratio": "16:9"}}), encoding="utf-8")
    (root / "剧集" / "EP001" / "分镜.md").write_text(BOARD, encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(media, "extract_tail_frame", lambda v: None)
    from app.config import settings
    monkeypatch.setattr(settings, "projects_root", tmp_path)
    return Project(root)


def _preview():
    from app import main
    return main.produce_preview("demo", "EP001")


def _set_doc_mtime(proj, when):
    for name in ("分镜.md", "视频提示词.md"):
        f = proj.ep_dir("EP001") / name
        if not f.exists():
            f.write_text("# 视频提示词\n", encoding="utf-8")
        os.utime(f, (when, when))


def _write_task(proj, tid, seg, status, version=2):
    d = proj.ep_dir("EP001") / ".muse-tasks"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{tid}.json").write_text(json.dumps({
        "task_id": tid, "kind": "video", "status": status, "episode": "EP001",
        "created_at": "2026-12-13T00:29:24+08:00",
        "node": {"type": "segment", "id": seg, "label": f"EP001 {seg}"},
        "target": {"path": f"剧集/EP001/制作成果/视频/{seg}_v{version}.mp4",
                   "version": version},
    }, ensure_ascii=False), encoding="utf-8")


def test_selected_v2_produced_not_needs_build(proj):
    nodes.video_tree(proj)
    nodes.import_video(proj, "EP001", "1-1", b"v1", "a.mp4")
    nodes.select_video_version(proj, "EP001", "1-1", 1)
    nodes.import_video(proj, "EP001", "1-1", b"v2", "a.mp4")
    nodes.select_video_version(proj, "EP001", "1-1", 2)   # 队列确认选定新版
    nodes.import_video(proj, "EP001", "1-2", b"v1", "a.mp4")
    nodes.select_video_version(proj, "EP001", "1-2", 1)
    _set_doc_mtime(proj, time.time() - 3600)               # 文档比选定版旧
    pv = _preview()
    s1, s2 = pv["shots"]
    assert s1["status"] == "已出片" and s1["status_key"] == "produced"
    assert s1["selected_version"] == 2
    assert s1["selected_path"].endswith("视频/1-1/v2.mp4")
    assert s1["has_output"] and not s1["needs_build"] and not s1["prompt_newer"]
    assert s2["status"] == "已出片" and not s2["needs_build"]
    assert pv["produced_count"] == 2 and pv["to_build_count"] == 0
    assert pv["prompt_newer_count"] == 0 and pv["in_progress_count"] == 0


def test_old_selected_prompt_newer_stale_then_queued(proj):
    nodes.video_tree(proj)
    for seg in ("1-1", "1-2"):
        nodes.import_video(proj, "EP001", seg, b"v1", "a.mp4")
        nodes.select_video_version(proj, "EP001", seg, 1)
    _set_doc_mtime(proj, time.time() + 3600)               # 提示词已更新
    pv = _preview()
    assert all(i["status"] == "已出片·旧版待重生" for i in pv["shots"])
    assert pv["prompt_newer_count"] == 2 and pv["to_build_count"] == 2
    # 1-2 已建任务生成中：不再计待建，黄字只剩 1-1
    _write_task(proj, "MT-TEST-1", "1-2", "claimed")
    pv = _preview()
    s1, s2 = pv["shots"]
    assert s2["status"] == "生成中" and s2["in_progress"] and not s2["needs_build"]
    assert s1["needs_build"] and s1["prompt_newer"]
    assert pv["prompt_newer_count"] == 1 and pv["to_build_count"] == 1
    assert pv["in_progress_count"] == 1 and pv["produced_count"] == 2


def test_awaiting_new_version_status(proj):
    nodes.video_tree(proj)
    nodes.import_video(proj, "EP001", "1-1", b"v1", "a.mp4")
    nodes.select_video_version(proj, "EP001", "1-1", 1)
    out = proj.ep_dir("EP001") / "制作成果" / "视频"
    out.mkdir(parents=True, exist_ok=True)
    (out / "1-1_v2.mp4").write_bytes(b"v2")
    _write_task(proj, "MT-TEST-2", "1-1", "awaiting_confirm")
    _set_doc_mtime(proj, time.time() + 3600)
    pv = _preview()
    s1 = pv["shots"][0]
    assert s1["status"] == "新版待确认" and s1["status_key"] == "awaiting"
    assert s1["pending_version"] == 2
    assert s1["pending_path"].endswith("1-1_v2.mp4")
    assert not s1["needs_build"] and pv["prompt_newer_count"] == 0


def test_frontend_preview_fetched_before_cards():
    root = Path(__file__).resolve().parents[2]
    js = adapter_source()
    assert js.index("const pvFresh") < js.index("const qRows")
    assert "pvShot?.status" in js and "selected_path" in js
    assert "镜生成中/待确认" in js
