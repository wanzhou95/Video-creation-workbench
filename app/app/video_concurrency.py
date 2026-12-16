"""视频批量生成并发口径（2026-12-17 用户定版：先小批试并发 6）。

商品短剧一键生成、自动化⑤、/video 生成全部共用同一池：
同时最多 6 段提交/轮询，完成一个补一个。提交匀速限速
12 次/分钟：全局令牌节奏约每 5 秒提交 1 个（不是一批 12 个
瞬间全发），任意滚动 60 秒内提交不超过 12 个，三处入口和
并发补位提交共用同一限速器；首批 6 段约 25 秒内依次提交完。
Ciyuan 限流视频 15 次/分钟（账户+来源地址，文档未写并发任务
上限，轮询是否共用额度未明），按提交与轮询共用保守设计：
提交后先等 150 秒再首查（生成约 4-5 分钟，不用马上轮询），
之后每任务 40 秒轮询一次，6 任务合计 9 次/分；稳态补位提交
约 1.2 次/分，总量约 10.2 次/分，压在 15 次/分内留余量
（429 退避在各平台适配器内保留）。连续 3 段提交瞬时失败
（404/502/断连）熔断停批、余额错误停批——停批只停新提交，
在途段轮询到终态（已扣费不强杀），未启动段交回调用方标
未提交未计费。创作页是单条生成、无批量，不走此池。
并发数只改本文件 VIDEO_CONCURRENCY 一处，三处入口共用。
"""
from __future__ import annotations

import sys
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait

VIDEO_CONCURRENCY = 6
# 提交匀速限速：每 5 秒 1 个 = 12 次/分钟（滚动 60 秒不超过 12 个）
SUBMIT_STAGGER_SECONDS = 5.0
SUBMIT_RATE_PER_MINUTE = 60.0 / SUBMIT_STAGGER_SECONDS
# Ciyuan 轮询间隔：6 任务 × 60/40 = 9 次/分（+补位提交约 1.2 次/分 < 15/分限流）
CIYUAN_POLL_INTERVAL_SECONDS = 40.0
# 提交后延迟首查：生成约 4-5 分钟，先等 150 秒再第一次轮询，之后 40 秒/次
CIYUAN_FIRST_POLL_DELAY_SECONDS = 150.0
TRANSIENT_CIRCUIT_LIMIT = 3


class SubmitRateLimiter:
    """匀速提交限速器：相邻两次提交至少间隔 interval 秒。

    预约槽位后在锁外等待，多批次/多入口共用同一实例时，
    全局任意滚动 60 秒内提交数不超过 60/interval 个。
    """

    def __init__(self, interval: float):
        self.interval = interval
        self._lock = threading.Lock()
        self._next_at = 0.0

    def wait_turn(self) -> None:
        if not self.interval or self.interval <= 0:
            return
        with self._lock:
            now = time.monotonic()
            start = max(now, self._next_at)
            self._next_at = start + self.interval
        delay = start - time.monotonic()
        if delay > 0:
            time.sleep(delay)


# 三处入口（⑤/自动化//video）与补位提交共用的全局提交限速器
SUBMIT_LIMITER = SubmitRateLimiter(SUBMIT_STAGGER_SECONDS)


def submit_stagger() -> float:
    """生产匀速 5 秒/个（12 次/分）；pytest 下不真等（节奏由单测显式验证）。"""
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
    提交节奏：stagger=None 走全局限速器（生产 5 秒/个=12 次/分，
    pytest 下 0）；显式传 stagger 走本批局部错峰（单测用）。
    返回 {completed, stopped_reason, not_started}。
    """
    items = list(items)
    use_global_limiter = stagger is None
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
        if use_global_limiter:
            if stagger:
                SUBMIT_LIMITER.wait_turn()
        elif stagger and last_submit:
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
