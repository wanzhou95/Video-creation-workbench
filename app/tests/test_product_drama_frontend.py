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


def test_stage_run_button_no_flicker():
    """生成中按钮稳定禁用态：enhance 不得重置，进度只增量更新。"""
    js = (WEB / "adapter.js").read_text(encoding="utf-8")
    # 运行态单一来源 + addGenButton 只读渲染
    assert "_stageRunState" in js and "applyStageRunState" in js
    assert "btn.id = 'genBtn'; btn.disabled = false;" not in js
    assert "生成中 · " in js and "第' + _stageRunState.turns + '轮" in js
    # 同父不移动 DOM（appendChild 摘下重挂会闪）
    assert "btn.parentElement !== anchor" in js
    # 运行锁状态条存在也重新套用禁用态，不再 return 放任重置
    assert "head.querySelector('#runLockBar')) return" not in js
    assert "runLockCancel" in js
    # 进度文字变化不触发整页 enhance
    assert "progressOnly" in js
    # 一键自动化/④进度面板轮询不整段重建取消按钮
    assert "panel.dataset.autoSig" in js
    assert "panel.replaceWith(tmp.firstChild)" not in js
    # ⑤恢复按钮未变化不重建
    assert "old.outerHTML === html" in js
