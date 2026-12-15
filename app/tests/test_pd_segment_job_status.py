"""⑤单段生成状态显示（2026-12-16 用户「点了生成本段，看不到状态」）：
段接口带 job 状态（生成中/排队/失败）、重复提交 409 拦截、批量子 job
排队→生成→完成、失败原因透传、前端轮询与禁用接线。全部 tmp mock，
不真实计费生成。"""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest
from fastapi.testclient import TestClient
from tests.test_product_drama_segments import DOC

WEB = Path(__file__).resolve().parent.parent / "web"
BASE = "/api/projects/seg_job/product-drama"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import jobs, main, media, users
    from app.config import settings
    users.create_user("boss", "boss-pass-1", "admin")
    monkeypatch.setattr(main, "_SESSIONS_FILE", tmp_path / "sessions.json")
    root = tmp_path / "projects"
    root.mkdir()
    monkeypatch.setattr(settings, "projects_root", root)
    monkeypatch.setattr(settings, "app_data_dir", tmp_path / "data")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(jobs, "_DB_PATH", tmp_path / "jobs.db")
    jobs.init_jobs_db()
    main.JOBS.clear()
    c = TestClient(main.app)
    assert c.post("/api/login", json={"username": "boss",
                                      "password": "boss-pass-1"}).status_code == 200
    r = c.post("/api/projects", json={"id": "seg_job", "title": "段状态测试",
                                      "aspect": "9:16", "target_seconds": 600,
                                      "form": "商品短剧"})
    assert r.status_code == 201, r.text
    ep = root / "seg_job" / "剧集" / "EP001"
    ep.mkdir(parents=True, exist_ok=True)
    (ep / "视频提示词.md").write_text(DOC, encoding="utf-8")
    home = ep / "设定图"
    home.mkdir(exist_ok=True)
    for f in ("s1_街道.jpg", "01_小林.jpg", "_ref_product.png"):
        (home / f).write_bytes(b"\xff\xd8fake")
    assert c.put(f"{BASE}/settings",
                 json={"target_model": "seedance-2.5",
                       "resolution": "480P"}).status_code == 200
    return c


def _wait_job(c, jid, timeout=5):
    deadline = time.time() + timeout
    job = {}
    while time.time() < deadline:
        job = c.get(f"/api/jobs/{jid}").json()
        if job.get("status") in ("done", "error", "cancelled"):
            return job
        time.sleep(0.05)
    return job


def test_running_job_visible_and_duplicate_blocked(env, monkeypatch):
    c = env
    from app import product_drama as pd
    release = threading.Event()

    def fake_run(p, ep, index, *, model, resolution="720P", instruction="",
                 progress_cb=None):
        if progress_cb:
            progress_cb(phase="polling", provider_task_id="task_abc",
                        provider_status="processing")
        release.wait(5)
        return {"version": 1, "cost": 2.13, "path": "x.mp4"}

    monkeypatch.setattr(pd, "run_segment_api", fake_run)
    r = c.post(f"{BASE}/segments/1/generate", json={"confirm": True})
    assert r.status_code == 202, r.text
    jid = r.json()["id"]
    # 生成中：段接口带 job（刷新恢复显示），不再误显未生成
    for _ in range(100):
        d = c.get(f"{BASE}/segments").json()
        if (d["segments"][0].get("job") or {}).get("provider_task_id"):
            break
        time.sleep(0.05)
    job = d["segments"][0]["job"]
    assert job["id"] == jid and job["status"] == "running"
    assert job["model"] == "seedance-2.5" and job["resolution"] == "480P"
    assert job["phase"] == "polling"
    assert job["provider_task_id"] == "task_abc"
    assert job["provider_status"] == "processing"
    assert d["running_segments"] == [1]
    # 重复提交拦截（单段与一键全部），不重复扣费
    r2 = c.post(f"{BASE}/segments/1/generate", json={"confirm": True})
    assert r2.status_code == 409 and "不要重复提交" in r2.json()["detail"]
    r3 = c.post(f"{BASE}/segments/generate-all", json={"confirm": True})
    assert r3.status_code == 409 and "不要重复提交" in r3.json()["detail"]
    release.set()
    assert _wait_job(c, jid)["status"] == "done"
    d = c.get(f"{BASE}/segments").json()
    assert d["segments"][0]["job"]["status"] == "done"
    assert d["running_segments"] == []


def test_failed_job_error_visible(env, monkeypatch):
    c = env
    from app import product_drama as pd

    def fake_run(p, ep, index, *, model, resolution="720P", instruction="",
                 progress_cb=None):
        raise ValueError("Ciyuan 视频任务失败（积分自动退）: 内容审核未通过")

    monkeypatch.setattr(pd, "run_segment_api", fake_run)
    r = c.post(f"{BASE}/segments/1/generate", json={"confirm": True})
    assert r.status_code == 202, r.text
    assert _wait_job(c, r.json()["id"])["status"] == "error"
    d = c.get(f"{BASE}/segments").json()
    job = d["segments"][0]["job"]
    assert job["status"] == "error" and "内容审核未通过" in job["error"]
    assert d["running_segments"] == []


def test_batch_child_jobs_and_progress(env, monkeypatch):
    c = env
    from app import product_drama as pd
    seen = []

    def fake_run(p, ep, index, *, model, resolution="720P", instruction="",
                 progress_cb=None):
        seen.append(index)
        if progress_cb:
            progress_cb(phase="polling", provider_task_id=f"t{index}",
                        provider_status="processing")
        return {"version": 1, "cost": 2.13, "path": "x.mp4"}

    monkeypatch.setattr(pd, "run_segment_api", fake_run)
    r = c.post(f"{BASE}/segments/generate-all", json={"confirm": True})
    assert r.status_code == 202, r.text
    batch = _wait_job(c, r.json()["id"])
    assert batch["status"] == "done" and batch["done"] == batch["total"]
    assert seen == list(range(1, batch["total"] + 1))
    d = c.get(f"{BASE}/segments").json()
    assert d["batch_job"]["status"] == "done"
    assert d["batch_job"]["done"] == d["batch_job"]["total"]
    assert all(s["job"]["status"] == "done" for s in d["segments"])
    assert d["running_segments"] == []


def test_frontend_segment_status_wiring():
    js = (WEB / "adapter.js").read_text(encoding="utf-8")
    assert "segPollIfRunning" in js and "segJobActive" in js
    assert "已扣费生成中" in js and "恢复轮询中" in js and "已扣费状态不明" in js and "不要重复点生成" in js
    assert "生成失败：" in js and "批量生成中" in js
    assert "segPollIfRunning(d, () => reload()," in js
    assert "segPollIfRunning(sd, () => openNodeWorkbench()," in js
    # 轮询增量更新不整页闪：状态签名不变只改段卡文字
    assert "segStateSig" in js and "data-seg-status" in js
    assert "不整页重渲染" in js
    assert "稍后刷新看结果" not in js


def test_unknown_charge_blocks_until_resolved(env, monkeypatch):
    """旧版重启中断且无平台 id：已扣费状态不明，禁止重提，核对后解除。"""
    c = env
    from app import main, product_drama as pd
    main.JOBS["SEG-unknown1"] = {
        "id": "SEG-unknown1", "kind": "segment_produce", "stage": "produce",
        "episode": "EP001", "status": "error", "started": time.time() - 600,
        "pid": "seg_job", "segment": 1, "model": "seedance-2.5",
        "resolution": "480P", "cost": 2.13,
        "error": "服务重启导致任务中断（原进程未正常结束）"}
    d = c.get(f"{BASE}/segments").json()
    assert d["segments"][0]["job"]["charge_state"] == "unknown"
    assert d["unknown_segments"] == [1]
    r = c.post(f"{BASE}/segments/1/generate", json={"confirm": True})
    assert r.status_code == 409 and "二次扣费" in r.json()["detail"]
    r = c.post(f"{BASE}/segments/generate-all", json={"confirm": True})
    assert r.status_code == 409
    # 未确认核对不能解除
    r = c.post(f"{BASE}/segments/1/resolve-unknown", json={})
    assert r.status_code == 400
    r = c.post(f"{BASE}/segments/1/resolve-unknown",
               json={"confirm_checked": True})
    assert r.status_code == 200, r.text
    monkeypatch.setattr(pd, "run_segment_api",
                        lambda *a, **k: {"version": 1, "cost": 2.13})
    r = c.post(f"{BASE}/segments/1/generate", json={"confirm": True})
    assert r.status_code == 202, r.text
    assert _wait_job(c, r.json()["id"])["status"] == "done"


def test_init_preserves_recoverable_and_recovery_polls(env, monkeypatch):
    """重启不标失败已提交段；恢复只轮询平台任务并登记版本，不重提。"""
    c = env
    from app import jobs, main, product_drama as pd
    main.JOBS["SEG-recover1"] = {
        "id": "SEG-recover1", "kind": "segment_produce", "stage": "produce",
        "episode": "EP001", "status": "running", "started": time.time() - 300,
        "pid": "seg_job", "segment": 1, "model": "seedance-2.5",
        "resolution": "480P", "cost": 2.13, "phase": "polling",
        "provider_task_id": "task_xyz", "cost_points": "2.13"}
    jobs.init_jobs_db()   # 模拟重启
    job = jobs.list_jobs("seg_job", kinds=("segment_produce",))[0]
    assert job["status"] == "running" and job["phase"] == "recovering"
    d = c.get(f"{BASE}/segments").json()
    assert d["segments"][0]["job"]["charge_state"] == "recovering"

    def fake_poll(client, task_id, out, progress_cb=None):
        assert task_id == "task_xyz"
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"\x00\x00\x00\x18ftypmp42fake")
        return {"task_id": task_id}

    monkeypatch.setattr(pd, "poll_ciyuan_video", fake_poll)
    main._recover_segment_jobs()
    job = _wait_job(c, "SEG-recover1")
    assert job["status"] == "done" and job["result"]["recovered"] is True
    d = c.get(f"{BASE}/segments").json()
    assert d["segments"][0]["versions"], "恢复成片应登记为段版本"


def test_failed_refund_pending_state(env, monkeypatch):
    c = env
    from app import product_drama as pd

    def fake_run(p, ep, index, *, model, resolution="720P", instruction="",
                 progress_cb=None):
        progress_cb(phase="failed", provider_task_id="task_f",
                    provider_status="failed", refunded=None)
        raise ValueError("Ciyuan 视频任务失败（积分自动退 refunded=None）: 审核未通过")

    monkeypatch.setattr(pd, "run_segment_api", fake_run)
    r = c.post(f"{BASE}/segments/1/generate", json={"confirm": True})
    assert _wait_job(c, r.json()["id"])["status"] == "error"
    d = c.get(f"{BASE}/segments").json()
    assert d["segments"][0]["job"]["charge_state"] == "refund_pending"


def test_poll_ciyuan_success_result_field(tmp_path):
    """实测平台终态 success + result URL（非文档 completed/result_url）。"""
    from app import product_drama as pd

    class Resp:
        status_code = 200
        headers = {}
        content = b"mp4bytes"

        def __init__(self, data=None):
            self._data = data or {}

        def raise_for_status(self):
            pass

        def json(self):
            return self._data

    class Client:
        def get(self, url, headers=None):
            if url.endswith("/videos/task_s"):
                return Resp({"status": "success",
                             "result": "https://example.com/v.mp4"})
            return Resp()

    out = tmp_path / "SEG-02_v1.mp4"
    res = pd.poll_ciyuan_video(Client(), "task_s", out)
    assert res["task_id"] == "task_s" and out.read_bytes() == b"mp4bytes"
