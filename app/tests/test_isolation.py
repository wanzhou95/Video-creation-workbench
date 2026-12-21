"""账号项目隔离：各看各的、admin 全可见、存量无 owner 归 admin、新建记 owner。tmp，不计费。"""
import json, sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient


def _mkproj(root: Path, pid: str, owner: str = ""):
    d = root / pid
    (d / "剧集" / "EP001" / "视频" / "1-1").mkdir(parents=True)
    cfg = {"title": pid}
    if owner:
        cfg["owner"] = owner
    (d / "short-drama.json").write_text(json.dumps(cfg), encoding="utf-8")
    (d / "剧集" / "EP001" / "剧本.md").write_text("# 剧本", encoding="utf-8")
    (d / "剧集" / "EP001" / "视频" / "1-1" / "v1.mp4").write_bytes(b"fake")
    return d


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, web_common, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    users.create_user("alice", "alice-pass", "user")
    users.create_user("bob", "bob-pass", "user")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"
    _mkproj(root, "alice_proj", "alice")
    _mkproj(root, "bob_proj", "bob")
    _mkproj(root, "legacy_proj")  # 存量无 owner
    monkeypatch.setattr(settings, "projects_root", root)
    return TestClient(main.app)


def _login(c, u, p):
    c.post("/api/logout")
    assert c.post("/api/login", json={"username": u, "password": p}).status_code == 200


def test_list_filtered_and_admin_sees_all(client):
    _login(client, "alice", "alice-pass")
    ids = [p["id"] for p in client.get("/api/projects").json()]
    assert ids == ["alice_proj"]
    _login(client, "boss", "boss-pass-1")
    ids = sorted(p["id"] for p in client.get("/api/projects").json())
    assert ids == ["alice_proj", "bob_proj", "legacy_proj"]


def test_cross_access_404_everywhere(client):
    _login(client, "alice", "alice-pass")
    assert client.get("/api/projects/alice_proj").status_code == 200
    for url in ("/api/projects/bob_proj",
                "/api/projects/bob_proj/docs/剧本.md",
                "/api/projects/bob_proj/nodes",
                "/api/projects/bob_proj/video-tree",
                "/api/projects/bob_proj/materials",
                "/api/projects/bob_proj/trash",
                "/api/projects/bob_proj/outputs",
                "/api/projects/legacy_proj",
                "/api/costs?pid=bob_proj",
                "/api/media/jobs?pid=bob_proj"):
        assert client.get(url).status_code == 404, url
    # 下载他人视频同样 404
    r = client.get("/api/projects/bob_proj/nodes/asset/file",
                   params={"path": "剧集/EP001/视频/1-1/v1.mp4", "download": 1})
    assert r.status_code == 404
    # 生成/写文档被拦（不计费：preview 也拦）
    assert client.get("/api/projects/bob_proj/produce/preview").status_code == 404
    assert client.post("/api/projects/bob_proj/nodes/generate",
                       json={"prompt": "x", "preview": True}).status_code == 404
    # 素材聚合不含他人项目；引用他人素材被拦
    mats = client.get("/api/materials").json()["materials"]
    assert all(m.get("pid") != "bob_proj" for m in mats)
    r = client.post("/api/projects/alice_proj/materials/reference",
                    json={"source_pid": "bob_proj", "path": "剧集/EP001/视频/1-1/v1.mp4"})
    assert r.status_code == 404
    # 成本看板只算自己（无数据时 job_count=0 且不报错）
    assert client.get("/api/costs").status_code == 200


def test_admin_full_access_and_legacy_owner(client):
    _login(client, "boss", "boss-pass-1")
    for pid in ("alice_proj", "bob_proj", "legacy_proj"):
        assert client.get(f"/api/projects/{pid}").status_code == 200
    meta = client.get("/api/projects/legacy_proj").json()
    assert meta["owner"] == ""  # 存量未落盘改写，前端显示为管理员


def test_new_project_records_owner(client, tmp_path, monkeypatch):
    _login(client, "alice", "alice-pass")
    r = client.post("/api/projects", json={"id": "alice_new", "title": "新项目"})
    assert r.status_code == 201, r.text
    assert r.json()["owner"] == "alice"
    _login(client, "bob", "bob-pass")
    assert client.get("/api/projects/alice_new").status_code == 404
