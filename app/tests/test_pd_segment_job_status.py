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
from app.tests._adapter_src import adapter_source

WEB = Path(__file__).resolve().parent.parent / "web"
BASE = "/api/projects/seg_job/product-drama"


@pytest.fixture()
def env(tmp_path, monkeypatch):
    monkeypatch.setenv("AIVIDEO_USERS_FILE", str(tmp_path / "users.json"))
    from app import jobs, main, web_common, media, users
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
    from app import pd_video, product_drama as pd
    release = threading.Event()

    def fake_run(p, ep, index, *, model, resolution="720P", instruction="",
                 prompt_override=None, progress_cb=None):
        if progress_cb:
            progress_cb(phase="polling", provider_task_id="task_abc",
                        provider_status="processing")
        release.wait(5)
        return {"version": 1, "cost": 2.13, "path": "x.mp4"}

    monkeypatch.setattr(pd_video, "run_segment_api", fake_run)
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
    from app import pd_video, product_drama as pd

    def fake_run(p, ep, index, *, model, resolution="720P", instruction="",
                 prompt_override=None, progress_cb=None):
        raise ValueError("Ciyuan 视频任务失败（积分自动退）: 内容审核未通过")

    monkeypatch.setattr(pd_video, "run_segment_api", fake_run)
    r = c.post(f"{BASE}/segments/1/generate", json={"confirm": True})
    assert r.status_code == 202, r.text
    assert _wait_job(c, r.json()["id"])["status"] == "error"
    d = c.get(f"{BASE}/segments").json()
    job = d["segments"][0]["job"]
    assert job["status"] == "error" and "内容审核未通过" in job["error"]
    assert d["running_segments"] == []


def test_batch_child_jobs_and_progress(env, monkeypatch):
    c = env
    from app import pd_video, product_drama as pd
    seen = []

    def fake_run(p, ep, index, *, model, resolution="720P", instruction="",
                 prompt_override=None, progress_cb=None):
        seen.append(index)
        if progress_cb:
            progress_cb(phase="polling", provider_task_id=f"t{index}",
                        provider_status="processing")
        return {"version": 1, "cost": 2.13, "path": "x.mp4"}

    monkeypatch.setattr(pd_video, "run_segment_api", fake_run)
    r = c.post(f"{BASE}/segments/generate-all", json={"confirm": True})
    assert r.status_code == 202, r.text
    batch = _wait_job(c, r.json()["id"])
    assert batch["status"] == "done" and batch["done"] == batch["total"]
    assert sorted(seen) == list(range(1, batch["total"] + 1))  # 并发10完成顺序不定
    d = c.get(f"{BASE}/segments").json()
    assert d["batch_job"]["status"] == "done"
    assert d["batch_job"]["done"] == d["batch_job"]["total"]
    assert all(s["job"]["status"] == "done" for s in d["segments"])
    assert d["running_segments"] == []


def test_frontend_segment_status_wiring():
    js = adapter_source()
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
    from app import main, pd_video, web_common, product_drama as pd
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
    monkeypatch.setattr(pd_video, "run_segment_api",
                        lambda *a, **k: {"version": 1, "cost": 2.13})
    r = c.post(f"{BASE}/segments/1/generate", json={"confirm": True})
    assert r.status_code == 202, r.text
    assert _wait_job(c, r.json()["id"])["status"] == "done"


def test_init_preserves_recoverable_and_recovery_polls(env, monkeypatch):
    """重启不标失败已提交段；恢复只轮询平台任务并登记版本，不重提。"""
    c = env
    from app import jobs, main, pd_video, web_common, product_drama as pd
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

    monkeypatch.setattr("app.pd_video.poll_ciyuan_video", fake_poll)
    main._recover_segment_jobs()
    job = _wait_job(c, "SEG-recover1")
    assert job["status"] == "done" and job["result"]["recovered"] is True
    d = c.get(f"{BASE}/segments").json()
    assert d["segments"][0]["versions"], "恢复成片应登记为段版本"


def test_failed_refund_pending_state(env, monkeypatch):
    c = env
    from app import pd_video, product_drama as pd

    def fake_run(p, ep, index, *, model, resolution="720P", instruction="",
                 prompt_override=None, progress_cb=None):
        progress_cb(phase="failed", provider_task_id="task_f",
                    provider_status="failed", refunded=None)
        raise ValueError("Ciyuan 视频任务失败（积分自动退 refunded=None）: 审核未通过")

    monkeypatch.setattr(pd_video, "run_segment_api", fake_run)
    r = c.post(f"{BASE}/segments/1/generate", json={"confirm": True})
    assert _wait_job(c, r.json()["id"])["status"] == "error"
    d = c.get(f"{BASE}/segments").json()
    assert d["segments"][0]["job"]["charge_state"] == "refund_pending"


def test_poll_ciyuan_success_result_field(tmp_path):
    """实测平台终态 success + result URL（非文档 completed/result_url）。"""
    from app import pd_video, product_drama as pd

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


# ---- 2026-12-16 Ciyuan 官方文档口径：轮询重试/恢复下载/熔断/批次取消 ----

class _Resp:
    def __init__(self, status_code=200, data=None, headers=None,
                 content=b"mp4bytes"):
        self.status_code = status_code
        self._data = data or {}
        self.headers = headers or {}
        self.content = content
        self.text = str(self._data)

    def raise_for_status(self):
        if self.status_code >= 400:
            raise RuntimeError(f"HTTP {self.status_code}")

    def json(self):
        return self._data


def test_poll_ciyuan_404_retry_alternate_tasks_path(tmp_path, monkeypatch):
    """404/502 抖动重试，404 交替试 /tasks 等价路径，最终 success 下载。"""
    from app import pd_video, product_drama as pd
    from app.config import settings
    monkeypatch.setattr(settings, "ciyuanart_api_key", "test-key")
    monkeypatch.setattr(settings, "ciyuanart_base_url",
                        "https://ciyuanart.im/v1")
    calls = []

    class Client:
        def get(self, url, headers=None):
            calls.append(url)
            if url.endswith("/videos/task_r"):
                return _Resp(404)
            if url.endswith("/tasks/task_r"):
                return _Resp(502)
            if url.endswith("/videos/task_r2"):
                pass
            if "example.com" in url:
                return _Resp(200)
            return _Resp(200, {"status": "success",
                               "result": "https://example.com/v.mp4"})

    # 第3次轮询回到 /videos 需 success：用计数客户端
    seq = [_Resp(404), _Resp(502),
           _Resp(200, {"status": "completed",
                       "result_url": "https://example.com/v.mp4"}),
           _Resp(200)]

    class SeqClient:
        def get(self, url, headers=None):
            calls.append(url)
            return seq.pop(0)

    out = tmp_path / "SEG-01_v1.mp4"
    res = pd.poll_ciyuan_video(SeqClient(), "task_r", out,
                               interval_sec=0, _sleep=lambda x: None)
    assert res["task_id"] == "task_r" and out.read_bytes() == b"mp4bytes"
    assert calls[0].endswith("/v1/videos/task_r")
    assert calls[1].endswith("/v1/tasks/task_r")  # 等价路径交替
    assert calls[2].endswith("/v1/videos/task_r")


def test_poll_ciyuan_failed_refund_header(tmp_path, monkeypatch):
    """failed 终态读退款响应头并挂到异常上落库。"""
    from app import pd_video, product_drama as pd
    from app.config import settings
    monkeypatch.setattr(settings, "ciyuanart_api_key", "test-key")

    class Client:
        def get(self, url, headers=None):
            return _Resp(200, {"status": "failed", "error": "审核未通过"},
                         headers={"X-Vozeb-Pro-Points-Refunded": "2.16"})

    with pytest.raises(ValueError) as ei:
        pd.poll_ciyuan_video(Client(), "task_f", tmp_path / "o.mp4",
                             interval_sec=0, _sleep=lambda x: None)
    assert getattr(ei.value, "refunded", None) == "2.16"


def test_poll_ciyuan_unknown_after_retry_window(tmp_path, monkeypatch):
    """重试窗口内一直 404：标已扣费状态不明（拦截重生），不标可重生。"""
    from app import pd_video, product_drama as pd
    from app.config import settings
    monkeypatch.setattr(settings, "ciyuanart_api_key", "test-key")
    clock = [0.0]

    class Client:
        def get(self, url, headers=None):
            return _Resp(404)

    with pytest.raises(pd.CiyuanPollUnknownError) as ei:
        pd.poll_ciyuan_video(
            Client(), "task_u", tmp_path / "o.mp4", retry_window_sec=30,
            interval_sec=15, _sleep=lambda x: clock.__setitem__(0, clock[0] + x),
            _now=lambda: clock[0])
    assert ei.value.charged_unknown and ei.value.task_id == "task_u"
    assert "不要重新生成" in str(ei.value)


def test_batch_transient_circuit_breaker(env, monkeypatch):
    """连续3段提交404/502熔断停批，剩余未提交未计费。"""
    c = env
    from app import pd_video, product_drama as pd
    seen = []

    def fake_run(p, ep, index, *, model, resolution="720P", instruction="",
                 prompt_override=None, progress_cb=None):
        seen.append(index)
        raise pd.CiyuanTransientError("Ciyuan 提交失败 HTTP 404", 404)

    # 夹具 DOC 只有 2 段，扩到 12 段验证并发10首窗熔断后剩余段不提交
    from app.config import settings
    from tests.test_product_drama_segments import DOC as _DOC
    body = "**上传素材**" + _DOC.split("## 段 2", 1)[1].split("**上传素材**", 1)[1]
    extra = "".join(f"\n## 段 {i}｜场 1｜街道 · 段{i}\n"
                    + body.replace("好用", f"好用第{i}次")
                    for i in range(3, 13))
    ep_doc = (settings.projects_root / "seg_job" / "剧集" / "EP001"
              / "视频提示词.md")
    ep_doc.write_text(_DOC + extra, encoding="utf-8")
    monkeypatch.setattr(pd_video, "run_segment_api", fake_run)
    r = c.post(f"{BASE}/segments/generate-all", json={"confirm": True})
    assert r.status_code == 202, r.text
    batch = _wait_job(c, r.json()["id"])
    assert sorted(seen) == list(range(1, 11)), "并发10首窗全连败熔断，后续段不提交"
    assert batch["stopped_reason"] == "provider_transient"
    d = c.get(f"{BASE}/segments").json()
    rest = [s for s in d["segments"] if s["index"] > 10]
    assert rest and all(s["job"]["status"] == "cancelled" for s in rest)
    assert all("未提交未计费" in s["job"]["error"] for s in rest)


def test_batch_cancel_queued_not_submitted(env, monkeypatch):
    """取消批次（并发10）：排队段立刻取消未计费不再提交，在途10段
    跑完批次停，取消后可一键续跑剩余。"""
    c = env
    from app import pd_video, product_drama as pd
    seen = []
    release = threading.Event()

    def fake_run(p, ep, index, *, model, resolution="720P", instruction="",
                 prompt_override=None, progress_cb=None):
        seen.append(index)
        if not release.is_set():
            release.wait(5)
        return {"version": 1, "cost": 2.13, "path": "x.mp4"}

    # 扩到12段：并发10在途段1-10，段11-12排队可取消
    from app.config import settings
    from tests.test_product_drama_segments import DOC as _DOC
    body = "**上传素材**" + _DOC.split("## 段 2", 1)[1].split("**上传素材**", 1)[1]
    extra = "".join(f"\n## 段 {i}｜场 1｜街道 · 段{i}\n"
                    + body.replace("好用", f"好用第{i}次")
                    for i in range(3, 13))
    (settings.projects_root / "seg_job" / "剧集" / "EP001"
     / "视频提示词.md").write_text(_DOC + extra, encoding="utf-8")
    monkeypatch.setattr(pd_video, "run_segment_api", fake_run)
    r = c.post(f"{BASE}/segments/generate-all", json={"confirm": True})
    assert r.status_code == 202, r.text
    bid = r.json()["id"]
    for _ in range(100):
        if len(seen) >= 10:
            break
        time.sleep(0.05)
    assert sorted(seen) == list(range(1, 11))
    d = c.get(f"{BASE}/segments").json()
    assert d["batch_job"]["concurrency"] == 10
    assert d["batch_job"]["running_segments"] == list(range(1, 11))
    assert d["batch_job"]["queued_count"] == d["batch_job"]["total"] - 10
    rc = c.post(f"{BASE}/segments/generate-all/cancel", json={})
    assert rc.status_code == 200, rc.text
    assert rc.json()["cancelled_segments"] == list(range(11, d["batch_job"]["total"] + 1))
    d = c.get(f"{BASE}/segments").json()
    queued = [s for s in d["segments"] if s["index"] > 10]
    assert all(s["job"]["status"] == "cancelled" for s in queued)
    assert all(s["job"]["elapsed_seconds"] == 0 for s in queued)
    release.set()
    batch = _wait_job(c, bid)
    assert batch["stopped_reason"] == "cancelled"
    assert sorted(seen) == list(range(1, 11)), "取消后排队段不得再提交"
    # 取消后可一键续跑剩余（段1 已有 job done 但无版本登记，
    # only_missing 仍会包含段1，这里只验证能再次提交不 409）
    r2 = c.post(f"{BASE}/segments/generate-all", json={"confirm": True})
    assert r2.status_code == 202, r2.text
    _wait_job(c, r2.json()["id"])


def test_recover_provider_download(env, monkeypatch):
    """失败卡按平台任务号恢复下载：只查询登记，不重新提交计费。"""
    c = env
    from app import main, pd_video, web_common, product_drama as pd
    main.JOBS["SEG-failed1"] = {
        "id": "SEG-failed1", "kind": "segment_produce", "stage": "produce",
        "episode": "EP001", "status": "error", "started": time.time() - 600,
        "pid": "seg_job", "segment": 1, "model": "seedance-2.5",
        "resolution": "480P", "cost": 2.13, "phase": "polling",
        "provider_task_id": "XM-old-task",
        "error": "HTTPStatusError: 404"}
    d = c.get(f"{BASE}/segments").json()
    assert d["segments"][0]["job"]["provider_task_id"] == "XM-old-task"
    seen = {}

    def fake_resume(p, ep, index, *, model, provider_task_id,
                    resolution=None, progress_cb=None, select_version=True):
        seen.update(task=provider_task_id, index=index,
                    select=select_version)
        return {"index": index, "version": 1, "recovered": True}

    monkeypatch.setattr(pd_video, "resume_segment_api", fake_resume)
    r = c.post(f"{BASE}/segments/1/recover-provider", json={})
    assert r.status_code == 202, r.text
    job = _wait_job(c, r.json()["id"])
    assert job["status"] == "done" and seen["task"] == "XM-old-task"
    # 无任务号段恢复应 400 明示
    r2 = c.post(f"{BASE}/segments/2/recover-provider", json={})
    assert r2.status_code == 400


def test_frontend_recover_cancel_wiring():
    js = adapter_source()
    assert "按平台任务号恢复下载" in js and "recover-provider" in js
    assert "取消批次" in js and "generate-all/cancel" in js
    assert "排队中（未提交未扣费，等待提交）" in js
    assert "segJobRecoverable" in js
    # 轮询增量更新不重置筛选/滚动/展开/视频
    assert "segPatchInPlace" in js and "segCaptureUi" in js
    assert "segRestoreUi" in js and "data-seg-counts" in js
    assert "不重置筛选" in js
