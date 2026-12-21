"""④设定图生成进度（2026-12-16 用户「生成进度没得看」）：批量 job
x/N/当前张/成功失败、单张卡状态、取消未开始、失败继续、余额停批、
刷新恢复（资产接口带 job）、前端进度面板/轮询接线。全部 tmp mock。"""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient
from app.tests._adapter_src import adapter_source

WEB = Path(__file__).resolve().parent.parent / "web"
BASE = "/api/projects/asset_prog/product-drama"
DOC = (
    "## 段 1｜场 1｜客厅 · 开场\n\n"
    "**上传素材**：图 1 = `01_苏晚.jpg`（苏晚）、图 2 = `s1_客厅.jpg`（客厅）、"
    "图 3 = `02_林城.jpg`（林城）\n\n"
    "```text\n分镜1（0-5s）：苏晚走进客厅 图1 图2 图3\n```\n")
_ENSURE_CALLS = []


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import jobs, main, web_common, media, pd_assets, product_drama, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    monkeypatch.setattr(web_common, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"
    root.mkdir()
    monkeypatch.setattr(settings, "projects_root", root)
    monkeypatch.setattr(settings, "app_data_dir", tmp_path / "data")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(jobs, "_DB_PATH", tmp_path / "jobs.db")
    jobs.init_jobs_db()
    main.JOBS.clear()
    # 差异化提示词自动生成是付费文本调用：本文件只测批量进度，
    # 必须 mock 成即时回落（零费用、确定性）。否则每批真调文本
    # 模型约 8s，_wait_batch 超时后后台线程串到下一用例，把
    # 上一批第一张记进下一批 seen，假象为第一张生成两次。
    _ENSURE_CALLS.clear()

    def _fake_ensure(p, ep="EP001", **kw):
        _ENSURE_CALLS.append(ep)
        return {"status": "fallback", "auto": True,
                "note": "测试 mock 回落固定模板"}

    # 4c后 generate_assets 与 ensure_character_prompts 同在 pd_assets
    # 裸名调用，patch 目标须是 pd_assets（patch 转发层无效）
    monkeypatch.setattr(pd_assets, "ensure_character_prompts",
                        _fake_ensure)
    c = TestClient(main.app)
    assert c.post("/api/login", json={"username": "boss",
                                      "password": "boss-pass-1"}).status_code == 200
    r = c.post("/api/projects", json={"id": "asset_prog", "title": "进度测试",
                                      "aspect": "9:16", "target_seconds": 600,
                                      "form": "商品短剧"})
    assert r.status_code == 201, r.text
    ep = root / "asset_prog" / "剧集" / "EP001"
    ep.mkdir(parents=True, exist_ok=True)
    (ep / "视频提示词.md").write_text(DOC, encoding="utf-8")
    return c, tmp_path


def _wait_batch(c, timeout=8):
    deadline = time.time() + timeout
    d = {}
    while time.time() < deadline:
        d = c.get(f"{BASE}/assets").json()
        b = d.get("batch_job") or {}
        if b.get("status") in ("done", "cancelled", "error"):
            return d
        time.sleep(0.05)
    return d


def _fake_image(tmp_path, fail=(), balance=(), gate=None, seen=None):
    def fake(prompt, **kw):
        label = kw.get("anchor_label") or ""
        if seen is not None:
            seen.append(label)
        if gate is not None:
            gate.wait(5)
        if label in balance:
            raise ValueError("火山方舟账户余额不足/已欠费，请充值后重试")
        if label in fail:
            raise ValueError("内容审核未通过")
        out = tmp_path / f"gen_{label}.png"
        out.write_bytes(b"png")
        return {"output_path": str(out), "version": 1}
    return fake


def test_batch_progress_counts_and_refresh_restore(env, monkeypatch):
    c, tmp_path = env
    from app import media
    gate = threading.Event()
    seen = []
    monkeypatch.setattr(media, "run_image",
                        _fake_image(tmp_path, gate=gate, seen=seen))
    r = c.post(f"{BASE}/assets/generate",
               json={"confirm": True, "suite": "api",
                     "provider": "volcengine",
                     "model": "doubao-seedream-5-0-flash-260915"})
    assert r.status_code == 202, r.text
    assert r.json()["total"] == 3
    # 生成中刷新：资产接口带批量进度 + 每卡排队/生成中
    d = {}
    for _ in range(100):
        d = c.get(f"{BASE}/assets").json()
        if (d.get("batch_job") or {}).get("current"):
            break
        time.sleep(0.05)
    b = d["batch_job"]
    assert b["status"] == "running" and b["total"] == 3 and b["done"] == 0
    assert b["current"] and b["model_label"]
    statuses = {a["file"]: (a.get("job") or {}).get("status")
                for a in d["assets"]}
    assert "running" in statuses.values()
    assert "queued" in statuses.values()
    # 重复批量提交拦截
    r2 = c.post(f"{BASE}/assets/generate",
                json={"confirm": True, "suite": "api",
                      "provider": "volcengine",
                      "model": "doubao-seedream-5-0-flash-260915"})
    assert r2.status_code == 409
    gate.set()
    d = _wait_batch(c)
    b = d["batch_job"]
    assert b["status"] == "done" and b["done"] == 3
    assert b["success"] == 3 and b["failed"] == 0
    assert all(a["exists"] for a in d["assets"])
    assert len(seen) == 3


def test_batch_cancel_unstarted(env, monkeypatch):
    c, tmp_path = env
    from app import media
    gate = threading.Event()
    seen = []
    monkeypatch.setattr(media, "run_image",
                        _fake_image(tmp_path, gate=gate, seen=seen))
    r = c.post(f"{BASE}/assets/generate",
               json={"confirm": True, "suite": "api",
                     "provider": "volcengine",
                     "model": "doubao-seedream-5-0-flash-260915"})
    assert r.status_code == 202, r.text
    for _ in range(100):
        d = c.get(f"{BASE}/assets").json()
        if (d.get("batch_job") or {}).get("current"):
            break
        time.sleep(0.05)
    rc = c.post(f"{BASE}/assets/generate/cancel",
                json={"job_id": r.json()["id"]})
    assert rc.status_code == 200 and "未开始" in rc.json()["note"]
    gate.set()
    d = _wait_batch(c)
    b = d["batch_job"]
    assert b["status"] == "cancelled" and b["success"] == 1
    assert len(seen) == 1  # 未开始的不再生成
    cancelled = [a for a in d["assets"]
                 if (a.get("job") or {}).get("status") == "cancelled"]
    assert len(cancelled) == 2


def test_batch_failure_continues_and_balance_stops(env, monkeypatch):
    c, tmp_path = env
    from app import media
    monkeypatch.setattr(media, "run_image",
                        _fake_image(tmp_path, fail=("s1_客厅",)))
    r = c.post(f"{BASE}/assets/generate",
               json={"confirm": True, "suite": "api",
                     "provider": "volcengine",
                     "model": "doubao-seedream-5-0-flash-260915"})
    assert r.status_code == 202, r.text
    d = _wait_batch(c)
    b = d["batch_job"]
    assert b["done"] == 3 and b["success"] == 2 and b["failed"] == 1
    failed = [a for a in d["assets"]
              if (a.get("job") or {}).get("status") == "error"]
    assert len(failed) == 1 and "内容审核" in failed[0]["job"]["error"]


def test_balance_stops_batch(env, monkeypatch):
    c, tmp_path = env
    from app import media
    seen = []
    # 第一张即欠费：后续不再提交
    monkeypatch.setattr(media, "run_image",
                        _fake_image(tmp_path, balance=("01_苏晚", "s1_客厅", "02_林城"),
                                    seen=seen))
    r = c.post(f"{BASE}/assets/generate",
               json={"confirm": True, "suite": "api",
                     "provider": "volcengine",
                     "model": "doubao-seedream-5-0-flash-260915"})
    assert r.status_code == 202, r.text
    d = _wait_batch(c)
    b = d["batch_job"]
    assert b["stopped_reason"] == "balance" and b["failed"] == 1
    assert len(seen) == 1
    assert "余额不足已停止" in b["note"]


def test_single_asset_job_status(env, monkeypatch):
    c, tmp_path = env
    from app import media
    gate = threading.Event()
    monkeypatch.setattr(media, "run_image",
                        _fake_image(tmp_path, gate=gate))
    r = c.post(f"{BASE}/assets/custom",
               json={"kind": "character", "name": "苏晚",
                     "file_id": "01_苏晚.jpg", "prompt": "人物图：苏晚",
                     "confirm": True, "suite": "api",
                     "provider": "volcengine",
                     "model": "doubao-seedream-5-0-flash-260915"})
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "running"
    d = c.get(f"{BASE}/assets").json()
    hit = next(a for a in d["assets"] if a["file"] == "01_苏晚.jpg")
    assert hit["job"]["status"] == "running"
    assert hit["job"]["model_label"]
    gate.set()
    for _ in range(100):
        d = c.get(f"{BASE}/assets").json()
        hit = next(a for a in d["assets"] if a["file"] == "01_苏晚.jpg")
        if hit["exists"] and hit["job"]["status"] == "done":
            break
        time.sleep(0.05)
    assert hit["exists"] and hit["job"]["status"] == "done"


def test_confirm_gate_not_bypassed(env, monkeypatch):
    c, tmp_path = env
    from app import media
    monkeypatch.setattr(media, "run_image",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("未确认不应计费生成")))
    r = c.post(f"{BASE}/assets/generate",
               json={"confirm": False, "suite": "api",
                     "provider": "volcengine",
                     "model": "doubao-seedream-5-0-flash-260915"})
    assert r.status_code == 400 and "confirm" in r.json()["detail"]


def test_batch_ensure_once_and_each_asset_generated_once(env, monkeypatch):
    """整批差异化只尝试一次：回落后不逐张重试付费文本调用，
    每张设定图只生成一次（防重复扣费）。"""
    c, tmp_path = env
    from app import media
    seen = []
    monkeypatch.setattr(media, "run_image",
                        _fake_image(tmp_path, seen=seen))
    r = c.post(f"{BASE}/assets/generate",
               json={"confirm": True, "suite": "api",
                     "provider": "volcengine",
                     "model": "doubao-seedream-5-0-flash-260915"})
    assert r.status_code == 202, r.text
    assert r.json()["total"] == 3
    d = _wait_batch(c)
    b = d["batch_job"]
    assert b["status"] == "done" and b["success"] == 3
    assert sorted(seen) == ["01_苏晚", "02_林城", "s1_客厅"]
    assert len(seen) == len(set(seen))
    assert len(_ENSURE_CALLS) == 1


def test_batch_duplicate_todo_generated_once(env, monkeypatch):
    """todo 重复条目只排一张：child job 不被覆盖、同一文件
    不重复生成不重复扣费。"""
    c, tmp_path = env
    from app import main, web_common, media, product_drama
    from app.config import settings
    from app.project import Project
    seen = []
    monkeypatch.setattr(media, "run_image",
                        _fake_image(tmp_path, seen=seen))
    p = Project(settings.projects_root / "asset_prog")
    status = product_drama.assets_status(p, "EP001")
    todo = status["missing"] + [status["missing"][0]]
    job = main._start_asset_batch(
        "asset_prog", "EP001", todo, suite="api",
        provider="volcengine",
        model="doubao-seedream-5-0-flash-260915",
        confirm=True, status=status)
    assert job["total"] == 3
    d = _wait_batch(c)
    b = d["batch_job"]
    assert b["status"] == "done" and b["success"] == 3
    assert len(seen) == 3 and len(set(seen)) == 3
    assert len(_ENSURE_CALLS) == 1


def test_frontend_progress_wiring():
    adapter = adapter_source()
    for token in ("批量生成缺图（", "assetProgressHtml", "data-asset-progress",
                  "data-asset-status", "assetPollIfRunning", "bindAssetCancel",
                  "取消批量生成", "当前：", "已用时", "重试生成",
                  "assets/generate/cancel", "不要重复提交",
                  "updateAssetCards", "refreshAssetCards", "data-asset-card",
                  "data-asset-thumb", "data-asset-meta", "data-asset-count"):
        assert token in adapter, token
    # 闪烁修复：轮询状态变化只增量更新卡片，不整页 refresh/滚动恢复
    poll = adapter.split("const assetPollIfRunning", 1)[1].split("};", 1)[0]
    assert "updateAssetCards(fresh" in poll
    assert "await refresh()" not in poll
    assert "scrollTo" not in poll
