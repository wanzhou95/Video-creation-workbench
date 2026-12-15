"""账号体系测试：哈希存储、登录、权限、增删、删最后管理员被拒。全部本地 mock，不计费。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from fastapi.testclient import TestClient


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, users
    users.create_user("boss", "boss-pass-1", "admin")
    monkeypatch.setattr(main, "_SESSIONS_FILE", tmp_path / "sessions.json")
    return TestClient(main.app)


def _login(c, u, p):
    return c.post("/api/login", json={"username": u, "password": p})


def test_login_ok_and_fail(client):
    assert _login(client, "boss", "wrong").status_code == 401
    r = _login(client, "boss", "boss-pass-1")
    assert r.status_code == 200 and r.json()["role"] == "admin"
    s = client.get("/api/session").json()
    assert s == {"authed": True, "username": "boss", "role": "admin",
                 "paid_enabled": True}


def test_unauthenticated_api_blocked(client):
    r = client.get("/api/projects")
    assert r.status_code == 401
    # 绝不发 WWW-Authenticate，否则浏览器弹原生 BasicAuth 白框
    assert "www-authenticate" not in r.headers
    assert r.json()["error"] == "login_required"
    assert client.get("/api/admin/users").status_code == 401


def test_admin_crud_and_user_forbidden(client):
    _login(client, "boss", "boss-pass-1")
    r = client.post("/api/admin/users",
                    json={"username": "alice", "password": "alice-pass", "role": "user"})
    assert r.status_code == 200
    names = [u["username"] for u in client.get("/api/admin/users").json()]
    assert names == ["boss", "alice"]
    assert "password_hash" not in client.get("/api/admin/users").text
    # 重置密码后旧密码失效
    client.post("/api/admin/users/alice/password", json={"password": "alice-new"})
    client.post("/api/logout")
    assert _login(client, "alice", "alice-pass").status_code == 401
    assert _login(client, "alice", "alice-new").status_code == 200
    # 普通账号不能用账号管理
    assert client.get("/api/admin/users").status_code == 403
    assert client.post("/api/admin/users",
                       json={"username": "x", "password": "y"}).status_code == 403
    client.post("/api/logout")
    _login(client, "boss", "boss-pass-1")
    assert client.delete("/api/admin/users/alice").status_code == 200


def test_cannot_delete_self_or_last_admin(client):
    _login(client, "boss", "boss-pass-1")
    assert client.delete("/api/admin/users/boss").status_code == 400
    client.post("/api/admin/users",
                json={"username": "boss2", "password": "p2-pass", "role": "admin"})
    assert client.delete("/api/admin/users/boss2").status_code == 200
    # 只剩一个 admin 时（换个 actor 也删不掉最后一个）
    from app import users
    with pytest.raises(ValueError):
        users.delete_user("boss", "someone-else")
