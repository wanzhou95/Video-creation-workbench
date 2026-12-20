"""新账号回归：空项目列表不误报后端未连接、切账号不残留上一账号创作卡片、记录隔离。"""
from pathlib import Path

from app import create_video
from app.tests._adapter_src import adapter_source

ROOT = Path(__file__).resolve().parents[2]
ADAPTER = adapter_source()


def test_empty_project_list_is_not_backend_down():
    # 新账号 /api/projects 返回 [] 是正常响应，fetchAll 不能 return null 触发红条
    assert "if (!list.length) return null" not in ADAPTER
    assert "空项目列表（新账号）是后端正常响应不是断连" in ADAPTER
    # URL 里残留上一账号的 pid 时清掉，走无项目状态而非 404 误报
    assert "if (PID && !list.some(p => p.id === PID)) PID = null" in ADAPTER


def test_account_switch_repaints_creation_records():
    # 登录成功后按当前账号重拉创作记录；登出即清卡片
    assert "cvPaintRecords();   // 切账号后按当前账号重拉创作记录" in ADAPTER
    assert "登出即清创作卡片" in ADAPTER


def test_creation_records_isolated_by_owner(monkeypatch):
    recs = [
        {"id": "CI-a", "kind": "image", "owner": "wanzhou", "model": "volcengine",
         "status": "succeeded", "created_at": 2},
        {"id": "CI-b", "kind": "image", "owner": "user1", "model": "muse",
         "status": "succeeded", "created_at": 1},
    ]
    monkeypatch.setattr(create_video, "_load", lambda: [dict(r) for r in recs])
    monkeypatch.setattr(create_video, "_save", lambda records: None)
    mine = create_video.list_records({"username": "user1", "role": "user"})
    assert [r["id"] for r in mine] == ["CI-b"]   # 新账号看不到管理员的橘猫图
    admin = create_video.list_records({"username": "wanzhou", "role": "admin"})
    assert {r["id"] for r in admin} == {"CI-a", "CI-b"}
