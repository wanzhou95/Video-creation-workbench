"""步骤门禁回归：可达性以产物存在为准，早期空步不锁死已生成步。

复现：三沙民宿卖点未填（①未完成）但②-⑥产物齐全打勾，旧逻辑
frontier=0 -> maxStep=1，后续步全锁、⑦灰色，重新打开停在①。
"""
from pathlib import Path

INDEX = Path(__file__).resolve().parents[1] / "web" / "index.html"


def test_furthest_artifact_unlocks_later_steps():
    html = INDEX.read_text(encoding="utf-8")
    # jump 与 studioHead 两处同口径：最远已生成步 +1 可达
    assert html.count("const furthest = done.reduce((m,x,i)=>x?i+1:m, 0);") == 2
    assert "Math.max(frontier === -1 ? 7 : frontier + 1, furthest + 1)" in html
    assert "Math.max(frontier === -1 ? steps.length : frontier + 1, furthest + 1)" in html
    # 旧锁死逻辑不得回归
    assert "const maxStep = frontier === -1 ? 7 : frontier + 1;" not in html


def test_locked_step_toast_names_step_and_jumps():
    html = INDEX.read_text(encoding="utf-8")
    # 横幅说明具体哪步待完成，并跳到该步（不是只弹一句泛话）
    assert "已跳到待完成步" in html
    assert "先完成「'+steps[maxStep-1]+'」" in html
    # 锁定步点击走 jump（内部拦截+跳转），不再只是 toast
    assert "cursor:not-allowed" not in html.split("const locked = s > maxStep;")[1].split("join('')")[0]


def test_left_nav_order_product_before_nodes_and_muse():
    adapter = (INDEX.parent / "adapter.js").read_text(encoding="utf-8")
    # 节点工作台插在商品短剧后面（无商品时退回漫剧后）
    assert "document.querySelector('.nav-item[data-nav=\"product\"]')\n        || document.querySelector('.nav-item[data-nav=\"manju\"]')" in adapter
    # 商品短剧插入后把已存在的节点/Muse 移到其下面，顺序不依赖初始化先后
    assert "['nodes', 'muse-auto'].forEach(nav => {" in adapter
