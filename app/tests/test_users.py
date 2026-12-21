"""账号体系测试：哈希存储、登录、权限、增删、删最后管理员被拒。全部本地 mock，不计费。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest
from fastapi.testclient import TestClient
from app.tests._adapter_src import adapter_source


@pytest.fixture()
def client(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import main, web_common, users
    users.create_user("boss", "boss-pass-1", "admin")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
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


def test_role_change_guards_and_immediate_effect(client):
    from fastapi.testclient import TestClient
    from app import main, web_common
    _login(client, "boss", "boss-pass-1")
    client.post("/api/admin/users", json={"username": "alice",
                "password": "alice-pass", "role": "user",
                "paid_enabled": False})
    # 新增时付费初始开关生效；重名明确报错
    listed = {u["username"]: u for u in client.get("/api/admin/users").json()}
    assert listed["alice"]["paid_enabled"] is False
    r = client.post("/api/admin/users", json={"username": "alice",
                    "password": "x-pass"})
    assert r.status_code == 400 and "不能重复" in r.json()["detail"]
    # alice 登录后升管理员：已登录 session 立即变管理员、付费永远允许
    alice = TestClient(main.app)
    _login(alice, "alice", "alice-pass")
    assert alice.get("/api/admin/users").status_code == 403
    r = client.put("/api/admin/users/alice/role", json={"role": "admin"})
    assert r.status_code == 200 and r.json()["role"] == "admin"
    assert r.json()["paid_enabled"] is True
    assert alice.get("/api/session").json()["role"] == "admin"
    assert alice.get("/api/admin/users").status_code == 200
    # 降回普通：立即生效，付费开关恢复原值（禁止）
    r = client.put("/api/admin/users/alice/role", json={"role": "user"})
    assert r.status_code == 200 and r.json()["paid_enabled"] is False
    assert alice.get("/api/session").json()["role"] == "user"
    assert alice.get("/api/admin/users").status_code == 403
    # 普通账号改级别/改密码/删除一律 403
    assert alice.put("/api/admin/users/boss/role",
                     json={"role": "user"}).status_code == 403
    assert alice.post("/api/admin/users/boss/password",
                      json={"password": "hacked"}).status_code == 403
    assert alice.delete("/api/admin/users/boss").status_code == 403
    # 护栏：不能把自己降级、不能降级最后一个管理员、级别值校验
    assert client.put("/api/admin/users/boss/role",
                      json={"role": "user"}).status_code == 400
    from app import users
    with pytest.raises(ValueError):
        users.set_role("boss", "user", "someone-else")
    assert client.put("/api/admin/users/alice/role",
                      json={"role": "super"}).status_code == 400
    assert client.put("/api/admin/users/ghost/role",
                      json={"role": "admin"}).status_code == 400


def test_password_change_invalidates_sessions(client):
    from fastapi.testclient import TestClient
    from app import main, web_common
    _login(client, "boss", "boss-pass-1")
    client.post("/api/admin/users", json={"username": "alice",
                "password": "alice-pass", "role": "user"})
    alice = TestClient(main.app)
    _login(alice, "alice", "alice-pass")
    assert alice.get("/api/session").json()["authed"] is True
    # 管理员改 alice 密码：alice 旧 session 立即失效，旧密码不能登、新密码能登
    r = client.post("/api/admin/users/alice/password",
                    json={"password": "alice-new2"})
    assert r.status_code == 200
    assert alice.get("/api/session").json()["authed"] is False
    assert _login(alice, "alice", "alice-pass").status_code == 401
    assert _login(alice, "alice", "alice-new2").status_code == 200
    # 改自己密码须验当前密码；改完自己 session 也失效
    assert client.post("/api/admin/users/boss/password",
                       json={"password": "boss-new"}).status_code == 400
    assert client.post("/api/admin/users/boss/password",
                       json={"password": "boss-new",
                             "current_password": "wrong"}).status_code == 400
    assert client.post("/api/admin/users/boss/password",
                       json={"password": "boss-new",
                             "current_password": "boss-pass-1"}).status_code == 200
    assert client.get("/api/session").json()["authed"] is False
    assert _login(client, "boss", "boss-pass-1").status_code == 401
    assert _login(client, "boss", "boss-new").status_code == 200


def test_account_admin_frontend_buttons():
    js = adapter_source()
    for label in ("改密码", "升为管理员", "降为普通", "删除", "新增账号",
                  "不能把自己降级", "不能删除最后一个管理员",
                  "项目数据不会随账号删除", "用户名不能改名"):
        assert label in js, label
    assert "新增 / 重置密码 / 删除账号" not in js
    assert "/role" in js and "current_password" in js


def test_cookie_name_by_port_and_restart_keeps_login(client, monkeypatch):
    """8000/8001 cookie 名不同互不覆盖；sessions 落盘，重启后原 cookie 仍有效；登出失效。"""
    from app import main, web_common
    monkeypatch.setenv("PORT", "8000")
    assert main._session_cookie_name() == "ai_video_session"
    monkeypatch.setenv("PORT", "8001")
    assert main._session_cookie_name() == "ai_video_session_8001"
    r = _login(client, "boss", "boss-pass-1")
    assert r.status_code == 200
    assert "ai_video_session_8001=" in r.headers["set-cookie"]
    assert "httponly" in r.headers["set-cookie"].lower()
    token = client.cookies.get("ai_video_session_8001")
    assert token
    restarted = TestClient(main.app)
    restarted.cookies.set("ai_video_session_8001", token)
    assert restarted.get("/api/session").json()["authed"] is True
    assert client.post("/api/logout").status_code == 200
    assert restarted.get("/api/session").json()["authed"] is False
