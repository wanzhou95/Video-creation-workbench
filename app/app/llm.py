"""OpenAI 兼容的对话客户端（智谱 / 硅基流动 / OpenAI 均可），只封装「带工具调用的一轮」。

分工见《开发计划.md》§9：主力 DeepSeek-V4.1-Flash（硅基流动），兜底 glm-4.7-flash（智谱）。
韧性策略：
- 主模型遇 429 / 5xx / 超时 → 短暂退避后最多重试 1 次；仍失败则切兜底。
- 兜底再失败 → 短暂延迟后回到主模型再试 1 次（常见情况是主模型限流已解除、兜底只是偶发波动）。
这样 3 次尝试的窗口内大概率能打通，不阻塞引擎循环。
"""
from __future__ import annotations

import json
import time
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
        """主模型 → 兜底 → 延迟再试主模型（每路最多 1 次退避重试）。"""
        last_err: Exception | None = None

        # 尝试 1：主力（含 1 次退避重试）
        for delay in (0, 2):
            if delay:
                time.sleep(delay)
            try:
                return self._call(self._client, self.model, messages, tools)
            except Exception as e:
                last_err = e
                if not _retryable(e) or delay:
                    break           # 非可重试错误或已退避过，不再在主力上浪费
        # 主力挂了，切兜底
        self.used_fallback = True
        if self._fallback is not None:
            for delay in (0, 1):
                if delay:
                    time.sleep(delay)
                try:
                    return self._call(self._fallback, self.fallback_model, messages, tools)
                except Exception as e:
                    last_err = e
                    if not _retryable(e) or delay:
                        break
            # 兜底也挂了，延迟 3 秒回到主力再试一次（最常见：主力限流窗口已过）
            time.sleep(3)
            try:
                return self._call(self._client, self.model, messages, tools)
            except Exception as e:
                last_err = e
        if last_err is not None:
            raise last_err
        raise RuntimeError("LLMClient.chat: 未知失败")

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


def _retryable(err: Exception) -> bool:
    """429 / 5xx / 超时（网络抖动）→ 短暂延迟可重试；余额不足/认证错误/格式错误直接抛。"""
    name = type(err).__name__
    if name == "RateLimitError":
        return True
    if name in ("APIConnectionError", "APITimeoutError", "ConnectTimeout", "ReadTimeout"):
        return True
    # openai 包的 APIStatusError 含 4xx/5xx；只对 5xx 重试
    status = getattr(err, "status_code", None) or getattr(getattr(err, "response", None), "status_code", None)
    if isinstance(status, int) and 500 <= status < 600:
        return True
    return False
