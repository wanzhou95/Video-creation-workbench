"""拆分7c收官守卫：product_drama 转发层已删除，防回归。

口径：禁的是「模块引用」——import product_drama / from app import
product_drama / from app.product_drama import ...，以及字符串 patch
目标 "app.product_drama.xxx"。以下不算引用、不禁：注释与 docstring
里的历史提及、项目配置 flow 键 "product_drama"、Project.product_drama()
方法、routes 函数名 product_drama_*、测试文件名 test_product_drama_*。
调用方与测试一律直引 pd_assets/pd_segments/pd_script/pd_video/
pd_duration/pd_common/pd_doc_edit。
"""
from __future__ import annotations

import ast
import re
from pathlib import Path

_APP_DIR = Path(__file__).resolve().parent.parent  # app/
_MOD = "product" + "_drama"  # 拼接避免本文件字符串自命中 patch 目标扫描
_PATCH_TARGET = re.compile(r"^(app\.)?" + _MOD + r"\.[A-Za-z_]\w*(\.\w+)*$")


def _module_refs(path: Path) -> list[str]:
    tree = ast.parse(path.read_text(encoding="utf-8"))
    hits = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for a in node.names:
                if a.name.split(".")[-1] == _MOD:
                    hits.append(f"{path.name}:{node.lineno} import {a.name}")
        elif isinstance(node, ast.ImportFrom):
            if (node.module or "").split(".")[-1] == _MOD:
                hits.append(f"{path.name}:{node.lineno} from {node.module}")
            elif any(a.name == _MOD for a in node.names):
                hits.append(
                    f"{path.name}:{node.lineno} from {node.module} import {_MOD}")
        elif isinstance(node, ast.Constant) and isinstance(node.value, str):
            if _PATCH_TARGET.match(node.value):
                hits.append(f"{path.name}:{node.lineno} patch目标 {node.value}")
    return hits


def test_forwarding_module_deleted():
    assert not (_APP_DIR / "app" / (_MOD + ".py")).exists()


def test_no_product_drama_module_refs():
    hits = []
    for sub in ("app", "tests"):
        for path in sorted((_APP_DIR / sub).glob("*.py")):
            hits += _module_refs(path)
    assert hits == [], "转发层引用残留（改直引 pd_*）:\n" + "\n".join(hits)
