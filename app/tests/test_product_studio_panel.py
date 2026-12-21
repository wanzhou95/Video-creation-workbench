"""商品短剧工作室面板回归：step1/2 必须用商品专属面板，不得复用漫剧原著面板。

根因（2026-12-14 用户截图）：paintStudio 分发写死
``k === 'minsu' ? s1Minsu : s1Manju``，商品短剧落进漫剧「原著/点子」面板，
其「快评并分集」按钮还写死 jump('manju', 2)，点击直接跳到漫剧工作室。
"""
from pathlib import Path
from app.tests._adapter_src import adapter_source

WEB = Path(__file__).resolve().parents[1] / "web"
INDEX = (WEB / "index.html").read_text(encoding="utf-8")
ADAPTER = adapter_source()


def test_product_has_own_step1_step2_panels():
    assert "function s1Product(p){" in INDEX
    assert "function s2Product(p){" in INDEX
    # 商品面板讲商品图+卖点 / product-brief，不出现漫剧原著话术
    s1 = INDEX.split("function s1Product(p){", 1)[1].split("function s2Product(p){", 1)[0]
    assert "商品图 + 卖点" in s1
    assert "原著" not in s1
    assert "jump(\\'product\\',2)" in s1
    s2 = INDEX.split("function s2Product(p){", 1)[1].split("/* ---------- S2 民宿", 1)[0]
    assert "项目开发/product-brief.md" in s2
    assert "jump(\\'manju\\'" not in s2


def test_paint_studio_dispatches_product_branch():
    # 漫剧旧面板已删除：非民宿分支即商品面板，旧 s1Manju/s2Manju 不得回来
    for src in (INDEX, ADAPTER):
        assert "s1Minsu(p) : s1Product(p)" in src
        assert "s2Minsu(p) : s2Product(p)" in src
        assert "function s1Manju(p)" not in src
        assert "function s2Manju(p)" not in src
    # 旧的复用写法不得回来
    assert "商品短剧 step 1 复用漫剧" not in ADAPTER


def test_product_step_labels_match_stage_map():
    # step1=product-analyze（商品图+卖点），step2=develop（分析分集），标签须与映射一致
    assert "window.P_STEPS = ['商品图+卖点', '分析分集'" in ADAPTER
