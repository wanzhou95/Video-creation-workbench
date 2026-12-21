"""图片/视频/音频下载：attachment 头、文件名、未登录拦截、路径穿越拒绝。tmp 项目，不计费。"""
import json, sys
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
    root = tmp_path / "projects" / "demo"
    (root / "剧集" / "EP001" / "视频" / "1-1").mkdir(parents=True)
    (root / "设定集" / "人物" / "江临" / "身份").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps({"title": "demo"}), encoding="utf-8")
    (root / "剧集" / "EP001" / "视频" / "1-1" / "v2.mp4").write_bytes(b"fake-mp4")
    (root / "设定集" / "人物" / "江临" / "身份" / "四视图.png").write_bytes(b"fake-png")
    (tmp_path / "secret.txt").write_text("secret", encoding="utf-8")
    monkeypatch.setattr(settings, "projects_root", tmp_path / "projects")
    return TestClient(main.app)


def _login(c):
    assert c.post("/api/login", json={"username": "boss", "password": "boss-pass-1"}).status_code == 200


def test_download_video_attachment_and_name(client):
    url = "/api/projects/demo/nodes/asset/file"
    params = {"path": "剧集/EP001/视频/1-1/v2.mp4", "download": 1, "dl_name": "demo_EP001_1-1_v2"}
    assert client.get(url, params=params).status_code == 401  # 未登录拦截
    _login(client)
    r = client.get(url, params=params)
    assert r.status_code == 200 and r.content == b"fake-mp4"
    cd = r.headers["content-disposition"]
    assert cd.startswith("attachment") and "demo_EP001_1-1_v2.mp4" in cd
    # 预览不变：无 download 时不强制附件
    r2 = client.get(url, params={"path": params["path"]})
    assert "attachment" not in r2.headers.get("content-disposition", "")


def test_download_image_and_traversal_rejected(client):
    _login(client)
    r = client.get("/api/projects/demo/nodes/asset/file",
                   params={"path": "设定集/人物/江临/身份/四视图.png", "download": 1,
                           "dl_name": "demo_江临_v1"})
    assert r.status_code == 200 and "attachment" in r.headers["content-disposition"]
    assert ".png" in r.headers["content-disposition"]
    for bad in ("../secret.txt", "../../secret.txt", "/etc/passwd"):
        r = client.get("/api/projects/demo/nodes/asset/file",
                       params={"path": bad, "download": 1})
        assert r.status_code in (400, 404) and b"secret" not in r.content
