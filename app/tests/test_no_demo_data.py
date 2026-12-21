"""防回归：运行时代码不得含写死演示数据（样例人物/剧情/项目名）。

阶段页只渲染当前项目真实文档，无文档显示空状态。
测试 fixture（mock_llm 等）不在扫描范围。
"""
from pathlib import Path
from app.tests._adapter_src import adapter_source

ROOT = Path(__file__).resolve().parents[2]
KEYWORDS = ["林晚", "陆沉", "敲门", "她没有点外卖", "街道（雨夜）", "旧手机（裂屏）",
            "minsu_xiamen", "manju_yuye", "warm-piano", "这个周末，把海景订下来",
            "20 章 → 8 集"]


def _runtime_sources():
    files = [ROOT / "app/web/index.html"] + sorted((ROOT / "app/web").glob("adapter*.js"))
    files += sorted((ROOT / "app/app").glob("*.py"))
    return files


def test_no_hardcoded_demo_data_in_runtime():
    hits = []
    for f in _runtime_sources():
        text = f.read_text(encoding="utf-8")
        for kw in KEYWORDS:
            if kw in text:
                hits.append(f"{f.name}: {kw}")
    assert not hits, "写死演示数据残留: " + "; ".join(hits)


def test_stage_pages_have_empty_states():
    html = (ROOT / "app/web/index.html").read_text(encoding="utf-8")
    # 旧漫剧②分析分集页已下线；民宿共用阶段页空状态保留
    for marker in ["还没有剧本", "还没有视觉设定",
                   "还没有分镜", "还没有视频提示词"]:
        assert marker in html, marker
    assert "还没有分析与分集结果" not in html


def test_motions_parsed_from_real_doc():
    js = adapter_source()
    assert "blocksOf(docs['视频提示词.md'])" in js
    assert "\n    motions,\n" in js  # adapt 透传真实解析结果，非写死空数组
