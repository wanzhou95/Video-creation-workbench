"""按项目成本：分类数量×单价、pending 不计、失败已扣/退款、文本估算、mock 隔离。"""
import json
import time

from app import costs


def _media(**kw):
    base = {"pid": "p1", "provider": "seedance2.5", "model": "FY-seedance2.5-flash",
            "node_type": "segment", "suite": "api", "status": "succeeded",
            "seconds": 12, "price": 0.18, "cost": 2.16, "params_json": "{}"}
    base.update(kw)
    return base


def test_categories_quantity_and_total():
    rows = [
        _media(), _media(),                                    # 视频 2 段
        _media(provider="volcengine-image", model="seedream",
               node_type="asset", seconds=0, price=0.12, cost=0.12),
        _media(provider="volcengine-image", model="seedream",
               node_type="asset", seconds=0, price=0.12, cost=0.12),
        _media(suite="muse", provider="muse", cost=0, price=0),
    ]
    text = [{"status": "succeeded", "prompt_tokens": 100000,
             "completion_tokens": 10000, "cost": 0.28}]
    agg = costs.aggregate(rows, text)
    assert agg["categories"]["video"]["count"] == 2
    assert agg["categories"]["video"]["total"] == 4.32
    assert agg["categories"]["video"]["seconds"] == 24
    assert agg["categories"]["image"]["count"] == 2
    assert agg["categories"]["image"]["total"] == 0.24
    assert agg["categories"]["image"]["price_breakdown"]["0.12"]["count"] == 2
    assert agg["categories"]["text"]["count"] == 1
    assert agg["categories"]["text"]["total"] == 0.28
    assert agg["categories"]["muse"]["count"] == 1
    assert agg["categories"]["muse"]["total"] == 0
    assert agg["total_cost"] == 4.84


def test_pending_not_counted_failed_charged_and_refund():
    rows = [
        _media(status="pending"),                              # 进行中不计总价
        _media(status="failed",                                # 已扣未退：计入
               params_json=json.dumps({"charged": True})),
        _media(status="failed",                                # 已扣全退：净额 0
               params_json=json.dumps({"charged": True, "refunded": 2.16})),
        _media(status="failed"),                               # 无标记：不计单列
        _media(params_json=json.dumps({"refunded": 0.5})),     # 成功后部分退款冲减
    ]
    agg = costs.aggregate(rows, [])
    assert agg["pending"] == {"count": 1, "estimated": 2.16}
    assert agg["failed_charged"] == {"count": 2, "total": 2.16}
    assert agg["failed_uncounted"]["count"] == 1
    assert agg["refunded_total"] == 2.66
    # 总价 = 失败已扣 2.16 + 成功净额 1.66；pending 不在内
    assert agg["total_cost"] == 3.82


def test_text_estimate_peak_offpeak_and_unknown():
    # 2026-12-16 周三 10:00 北京时间 = 高峰 输入2/输出8
    peak_ts = time.mktime(time.strptime("2026-12-16 02:00:00", "%Y-%m-%d %H:%M:%S")) \
        - time.timezone  # UTC 02:00 = 北京 10:00（与本机时区无关地构造）
    # 直接用北京时区构造更稳：epoch = 北京墙钟 - 8h
    import calendar
    peak_ts = calendar.timegm((2026, 12, 16, 2, 0, 0))    # UTC02 = 北京10 高峰
    off_ts = calendar.timegm((2026, 12, 16, 14, 0, 0))    # UTC14 = 北京22 空闲
    m = "deepseek-v4-1-flash-261017"
    assert costs.estimate_text_cost("ark", m, 1_000_000, 1_000_000, peak_ts) == 10.0
    assert costs.estimate_text_cost("ark", m, 1_000_000, 1_000_000, off_ts) == 5.0
    assert costs.estimate_text_cost("siliconflow", m, 100, 100, peak_ts) is None
    assert costs.estimate_text_cost("ark", "other-model", 100, 100, peak_ts) is None


def test_record_text_isolated_db_and_pytest_skip(tmp_path):
    db = tmp_path / "media.db"
    # pytest 下不传 db_path 不落真实库
    assert costs.record_text("p1", "EP001", "script-source", "ark",
                             "deepseek-v4-1-flash-261017",
                             {"prompt": 1000, "completion": 500}) is False
    assert costs.record_text("p1", "EP001", "script-source", "ark",
                             "deepseek-v4-1-flash-261017",
                             {"prompt": 1000, "completion": 500},
                             db_path=db) is True
    agg = costs.project_costs({"p1"}, db_path=db)
    assert agg["categories"]["text"]["count"] == 1
    assert agg["categories"]["text"]["prompt_tokens"] == 1000
    # 假 pid 不在集合内不计
    assert costs.project_costs({"pd_proj"}, db_path=db)["total_cost"] == 0
