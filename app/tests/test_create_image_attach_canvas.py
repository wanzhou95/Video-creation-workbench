"""3.0：创作图片生成/作品挂项目/画布布局与连线（mock，无计费）。"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import canvas as canvas_layer
from app import create_video as cv
from app.config import settings
from app.project import Project

ALICE = {"username": "alice", "role": "user"}


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "app_data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "projects_root", tmp_path / "projects")
    return tmp_path


def _project(tmp_path, pid="demo"):
    root = tmp_path / "projects" / pid
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "剧集" / "EP002").mkdir(parents=True)
    (root / "short-drama.json").write_text(
        json.dumps({"title": "t", "owner": "alice"}), encoding="utf-8")
    return Project(root)


def test_image_preview_and_validate():
    p = cv.preview_image(prompt="猫", model="volcengine", mode="reference_image",
                         aspect="9:16", image_count=1)
    assert p["estimated_cost"] == 0.12 and p["skill_refs"]
    with pytest.raises(ValueError):  # MiniMax 未确认参考图
        cv.validate_image(prompt="x", model="minimax", mode="reference_image",
                          aspect="1:1", image_count=1)
    with pytest.raises(ValueError):
        cv.validate_image(prompt="x", model="muse", mode="text_to_image",
                          aspect="1:1", image_count=1)


def test_image_record_muse_task_and_isolation(home):
    rec = cv.create_image_record(ALICE, prompt="橘猫海边", model="muse",
                                 mode="text_to_image", aspect="16:9", images=[])
    assert rec["kind"] == "image" and rec["status"] == "pending_confirm"
    assert [r["id"] for r in cv.list_records(ALICE, kind="image")] == [rec["id"]]
    assert cv.list_records(ALICE, kind="video") == []
    assert cv.list_records({"username": "bob", "role": "user"}) == []
    out = cv.confirm_record(ALICE, rec["id"])
    assert out["status"] == "generating"
    tasks = list((home / "data" / "creation_media" / ".muse-tasks").glob("*.json"))
    manifest = json.loads(tasks[0].read_text(encoding="utf-8"))
    assert manifest["kind"] == "image" and manifest["project"] == "__creation__"
    assert manifest["target"]["path"].endswith(f"{rec['id']}/output.png")
    assert manifest["skill_refs"]
    # 巡检回写后可见
    (home / "data" / "creation_media" / rec["id"] / "output.png").write_bytes(b"png")
    manifest["status"] = "awaiting_confirm"
    tasks[0].write_text(json.dumps(manifest), encoding="utf-8")
    assert cv.get_record(ALICE, rec["id"])["status"] == "succeeded"


def test_attach_image_to_project(home):
    proj = _project(home)
    rec = cv.create_image_record(ALICE, prompt="海边小屋场景", model="muse",
                                 mode="text_to_image", aspect="16:9", images=[])
    d = home / "data" / "creation_media" / rec["id"]
    d.mkdir(parents=True, exist_ok=True)
    (d / "output.png").write_bytes(b"\x89PNG")
    cv._update(rec["id"], status="succeeded",
               output_path=f"{rec['id']}/output.png")
    out = cv.attach_record(ALICE, rec["id"], proj, category="scene",
                           name="海边小屋")
    assert out["attached"]["ref"].startswith("REF-SCENE")
    assert (proj.root / out["attached"]["path"]).is_file()
    assert cv.get_record(ALICE, rec["id"])["project_id"] == "demo"


def test_attach_video_requires_episode_and_registers_segment(home, monkeypatch):
    proj = _project(home)
    rec = cv.create_record(ALICE, prompt="猫跑", model="muse",
                           mode="text_to_video", duration=5, aspect="16:9",
                           resolution="720P", images=[])
    d = home / "data" / "creation_media" / rec["id"]
    (d / "output.mp4").write_bytes(b"mp4")
    cv._update(rec["id"], status="succeeded",
               output_path=f"{rec['id']}/output.mp4")
    with pytest.raises(ValueError, match="选剧集"):
        cv.attach_record(ALICE, rec["id"], proj)
    from app import media
    monkeypatch.setattr(media, "extract_tail_frame", lambda v: None)
    out = cv.attach_record(ALICE, rec["id"], proj, episode="EP002",
                           select=True)
    assert out["attached"]["episode"] == "EP002"
    assert out["attached"]["segment"] == "2-1"
    assert out["attached"]["version"] == 1 and out["attached"]["selected"]
    assert (proj.root / out["attached"]["path"]).is_file()


def test_canvas_layout_roundtrip_and_roles(home):
    proj = _project(home)
    saved = canvas_layer.save_layout(proj, "EP001", {
        "positions": {"seg:1-1": {"x": 10, "y": 20}},
        "edges": [{"source": "asset:REF-SCENE-01", "target": "seg:1-1",
                   "role": "first_frame"},
                  {"source": "x", "target": "y", "role": "bogus"}],
        "free_nodes": [{"id": "free-1", "kind": "text", "title": "想法",
                        "prompt": "海边"}],
        "groups": [{"id": "g1", "title": "分镜组", "members": ["seg:1-1"]}],
        "viewport": {"x": 5, "y": 6, "k": 99}})
    assert saved["edges"][0]["role"] == "first_frame"
    assert saved["edges"][1]["role"] == "reference"  # 非法 role 降级
    assert saved["viewport"]["k"] == 3.0
    loaded = canvas_layer.load_layout(proj, "EP001")
    assert loaded["positions"]["seg:1-1"] == {"x": 10.0, "y": 20.0}
    assert loaded["free_nodes"][0]["kind"] == "text"


def test_canvas_data_derived_nodes(home):
    proj = _project(home)
    (proj.root / "剧集" / "EP001" / "剧本.md").write_text("# 剧本\n正文",
                                                           encoding="utf-8")
    data = canvas_layer.canvas_data(proj, "EP001")
    kinds = {n["kind"] for n in data["nodes"]}
    assert "text" in kinds
    assert data["layout"]["positions"] == {}
    assert "storyboard" in data and "history" in data
