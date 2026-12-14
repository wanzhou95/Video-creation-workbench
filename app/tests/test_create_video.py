"""创作页独立视频生成：校验/预览价/账号隔离/Muse任务/付费payload（mock，无计费）。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from app import create_video as cv
from app.config import settings


@pytest.fixture()
def home(tmp_path, monkeypatch):
    monkeypatch.setattr(settings, "app_data_dir", tmp_path / "data")
    monkeypatch.setattr(settings, "projects_root", tmp_path / "projects")
    return tmp_path


def test_preview_muse_free_and_paid_price():
    m = cv.preview(prompt="猫看海", model="muse", mode="text_to_video",
                   duration=10, aspect="16:9", resolution="720P", image_count=0)
    assert m["estimated_cost"] == 0 and m["ready"]
    w = cv.preview(prompt="猫看海", model="wan3", mode="reference_image",
                   duration=10, aspect="9:16", resolution="720P", image_count=3)
    assert w["estimated_cost"] == 6.0 and not w["price_estimated"]
    s = cv.preview(prompt="猫看海", model="seedance", mode="text_to_video",
                   duration=10, aspect="16:9", resolution="720P", image_count=0)
    assert s["price_estimated"] is True


def test_validate_mode_constraints():
    with pytest.raises(ValueError):  # H3 不支持参考图
        cv.validate(prompt="x", model="minimax-h3", mode="reference_image",
                    duration=5, aspect="16:9", resolution="720P", image_count=2)
    with pytest.raises(ValueError):  # 首尾帧须恰好 2 张
        cv.validate(prompt="x", model="wan3", mode="first_last_frame",
                    duration=5, aspect="16:9", resolution="720P", image_count=1)
    with pytest.raises(ValueError):  # Seedance 2.0 时长上限 15
        cv.validate(prompt="x", model="seedance", mode="text_to_video",
                    duration=20, aspect="16:9", resolution="720P", image_count=0)
    with pytest.raises(ValueError):  # 参考图超上限
        cv.validate(prompt="x", model="seedance", mode="reference_image",
                    duration=5, aspect="16:9", resolution="720P", image_count=10)


def test_happywan_needs_workspace(monkeypatch):
    monkeypatch.setattr(settings, "dashscope_workspace_id", "")
    p = cv.preview(prompt="x", model="happywan", mode="text_to_video",
                   duration=10, aspect="16:9", resolution="720P", image_count=0)
    assert not p["ready"] and "DASHSCOPE_WORKSPACE_ID" in p["hint"]


def test_record_isolation_and_muse_task(home):
    alice = {"username": "alice", "role": "user"}
    bob = {"username": "bob", "role": "user"}
    admin = {"username": "root", "role": "admin"}
    rec = cv.create_record(alice, prompt="橘猫坐在窗边看海", model="muse",
                           mode="first_frame", duration=10, aspect="9:16",
                           resolution="720P", images=[("a.png", b"\x89PNG")])
    assert rec["status"] == "pending_confirm" and rec["estimated_cost"] == 0
    assert [r["id"] for r in cv.list_records(alice)] == [rec["id"]]
    assert cv.list_records(bob) == []
    assert [r["id"] for r in cv.list_records(admin)] == [rec["id"]]
    with pytest.raises(ValueError):
        cv.get_record(bob, rec["id"])
    out = cv.confirm_record(alice, rec["id"])
    assert out["status"] == "generating" and out["task_id"].startswith("MT-")
    tasks = list((home / "data" / "creation_media" / ".muse-tasks").glob("*.json"))
    assert len(tasks) == 1
    import json as _json
    manifest = _json.loads(tasks[0].read_text(encoding="utf-8"))
    assert manifest["project"] == "__creation__"
    assert manifest["target"]["path"].endswith(f"{rec['id']}/output.mp4")
    assert rec["project_id"] == ""  # 二期挂项目预留
    # 删除：记录与文件一并清掉（生成中不可删，先模拟失败态）
    manifest["status"] = "cancelled"
    tasks[0].write_text(_json.dumps(manifest), encoding="utf-8")
    assert cv.get_record(alice, rec["id"])["status"] == "failed"
    assert cv.delete_record(alice, rec["id"])["ok"]
    assert cv.list_records(alice) == []


def test_paid_payload_roles(home, monkeypatch):
    monkeypatch.setattr(settings, "dashscope_api_key", "test-key")
    rec = cv.create_record({"username": "a", "role": "user"}, prompt="x",
                           model="wan3", mode="first_last_frame", duration=5,
                           aspect="16:9", resolution="720P",
                           images=[("a.png", b"1"), ("b.png", b"2")])
    seen = {}

    class Resp:
        def __init__(self, data): self._d = data; self.text = "{}"; self.content = b"mp4"
        def json(self): return self._d
        def raise_for_status(self): pass

    class Client:
        def post(self, url, headers=None, json=None):
            seen["payload"] = json
            return Resp({"output": {"task_id": "t1"}})
        def get(self, url, headers=None):
            if url.endswith("t1"):
                return Resp({"output": {"task_status": "SUCCEEDED",
                                        "video_url": "https://x/v.mp4"}})
            return Resp({})

    out = cv.run_paid(rec, client=Client())
    types = [m["type"] for m in seen["payload"]["input"]["media"]]
    assert types == ["first_frame", "last_frame"]
    assert (home / "data" / "creation_media" / out).is_file()
