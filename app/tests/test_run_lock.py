"""阶段运行锁测试：残留自动释放、取消、报错含阶段与开始时间。不调模型、不花钱。
运行：cd app && .venv\\Scripts\\python -m pytest tests -q"""
from __future__ import annotations

import sys
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import main, web_common  # noqa: E402


def _setup(monkeypatch):
    monkeypatch.setattr(web_common, "_LOCKS", {})
    monkeypatch.setattr(web_common, "_LOCK_OWNERS", {})
    monkeypatch.setattr(web_common, "JOBS", {})


def test_busy_error_names_stage_and_start(monkeypatch):
    _setup(monkeypatch)
    web_common.JOBS["j1"] = {"id": "j1", "status": "running", "started": time.time()}
    assert main._acquire_lock("k", "j1", "novel-analyze", "p1") is None
    holder = main._acquire_lock("k", "j2", "develop", "p1")
    assert holder and holder["stage"] == "novel-analyze"
    msg = main._lock_busy_error(holder)
    assert "novel-analyze" in msg and "开始" in msg and "取消运行" in msg
    main._release_lock("k", "j1")


def test_stale_lock_auto_released_when_job_terminal(monkeypatch):
    _setup(monkeypatch)
    web_common.JOBS["j1"] = {"id": "j1", "status": "running", "started": time.time()}
    assert main._acquire_lock("k", "j1", "write", "p1") is None
    web_common.JOBS["j1"]["status"] = "done"          # 线程已结束但锁残留
    assert main._lock_holder("k") is None       # 自动释放
    web_common.JOBS["j2"] = {"id": "j2", "status": "running", "started": time.time()}
    assert main._acquire_lock("k", "j2", "assets", "p1") is None
    main._release_lock("k", "j2")


def test_timeout_lock_auto_released(monkeypatch):
    _setup(monkeypatch)
    web_common.JOBS["j1"] = {"id": "j1", "status": "running", "started": time.time()}
    assert main._acquire_lock("k", "j1", "write", "p1") is None
    web_common._LOCK_OWNERS["k"]["started"] = time.time() - main.LOCK_STALE_SEC - 1
    assert main._lock_holder("k") is None
    assert web_common.JOBS["j1"]["status"] == "error"  # 卡死 job 被收敛


def test_release_only_own_lock(monkeypatch):
    _setup(monkeypatch)
    web_common.JOBS["j1"] = {"id": "j1", "status": "running", "started": time.time()}
    assert main._acquire_lock("k", "j1", "write", "p1") is None
    main._release_lock("k", "someone-else")      # 旧线程不能误放
    assert main._lock_holder("k")["jid"] == "j1"
    main._release_lock("k", "j1")
    assert main._lock_holder("k") is None
