"""旧工作室双套/原著草稿后端：Muse 套生产建任务不计费、provider 映射、原著文档存取回填。tmp，不计费。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, web_common, media, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"; root.mkdir()
    monkeypatch.setattr(settings, "projects_root", root)
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    c = TestClient(main.app)
    assert c.post("/api/login", json={"username": "boss", "password": "boss-pass-1"}).status_code == 200
    assert c.post("/api/projects", json={"id": "manju_t", "title": "漫剧测试",
                                         "aspect": "9:16", "target_seconds": 90,
                                         "form": "二维动态漫"}).status_code == 201
    ep = root / "manju_t" / "剧集" / "EP001"; ep.mkdir(parents=True, exist_ok=True)
    (ep / "分镜.md").write_text(
        "# 分镜\n\n## SHOT-EP001-01 · 公路\n- 时长：5\n- 起点：公路\n- 动作：前行\n- 终点：远方\n",
        encoding="utf-8")
    return c


def test_suite_provider_mapping_and_meta(client):
    r = client.put("/api/projects/manju_t/nodes/suite", json={"suite": "api", "provider": "wan3"})
    assert r.json() == {"suite": "api", "provider": "wan3"}
    meta = client.get("/api/projects/manju_t").json()
    assert meta["generation_suite"] == "api" and meta["video_provider"] == "wan3"
    assert meta["aspect"] == "9:16" and meta["seconds"] == 90  # 画幅时长同源 short-drama.json
    pv = client.get("/api/projects/manju_t/produce/preview").json()
    assert pv["suite"] == "api" and pv["provider"] == "wan3" and pv["price_per_second"] > 0
    assert client.put("/api/projects/manju_t/nodes/suite",
                      json={"suite": "api", "provider": "bogus"}).status_code == 400


def test_muse_suite_produce_creates_tasks_no_billing(client):
    client.put("/api/projects/manju_t/nodes/suite", json={"suite": "muse"})
    pv = client.get("/api/projects/manju_t/produce/preview").json()
    assert pv["suite"] == "muse" and pv["provider"] == "muse"
    assert pv["price_per_second"] == 0 and pv["estimated_cost"] == 0 and pv["video_configured"]
    # 无 confirm 也可：不计费，只建任务
    r = client.post("/api/projects/manju_t/produce/run-batch", params={"confirm": False})
    assert r.status_code == 202, r.text
    body = r.json()
    assert body["suite"] == "muse" and body["total_cost"] == 0 and len(body["muse_tasks"]) == 1
    tasks = client.get("/api/projects/manju_t/muse-tasks").json()
    assert len(tasks) == 1 and tasks[0]["status"] == "pending"


def test_novel_draft_save_and_refill(client):
    text = "第一章 公路求生\n戚许抱起矿泉水。"
    r = client.put("/api/projects/manju_t/docs/原著", json={"content": text})
    assert r.status_code == 200
    got = client.get("/api/projects/manju_t/docs/原著").json()
    assert got["exists"] and got["content"] == text
