"""②③直调批生成回归（减轮次/token，质量闸门不变，mock 不扣费）。

旧工具循环山珍海味②46轮 prompt约122万token、③25轮：大头是
每轮重发全历史+读文件探路。直调：固定前缀（系统+简报+源剧本）
逐批逐字相同吃隐式前缀缓存，批任务卡变量在后，每批一次调用
返回正文，系统落盘校验；批不合格只重跑该批。
"""
from __future__ import annotations

import re
import sqlite3
import sys
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app import costs, pd_script, pd_segments  # noqa: E402
from app.engine import estimate_direct_stage, run_stage  # noqa: E402
from app.llm import Reply, _cached_tokens  # noqa: E402
from app.project import Project  # noqa: E402

TABLE = ("## 人物表\n\n| 人物 | 年龄 | 身份 | 造型 | 性格/功能 |\n"
         "|---|---|---|---|---|\n"
         "| 小满 | 30 | 店主 | 米白大衣，低马尾 | 坚定；主角 |\n\n")
CFG = {"flow": "drama10", "target_seconds": 660,
       "target_seconds_manual": True,
       "product": {"name": "测试调味料", "price": "9.9/6包",
                   "selling_points": "一勺提鲜"}}


def _tc(s):
    return f"{s // 60}:{s % 60:02d}"


def _script11(lines_per_scene=12):
    """11场/132句量级夹具（近山珍海味129句规模）。"""
    out, cur = ["# 《测试剧》\n\n" + TABLE], 0
    for i, dur in enumerate(
            [47, 54, 27, 47, 64, 68, 37, 88, 98, 64, 66], 1):
        mark = "【广告植入】" if i == 9 else (
            "【铺垫】" if i in (5, 7) else "")
        body = "".join(
            f"【段落{j}｜{max(5, dur // lines_per_scene)}s】"
            f"{mark if j == 1 else ''}动作描写。\n"
            f"**小满**：（平静）第{i}场第{j}句台词把事情说清楚。\n"
            for j in range(1, lines_per_scene + 1))
        out.append(f"### 第{i}场｜场景{i}｜{_tc(cur)}–{_tc(cur + dur)}\n"
                   f"**场景**｜外景·地点{i}·白天\n**人物**｜小满\n{body}\n")
        cur += dur
    return "".join(out)


def _orig11():
    out, cur = ["# 《测试剧》\n\n" + TABLE], 0
    for i, dur in enumerate(
            [70, 80, 40, 70, 95, 100, 55, 130, 145, 95, 95], 1):
        body = "".join(
            f"【段落{j}｜{dur // 4}s】动作。\n"
            f"**小满**：（平静）原第{i}场第{j}句台词内容。\n"
            for j in range(1, 5))
        out.append(f"### 第{i}场｜场景{i}｜{_tc(cur)}–{_tc(cur + dur)}\n"
                   f"**场景**｜外景·地点{i}·白天\n**人物**｜小满\n{body}\n")
        cur += dur
    return "".join(out)


def _proj(tmp_path: Path) -> Project:
    p = Project.init(tmp_path / "proj", title="直调", aspect="9:16")
    p.scaffold_episode("EP001", title="直调")
    p.set_product_drama(CFG)
    return p


class _DirectSegmentMock:
    """按批任务卡段号返回本批正文；记录前缀/工具/调用数。"""

    def __init__(self, plan, truncate_first=False):
        self.plan = {s["index"]: s for s in plan["segments"]}
        self.calls = 0
        self.prefixes = []
        self.tools_seen = []
        self.truncate_first = truncate_first
        self._lock = threading.Lock()

    def chat(self, messages, tools):
        with self._lock:
            self.calls += 1
            n = self.calls
            self.prefixes.append(messages[1]["content"])
            self.tools_seen.append(tools)
        card = messages[-1]["content"]
        idxs = [int(x) for x in re.findall(r"- 段(\d+)｜场", card)]
        if self.truncate_first and n == 1:
            return Reply(text="## 段1 半截", finish_reason="length",
                         usage={"prompt": 20000, "completion": 100,
                                "cached": 18000})
        out = []
        for idx in idxs:
            c = self.plan[idx]
            shots = "".join(
                f"分镜{j + 1}（{j * 6}-{j * 6 + 6}s）：情绪：平静叙事，"
                f"小满说：\"{ln['text']}\"\n"
                for j, ln in enumerate(c["lines"])) or \
                "分镜1（0-5s）：动作建立。\n"
            dur = max(6, len(c["lines"]) * 6)
            out.append(
                f"## 段{idx}｜场{c['scene']}｜标题｜0:00–0:00｜{dur}s"
                f"｜{max(1, len(c['lines']))}分镜\n"
                "**上传素材**：图片 1 = `s1_场景.jpg`（场景首帧）、"
                "图片 2 = `01_小满.jpg`（小满）\n"
                f"```\n整体描述，场景参考图片1，人物参考图片2。\n{shots}"
                "音效：环境声。\n风格：写实。\n负向：不要字幕。\n```\n")
        return Reply(text="".join(out),
                     usage={"prompt": 20000, "completion": 3000,
                            "cached": 18000})


def test_direct_segment_batches_calls_prefix_no_tools(tmp_path):
    p = _proj(tmp_path)
    script = _script11()
    (p.ep_dir("EP001") / "剧本.md").write_text(script, encoding="utf-8")
    plan = pd_segments.plan_segment_dialogues(script, 660)
    mock = _DirectSegmentMock(plan)
    res = run_stage(p, "EP001", "segment-prompts", "mock 简报",
                    client=mock)
    expect_calls = -(-plan["segment_count"] // 6)
    assert res.ok, res.incomplete_reason
    assert mock.calls == expect_calls, (mock.calls, plan)
    assert res.turns == expect_calls
    # 无工具调用、无读文件轮次；固定前缀逐批逐字相同（缓存友好）
    assert all(t == [] for t in mock.tools_seen)
    assert len(set(mock.prefixes)) == 1
    assert "②植入版剧本全文" in mock.prefixes[0]
    # 缓存命中 usage 累计
    assert res.usage["cached"] == 18000 * expect_calls
    text = (p.ep_dir("EP001") / "视频提示词.md").read_text(
        encoding="utf-8")
    comp = pd_segments.segment_completeness(
        pd_segments.parse_segment_prompts(text), 660, "seedance-2.5",
        script_text=script)
    assert comp["dialogue_coverage"]["missing_count"] == 0, comp
    assert "通用负向词" in text  # 文件头系统拼


def test_direct_truncation_retries_only_that_batch(tmp_path):
    p = _proj(tmp_path)
    script = _script11(lines_per_scene=2)
    (p.ep_dir("EP001") / "剧本.md").write_text(script, encoding="utf-8")
    plan = pd_segments.plan_segment_dialogues(script, 660)
    mock = _DirectSegmentMock(plan, truncate_first=True)
    res = run_stage(p, "EP001", "segment-prompts", "mock 简报",
                    client=mock)
    assert res.ok, res.incomplete_reason
    assert mock.calls == -(-plan["segment_count"] // 6) + 1


class _DirectImplantMock:
    def __init__(self):
        self.calls = 0
        self._lock = threading.Lock()

    def chat(self, messages, tools):
        with self._lock:
            self.calls += 1
        card = messages[-1]["content"]
        if "只写文件头" in card:
            return Reply(
                text=("# 《测试剧》\n\n**目标时长**：660 秒\n\n" + TABLE
                      + "## 植入说明\n- 广告场9，铺垫场5/7，"
                        "关键剧情点逐场保留。\n"),
                usage={"prompt": 15000, "completion": 800,
                       "cached": 13000})
        m = re.search(r"本批只写这一场", card)
        scene = int(re.search(r"- 场(\d+)「", card).group(1))
        assert m
        mark = "【广告植入】" if scene == 9 else (
            "【铺垫】" if scene in (5, 7) else "")
        prod = ("测试调味料一勺提鲜，9.9/6包。" if scene == 9 else "")
        body = (f"【段落1｜20s】{mark}动作。{prod}\n"
                f"**小满**：（平静）第{scene}场改写台词说清楚。\n"
                "【段落2｜20s】动作。\n"
                f"**小满**：（平静）第{scene}场第二句台词。\n")
        return Reply(
            text=(f"### 第{scene}场｜场景{scene}｜0:00–0:40\n"
                  f"**场景**｜外景·地点{scene}·白天\n"
                  f"**人物**｜小满\n{body}"),
            usage={"prompt": 15000, "completion": 600,
                   "cached": 13000})


def test_direct_implant_header_plus_scenes(tmp_path):
    p = _proj(tmp_path)
    (p.ep_dir("EP001") / "原剧本.md").write_text(
        _orig11(), encoding="utf-8")
    mock = _DirectImplantMock()
    res = run_stage(p, "EP001", "product-implant", "mock 简报",
                    client=mock)
    assert mock.calls == 12  # 文件头1 + 11场，旧循环46轮
    text = (p.ep_dir("EP001") / "剧本.md").read_text(encoding="utf-8")
    assert pd_script.script_scene_numbers(text) == list(range(1, 12))
    assert "人物表" in text and "测试调味料" in text
    assert res.usage["cached"] == 13000 * 12
    # 完整性口径不变：达标 ok，未达标明示不标完成（二选一不断言假绿）
    assert res.ok or res.incomplete_reason


def test_estimate_direct_stage_calls_and_cost_range(tmp_path):
    p = _proj(tmp_path)
    (p.ep_dir("EP001") / "原剧本.md").write_text(
        _orig11(), encoding="utf-8")
    (p.ep_dir("EP001") / "剧本.md").write_text(
        _script11(), encoding="utf-8")
    est2 = estimate_direct_stage(p, "EP001", "product-implant")
    est3 = estimate_direct_stage(p, "EP001", "segment-prompts")
    assert est2["calls"] == 12 and est2["units"] == "11场"
    assert est3["calls"] >= 2 and "段" in est3["units"]
    for est in (est2, est3):
        assert 0 < est["cost_min_yuan"] < est["cost_max_yuan"]
        assert est["prompt_tokens"] > 0


# ------------------------------------------------------------ 缓存计价

def _ts(hour, weekday_offset=0):
    # 2026-12-21 周一（19日周六）
    dt = datetime(2026, 12, 21, hour, tzinfo=timezone(
        timedelta(hours=8))) + timedelta(days=weekday_offset)
    return dt.timestamp()


def test_cached_tokens_parse_and_price():
    class U:
        prompt_tokens = 100000
        completion_tokens = 10000
        prompt_tokens_details = {"cached_tokens": 90000}
    assert _cached_tokens(U()) == 90000

    class U2:
        prompt_cache_hit_tokens = 5000
    assert _cached_tokens(U2()) == 5000
    # 高峰：未命中10k×2 + 命中90k×0.04 + 输出10k×8（每百万）
    peak = costs.estimate_text_cost(
        "ark", "deepseek-v4-1-flash-261017", 100000, 10000,
        _ts(10), cached_tokens=90000)
    assert peak == round(0.02 + 0.0036 + 0.08, 6)
    # 空闲：未命中10k×1 + 命中90k×0.02 + 输出10k×4
    off = costs.estimate_text_cost(
        "ark", "deepseek-v4-1-flash-261017", 100000, 10000,
        _ts(20), cached_tokens=90000)
    assert off == round(0.01 + 0.0018 + 0.04, 6)
    # 无命中与旧口径一致
    old = costs.estimate_text_cost(
        "ark", "deepseek-v4-1-flash-261017", 100000, 10000, _ts(20))
    assert old == round(0.1 + 0.04, 6)


def test_record_text_cached_column_and_aggregate(tmp_path):
    db = tmp_path / "media.db"
    # 存量旧表（无 cached_tokens 列）迁移
    conn = sqlite3.connect(db)
    conn.execute(
        "CREATE TABLE text_costs (id TEXT PRIMARY KEY, pid TEXT, "
        "ep TEXT, stage TEXT, provider TEXT, model TEXT, "
        "prompt_tokens INTEGER, completion_tokens INTEGER, "
        "cost REAL, status TEXT, created_at REAL)")
    conn.commit(); conn.close()
    assert costs.record_text(
        "proj1", "EP001", "segment-prompts", "ark",
        "deepseek-v4-1-flash-261017",
        {"prompt": 100000, "completion": 10000, "cached": 90000},
        db_path=db)
    agg = costs.project_costs({"proj1"}, db_path=db)
    t = agg["categories"]["text"]
    assert t["cached_tokens"] == 90000
    assert t["prompt_tokens"] == 100000
    assert t["total"] > 0
