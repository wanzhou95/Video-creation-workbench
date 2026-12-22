"""生图默认通道统一火山 Seedream（2026-12-16）：未指定 provider 不再落 MiniMax。

历史：2026-12-14 只加了火山通道可选、创作页验证过，全局默认没切，
④设定图等未传 provider 的入口落到 MiniMax image-01-live（偏动漫风）。
本次统一：config 默认 volcengine、各入口未指定默认 Seedream、页面下拉
默认选中并标注 ¥0.12/张；MiniMax/Kolors/Kontext 保留手动切换。
mock/preview only，不真实计费。
"""
import json
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
import pytest

from app import create_video, media, nodes, pd_assets
from app.config import settings
from app.project import Project
from app.tests._adapter_src import adapter_source

ROOT = Path(__file__).resolve().parent.parent


@pytest.fixture()
def proj(tmp_path, monkeypatch):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    (root / "short-drama.json").write_text(json.dumps(
        {"title": "demo", "generation_suite": "api",
         "format": {"aspect_ratio": "9:16"}}), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    monkeypatch.setattr(settings, "projects_root", tmp_path)
    return Project(root)


def test_config_and_env_example_default_volcengine():
    cfg = (ROOT / "app" / "config.py").read_text(encoding="utf-8")
    assert '_env("IMAGE_PROVIDER", "volcengine")' in cfg
    example = (ROOT / ".env.example").read_text(encoding="utf-8")
    assert "IMAGE_PROVIDER=volcengine" in example
    assert "IMAGE_PROVIDER=minimax" not in example


def test_unspecified_provider_defaults_seedream_everywhere(proj, monkeypatch):
    monkeypatch.setattr(settings, "image_provider", "volcengine")
    assert media.default_image_provider() == "volcengine"
    assert media.default_image_provider(None) == "volcengine"
    assert media.image_model_for() == settings.seedream_image_model
    assert media.capabilities()["image_provider"] == "volcengine"
    assert pd_assets._asset_image_provider() == "volcengine"
    assert pd_assets._asset_image_provider(None) == "volcengine"
    # 节点 preview 未指定 provider：Seedream + ¥0.12
    out = nodes._preview(proj, ep="EP001", suite="api", kind="image",
                         mode="text_to_image", prompt="x", node_id="n",
                         params={}, references=[])
    assert out["provider"] == "volcengine"
    assert out["model"] == settings.seedream_image_model
    assert out["estimated_cost"] == 0.12
    # 参考图生图未指定 provider 也走 Seedream（支持参考图，不再被 MiniMax 灰化）
    out2 = nodes._preview(proj, ep="EP001", suite="api", kind="image",
                          mode="image_to_image", prompt="x", node_id="n",
                          params={}, references=[{"path": "a.png"}])
    assert out2["provider"] == "volcengine" and out2["estimated_cost"] == 0.12


def test_explicit_provider_still_honored():
    # 手动切换保留：显式 minimax/siliconflow 不被默认覆盖
    assert media.default_image_provider("minimax") == "minimax"
    assert media.default_image_provider("siliconflow") == "siliconflow"
    assert pd_assets._asset_image_provider("minimax") == "minimax"


def test_missing_ark_key_errors_not_silent_minimax(proj, monkeypatch):
    monkeypatch.setattr(settings, "image_provider", "volcengine")
    monkeypatch.setattr(settings, "volcengine_image_configured", False)
    # 真 key 必须一并清空：只关 configured 标志曾真发 Ark（欠费未扣费）；
    # conftest 网络哨兵兜底，触网即 AssertionError 而非计费请求
    monkeypatch.setattr(settings, "ark_api_key", "")
    with pytest.raises(media.MediaError, match="ARK_API_KEY"):
        media.run_image("一只猫", pid="demo")  # 未指定 provider
    with pytest.raises(media.MediaError, match="未知生图供应商"):
        media.run_image("一只猫", pid="demo", provider="nope")


def test_creation_image_label_and_price():
    spec = create_video.CREATE_IMAGE_MODELS["volcengine"]
    assert "火山 Seedream-5.0-flash" in spec["label"]
    assert "¥0.12/张" in spec["label"] and spec["price"] == 0.12
    # MiniMax/Kolors/Kontext 仍在注册表可手动选
    for k in ("minimax", "siliconflow", "siliconflow-kontext", "muse"):
        assert k in create_video.CREATE_IMAGE_MODELS


def test_frontend_dropdowns_default_seedream():
    adapter = adapter_source()
    # 节点图片创作下拉：火山第一项（默认选中）且标注价格，MiniMax 不再打头
    assert ("'<option value=\"volcengine\">火山 Seedream-5.0-flash · ¥0.12/张</option>"
            "<option value=\"siliconflow\">硅基流动 Kolors/Kontext</option>"
            "<option value=\"minimax\">MiniMax Image</option></select>'") in adapter
    # 创作页图片默认选 volcengine（付费开通时），手动选过尊重选择
    assert "CV.chosen[CV.kind]" in adapter  # 手动选过优先恢复
    assert "? 'volcengine'" in adapter  # 没选过默认火山
    canvas = (ROOT / "web" / "canvas3.js").read_text(encoding="utf-8")
    assert "火山 Seedream-5.0-flash" in canvas
