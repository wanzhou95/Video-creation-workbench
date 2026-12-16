"""视频生成并发3（2026-12-16 用户定版）：上限/补位/错峰/取消/熔断/
余额停批/失败继续。全部 mock，不真实计费。"""
import sys
import threading
import time
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import video_concurrency as vc

WEB = Path(__file__).resolve().parent.parent / "web"


def test_concurrency_cap3_and_refill():
    started, lock = [], threading.Lock()
    release = {i: threading.Event() for i in range(6)}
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
        vc.run_batch(list(range(6)), worker, stagger=0)))
    t.start()
    deadline = time.time() + 5
    while len(started) < 3 and time.time() < deadline:
        time.sleep(0.02)
    assert sorted(started) == [0, 1, 2], "同时最多3段"
    time.sleep(0.2)
    assert len(started) == 3, "未完成不补位超3"
    release[0].set()  # 完成一个补一个
    deadline = time.time() + 5
    while len(started) < 4 and time.time() < deadline:
        time.sleep(0.02)
    assert len(started) == 4
    for e in release.values():
        e.set()
    t.join(5)
    assert active["max"] == 3
    assert result["completed"] == 6 and not result["not_started"]


def test_submit_stagger():
    times = []

    def worker(i):
        times.append(time.monotonic())
        return {"ok": True}

    vc.run_batch([1, 2, 3], worker, stagger=0.2)
    gaps = [b - a for a, b in zip(times, times[1:])]
    assert all(g >= 0.18 for g in gaps), gaps
    assert vc.VIDEO_CONCURRENCY == 3
    assert 2 <= vc.SUBMIT_STAGGER_SECONDS <= 3


def test_transient_circuit_breaker_no_extra_submit():
    seen = []

    def worker(i):
        seen.append(i)
        return {"ok": False, "transient": True, "error": "404"}

    r = vc.run_batch(list(range(8)), worker, stagger=0)
    assert sorted(seen) == [0, 1, 2], "3连败熔断后不再提交"
    assert r["stopped_reason"] == "provider_transient"
    assert r["not_started"] == [3, 4, 5, 6, 7]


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
        list(range(8)), worker, stagger=0,
        should_stop=lambda: "cancelled" if cancel.is_set() else "")))
    t.start()
    deadline = time.time() + 5
    while len(started) < 3 and time.time() < deadline:
        time.sleep(0.02)
    cancel.set()
    release.set()
    t.join(5)
    assert sorted(started) == [0, 1, 2], "取消后排队段不再提交"
    assert result["completed"] == 3, "在途3段完成"
    assert result["stopped_reason"] == "cancelled"
    assert result["not_started"] == [3, 4, 5, 6, 7]


def test_success_resets_transient_count():
    outcomes = {0: {"ok": False, "transient": True},
                1: {"ok": False, "transient": True},
                2: {"ok": True}, 3: {"ok": False, "transient": True},
                4: {"ok": False, "transient": True}, 5: {"ok": True}}
    r = vc.run_batch(list(range(6)), lambda i: outcomes[i], stagger=0)
    assert r["completed"] == 6 and not r["stopped_reason"]


def test_frontend_batch_concurrency_wiring():
    js = (WEB / "adapter.js").read_text(encoding="utf-8")
    assert "批量生成中（并发" in js
    assert "生成中段" in js and "排队" in js
    assert "批次取消中（在途段完成后停）" in js
