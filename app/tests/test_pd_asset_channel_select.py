"""④设定图确认框生图模型选择：通道清单/校验、单张与批量按所选通道走、
Muse 建队列不调付费、付费禁用拦截、前端下拉接线。"""
import json, sys
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import media, product_drama
from app.project import Project


def _proj(tmp_path, monkeypatch, suite="api"):
    root = tmp_path / "demo"
    (root / "剧集" / "EP001").mkdir(parents=True)
    cfg = {"title": "demo", "generation_suite": suite,
           "creator_authority": {"production_profile": {"choices": {"form": "商品短剧"}}},
           "product_drama": {"flow": "drama10", "target_model": "wan3",
                             "product": {"name": "湿巾"}}}
    (root / "short-drama.json").write_text(
        json.dumps(cfg, ensure_ascii=False), encoding="utf-8")
    monkeypatch.setattr(media, "_DB_PATH", tmp_path / "media.db")
    (root / "剧集" / "EP001" / "视频提示词.md").write_text(
        "## 段 1｜场 1｜客厅 · 开场\n\n"
        "**上传素材**：图 1 = `01_苏晚.jpg`（苏晚）\n\n"
        "```text\n分镜1（0-5s）：苏晚走进客厅 图1\n```\n", encoding="utf-8")
    return Project(root)


def test_image_channels_listed_with_price_and_configured(monkeypatch):
    monkeypatch.setattr(media.settings, "volcengine_image_configured", True)
    monkeypatch.setattr(media.settings, "minimax_image_configured", False)
    monkeypatch.setattr(media.settings, "siliconflow_api_key", "x")
    chans = media.image_channels()
    by_provider = {}
    for c in chans:
        by_provider.setdefault(c["provider"], []).append(c)
    assert by_provider["volcengine"][0]["price"] == 0.12
    assert by_provider["volcengine"][0]["configured"] is True
    assert by_provider["volcengine"][0]["reference_image"] is True
    assert by_provider["muse"][0]["price"] == 0
    assert by_provider["minimax"][0]["configured"] is False
    kolors = [c for c in by_provider["siliconflow"]
              if c["model"] == "Kwai-Kolors/Kolors"][0]
    assert kolors["reference_image"] is False
    assert media.capabilities()["image_channels"] == chans


def test_validate_image_channel_rejects_unknown():
    assert media.validate_image_channel("siliconflow", "Kwai-Kolors/Kolors") == \
        ("siliconflow", "Kwai-Kolors/Kolors")
    with pytest.raises(ValueError):
        media.validate_image_channel("nope", None)
    with pytest.raises(ValueError):
        media.validate_image_channel("volcengine", "Kwai-Kolors/Kolors")


def test_assets_status_carries_channels(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    st = product_drama.assets_status(p, "EP001")
    providers = [c["provider"] for c in st["image_channels"]]
    assert providers[0] == "volcengine" and "muse" in providers


def test_single_gen_muse_channel_builds_task_without_paid_call(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, suite="api")

    def boom(*a, **k):
        raise AssertionError("Muse 通道不应调用付费生图")

    monkeypatch.setattr(media, "run_image", boom)
    out = product_drama.custom_asset(
        p, "EP001", kind="character", name="苏晚", file_id="01_苏晚.jpg",
        prompt="人物图：苏晚", suite="muse")
    assert out["status"] == "muse_task" and out["task_id"]


def test_single_gen_selected_provider_and_model(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    pv = product_drama.custom_asset(
        p, "EP001", kind="character", name="苏晚", file_id="01_苏晚.jpg",
        suite="api", provider="siliconflow", model="Kwai-Kolors/Kolors",
        preview=True)
    assert pv["provider"] == "siliconflow"
    assert pv["model"] == "Kwai-Kolors/Kolors"
    assert pv["estimated_cost"] == 0

    seen = {}

    def fake_run_image(prompt, **kw):
        seen.update(kw)
        out = tmp_path / "gen.png"
        out.write_bytes(b"png")
        return {"output_path": str(out), "version": 1}

    monkeypatch.setattr(media, "run_image", fake_run_image)
    out = product_drama.custom_asset(
        p, "EP001", kind="character", name="苏晚", file_id="01_苏晚.jpg",
        prompt="人物图：苏晚", suite="api", confirm=True,
        provider="siliconflow", model="Kwai-Kolors/Kolors")
    assert out["status"] == "generated"
    assert seen["provider"] == "siliconflow"
    assert seen["image_model"] == "Kwai-Kolors/Kolors"


def test_batch_gen_uses_selected_channel_for_whole_batch(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch)
    seen = []

    def fake_run_image(prompt, **kw):
        seen.append((kw.get("provider"), kw.get("image_model")))
        out = tmp_path / f"gen{len(seen)}.png"
        out.write_bytes(b"png")
        return {"output_path": str(out), "version": 1}

    monkeypatch.setattr(media, "run_image", fake_run_image)
    out = product_drama.generate_assets(
        p, "EP001", suite="api", confirm=True,
        provider="minimax", model="image-01-live")
    assert out["provider"] == "minimax" and out["model"] == "image-01-live"
    assert seen and all(s == ("minimax", "image-01-live") for s in seen)
    assert any(r["status"] == "generated" for r in out["results"])


def test_batch_gen_muse_channel_builds_tasks(tmp_path, monkeypatch):
    p = _proj(tmp_path, monkeypatch, suite="api")
    monkeypatch.setattr(media, "run_image",
                        lambda *a, **k: (_ for _ in ()).throw(
                            AssertionError("Muse 批量不应调用付费生图")))
    out = product_drama.generate_assets(p, "EP001", suite="muse")
    assert out["suite"] == "muse" and out["provider"] == "muse"
    assert any(r["status"] == "muse_task" for r in out["results"])


def test_endpoints_paid_gated_and_pass_channel():
    main = (Path(__file__).resolve().parent.parent / "app" / "main.py") \
        .read_text(encoding="utf-8")
    seg = main.split('"/api/projects/{pid}/product-drama/assets/generate"')[1][:2600]
    assert "_require_paid" in seg
    # 批量后台 job：通道校验后整批共用 provider/model
    assert "validate_image_channel" in seg and "_start_asset_batch" in seg
    seg2 = main.split('"/api/projects/{pid}/product-drama/assets/custom"')[1][:900]
    assert "_require_paid" in seg2


def test_frontend_channel_select_wiring():
    adapter = (Path(__file__).resolve().parent.parent / "web" / "adapter.js") \
        .read_text(encoding="utf-8")
    for token in ("pdImageChannel", "生图模型", "生图模型（整批统一）",
                  "pdChannelOptions", "pdDefaultChannel", "pdRememberChannel",
                  "localStorage", "未配置 key", "未开通付费功能",
                  "不支持参考图", "只能选 Muse ¥0",
                  "可在确认框换 Muse ¥0 或其他生图模型重试",
                  "pdBindChannelForm", "id=\"pdChannel\""):
        assert token in adapter, token
