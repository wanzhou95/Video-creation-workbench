"""Muse 自动运行开关：默认关闭、管理员可改、普通只读、队列概览按可见项目。tmp，不计费。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient


def _task(root, pid, tid, status, stage="write"):
    d = root / pid / "剧集" / "EP001" / ".muse-tasks"
    d.mkdir(parents=True, exist_ok=True)
    (d / f"{tid}.json").write_text(json.dumps({
        "task_id": tid, "kind": "text", "status": status, "episode": "EP001",
        "params": {"stage": stage}, "node": {"id": stage, "label": ""},
        "target": {"path": "剧集/EP001/剧本.md"},
        "created_at": "2026-12-12T16:00:00+08:00",
        "history": [{"from": "pending", "to": status, "at": "2026-12-12T16:01:00+08:00"}],
    }, ensure_ascii=False), encoding="utf-8")


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, web_common, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    users.create_user("alice", "alice-pass", "user")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    monkeypatch.setattr(settings, "app_data_dir", tmp_path / "data")
    root = tmp_path / "projects"
    for pid, owner in (("alice_proj", "alice"), ("other_proj", "bob")):
        d = root / pid
        d.mkdir(parents=True)
        (d / "short-drama.json").write_text(
            json.dumps({"title": pid, "owner": owner}), encoding="utf-8")
    _task(root, "alice_proj", "MT-1", "pending")
    _task(root, "alice_proj", "MT-2", "awaiting_confirm", "assets")
    _task(root, "other_proj", "MT-3", "pending")
    monkeypatch.setattr(settings, "projects_root", root)
    return TestClient(main.app)


def _login(c, u, p):
    c.post("/api/logout")
    assert c.post("/api/login", json={"username": u, "password": p}).status_code == 200


def test_default_off_admin_toggle_and_state_file(client, tmp_path):
    _login(client, "boss", "boss-pass-1")
    d = client.get("/api/muse-auto").json()
    assert d["enabled"] is False and d["interval_minutes"] == 1 and d["can_edit"] is True
    assert d["pending_count"] == 2 and d["awaiting_confirm_count"] == 1
    assert d["recent_completed"][0]["task_id"] == "MT-2"
    assert "视觉设定" in d["recent_completed"][0]["label"]
    r = client.put("/api/muse-auto", json={"enabled": True,
                   "last_check": "2026-12-12T16:30:00+08:00", "last_result": "无待处理任务"})
    assert r.status_code == 200 and r.json()["enabled"] is True
    saved = json.loads((tmp_path / "data" / "muse_auto.json").read_text(encoding="utf-8"))
    assert saved == {"enabled": True, "last_check": "2026-12-12T16:30:00+08:00",
                     "last_result": "无待处理任务"}
    assert client.put("/api/muse-auto", json={"enabled": False}).json()["enabled"] is False
    assert client.put("/api/muse-auto", json={}).status_code == 400


def test_normal_user_readonly_and_queue_scoped(client):
    _login(client, "alice", "alice-pass")
    d = client.get("/api/muse-auto").json()
    assert d["can_edit"] is False
    assert d["pending_count"] == 1  # 只算自己项目，不含 other_proj
    assert all(t["project"] == "alice_proj" for t in d["recent_completed"])
    assert client.put("/api/muse-auto", json={"enabled": True}).status_code == 403
