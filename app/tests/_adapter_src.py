"""adapter分段文件拼接（架构拆分第3步）：按index.html中script加载顺序拼接
全部adapter-*.js分段 + adapter-init.js残余，返回与浏览器实际加载等价的全文，
供字符串断言类测试使用。此后每抽一段，只需保证index.html顺序正确，
本helper自动跟随，无需改测试。"""
import re
from pathlib import Path

WEB = Path(__file__).resolve().parent.parent / "web"


def adapter_files():
    idx = (WEB / "index.html").read_text(encoding="utf-8")
    names = re.findall(r'<script src="(adapter[^"?]*\.js)(?:\?[^"]*)?"></script>', idx)
    assert names, "index.html未找到adapter script标签"
    return names


def adapter_source():
    return "\n".join((WEB / n).read_text(encoding="utf-8") for n in adapter_files())
