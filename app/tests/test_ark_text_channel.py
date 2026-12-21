"""方舟 DeepSeek 文本主通道（2026-12-15 用户决定）：通道链顺序/思考参数/
主失败切兜底/TEXT_PROVIDER 回退/页面标注。全部 mock，不计费、不打印密钥。"""
import sys
import types
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from app.config import Settings
from app.llm import LLMClient
from app.tests._adapter_src import adapter_source

WEB = Path(__file__).resolve().parent.parent / "web"
APP = Path(__file__).resolve().parent.parent / "app"


def _settings(**over):
    s = Settings()
    s.text_provider = "ark"
    s.ark_api_key = "test-ark-key"
    s.ark_base_url = "https://ark.cn-beijing.volces.com/api/v3"
    s.ark_text_model = "deepseek-v4-1-flash-261017"
    s.ark_text_thinking = "disabled"
    s.llm_api_key = "test-sf-key"
    s.llm_base_url = "https://api.siliconflow.cn/v1"
    s.llm_model = "deepseek-ai/DeepSeek-V4.1-Flash"
    s.llm_fallback_api_key = "test-zhipu-key"
    s.llm_fallback_base_url = "https://open.bigmodel.cn/api/paas/v4"
    s.llm_fallback_model = "glm-4.7-flash"
    for k, v in over.items():
        setattr(s, k, v)
    return s


def _fake_openai(monkeypatch, fail_models=()):
    calls = []

    class _Msg:
        content = "你好"
        tool_calls = None

    class _Resp:
        choices = [types.SimpleNamespace(message=_Msg())]
        usage = types.SimpleNamespace(prompt_tokens=10, completion_tokens=2)

    class _Completions:
        def __init__(self, client):
            self.client = client

        def create(self, **kwargs):
            calls.append({"base_url": self.client.base_url,
                          "api_key": self.client.api_key, **kwargs})
            if kwargs["model"] in fail_models:
                raise RuntimeError("mock channel down")
            return _Resp()

    class _OpenAI:
        def __init__(self, api_key=None, base_url=None):
            self.api_key = api_key
            self.base_url = base_url
            self.chat = types.SimpleNamespace(completions=_Completions(self))

    monkeypatch.setitem(sys.modules, "openai", types.SimpleNamespace(OpenAI=_OpenAI))
    return calls


def test_default_chain_ark_primary_thinking_disabled():
    s = _settings()
    chans = s.text_channels()
    assert [c["provider"] for c in chans] == ["ark", "siliconflow", "zhipu"]
    assert chans[0]["model"] == "deepseek-v4-1-flash-261017"
    assert chans[0]["extra_body"] == {"thinking": {"type": "disabled"}}
    assert s.text_model_label() == "DeepSeek-V4.1-Flash（火山方舟）"
    assert "硅基流动" in s.text_fallback_label()
    assert s.text_configured()


def test_chat_primary_request_shape(monkeypatch):
    calls = _fake_openai(monkeypatch)
    client = LLMClient.from_settings(_settings())
    reply = client.chat([{"role": "user", "content": "只回复两个字：你好"}], [])
    assert reply.text == "你好" and reply.usage == {"prompt": 10, "completion": 2, "cached": 0}
    assert len(calls) == 1
    c = calls[0]
    assert c["base_url"] == "https://ark.cn-beijing.volces.com/api/v3"
    assert c["api_key"] == "test-ark-key"          # 鉴权头走 ARK key（mock 值）
    assert c["model"] == "deepseek-v4-1-flash-261017"
    assert c["extra_body"] == {"thinking": {"type": "disabled"}}
    assert client.used_fallback is False
    assert client.used_label == "DeepSeek-V4.1-Flash（火山方舟）"


def test_primary_fail_falls_to_siliconflow_then_zhipu(monkeypatch):
    calls = _fake_openai(monkeypatch, fail_models={"deepseek-v4-1-flash-261017"})
    client = LLMClient.from_settings(_settings())
    assert client.chat([{"role": "user", "content": "hi"}], []).text == "你好"
    assert [c["model"] for c in calls] == [
        "deepseek-v4-1-flash-261017", "deepseek-ai/DeepSeek-V4.1-Flash"]
    assert client.used_fallback is True and "硅基流动" in client.used_label

    calls = _fake_openai(monkeypatch, fail_models={
        "deepseek-v4-1-flash-261017", "deepseek-ai/DeepSeek-V4.1-Flash"})
    client = LLMClient.from_settings(_settings())
    assert client.chat([{"role": "user", "content": "hi"}], []).text == "你好"
    assert calls[-1]["model"] == "glm-4.7-flash"
    assert "智谱" in client.used_label


def test_text_provider_siliconflow_reverts_old_chain():
    s = _settings(text_provider="siliconflow")
    chans = s.text_channels()
    assert [c["provider"] for c in chans] == ["siliconflow", "zhipu"]
    assert "硅基流动" in s.text_model_label()


def test_ark_key_missing_label_falls_back_honestly():
    s = _settings(ark_api_key="")
    assert [c["provider"] for c in s.text_channels()] == ["siliconflow", "zhipu"]
    assert "火山方舟" not in s.text_model_label()


def test_thinking_can_be_enabled():
    s = _settings(ark_text_thinking="enabled")
    assert s.text_channels()[0]["extra_body"] == {"thinking": {"type": "enabled"}}


def test_node_model_override_uses_legacy_chain():
    s = _settings()
    chans = s.text_channels("some-legacy-model")
    assert chans[0]["model"] == "some-legacy-model"
    assert chans[0]["provider"] == "siliconflow"


def test_labels_wired_not_hardcoded_siliconflow():
    adapter = adapter_source()
    assert "原配置文本 API；顶部选的视频模型不写剧本" in adapter
    assert "硅基流动 API；顶部选的视频模型不写剧本" not in adapter
    main = (APP / "main.py").read_text(encoding="utf-8") + (APP / "routes_account.py").read_text(encoding="utf-8")  # 6f: health 搬 routes_account
    assert "settings.text_model_label()" in main
    assert "settings.llm_model" not in main
