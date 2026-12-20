"""创作页控件回归：无项目/接口失败也不能只剩 Muse、价格预览可点、秒数可输入。"""
from pathlib import Path
import pytest
from app import create_video
from app.tests._adapter_src import adapter_source

ROOT = Path(__file__).resolve().parents[2]
ADAPTER = adapter_source()
INDEX = (ROOT / "app/web/index.html").read_text(encoding="utf-8")

def test_no_project_still_inits_creation_controls():
    assert "enhanceHome();  // 无项目也要绑创作页控件" in ADAPTER
    assert "initCreateVideo();     // 创作页控件页面加载即绑" in ADAPTER

def test_fallback_models_keep_paid_options():
    for k in ("wan3", "happywan", "seedance", "seedance-2.5", "minimax-h3"):
        assert k in ADAPTER and f'value="{k}"' in INDEX
    for k in ("volcengine", "siliconflow", "siliconflow-kontext", "minimax"):
        assert k in ADAPTER
    assert "CV.loadError" in ADAPTER  # 接口失败可见提示，不静默

def test_price_preview_clickable_with_feedback():
    assert '<button type="button" class="cpill" id="cvPrice"' in INDEX
    assert "cvEl('cvPrice').onclick = () => cvPreview(true)" in ADAPTER
    assert "价格预览失败" in ADAPTER and "价格预览：" in ADAPTER

def test_duration_direct_input():
    assert 'id="cvDurationVal" type="number"' in INDEX
    assert "applyDurInput" in ADAPTER and "秒数请输入" in ADAPTER

def test_preview_empty_prompt_still_prices():
    p = create_video.preview(prompt="", model="happywan", mode="text_to_video",
                             duration=10, aspect="16:9", resolution="720P", image_count=0)
    assert p["estimated_cost"] == pytest.approx(6.0)
    assert p["label"] == "HappyWan"
    pi = create_video.preview_image(prompt="", model="volcengine", mode="text_to_image",
                                    aspect="16:9", image_count=0)
    assert pi["estimated_cost"] == pytest.approx(0.12)

def test_seedance25_default_480_manual_720_kept():
    p = create_video.preview(prompt="", model="seedance-2.5",
                             mode="text_to_video", duration=10,
                             aspect="16:9", resolution="", image_count=0)
    assert p["resolution"] == "480P" and p["estimated_cost"] == pytest.approx(1.7)
    p = create_video.preview(prompt="", model="seedance-2.5",
                             mode="text_to_video", duration=10,
                             aspect="16:9", resolution="720P", image_count=0)
    assert p["resolution"] == "720P" and p["estimated_cost"] == pytest.approx(3.1)
    assert "cvResolutionChoice" in ADAPTER
    assert "default_resolution: '480P'" in ADAPTER


def test_create_still_requires_prompt():
    with pytest.raises(ValueError):
        create_video.validate(prompt="", model="muse", mode="text_to_video",
                              duration=10, aspect="16:9", resolution="720P", image_count=0)
