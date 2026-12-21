"""新建项目默认 ID：自动生成避重、重名/非法拒绝不覆盖。tmp，不计费。"""
import re, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, web_common, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"
    root.mkdir()
    monkeypatch.setattr(settings, "projects_root", root)
    c = TestClient(main.app)
    assert c.post("/api/login", json={"username": "boss", "password": "boss-pass-1"}).status_code == 200
    return c


def test_suggest_id_avoids_existing(client):
    r = client.get("/api/projects/suggest-id", params={"form": "漫剧新流程"})
    assert r.status_code == 200
    first = r.json()["id"]
    assert re.fullmatch(r"manju_\d{8}_1", first)
    assert client.post("/api/projects", json={"id": first, "title": "一"}).status_code == 201
    second = client.get("/api/projects/suggest-id", params={"form": "漫剧新流程"}).json()["id"]
    assert second != first and second.endswith("_2")
    assert client.get("/api/projects/suggest-id", params={"form": "商品短剧"}).json()["id"].startswith("product_")
    assert client.get("/api/projects/suggest-id", params={"form": "实拍"}).json()["id"].startswith("minsu_")


def test_duplicate_and_invalid_rejected(client):
    assert client.post("/api/projects", json={"id": "dup_proj", "title": "原"}).status_code == 201
    r = client.post("/api/projects", json={"id": "dup_proj", "title": "覆盖"})
    assert r.status_code == 409
    assert client.get("/api/projects/dup_proj").json()["title"] == "原"
    for bad in ("", "中文id", "a/b", "..", "-lead", "has space"):
        r = client.post("/api/projects", json={"id": bad, "title": "x"})
        assert r.status_code == 400, bad
