"""商品短剧重构⑥：前端五步面板与接线存在性（防串旧流程）。"""
import sys
from pathlib import Path
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
WEB = Path(__file__).resolve().parent.parent / "web"


def test_index_drama10_panels():
    html = (WEB / "index.html").read_text(encoding="utf-8")
    for fn in ("s1Drama", "s2Drama", "s3Drama", "s4Drama", "s5Drama", "isDrama10"):
        assert f"function {fn}" in html, fn
    assert "PD_STEPS = ['剧本来源', '商品植入', '段提示词', '设定图', '视频生成']" in html
    # 旧面板保留（存量 shortplay 不动）
    assert "function s1Product" in html and "function s2Product" in html


def test_adapter_drama10_wiring():
    js = (WEB / "adapter.js").read_text(encoding="utf-8")
    assert "bindProductDrama" in js
    assert "'script-source', '原剧本.md'" in js
    assert "'product-implant', '剧本.md'" in js
    assert "'segment-prompts', '视频提示词.md'" in js
    assert "/product-drama/reference-video" in js
    assert "/product-drama/segments/generate-all" in js
    assert "/product-drama/splice" in js
    assert "'原剧本.md'" in js  # DOC_NAMES 已含
