"""前端作用域回归：确认弹窗函数不能困在 enhanceHome 闭包里。

实测 bug：askRegenDownstream 定义在 enhanceHome 内，设定确认/确认回写
（enhanceHome 外）调用报 "askRegenDownstream is not defined"，点确认没反应。
队列确认在 enhanceHome 内所以正常。STAGE_LABEL_JS 同类（过期横幅在外面用）。
"""
import re
from pathlib import Path
from app.tests._adapter_src import adapter_source

WEB = Path(__file__).resolve().parent.parent / "web"
ADAPTER = adapter_source()
INDEX = (WEB / "index.html").read_text(encoding="utf-8")


def test_ask_regen_downstream_in_shared_scope():
    define = ADAPTER.index("async function askRegenDownstream")
    enhance = ADAPTER.index("async function enhanceHome")
    assert define < enhance, "askRegenDownstream 必须定义在 enhanceHome 外的共用作用域"
    assert ADAPTER.index("const STAGE_LABEL_JS") < enhance
    # 三处确认调用都在：队列确认 / 设定确认·定稿 / 确认回写
    assert ADAPTER.count("await askRegenDownstream(stage)") == 3


def test_no_enhance_home_local_used_outside():
    """enhanceHome 内定义的函数/常量，外面（showLoginGate 之后）不得直接引用。"""
    start = ADAPTER.index("async function enhanceHome")
    end = ADAPTER.index("function showLoginGate")
    inside, outside = ADAPTER[start:end], ADAPTER[end:]
    defs = set(re.findall(r"^  (?:async )?function (\w+)", inside, re.M))
    defs |= set(re.findall(r"^  (?:const|let) (\w+)", inside, re.M))
    leaked = {d for d in defs if re.search(r"\b" + re.escape(d) + r"\b", outside)}
    assert not leaked, f"enhanceHome 内部定义被外面引用（运行时 not defined）: {sorted(leaked)}"


def test_onclick_handlers_reachable():
    """index/adapter 里 onclick="fn(...)" 的 fn 必须全局可达：
    index 内联 function 定义，或 window.fn = 挂载。"""
    names = set(re.findall(r'onclick=\\?"([A-Za-z_$][\w$]*)', INDEX + ADAPTER))
    names |= set(re.findall(r"onclick='([A-Za-z_$][\w$]*)", INDEX + ADAPTER))
    names -= {"window", "location", "document", "var", "this", "event", "return"}
    missing = []
    for n in sorted(names):
        if re.search(r"function " + re.escape(n) + r"\s*\(", INDEX):
            continue
        if re.search(r"window\." + re.escape(n) + r"\s*=", INDEX + ADAPTER):
            continue
        missing.append(n)
    assert not missing, f"onclick 函数全局不可达: {missing}"
