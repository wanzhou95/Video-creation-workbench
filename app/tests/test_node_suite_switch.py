"""节点工作台生成套切换回归：集级套覆盖项目级时，顶部切换（带 ep）须两级一起改，
生效套立即变化（此前只改项目级，点「原配置」高亮不变、像没反应）。tmp，不计费。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, media, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    monkeypatch.setattr(main, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"; root.mkdir()
    monkeypatch.setattr(settings, "projects_root", root)
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    c = TestClient(main.app)
    assert c.post("/api/login", json={"username": "boss", "password": "boss-pass-1"}).status_code == 200
    assert c.post("/api/projects", json={"id": "pd_t", "title": "商品短剧test",
                                         "aspect": "9:16", "target_seconds": 60,
                                         "form": "商品短剧"}).status_code == 201
    (root / "pd_t" / "剧集" / "EP001").mkdir(parents=True, exist_ok=True)
    return c


def test_episode_override_blocks_project_only_switch(client):
    # 集级 muse 覆盖：只改项目级到 api，生效套仍是 muse（旧 bug 现场）
    client.put("/api/projects/pd_t/video-tree/episode-suite",
               params={"ep": "EP001", "suite": "muse"})
    client.put("/api/projects/pd_t/nodes/suite", json={"suite": "api"})
    d = client.get("/api/projects/pd_t/nodes").json()
    assert d["project_suite"] == "api" and d["suite"] == "muse"


def test_top_switch_with_ep_changes_effective_suite(client):
    client.put("/api/projects/pd_t/video-tree/episode-suite",
               params={"ep": "EP001", "suite": "muse"})
    r = client.put("/api/projects/pd_t/nodes/suite",
                   json={"suite": "api", "ep": "EP001"})
    assert r.status_code == 200 and r.json()["suite"] == "api"
    assert r.json()["episode"] == "EP001"
    d = client.get("/api/projects/pd_t/nodes").json()
    assert d["suite"] == "api" and d["project_suite"] == "api"
    # 切回 muse 同样生效且刷新（重新聚合）保留
    client.put("/api/projects/pd_t/nodes/suite", json={"suite": "muse", "ep": "EP001"})
    assert client.get("/api/projects/pd_t/nodes").json()["suite"] == "muse"


def test_frontend_suite_switch_wiring():
    js = (Path(__file__).resolve().parent.parent / "web" / "adapter.js").read_text(encoding="utf-8")
    assert "ep: d.episode" in js                      # 顶部切换带当前集
    assert "生成套切换失败" in js                      # 失败有反馈，不静默
    assert "原配置套：直接调用 API 生成" in js         # 切原配置文案随套变化
    assert 'id="nodeEpSel"' in js                     # EP 集选择是真下拉
    assert "剧集级生成套切换失败" in js
