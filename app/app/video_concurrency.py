"""视频批量生成并发口径（2026-12-16 用户定版：并发 3）。

商品短剧一键生成、自动化⑤、/video 生成全部共用同一池：
同时最多 3 段提交/轮询，完成一个补一个；提交错峰 2.5 秒避开
平台瞬时限速（429 退避在各平台适配器内保留）；连续 3 段提交
瞬时失败（404/502/断连）熔断停批、余额错误停批——停批只停
新提交，在途段轮询到终态（已扣费不强杀），未启动段交回调用方
标未提交未计费。创作页是单条生成、无批量，不走此池。
"""
from __future__ import annotations

import sys
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

VIDEO_CONCURRENCY = 3
SUBMIT_STAGGER_SECONDS = 2.5
TRANSIENT_CIRCUIT_LIMIT = 3


def submit_stagger() -> float:
    """生产错峰 2.5 秒；pytest 下不真等（错峰本身由单测显式传参验证）。"""
    return 0.0 if "pytest" in sys.modules else SUBMIT_STAGGER_SECONDS


def run_batch(items, worker, *, max_workers: int = VIDEO_CONCURRENCY,
              stagger: float | None = None, should_stop=None,
              on_outcome=None) -> dict:
    """并发跑 worker(item) -> outcome dict。

    outcome 约定：ok 成功；transient=True 为提交瞬时失败（熔断计数，
    任一成功清零）；balance=True 余额错误停批。on_outcome(item,
    outcome) 在协调线程串行回调（落进度/错误清单免竞态），返回
    非空字符串可主动停批（如自动化单段失败即停）。
    should_stop() 返回非空原因时不再提交新段（批次取消）。
    返回 {completed, stopped_reason, not_started}。
    """
    items = list(items)
    if stagger is None:
        stagger = submit_stagger()
    stopped = ""
    consecutive_transient = 0
    draining = False        # 有瞬时失败：等在途窗口出结果再补位
    window_success = False  # 本窗口有成功则不熔断（平台间歇抖动）
    completed = 0
    next_i = 0
    last_submit = 0.0
    in_flight: dict = {}

    def _submit(pool):
        nonlocal next_i, last_submit
        if stagger and last_submit:
            delay = last_submit + stagger - time.monotonic()
            if delay > 0:
                time.sleep(delay)
        item = items[next_i]
        next_i += 1
        last_submit = time.monotonic()
        in_flight[pool.submit(worker, item)] = item

    with ThreadPoolExecutor(max_workers=max_workers,
                            thread_name_prefix="video-batch") as pool:
        while next_i < len(items) or in_flight:
            while (not stopped and next_i < len(items)
                   and len(in_flight) < max_workers):
                if draining and in_flight:
                    break
                if should_stop is not None:
                    stopped = should_stop() or ""
                    if stopped:
                        break
                _submit(pool)
            if not in_flight:
                break
            done_futs, _ = wait(list(in_flight), timeout=0.5,
                                return_when=FIRST_COMPLETED)
            if not done_futs:
                if not stopped and should_stop is not None:
                    stopped = should_stop() or ""
                continue
            for fut in done_futs:
                item = in_flight.pop(fut)
                outcome = fut.result() or {}
                completed += 1
                if outcome.get("ok"):
                    window_success = True
                elif outcome.get("transient"):
                    consecutive_transient += 1
                    draining = True
                if on_outcome is not None:
                    reason = on_outcome(item, outcome)
                    if reason and not stopped:
                        stopped = reason
                if not stopped and outcome.get("balance"):
                    stopped = "balance"
            if draining and not in_flight:
                # 窗口出齐：有成功=平台间歇抖动，清零继续；
                # 全瞬时失败且累计3段=熔断停批
                if window_success:
                    consecutive_transient = 0
                elif (not stopped
                        and consecutive_transient >= TRANSIENT_CIRCUIT_LIMIT):
                    stopped = "provider_transient"
                draining = False
                window_success = False
    return {"completed": completed, "stopped_reason": stopped,
            "not_started": items[next_i:]}
