"""视频生成并发10（2026-12-17 用户定版试）：上限/补位/错峰/取消/熔断/
余额停批/失败继续。全部 mock，不真实计费。"""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import video_concurrency as vc
from app.tests._adapter_src import adapter_source

WEB = Path(__file__).resolve().parent.parent / "web"


def test_concurrency_cap10_and_refill():
    started, lock = [], threading.Lock()
    release = {i: threading.Event() for i in range(20)}
    active = {"n": 0, "max": 0}

    def worker(i):
        with lock:
            started.append(i)
            active["n"] += 1
            active["max"] = max(active["max"], active["n"])
        release[i].wait(5)
        with lock:
            active["n"] -= 1
        return {"ok": True}

    result = {}
    t = threading.Thread(target=lambda: result.update(
        vc.run_batch(list(range(20)), worker, stagger=0)))
    t.start()
    deadline = time.time() + 5
    while len(started) < 10 and time.time() < deadline:
        time.sleep(0.02)
    assert sorted(started) == list(range(10)), "同时最多10段"
    time.sleep(0.2)
    assert len(started) == 10, "未完成不补位超10"
    release[0].set()  # 完成一个补一个
    deadline = time.time() + 5
    while len(started) < 11 and time.time() < deadline:
        time.sleep(0.02)
    assert len(started) == 11
    for e in release.values():
        e.set()
    t.join(5)
    assert active["max"] == 10
    assert result["completed"] == 20 and not result["not_started"]


def test_submit_stagger():
    times = []

    def worker(i):
        times.append(time.monotonic())
        return {"ok": True}

    vc.run_batch([1, 2, 3], worker, stagger=0.2)
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert all(g >= 0.18 for g in gaps), gaps
    assert vc.VIDEO_CONCURRENCY == 10
    assert vc.SUBMIT_STAGGER_SECONDS == 5.0
    assert vc.SUBMIT_RATE_PER_MINUTE == 12


def test_transient_circuit_breaker_no_extra_submit():
    seen = []

    def worker(i):
        seen.append(i)
        return {"ok": False, "transient": True, "error": "404"}

    r = vc.run_batch(list(range(14)), worker, stagger=0)
    assert sorted(seen) == list(range(10)), "首窗10段全瞬时失败熔断后不再提交"
    assert r["stopped_reason"] == "provider_transient"
    assert r["not_started"] == [10, 11, 12, 13]


def test_balance_stops_and_failure_continues():
    seen = []

    def worker(i):
        seen.append(i)
        if i == 0:
            return {"ok": False, "error": "内容审核"}  # 普通失败继续
        if i == 3:
            return {"ok": False, "balance": True, "error": "余额不足"}
        return {"ok": True}

    r = vc.run_batch(list(range(8)), worker, stagger=0)
    assert r["stopped_reason"] == "balance"
    assert 1 in seen and 2 in seen, "普通失败不阻断其余段"
    assert all(i not in seen for i in r["not_started"])


def test_cancel_stops_new_submits_inflight_finish():
    started, release = [], threading.Event()
    cancel = threading.Event()

    def worker(i):
        started.append(i)
        release.wait(5)
        return {"ok": True}

    result = {}
    t = threading.Thread(target=lambda: result.update(vc.run_batch(
        list(range(20)), worker, stagger=0,
        should_stop=lambda: "cancelled" if cancel.is_set() else "")))
    t.start()
    deadline = time.time() + 5
    while len(started) < 10 and time.time() < deadline:
        time.sleep(0.02)
    cancel.set()
    release.set()
    t.join(5)
    assert sorted(started) == list(range(10)), "取消后排队段不再提交"
    assert result["completed"] == 10, "在途10段完成"
    assert result["stopped_reason"] == "cancelled"
    assert result["not_started"] == list(range(10, 20))


def test_success_resets_transient_count():
    outcomes = {0: {"ok": False, "transient": True},
                1: {"ok": False, "transient": True},
                2: {"ok": True}, 3: {"ok": False, "transient": True},
                4: {"ok": False, "transient": True}, 5: {"ok": True}}
    r = vc.run_batch(list(range(6)), lambda i: outcomes[i], stagger=0)
    assert r["completed"] == 6 and not r["stopped_reason"]


def test_frontend_batch_concurrency_wiring():
    js = adapter_source()
    assert "批量生成中（并发" in js
    assert "生成中段" in js and "排队" in js
    assert "批次取消中（在途段完成后停）" in js


def test_ciyuan_poll_params_user_spec():
    """用户定版：并发10、提交12次/分匀速、延迟首查150秒、
    之后每任务40秒轮询（轮询不按 15 次/分额度节流）。"""
    assert vc.VIDEO_CONCURRENCY == 10
    assert vc.SUBMIT_RATE_PER_MINUTE == 12
    assert vc.CIYUAN_POLL_INTERVAL_SECONDS == 40
    assert vc.CIYUAN_FIRST_POLL_DELAY_SECONDS == 150


def test_ciyuan_delayed_first_poll(tmp_path):
    """新提交先等150秒再首查；恢复轮询默认立即查。"""
    import inspect
    from app import pd_video
    sig = inspect.signature(pd_video.poll_ciyuan_video)
    assert sig.parameters["interval_sec"].default == vc.CIYUAN_POLL_INTERVAL_SECONDS
    assert sig.parameters["first_delay_sec"].default == 0

    events = []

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
            events.append(("get", url))
            if "/videos/" in url:
                return Resp({"status": "success",
                             "result": "https://example.com/v.mp4"})
            return Resp()

    statuses = []
    out = tmp_path / "SEG-01_v1.mp4"
    res = pd_video.poll_ciyuan_video(
        Client(), "task_d", out,
        progress_cb=lambda **kw: statuses.append(kw.get("provider_status")),
        first_delay_sec=vc.CIYUAN_FIRST_POLL_DELAY_SECONDS,
        _sleep=lambda s: events.append(("sleep", s)))
    assert events[0] == ("sleep", 150.0), "首查前先等150秒"
    assert events[1][0] == "get"
    assert any("已提交·生成中" in (s or "") and "开始查询" in s
               for s in statuses)
    assert res["task_id"] == "task_d"


def test_submit_rate_limiter_even_pacing():
    """匀速限速：相邻提交至少间隔 interval，不是攒批瞬间全发。"""
    limiter = vc.SubmitRateLimiter(0.2)
    times = []
    for _ in range(4):
        limiter.wait_turn()
        times.append(time.monotonic())
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert all(g >= 0.18 for g in gaps), gaps
    # 滚动窗口：任意 0.6 秒窗口内不超过 4 个（对应生产 60 秒不超过 12 个）
    assert times[-1] - times[0] >= 0.54
