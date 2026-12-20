"""adapter拆分段跨段裸名引用回归（2026-12-20项目弹窗点不进去）。

3b把projects段抽成classic script后，_pickProject裸名调用仍留在
adapter.js残余IIFE内的_confirmLeavePdDocEdit/_confirmLeaveNodeText/reload，
点击即ReferenceError、弹窗无反应；account段登录落地的
shortLanding/minsuLanding/reload同理。残余须把这些名字导出到window，
抽出段函数体在点击时求值即可解析。本测试静态守卫：抽出段裸名调用的
残余顶层函数，必须已定义在抽出段/index内联，或由残余window导出。
"""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"


def _top_level_functions(text, indent=""):
    return set(re.findall(
        r"^" + indent + r"(?:async function|function)\s+([A-Za-z_$][\w$]*)",
        text, re.M))


def test_extracted_segments_bare_calls_resolve():
    residual = (WEB / "adapter.js").read_text(encoding="utf-8")
    residual_fns = _top_level_functions(residual, indent="  ")
    exported = set(re.findall(r"window\.([A-Za-z_$][\w$]*)\s*=", residual))
    index = (WEB / "index.html").read_text(encoding="utf-8")
    index_fns = set(re.findall(r"(?:function|let|const|var)\s+([A-Za-z_$][\w$]*)", index))

    extracted = sorted(WEB.glob("adapter-*.js"))
    defined = set()
    for f in extracted:
        defined |= _top_level_functions(f.read_text(encoding="utf-8"))

    unresolved = {}
    for f in extracted:
        text = f.read_text(encoding="utf-8")
        for name in sorted(residual_fns - defined - index_fns - exported):
            if re.search(r"(?<![\w$.])" + re.escape(name) + r"\s*\(", text):
                unresolved.setdefault(f.name, []).append(name)
    assert not unresolved, f"抽出段裸名调用残余IIFE未导出函数: {unresolved}"


def test_project_picker_dependencies_exported():
    residual = (WEB / "adapter.js").read_text(encoding="utf-8")
    for name in ("reload", "_confirmLeavePdDocEdit", "_confirmLeaveNodeText",
                 "shortLanding", "minsuLanding"):
        assert f"window.{name} = {name};" in residual
    projects = (WEB / "adapter-projects.js").read_text(encoding="utf-8")
    assert "el.onclick = () => _pickProject(el.dataset.pick, studioPage)" in projects
