"""商品短剧重构①：模型注册表/段规划/段提示词解析校验/素材提取。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from app import pd_assets, pd_duration, pd_segments, pd_video

DOC = """# 测试片 段提示词

## 通用负向词（每段都带）

```
No subtitles, no watermark
```

## 段 1｜场 1｜街道 · 开场

**上传素材**：图 1 = `s1_街道.jpg`（场景首帧）、图 2 = `01_小林.jpg`（小林）

```
写实电影感短剧，街道，清晨。11.8 秒，六个分镜。
人物形象参考图2（小林），场景参考图1。
分镜1（0-2s）：全景，小林走进画面。
分镜2（2-3.9s）：中景，小林说："来了。"
分镜3（3.9-5.9s）：近景，表情变化。
分镜4（5.9-7.9s）：特写，手部动作。
分镜5（7.9-9.8s）：中景，转身。
分镜6（9.8-11.8s）：全景，定格。
音效：街道环境声。
风格：35mm 胶片。
```

## 段 2｜场 1｜街道 · 产品段

**上传素材**：图 1 = `s1_街道.jpg`（场景首帧）、图 2 = `01_小林.jpg`（小林）、图 3 = `_ref_product.png`（测试产品包装）

```
写实电影感短剧，街道。11.8 秒，六个分镜。
人物形象参考图2（小林），产品参考图3，场景参考图1。
分镜1（0-2s）：中景，拿出产品。
分镜2（2-3.9s）：特写，包装正面。
分镜3（3.9-5.9s）：近景，使用演示。
分镜4（5.9-7.9s）：特写，效果。
分镜5（7.9-9.8s）：中景，小林说："好用。"
分镜6（9.8-11.8s）：全景，收尾。
音效：环境声。
风格：干净侧光。
```
"""


def test_plan_10min_wan():
    plan = pd_duration.plan_segments(600, "wan3")
    assert plan["count"] == 50  # 平均约 12s/段估算，单段 5–28s 可变
    assert plan["duration_min"] == 5 and plan["duration_max"] == 28
    assert abs(plan["total_seconds"] - 600) < 12
    lo, hi = plan["ad_segment_range"]
    assert 0.55 <= lo / plan["count"] <= 0.65
    assert hi / plan["count"] <= 0.75


def test_parse_and_validate_ok():
    parsed = pd_segments.parse_segment_prompts(DOC)
    assert parsed["negative"] == "No subtitles, no watermark"
    assert len(parsed["segments"]) == 2
    assert parsed["segments"][0]["duration"] == 11.8
    assert parsed["total_seconds"] == 23.6
    assert pd_segments.validate_segments(parsed, "wan3") == []


def test_validate_seedance_ref_word_and_limit():
    parsed = pd_segments.parse_segment_prompts(DOC)
    # 引用词兼容：正文图N对 Seedance 图片N 口径也算引用，不误报
    errs = pd_segments.validate_segments(parsed, "seedance")
    assert not any("未引用" in e for e in errs)


def test_validate_catches_gap():
    bad = DOC.replace("分镜2（2-3.9s）", "分镜2（2.5-3.9s）", 1)
    errs = pd_segments.validate_segments(pd_segments.parse_segment_prompts(bad), "wan3")
    assert any("不相接" in e for e in errs)


def test_extract_assets_kinds():
    assets = pd_assets.extract_assets(pd_segments.parse_segment_prompts(DOC))
    kinds = {a["file"]: a["kind"] for a in assets}
    assert kinds == {"s1_街道.jpg": "scene", "01_小林.jpg": "character",
                     "_ref_product.png": "product"}
    char = [a for a in assets if a["kind"] == "character"][0]
    assert char["segments"] == [1, 2]


def test_price_preview():
    p = pd_video.segment_price("wan3", 11.8, "720P")
    assert p["cost"] == 7.08 and p["estimated"] is False
    s = pd_video.segment_price("seedance", 11.8, "720P")
    assert s["estimated"] is True and s["cost"] > p["cost"]


def test_format_block_per_model():
    assert "图1" in pd_segments.segment_format_block("wan3", 600)
    block = pd_segments.segment_format_block("seedance", 600)
    assert "图片1" in block and "最多 9 张" in block
