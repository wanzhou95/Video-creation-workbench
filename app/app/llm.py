"""OpenAI 兼容的对话客户端（智谱 / 硅基流动 / OpenAI 均可），只封装「带工具调用的一轮」。

分工见《开发计划.md》§9：主力 DeepSeek-V4.1-Flash（硅基流动），兜底 glm-4.7-flash（智谱）。
主模型失败（限流 429 / 超时 / 余额不足）时自动切兜底重试一次；不在这里做更多重试——
重试节奏由引擎的工具循环控制（每轮本身就是一次重试机会）。
"""
from __future__ import annotations

import json
from dataclasses import dataclass, field


@dataclass
class ToolCall:
    """模型发出的一次工具调用；arguments 已从 JSON 字符串解析成 dict。"""
    id: str
    name: str
    arguments: dict


@dataclass
class Reply:
    """一轮对话的回包：正文 + 工具调用 + token 用量（三者可同时为空/存在）。"""
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict = field(default_factory=dict)


class LLMClient:
    """主模型 + 可选兜底模型。兜底未配置时主模型异常直接抛出。"""

    def __init__(self, api_key: str, base_url: str, model: str, *,
                 fallback_api_key: str = "", fallback_base_url: str = "", fallback_model: str = ""):
        from openai import OpenAI  # 延迟导入，便于 mock 测试不装依赖也能跑

        self.model = model
        self._client = OpenAI(api_key=api_key, base_url=base_url)
        self.used_fallback = False            # 本实例是否切过兜底（日志/展示用）
        self.fallback_model = fallback_model
        self._fallback = None
        if fallback_api_key and fallback_model:
            self._fallback = OpenAI(api_key=fallback_api_key, base_url=fallback_base_url or base_url)

    def chat(self, messages: list[dict], tools: list[dict]) -> Reply:
        """主模型失败（限流/超时/余额）时，用兜底模型重试一次。"""
        try:
            return self._call(self._client, self.model, messages, tools)
        except Exception:
            if not self._fallback:
                raise
            self.used_fallback = True
            return self._call(self._fallback, self.fallback_model, messages, tools)

    def _call(self, client, model: str, messages: list[dict], tools: list[dict]) -> Reply:
        """单次 chat.completions 调用：带工具表，解析回包为 Reply。"""
        kwargs = {"model": model, "messages": messages}
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        resp = client.chat.completions.create(**kwargs)
        msg = resp.choices[0].message
        calls = []
        for tc in msg.tool_calls or []:
            try:
                args = json.loads(tc.function.arguments or "{}")
            except json.JSONDecodeError:
                args = {"_raw": tc.function.arguments}   # 参数不是合法 JSON 时原样带回，交给上层当错误处理
            calls.append(ToolCall(id=tc.id, name=tc.function.name, arguments=args))
        usage = {}
        if getattr(resp, "usage", None):
            usage = {"prompt": resp.usage.prompt_tokens, "completion": resp.usage.completion_tokens}
        return Reply(text=msg.content or "", tool_calls=calls, usage=usage)
