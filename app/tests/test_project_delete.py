"""项目软删除/回收站：移入 projects/.trash 可恢复，彻底删除需再次确认，账号隔离。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient


def _mkproj(root: Path, pid: str, owner: str = ""):
    d = root / pid
    d.mkdir(parents=True)
    cfg = {"title": pid + "标题"}
    if owner:
        cfg["owner"] = owner
    (d / "short-drama.json").write_text(json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    (d / "note.txt").write_text("data", encoding="utf-8")
    return d


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    users.create_user("alice", "alice-pass", "user")
    users.create_user("bob", "bob-pass", "user")
    monkeypatch.setattr(main, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"
    _mkproj(root, "alice_proj", "alice")
    _mkproj(root, "bob_proj", "bob")
    _mkproj(root, "legacy_proj")
    monkeypatch.setattr(settings, "projects_root", root)
    return TestClient(main.app), root


def _login(c, u, p):
    c.post("/api/logout")
    assert c.post("/api/login", json={"username": u, "password": p}).status_code == 200


def test_soft_delete_and_restore(env):
    c, root = env
    _login(c, "alice", "alice-pass")
    # 确认 ID 不一致不删
    r = c.post("/api/projects/alice_proj/delete", json={"confirm_id": "nope"})
    assert r.status_code == 400 and (root / "alice_proj").exists()
    r = c.post("/api/projects/alice_proj/delete", json={"confirm_id": "alice_proj"})
    assert r.status_code == 200, r.text
    trash_id = r.json()["trash_id"]
    assert not (root / "alice_proj").exists()
    assert (root / ".trash" / trash_id / "note.txt").read_text(encoding="utf-8") == "data"
    assert "alice_proj" not in [p["id"] for p in c.get("/api/projects").json()]
    # 回收站可见性：alice 看见，bob 看不见且不能恢复
    items = c.get("/api/project-trash").json()["items"]
    assert [i["id"] for i in items] == ["alice_proj"]
    _login(c, "bob", "bob-pass")
    assert c.get("/api/project-trash").json()["items"] == []
    assert c.post(f"/api/project-trash/{trash_id}/restore", json={}).status_code == 404
    # alice 恢复
    _login(c, "alice", "alice-pass")
    r = c.post(f"/api/project-trash/{trash_id}/restore", json={})
    assert r.status_code == 200, r.text
    assert (root / "alice_proj" / "note.txt").exists()
    assert not (root / "alice_proj" / ".deleted.json").exists()
    assert "alice_proj" in [p["id"] for p in c.get("/api/projects").json()]


def test_isolation_and_admin_purge(env):
    c, root = env
    _login(c, "alice", "alice-pass")
    # 不能删别人的 / 存量无 owner 的
    assert c.post("/api/projects/bob_proj/delete", json={"confirm_id": "bob_proj"}).status_code == 404
    assert c.post("/api/projects/legacy_proj/delete", json={"confirm_id": "legacy_proj"}).status_code == 404
    assert (root / "bob_proj").exists() and (root / "legacy_proj").exists()
    # admin 可删全部；彻底删除需再次确认
    _login(c, "boss", "boss-pass-1")
    r = c.post("/api/projects/legacy_proj/delete", json={"confirm_id": "legacy_proj"})
    assert r.status_code == 200, r.text
    trash_id = r.json()["trash_id"]
    assert c.post(f"/api/project-trash/{trash_id}/purge", json={"confirm_id": "x"}).status_code == 400
    assert (root / ".trash" / trash_id).exists()
    r = c.post(f"/api/project-trash/{trash_id}/purge", json={"confirm_id": "legacy_proj"})
    assert r.status_code == 200, r.text
    assert not (root / ".trash" / trash_id).exists()


def test_restore_conflict(env):
    c, root = env
    _login(c, "alice", "alice-pass")
    trash_id = c.post("/api/projects/alice_proj/delete",
                      json={"confirm_id": "alice_proj"}).json()["trash_id"]
    _mkproj(root, "alice_proj", "alice")  # 同 ID 新项目占位
    r = c.post(f"/api/project-trash/{trash_id}/restore", json={})
    assert r.status_code == 409
    assert (root / ".trash" / trash_id).exists()


def test_frontend_delete_and_grouped_list():
    adapter = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(encoding="utf-8")
    assert "data-del=" in adapter and "/delete" in adapter
    assert "项目回收站" in adapter and "data-restore=" in adapter and "data-purge=" in adapter
    assert "data-studio-group" in adapter
    for label in ("民宿工作室", "漫剧工作室", "商品短剧工作室"):
        assert label in adapter
