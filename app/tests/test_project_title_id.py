"""项目标题显示项目 ID（冻结期小修）：同名项目靠 ID 区分。

工作室页头（/short 同壳）标题 = 名称（ID）· EP001；名称为空/与 ID
相同只显示一个；ID 缺失回落原名称。项目名编辑框只回填原始名，
带 ID 的显示名不能被改名保存写回标题。
"""
from pathlib import Path
from app.tests._adapter_src import adapter_source

WEB = Path(__file__).resolve().parent.parent / "web"


def test_studio_title_includes_project_id():
    adapter = adapter_source()
    index = (WEB / "index.html").read_text(encoding="utf-8")
    # adapt() 页头标题走 projLabel（名称（ID）），漫剧/商品短剧再缀 EP001
    assert "const label = projLabel(meta) || String(meta.title || '');" in adapter
    assert "(isManju || isProduct) ? label + ' · EP001' : label" in adapter
    # 旧写法（只显示名称+EP001）不得回归
    assert "meta.title + ' · EP001'" not in adapter
    # projLabel：名称为空/与 ID 相同只显示一个，ID 缺失不加空括号
    assert "t && id && t !== id ? t + '（' + id + '）' : (t || id)" in adapter
    # meta.name 为名称（ID）、rawTitle 为原始名，编辑框只回填原始名
    assert "name: label || title, id: meta.id || '', rawTitle: meta.title || ''" in adapter
    assert "nameInput.value = meta.title || pMeta.rawTitle || nameInput.value;" in adapter
    # 工作室页头只显示标题 + 画幅·时长，不再重复项目名
    assert "'<div class=\"sname\">'+esc(p.meta.title)+'<span>'+p.meta.aspect" in index
    # 首页/历史项目卡名称带 ID，同名项目可区分
    assert "p.title+'（'+p.id+'）'" in index
    # 门禁弹窗项目行同口径
    assert "projLabel(META) || META.title || ''" in adapter
