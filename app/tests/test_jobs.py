r"""JOBS 持久化测试：不调模型、不花钱，只用临时 SQLite。
运行：cd app && .venv\Scripts\python -m pytest tests -q"""
from __future__ import annotations

import sys
from collections import deque
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import jobs as jobs_mod  # noqa: E402


def _fresh(tmp_path: Path, monkeypatch):
    """每个测试用独立临时库，模拟一次干净启动。"""
    monkeypatch.setattr(jobs_mod, "_DB_PATH", tmp_path / "jobs.db")
    jobs_mod.init_jobs_db()
    return jobs_mod._JobStore()


def test_roundtrip_after_restart(tmp_path: Path, monkeypatch):
    store = _fresh(tmp_path, monkeypatch)
    store["abc"] = {"id": "abc", "status": "running", "stage": "write", "pid": "p1",
                    "started": 100.0, "turns": 3, "usage": {"prompt": 10}}
    store["abc"].update(status="done", ok=True, check_output="OK")

    # 模拟进程重启：内存清空，新 store 从库回填
    revived = jobs_mod._JobStore()
    j = revived.get("abc")
    assert j is not None
    assert j["status"] == "done"
    assert j["ok"] is True
    assert j["turns"] == 3
    assert j["usage"] == {"prompt": 10}
    assert revived["abc"]["id"] == "abc"


def test_direct_setitem_persists(tmp_path: Path, monkeypatch):
    store = _fresh(tmp_path, monkeypatch)
    store["b"] = {"id": "b", "status": "running", "started": 1.0}
    # 批量生产里大量用 job["done"] = i+1 这种直接赋值，也必须落库
    store["b"]["done"] = 2
    store["b"]["status"] = "done"
    revived = jobs_mod._JobStore()
    assert revived["b"]["done"] == 2
    assert revived["b"]["status"] == "done"


def test_events_are_memory_only(tmp_path: Path, monkeypatch):
    store = _fresh(tmp_path, monkeypatch)
    store["c"] = {"id": "c", "status": "running", "started": 1.0}
    store["c"]["events"] = deque([{"a": 1}], maxlen=200)
    assert list(store["c"]["events"]) == [{"a": 1}]
    # deque 不可 JSON 序列化，重启后不该带出来；SSE 对空 events 会首轮退出
    assert "events" not in jobs_mod._JobStore()["c"]


def test_pop_keeps_db_history(tmp_path: Path, monkeypatch):
    store = _fresh(tmp_path, monkeypatch)
    store["d"] = {"id": "d", "status": "done", "started": 1.0}
    store.pop("d", None)     # _prune_jobs 淘汰内存缓存
    assert "d" not in store
    assert jobs_mod._JobStore().get("d")["status"] == "done"


def test_restart_marks_stale_running_as_error(tmp_path: Path, monkeypatch):
    store = _fresh(tmp_path, monkeypatch)
    store["e"] = {"id": "e", "status": "running", "started": 1.0}
    jobs_mod.init_jobs_db()   # 模拟下一次启动
    revived = jobs_mod._JobStore()
    assert revived["e"]["status"] == "error"
    assert "重启" in revived["e"]["error"]
    assert revived["e"]["finished"]


def test_missing_job_still_returns_none(tmp_path: Path, monkeypatch):
    store = _fresh(tmp_path, monkeypatch)
    assert store.get("nope") is None
    assert jobs_mod._JobStore().get("nope") is None


def test_job_status_api_survives_restart(tmp_path: Path, monkeypatch):
    """端到端：进程重启后（main.JOBS 换成全新 store）GET /api/jobs/{jid} 仍返回任务。"""
    from fastapi.testclient import TestClient

    from app import main, web_common

    monkeypatch.setattr(jobs_mod, "_DB_PATH", tmp_path / "jobs.db")
    jobs_mod.init_jobs_db()
    # 上一进程写入
    old = jobs_mod._JobStore()
    old["api-1"] = {"id": "api-1", "status": "done", "stage": "write", "pid": "p1",
                    "started": 1.0, "ok": True, "turns": 2}
    # 新进程：main 里的 JOBS 是空的，只能从库回填
    monkeypatch.setattr(main, "JOBS", jobs_mod._JobStore())
    # 账号体系：先建临时管理员并登录（API 默认需认证）
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import users as user_store
    user_store.create_user("tester", "tester-pass", "admin")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    client = TestClient(main.app)
    assert client.post("/api/login", json={"username": "tester",
                                           "password": "tester-pass"}).status_code == 200
    r = client.get("/api/jobs/api-1")
    assert r.status_code == 200, r.text
    body = r.json()
    assert body["status"] == "done"
    assert body["ok"] is True
    assert body["turns"] == 2
