"""JOBS 持久化层：把 main.py 的阶段/生产任务表从纯内存挪到 SQLite。

设计要点（业务代码零改动）：
- JOBS 仍是 dict-like（_JobStore）：JOBS[jid] = {...} / job.update(...) / job["done"] = i+1
  照旧可用，每次写入同步落 data/jobs.db。
- 读取优先内存；内存没有（进程重启后）自动从库回填，因此 /api/jobs/{jid} 不再 404。
- events（SSE 增量日志）只活内存、不落库：重启后没有「过去的进度」可推，
  SSE 会立刻结束，前端靠轮询拿终态。
- init_jobs_db() 启动时把上次遗留的 running 标成 error，避免前端无限轮询
  （旧行为：进程被 kill 后任务永远 running，或重启后直接 404）。
"""
from __future__ import annotations

import json
import logging
import sqlite3
import threading
import time

from .config import settings

_DB_PATH = settings.app_data_dir / "jobs.db"
_LOCK = threading.RLock()
log = logging.getLogger(__name__)

_DDL = """
CREATE TABLE IF NOT EXISTS app_jobs (
  id TEXT PRIMARY KEY,
  kind TEXT, stage TEXT, pid TEXT, episode TEXT, shot TEXT,
  status TEXT NOT NULL,
  started REAL, finished REAL,
  ok INTEGER,
  error TEXT,
  payload TEXT NOT NULL DEFAULT '{}',
  created_at REAL NOT NULL, updated_at REAL NOT NULL
);
CREATE INDEX IF NOT EXISTS idx_app_jobs_pid ON app_jobs(pid);
CREATE INDEX IF NOT EXISTS idx_app_jobs_created ON app_jobs(created_at);
"""

# 固定列单独存，便于按 pid / 状态筛选；其余字段（turns/tokens/media_job/batch 进度等）
# 一股脑塞进 payload JSON，保持与旧内存 dict 的返回结构一致。
_FIXED = ("kind", "stage", "pid", "episode", "shot", "status", "started", "finished", "ok", "error")
_VOLATILE = {"events"}          # deque，只在内存里给 SSE 用


def _db() -> sqlite3.Connection:
    settings.app_data_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(_DB_PATH, check_same_thread=False)
    conn.row_factory = sqlite3.Row
    return conn


def init_jobs_db() -> None:
    """建表 + 收敛上次进程遗留任务（启动 once，此时无在跑任务）。

    例外：已提交平台的段生成（payload 有 provider_task_id，提交即扣费）
    保留 running 并标 phase=recovering，main 启动后只轮询恢复成片/退款，
    绝不标失败让用户重新生成造成二次扣费。无平台 id 的 running 才标
    error（状态不明，前端按已扣费待核对拦截重提）。"""
    with _LOCK, _db() as conn:
        conn.executescript(_DDL)
        now = time.time()
        # ④设定图排队子 job 重启后无人续跑：标取消未计费，不假装排队中
        conn.execute(
            "UPDATE app_jobs SET status='cancelled', error=?, finished=?, "
            "updated_at=? WHERE status='queued' AND kind='asset_produce'",
            ("服务重启，排队设定图未提交未计费，可重新生成", now, now))
        rows = conn.execute(
            "SELECT id, kind, payload FROM app_jobs WHERE status='running'"
        ).fetchall()
        for r in rows:
            try:
                payload = json.loads(r["payload"] or "{}")
            except json.JSONDecodeError:
                payload = {}
            if r["kind"] in ("segment_produce", "segment_batch") and (
                    payload.get("provider_task_id")
                    or r["kind"] == "segment_batch"):
                if r["kind"] == "segment_produce":
                    payload["phase"] = "recovering"
                    payload["provider_status"] = "恢复轮询中"
                    conn.execute(
                        "UPDATE app_jobs SET payload=?, updated_at=? WHERE id=?",
                        (json.dumps(payload, ensure_ascii=False), now, r["id"]))
                    mem = JOBS.get(r["id"]) if "JOBS" in globals() else None
                    if mem is not None:
                        dict.update(mem, phase="recovering",
                                    provider_status="恢复轮询中")
                continue
            conn.execute(
                "UPDATE app_jobs SET status='error', error=?, finished=?, "
                "updated_at=? WHERE id=?",
                ("服务重启导致任务中断（原进程未正常结束）", now, now, r["id"]),
            )


def _save(data: dict) -> None:
    """整行 upsert：调用方传的是任务当前完整快照。"""
    try:
        row = {k: data.get(k) for k in _FIXED}
        payload = {k: v for k, v in data.items()
                   if k not in _FIXED and k not in _VOLATILE and k != "id"}
        row["id"] = data.get("id")
        row["payload"] = json.dumps(payload, ensure_ascii=False, default=str)
        now = time.time()
        row["created_at"] = data.get("started") or now
        row["updated_at"] = now
        cols = ", ".join(row)
        ph = ", ".join("?" for _ in row)
        updates = ", ".join(f"{k}=excluded.{k}" for k in row if k != "id")
        with _LOCK, _db() as conn:
            conn.execute(
                f"INSERT INTO app_jobs ({cols}) VALUES ({ph}) "
                f"ON CONFLICT(id) DO UPDATE SET {updates}",
                tuple(row.values()),
            )
    except Exception:  # noqa: BLE001 —— 落库失败不能打断任务主流程，但要留日志
        log.warning("JOBS 落库失败（jid=%s）", data.get("id"), exc_info=True)


def _load(jid: str) -> dict | None:
    """从库里还原成旧内存 dict 的形状（固定列 + payload 展开）。"""
    try:
        with _LOCK, _db() as conn:
            r = conn.execute("SELECT * FROM app_jobs WHERE id=?", (jid,)).fetchone()
    except Exception:  # noqa: BLE001
        log.warning("JOBS 读取失败（jid=%s）", jid, exc_info=True)
        return None
    if not r:
        return None
    d = dict(r)
    try:
        extra = json.loads(d.pop("payload", "{}") or "{}")
    except json.JSONDecodeError:
        extra = {}
    d.pop("created_at", None)
    d.pop("updated_at", None)
    if "ok" in d and d["ok"] is not None:
        d["ok"] = bool(d["ok"])     # SQLite 存的是 0/1，还原成 bool
    extra.update({k: v for k, v in d.items() if v is not None and k != "id"})
    extra["id"] = d["id"]
    return extra


class _Job(dict):
    """dict 替身：下标赋值 / update 都同步落库（业务代码无需改）。"""

    def __init__(self, data: dict):
        super().__init__(data)
        self._store: _JobStore | None = None

    def __setitem__(self, key, value):
        super().__setitem__(key, value)
        if self._store is not None and key != "events":
            self._store._persist(self)

    def update(self, *args, **kwargs):
        super().update(*args, **kwargs)
        if self._store is not None:
            self._store._persist(self)


class _JobStore(dict):
    """JOBS 的 dict 替身：写入落库，读取缺口回填。淘汰只淘汰内存，库里永久留历史。"""

    def __setitem__(self, key, value):
        if not isinstance(value, _Job):
            value = _Job(value)
        value._store = self
        super().__setitem__(key, value)
        self._persist(value)

    def __getitem__(self, key):
        v = super().get(key)
        if v is None:
            v = self.get(key)           # get() 会查库回填
            if v is None:
                raise KeyError(key)
        return v

    def get(self, key, default=None):
        v = super().get(key)
        if v is None:
            row = _load(key)
            if row:
                v = _Job(row)
                v._store = self
                super().__setitem__(key, v)
        return v if v is not None else default

    def pop(self, key, *args):
        # 只淘汰内存缓存；SQLite 里的历史任务永久保留
        return super().pop(key, *args)

    def _persist(self, job):
        _save(dict(job))


JOBS = _JobStore()


def list_jobs(pid: str | None = None, kinds: tuple[str, ...] = (),
              limit: int = 200) -> list[dict]:
    """按项目/kind 列最近任务（新→旧）：库里历史 + 内存最新状态叠加。

    ⑤段卡靠它恢复生成中/失败状态：页面刷新后不再只看版本登记，
    running/queued/error 的段 job 也能显示出来（防重复提交）。
    """
    rows: dict[str, dict] = {}
    try:
        sql = "SELECT id FROM app_jobs WHERE 1=1"
        args: list = []
        if pid:
            sql += " AND pid=?"
            args.append(pid)
        if kinds:
            sql += f" AND kind IN ({','.join('?' for _ in kinds)})"
            args.extend(kinds)
        sql += " ORDER BY created_at DESC LIMIT ?"
        args.append(max(1, int(limit)))
        with _LOCK, _db() as conn:
            ids = [r[0] for r in conn.execute(sql, args)]
        for jid in ids:
            row = _load(jid)
            if row:
                rows[jid] = row
    except Exception:  # noqa: BLE001 读不到库时退回内存，不打断页面
        log.warning("JOBS 列表读取失败（pid=%s）", pid, exc_info=True)
    for jid, job in list(JOBS.items()):
        d = dict(job)
        d.pop("events", None)
        if pid and d.get("pid") != pid:
            continue
        if kinds and d.get("kind") not in kinds:
            continue
        rows[jid] = d
    out = sorted(rows.values(),
                 key=lambda d: d.get("started") or 0, reverse=True)
    return out[:max(1, int(limit))]
