"""按项目成本账本：文本 / 设定图 / 视频 / 音频 / Muse 分类聚合。

口径（2026-12-17 用户定版，替代旧「本轮成本=近24h」）：
- 按项目累计，不滚动窗口；项目列表页显示记住的当前项目并带项目名，
  无当前项目时显示全部可见项目合计并明示口径。
- pending/running 不计入总价，单列「进行中」预估。
- failed 只有 params_json 明确 charged=true（已扣费）才计入总价并单列；
  refunded 金额冲减（全额退款净额为 0）。无 charged 标记的历史失败
  不计入、单列计数并提示可能已扣未记录，不编造。
- 文本费用按实际 token 估算：火山方舟 DeepSeek-V4.1-Flash 官方价
  高峰（工作日 9–12/14–18 北京时间）输入¥2/输出¥8 每百万 tokens，
  空闲输入¥1/输出¥4；经济版为其 80%。缓存命中价未采集，按未命中
  估算（偏高），面板明示「估算」。其它通道单价未登记：只记
  次数/token，总价不计并明示。
- mock/pytest 记录隔离：record_text 在 pytest 下默认不落真实库；
  聚合只算真实项目 pid（调用方过滤），假 pid 不进任何总价。
"""
from __future__ import annotations

import json
import sqlite3
import sys
import time
import uuid
from datetime import datetime, timedelta, timezone

_TEXT_DDL = """
CREATE TABLE IF NOT EXISTS text_costs (
  id TEXT PRIMARY KEY,
  pid TEXT NOT NULL, ep TEXT, stage TEXT,
  provider TEXT, model TEXT,
  prompt_tokens INTEGER NOT NULL DEFAULT 0,
  completion_tokens INTEGER NOT NULL DEFAULT 0,
  cost REAL,               -- NULL = 单价未登记，只记 token 不计总价
  status TEXT NOT NULL DEFAULT 'succeeded',
  created_at REAL NOT NULL
);
"""

# 方舟 DeepSeek-V4.1-Flash 元/百万 tokens：(高峰输入, 高峰输出, 空闲输入, 空闲输出)
_ARK_DS_FLASH = (2.0, 8.0, 1.0, 4.0)
_BEIJING = timezone(timedelta(hours=8))

_IMAGE_NODE_TYPES = {"asset", "anchor", "keyframe", "create_image", "image"}
_AUDIO_NODE_TYPES = {"audio", "dialogue", "voice", "speech"}


def estimate_text_cost(provider: str, model: str, prompt_tokens: int,
                       completion_tokens: int, ts: float | None = None) -> float | None:
    """文本单次调用估算价（元）。单价未登记的通道返回 None。"""
    if (provider or "").lower() != "ark":
        return None
    m = (model or "").lower()
    if "deepseek-v4-1-flash" not in m and "deepseek-v4.1-flash" not in m:
        return None
    peak_in, peak_out, off_in, off_out = _ARK_DS_FLASH
    if "economy" in m or "经济" in (model or ""):
        peak_in, peak_out, off_in, off_out = (peak_in * 0.8, peak_out * 0.8,
                                              off_in * 0.8, off_out * 0.8)
    dt = datetime.fromtimestamp(ts or time.time(), tz=_BEIJING)
    peak = dt.weekday() < 5 and (9 <= dt.hour < 12 or 14 <= dt.hour < 18)
    pin, pout = (peak_in, peak_out) if peak else (off_in, off_out)
    return round((prompt_tokens or 0) * pin / 1e6
                 + (completion_tokens or 0) * pout / 1e6, 6)


def _connect(db_path=None):
    if db_path is not None:
        conn = sqlite3.connect(str(db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn, None
    from .media import _DB_LOCK, _db
    return _db(), _DB_LOCK


def record_text(pid: str, ep: str, stage: str, provider: str, model: str,
                usage: dict | None, *, db_path=None) -> bool:
    """文本调用入账（每次 API 调用一行）。pytest 下默认不落真实库，
    显式传 db_path 时才写（测试隔离）。失败不抛错，不阻塞生成。"""
    if not pid:
        return False
    if db_path is None and "pytest" in sys.modules:
        return False
    usage = usage or {}
    pt = int(usage.get("prompt") or 0)
    ct = int(usage.get("completion") or 0)
    now = time.time()
    cost = estimate_text_cost(provider, model, pt, ct, now)
    try:
        conn, lock = _connect(db_path)
        if lock is not None:
            lock.acquire()
        try:
            with conn:
                conn.execute(_TEXT_DDL)
                conn.execute(
                    "INSERT INTO text_costs (id,pid,ep,stage,provider,model,"
                    "prompt_tokens,completion_tokens,cost,status,created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                    (uuid.uuid4().hex, pid, ep, stage, provider, model,
                     pt, ct, cost, "succeeded", now))
        finally:
            if lock is not None:
                lock.release()
            conn.close()
        return True
    except Exception:  # noqa: BLE001 账本失败绝不阻塞生成
        return False


def classify_media(row: dict) -> str:
    """media_jobs 一行归类：muse / image / audio / video。"""
    if (row.get("suite") or "") == "muse" or (row.get("provider") or "") == "muse":
        return "muse"
    prov = (row.get("provider") or "").lower()
    nt = (row.get("node_type") or "").lower()
    if nt in _IMAGE_NODE_TYPES or prov.endswith("-image"):
        return "image"
    if nt in _AUDIO_NODE_TYPES or prov.endswith("-speech"):
        return "audio"
    return "video"


def _params(row: dict) -> dict:
    try:
        p = json.loads(row.get("params_json") or "{}")
        return p if isinstance(p, dict) else {}
    except (TypeError, ValueError):
        return {}


def _empty_cat() -> dict:
    return {"count": 0, "total": 0.0, "seconds": 0.0, "price_breakdown": {}}


def aggregate(media_rows: list[dict], text_rows: list[dict]) -> dict:
    """纯聚合（可测）：分类数量×单价/总价 + pending/失败已扣/退款单列。"""
    cats = {k: _empty_cat() for k in ("text", "image", "video", "audio", "muse")}
    cats["text"].update(prompt_tokens=0, completion_tokens=0, unknown_price_calls=0)
    pending = {"count": 0, "estimated": 0.0}
    failed_charged = {"count": 0, "total": 0.0}
    failed_uncounted = {"count": 0}
    refunded_total = 0.0
    by_model: dict[str, dict] = {}
    ok = failed = 0

    for r in media_rows:
        cat = classify_media(r)
        status = r.get("status") or ""
        cost = float(r.get("cost") or 0)
        params = _params(r)
        try:
            refunded = float(params.get("refunded") or 0)
        except (TypeError, ValueError):
            refunded = 0.0
        if status in ("pending", "running", "queued"):
            pending["count"] += 1
            pending["estimated"] += cost
            continue
        if status == "failed":
            failed += 1
            if params.get("charged"):
                net = max(cost - refunded, 0.0)
                refunded_total += min(refunded, cost)
                failed_charged["count"] += 1
                failed_charged["total"] += net
                c = cats[cat]
                c["count"] += 1
                c["total"] += net
                c["seconds"] += float(r.get("seconds") or 0)
            else:
                failed_uncounted["count"] += 1
            continue
        if status not in ("succeeded", "collected"):
            continue
        ok += 1
        net = max(cost - refunded, 0.0)
        refunded_total += min(refunded, cost)
        c = cats[cat]
        c["count"] += 1
        c["total"] += net
        c["seconds"] += float(r.get("seconds") or 0)
        price = r.get("price")
        if price is not None:
            key = f"{float(price):g}"
            b = c["price_breakdown"].setdefault(
                key, {"price": float(price), "count": 0, "seconds": 0.0, "total": 0.0})
            b["count"] += 1
            b["seconds"] += float(r.get("seconds") or 0)
            b["total"] += net
        m = r.get("model") or "未知"
        d = by_model.setdefault(m, {"seconds": 0.0, "cost": 0.0, "count": 0})
        d["seconds"] += float(r.get("seconds") or 0)
        d["cost"] += net
        d["count"] += 1

    for r in text_rows:
        if (r.get("status") or "succeeded") != "succeeded":
            continue
        c = cats["text"]
        c["count"] += 1
        c["prompt_tokens"] += int(r.get("prompt_tokens") or 0)
        c["completion_tokens"] += int(r.get("completion_tokens") or 0)
        if r.get("cost") is None:
            c["unknown_price_calls"] += 1
        else:
            c["total"] += float(r["cost"])

    for c in cats.values():
        c["total"] = round(c["total"], 4)
        c["seconds"] = round(c["seconds"], 1)
        for b in c["price_breakdown"].values():
            b["total"] = round(b["total"], 4)
            b["seconds"] = round(b["seconds"], 1)
    total = round(sum(c["total"] for c in cats.values()), 4)
    return {
        "total_cost": total,
        "categories": cats,
        "pending": {"count": pending["count"],
                    "estimated": round(pending["estimated"], 4)},
        "failed_charged": {"count": failed_charged["count"],
                           "total": round(failed_charged["total"], 4)},
        "failed_uncounted": failed_uncounted,
        "refunded_total": round(refunded_total, 4),
        "ok": ok, "failed": failed,
        "job_count": ok + failed + pending["count"],
        "total_seconds": round(cats["video"]["seconds"], 1),
        "success_rate": (round(ok / (ok + failed) * 100, 1) if (ok + failed) else 0),
        "by_model": {m: {"seconds": round(d["seconds"], 1),
                         "cost": round(d["cost"], 4), "count": d["count"]}
                     for m, d in by_model.items()},
    }


def project_costs(pids: set[str], *, days: int | None = None,
                  db_path=None) -> dict:
    """只算 pids 集合内项目（真实项目+账号可见性由调用方保证）。"""
    if not pids:
        return aggregate([], [])
    conn, lock = _connect(db_path)
    if lock is not None:
        lock.acquire()
    try:
        conn.execute(_TEXT_DDL)
        conn.commit()
        ph = ",".join("?" * len(pids))
        args: list = sorted(pids)
        where = f"pid IN ({ph})"
        if days:
            where += " AND created_at >= ?"
            args.append(time.time() - days * 86400)
        try:
            media_rows = [dict(r) for r in conn.execute(
                f"SELECT * FROM media_jobs WHERE {where}", args)]
        except sqlite3.OperationalError:
            media_rows = []
        text_rows = [dict(r) for r in conn.execute(
            f"SELECT * FROM text_costs WHERE {where}", args)]
    finally:
        if lock is not None:
            lock.release()
        conn.close()
    return aggregate(media_rows, text_rows)
