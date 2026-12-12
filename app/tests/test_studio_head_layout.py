"""阶段页头部布局回归：进度条固定在标题行下方整行显示，不被操作区挤没。"""
from pathlib import Path

INDEX = Path(__file__).resolve().parents[1] / "web" / "index.html"


def test_steps_full_width_below_title_row():
    css = INDEX.read_text(encoding="utf-8")
    # 进度条独占第二行整宽（order 大于标题/操作区），不再与按钮同行被 flex 挤成 0 宽
    assert ".studio-head .steps{order:10;flex:0 0 100%;width:100%}" in css
    # 操作区可收缩可换行：任务状态条/确认按钮再多也不溢出遮挡
    assert ".studio-head .sact{display:flex;align-items:center;gap:8px;flex:1 1 auto;flex-wrap:wrap;justify-content:flex-end;min-width:0}" in css
