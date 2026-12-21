"""付费 API 欠费/余额不足错误提示（全 mock，无真实请求无计费）。

口径：overdue balance 等英文原文统一翻译中文充值提示、保留 Request id、
不标可重试；批量生成遇欠费立即停批汇总，已生成保留、未生成不计费。
"""
import sys
from pathlib import Path
from types import SimpleNamespace

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

import pytest

from app import media, nodes, pd_assets, pd_video, provider_errors as pe
from app.config import settings
from app.tests._adapter_src import adapter_source

WEB = Path(__file__).resolve().parent.parent / "web"
APP = Path(__file__).resolve().parent.parent / "app"


def test_balance_message_ark_overdue():
    raw = ("The request failed because your account has an overdue balance. "
           "Request id: 0217973630920465fbc2824c96fe07bca")
    msg = pe.friendly_error("火山方舟", raw, 403)
    assert "火山方舟账户余额不足/已欠费" in msg
    assert "火山方舟控制台充值后重试" in msg
    assert "0217973630920465fbc2824c96fe07bca" in msg
    assert "overdue" not in msg and "（可重试）" not in msg
    assert pe.is_balance_error("insufficient balance")
    assert pe.is_balance_error("", 402)
    assert pe.friendly_error("火山方舟", "invalid parameter", 400) is None


def test_ciyuan_402_maps_to_points_recharge(monkeypatch, tmp_path):
    monkeypatch.setattr(settings, "ciyuanart_api_key", "test-key")
    resp = SimpleNamespace(status_code=402, headers={},
                           text='{"error":"insufficient points"}')
    client = SimpleNamespace(post=lambda *a, **k: resp)
    with pytest.raises(ValueError) as ei:
        pd_video.run_ciyuan_video(client, {"model": "x"}, tmp_path / "o.mp4")
    assert "Ciyuan账户积分不足/已欠费" in str(ei.value)
    assert "Ciyuan 平台充值后重试" in str(ei.value)


def test_batch_assets_stops_on_balance(tmp_path, monkeypatch):
    assets = [{"file": f"s{i}.jpg", "name": f"场景{i}", "kind": "scene",
               "prompt_raw": "空镜场景"} for i in (1, 2, 3)]
    # 4c后 generate_assets 在 pd_assets 内裸名调用 assets_status，
    # patch 目标须是 pd_assets（转发层已于7c删除）
    monkeypatch.setattr(pd_assets, "assets_status",
                        lambda p, ep: {"assets": assets, "missing": assets,
                                       "segment_count": 3})
    monkeypatch.setattr(nodes, "effective_suite", lambda p, ep, s=None: "api")
    calls = []

    def fake_run_image(prompt, **kw):
        calls.append(kw["anchor_label"])
        if len(calls) == 2:
            raise media.MediaError(
                pe.balance_message("火山方舟", "overdue balance"), balance=True)
        out = kw["out_dir"] / (kw["anchor_label"] + ".jpeg")
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_bytes(b"fake")
        return {"output_path": str(out), "version": 1}

    monkeypatch.setattr(media, "run_image", fake_run_image)
    monkeypatch.setattr(nodes, "register_asset", lambda *a, **k: {"ok": True})
    proj = SimpleNamespace(root=tmp_path, product_drama=lambda: {},
                           config_path=tmp_path / "nope.json")
    out = pd_assets.generate_assets(proj, "EP001", suite="api", confirm=True)
    assert calls == ["s1", "s2"]            # 第 3 张不再提交
    assert out["stopped"]["reason"] == "balance"
    assert out["stopped"]["generated"] == 1
    assert out["stopped"]["not_generated"] == 2
    assert "未计费" in out["stopped"]["note"]
    assert [r["status"] for r in out["results"]] == ["generated", "failed_balance"]


def test_frontend_no_retry_suffix_on_balance():
    js = adapter_source()
    assert "const isBalanceErr" in js and "retrySuffix(e.message)" in js
    assert "生成失败：' + e.message + '（可重试）'" not in js
    assert "stopped_reason" in js or "余额不足已停止" in js  # 批量停批进度面板展示
    main = (APP / "main.py").read_text(encoding="utf-8") + \
        (APP / "routes_pd.py").read_text(encoding="utf-8")  # 6b1: ④批量停批搬 routes_pd
    assert 'stopped_reason="balance"' in main  # 段批量停批
