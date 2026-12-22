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
  空闲输入¥1/输出¥4；经济版为其 80%。缓存命中按命中价估算
  （高峰¥0.04/空闲¥0.02 每百万，usage.cached 采集），未命中
  部分按全价，面板分开明示命中/未命中 token。其它通道单价未登记：只记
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
  cached_tokens INTEGER NOT NULL DEFAULT 0,
  cost REAL,               -- NULL = 单价未登记，只记 token 不计总价
  status TEXT NOT NULL DEFAULT 'succeeded',
  account TEXT,            -- 项目主人账号（key池批1；旧行 NULL）
  key_label TEXT,          -- 实际用哪把key的标签/global（旧行 NULL）
  created_at REAL NOT NULL
);
"""

# 方舟 DeepSeek-V4.1-Flash 元/百万 tokens：(高峰输入, 高峰输出, 空闲输入, 空闲输出)
_ARK_DS_FLASH = (2.0, 8.0, 1.0, 4.0)
# 隐式前缀缓存命中输入价（元/百万）：高峰0.04/空闲0.02，未命中的2%/2%
_ARK_DS_FLASH_CACHED = (0.04, 0.02)  # (高峰, 空闲)
_BEIJING = timezone(timedelta(hours=8))

_IMAGE_NODE_TYPES = {"asset", "anchor", "keyframe", "create_image", "image"}
_AUDIO_NODE_TYPES = {"audio", "dialogue", "voice", "speech"}


def estimate_text_cost(provider: str, model: str, prompt_tokens: int,
                       completion_tokens: int, ts: float | None = None,
                       cached_tokens: int = 0) -> float | None:
    """文本单次调用估算价（元）。单价未登记的通道返回 None。

    prompt_tokens 含缓存命中部分：命中按命中价、其余按未命中价，
    不再把缓存部分按全价估（旧口径偏高，山珍海味②账本¥1.34
    即全价估算，含缓存实际更低，平台流水为准）。"""
    if (provider or "").lower() != "ark":
        return None
    m = (model or "").lower()
    if "deepseek-v4-1-flash" not in m and "deepseek-v4.1-flash" not in m:
        return None
    peak_in, peak_out, off_in, off_out = _ARK_DS_FLASH
    peak_cached, off_cached = _ARK_DS_FLASH_CACHED
    if "economy" in m or "经济" in (model or ""):
        peak_in, peak_out, off_in, off_out = (peak_in * 0.8, peak_out * 0.8,
                                              off_in * 0.8, off_out * 0.8)
        peak_cached, off_cached = peak_cached * 0.8, off_cached * 0.8
    dt = datetime.fromtimestamp(ts or time.time(), tz=_BEIJING)
    peak = dt.weekday() < 5 and (9 <= dt.hour < 12 or 14 <= dt.hour < 18)
    pin, pout = (peak_in, peak_out) if peak else (off_in, off_out)
    pcached = peak_cached if peak else off_cached
    cached = max(0, min(int(cached_tokens or 0), int(prompt_tokens or 0)))
    return round((max(0, (prompt_tokens or 0) - cached)) * pin / 1e6
                 + cached * pcached / 1e6
                 + (completion_tokens or 0) * pout / 1e6, 6)


def _connect(db_path=None):
    if db_path is not None:
        conn = sqlite3.connect(str(db_path), check_same_thread=False)
        conn.row_factory = sqlite3.Row
        return conn, None
    from .media import _DB_LOCK, _db
    return _db(), _DB_LOCK


def record_text(pid: str, ep: str, stage: str, provider: str, model: str,
                usage: dict | None, *, db_path=None,
                account: str = "", key_label: str = "") -> bool:
    """文本调用入账（每次 API 调用一行）。pytest 下默认不落真实库，
    显式传 db_path 时才写（测试隔离）。失败不抛错，不阻塞生成。"""
    if not pid:
        return False
    if db_path is None and "pytest" in sys.modules:
        return False
    usage = usage or {}
    pt = int(usage.get("prompt") or 0)
    ct = int(usage.get("completion") or 0)
    cached = max(0, min(int(usage.get("cached") or 0), pt))
    now = time.time()
    cost = estimate_text_cost(provider, model, pt, ct, now,
                              cached_tokens=cached)
    try:
        conn, lock = _connect(db_path)
        if lock is not None:
            lock.acquire()
        try:
            with conn:
                conn.execute(_TEXT_DDL)
                _ensure_cached_column(conn)
                conn.execute(
                    "INSERT INTO text_costs (id,pid,ep,stage,provider,model,"
                    "prompt_tokens,completion_tokens,cached_tokens,cost,"
                    "status,account,key_label,created_at) "
                    "VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?)",
                    (uuid.uuid4().hex, pid, ep, stage, provider, model,
                     pt, ct, cached, cost, "succeeded",
                     account or None, key_label or None, now))
        finally:
            if lock is not None:
                lock.release()
            conn.close()
        return True
    except Exception:  # noqa: BLE001 账本失败绝不阻塞生成
        return False


def _ensure_cached_column(conn) -> None:
    """存量库 text_costs 无 cached_tokens 列时补列（旧行=0，
    即旧口径全价估算，不回填编造命中量）。"""
    cols = {r[1] for r in conn.execute("PRAGMA table_info(text_costs)")}
    if cols and "cached_tokens" not in cols:
        conn.execute("ALTER TABLE text_costs ADD COLUMN "
                     "cached_tokens INTEGER NOT NULL DEFAULT 0")
    for col in ("account", "key_label"):  # key池批1：旧行 NULL=未记录，不编造
        if cols and col not in cols:
            conn.execute(f"ALTER TABLE text_costs ADD COLUMN {col} TEXT")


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
    cats["text"].update(prompt_tokens=0, completion_tokens=0, cached_tokens=0,
                        unknown_price_calls=0)
    pending = {"count": 0, "estimated": 0.0}
    failed_charged = {"count": 0, "total": 0.0}
    failed_uncounted = {"count": 0}
    refunded_total = 0.0
    by_model: dict[str, dict] = {}
    by_key_label: dict[str, dict] = {}
    # 广告 vs 正剧：media params.source=manju_ad / text stage manju-ad-*
    # 或 ep=AD### 记广告，其余正剧；旧账无标记归正剧不编造
    by_source = {k: {"count": 0, "total": 0.0, "seconds": 0.0,
                     "text_count": 0, "text_total": 0.0,
                     "video_count": 0, "video_total": 0.0,
                     "by_ad": {}}
                 for k in ("drama", "ad")}

    def _src_of(params, ep="", stage=""):
        if (params or {}).get("source") == "manju_ad" \
                or str(stage or "").startswith("manju-ad-") \
                or str(ep or "").startswith("AD"):
            return "ad", str((params or {}).get("ad_id") or ep or "")
        return "drama", ""

    def _bump_source(params, ep, stage, amount, seconds=0.0, kind=""):
        src, ad_id = _src_of(params, ep, stage)
        d = by_source[src]
        d["count"] += 1
        d["total"] += float(amount or 0)
        d["seconds"] += float(seconds or 0)
        if kind == "text":
            d["text_count"] += 1
            d["text_total"] += float(amount or 0)
        elif kind == "video":
            d["video_count"] += 1
            d["video_total"] += float(amount or 0)
        if src == "ad" and ad_id:
            a = d["by_ad"].setdefault(
                ad_id, {"count": 0, "total": 0.0, "seconds": 0.0,
                        "text_count": 0, "text_total": 0.0,
                        "video_count": 0, "video_total": 0.0})
            a["count"] += 1
            a["total"] += float(amount or 0)
            a["seconds"] += float(seconds or 0)
            if kind == "text":
                a["text_count"] += 1
                a["text_total"] += float(amount or 0)
            elif kind == "video":
                a["video_count"] += 1
                a["video_total"] += float(amount or 0)

    def _bump_key(label, account, amount):
        # 旧账无标签单列「未记录（旧账）」，不冒充 global
        lab = str(label or "") or "未记录（旧账）"
        d = by_key_label.setdefault(lab, {"count": 0, "total": 0.0,
                                          "accounts": {}})
        d["count"] += 1
        d["total"] += float(amount or 0)
        acct = str(account or "") or "未记录"
        a = d["accounts"].setdefault(acct, {"count": 0, "total": 0.0})
        a["count"] += 1
        a["total"] += float(amount or 0)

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
                _bump_key(r.get("key_label") or params.get("key_label"),
                          r.get("account") or params.get("account"), net)
                _bump_source(params, r.get("ep"), "", net,
                             float(r.get("seconds") or 0),
                             "video" if cat == "video" else cat)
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
        _bump_key(r.get("key_label") or params.get("key_label"),
                  r.get("account") or params.get("account"), net)
        _bump_source(params, r.get("ep"), "", net,
                     float(r.get("seconds") or 0),
                     "video" if cat == "video" else cat)

    for r in text_rows:
        if (r.get("status") or "succeeded") != "succeeded":
            continue
        c = cats["text"]
        c["count"] += 1
        c["prompt_tokens"] += int(r.get("prompt_tokens") or 0)
        c["completion_tokens"] += int(r.get("completion_tokens") or 0)
        c["cached_tokens"] += int(r.get("cached_tokens") or 0)
        if r.get("cost") is None:
            c["unknown_price_calls"] += 1
        else:
            c["total"] += float(r["cost"])
        _bump_key(r.get("key_label"), r.get("account"),
                  float(r["cost"]) if r.get("cost") is not None else 0.0)
        _bump_source({}, r.get("ep"), r.get("stage"),
                     float(r["cost"]) if r.get("cost") is not None else 0.0,
                     0.0, "text")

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
        # 广告/正剧分开标注（数量×总价，估算口径同总价）
        "by_source": dict({
            k: {"count": d["count"], "total": round(d["total"], 4),
                "seconds": round(d["seconds"], 1),
                "text_count": d["text_count"],
                "text_total": round(d["text_total"], 4),
                "video_count": d["video_count"],
                "video_total": round(d["video_total"], 4),
                "by_ad": {aid: {"count": a["count"],
                                "total": round(a["total"], 4),
                                "seconds": round(a["seconds"], 1),
                                "text_count": a["text_count"],
                                "text_total": round(a["text_total"], 4),
                                "video_count": a["video_count"],
                                "video_total": round(a["video_total"], 4)}
                          for aid, a in d["by_ad"].items()}}
            for k, d in by_source.items()},
            by_ad={aid: {"ad_id": aid, "count": a["count"],
                         "total": round(a["total"], 4),
                         "seconds": round(a["seconds"], 1),
                         "text_count": a["text_count"],
                         "video_count": a["video_count"]}
                   for aid, a in by_source["ad"]["by_ad"].items()}),
        # key池批1：按实际用哪把key（标签）汇总，平台流水可对到key
        "by_key_label": {
            lab: {"count": d["count"], "total": round(d["total"], 4),
                  "accounts": {a: {"count": v["count"],
                                   "total": round(v["total"], 4)}
                               for a, v in d["accounts"].items()}}
            for lab, d in by_key_label.items()},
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
        _ensure_cached_column(conn)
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
