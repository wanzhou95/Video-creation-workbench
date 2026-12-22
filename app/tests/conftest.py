"""全局零费用哨兵：测试禁止真实网络/付费通道。

背景：test_image_default_provider 曾只 monkeypatch
volcengine_image_configured=False，settings.ark_api_key 仍是 .env 真 key，
run_image 绕过标志真发 Ark 生图（返回欠费未扣费）。
此后所有测试默认封死 requests/urllib/httpx 顶层/OpenAI 构造，
真要测请求组装的用例在用例内 monkeypatch 覆盖为 fake（后设者胜）。
TestClient 走进程内 transport，不受影响。
"""
import urllib.request

import pytest


def _boom(name):
    def _raise(*args, **kwargs):
        raise AssertionError(
            f"测试禁止真实网络调用 {name}：请在用例内 monkeypatch 为 fake，"
            "或确认付费入口在触网前已被拦截")
    return _raise


@pytest.fixture(autouse=True)
def _no_real_network(monkeypatch):
    try:
        import requests
        for fn in ("get", "post", "put", "patch", "delete", "head",
                   "options", "request"):
            monkeypatch.setattr(requests, fn, _boom(f"requests.{fn}"))
    except ImportError:
        pass
    monkeypatch.setattr(urllib.request, "urlopen",
                        _boom("urllib.request.urlopen"))
    try:
        import httpx
        for fn in ("get", "post", "put", "patch", "delete", "head",
                   "options", "request", "stream"):
            if hasattr(httpx, fn):
                monkeypatch.setattr(httpx, fn, _boom(f"httpx.{fn}"))
    except ImportError:
        pass
    try:
        import openai
        monkeypatch.setattr(openai, "OpenAI", _boom("openai.OpenAI"))
        if hasattr(openai, "AsyncOpenAI"):
            monkeypatch.setattr(openai, "AsyncOpenAI",
                                _boom("openai.AsyncOpenAI"))
    except ImportError:
        pass
