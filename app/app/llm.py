"""OpenAI 兼容的对话客户端，只封装「带工具调用的一轮」。

文本通道链（2026-12-15 用户决定）：主 = 火山方舟 DeepSeek-V4.1-Flash
（deepseek-v4-1-flash-261017，复用 ARK_API_KEY，思考默认关），
兜底 = 硅基流动 deepseek-ai/DeepSeek-V4.1-Flash，再兜底 = 智谱 glm-4.7-flash。
TEXT_PROVIDER=siliconflow 时回到旧链路（硅基流动主 + 智谱兜底）。
通道组装在 config.Settings.text_channels()，本模块只按链顺序尝试。

韧性策略：
- 每路遇 429 / 5xx / 超时 → 短暂退避后重试 1 次；仍失败切下一路。
- 全部失败 → 延迟 3 秒回到主通道再试 1 次（常见：主通道限流窗口已过）。
实际用了哪一路记在 used_label/used_model/used_fallback，并打日志（不含密钥）。
"""
from __future__ import annotations

import json
import logging
import time
from dataclasses import dataclass, field

from . import provider_errors

log = logging.getLogger(__name__)


@dataclass
class ToolCall:
    """模型发出的一次工具调用；arguments 已从 JSON 字符串解析成 dict。"""
    id: str
    name: str
    arguments: dict


@dataclass
class Reply:
    """一轮对话的回包：正文 + 工具调用 + token 用量（三者可同时为空/存在）。

    usage: {prompt, completion, cached}——cached 为隐式前缀缓存命中
    的输入 token（方舟 usage.prompt_tokens_details.cached_tokens，
    兼容 cached_tokens/prompt_cache_hit_tokens 字段名），账本按
    命中价估算，不再把缓存部分按全价算。finish_reason="length"
    表示输出截断，调用方只续该批。"""
    text: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: dict = field(default_factory=dict)
    finish_reason: str = ""


class LLMClient:
    """按通道链顺序尝试的文本客户端。channels 每项：
    {provider, label, model, base_url, api_key, extra_body}。"""

    def __init__(self, api_key: str = "", base_url: str = "", model: str = "", *,
                 fallback_api_key: str = "", fallback_base_url: str = "",
                 fallback_model: str = "", channels: list[dict] | None = None):
        if channels is None:
            channels = [{"provider": "legacy", "label": model, "model": model,
                         "base_url": base_url, "api_key": api_key, "extra_body": None}]
            if fallback_api_key and fallback_model:
                channels.append({"provider": "fallback", "label": fallback_model,
                                 "model": fallback_model,
                                 "base_url": fallback_base_url or base_url,
                                 "api_key": fallback_api_key, "extra_body": None})
        if not channels:
            raise RuntimeError("文本通道未配置：ARK_API_KEY / LLM_API_KEY 均未填（app/.env）")
        self.channels = channels
        self.model = channels[0]["model"]
        self.used_fallback = False            # 本实例是否切过兜底（日志/展示用）
        self.used_degraded_vision = False     # 兜底剥掉图片降级纯文本（须明示）
        self.used_label = channels[0]["label"]
        self.used_model = channels[0]["model"]
        self.fallback_model = channels[1]["model"] if len(channels) > 1 else ""
        self._clients: dict[int, object] = {}
        # 成本入账上下文 (pid, ep, stage)：调用方设置后每次成功 chat 按
        # 实际 token 记入本项目文本成本（costs.record_text）；未设置不记。
        self.cost_context: tuple | None = None

    @classmethod
    def from_settings(cls, settings, model_override: str | None = None,
                      prefer: str | None = None,
                      account: str | None = None) -> "LLMClient":
        # account=项目主人账号：方舟文本按 key 池指派取 key（见 config）
        return cls(channels=settings.text_channels(
            model_override, prefer=prefer, account=account))

    def _client_for(self, idx: int):
        if idx not in self._clients:
            from openai import OpenAI  # 延迟导入，便于 mock 测试不装依赖也能跑
            ch = self.channels[idx]
            self._clients[idx] = OpenAI(api_key=ch["api_key"], base_url=ch["base_url"])
        return self._clients[idx]

    def chat(self, messages: list[dict], tools: list[dict]) -> Reply:
        """主通道 → 逐级兜底 → 延迟再试主通道（每路最多 1 次退避重试）。"""
        last_err: Exception | None = None
        balance_msg = ""
        for idx, ch in enumerate(self.channels):
            for delay in (0, 2 if idx == 0 else 1):
                if delay:
                    time.sleep(delay)
                try:
                    reply = self._call(idx, _messages_for(ch, messages), tools)
                    if idx > 0 and _has_images(messages) \
                            and not ch.get("supports_vision"):
                        self.used_degraded_vision = True
                    self.used_fallback = idx > 0
                    self.used_label = ch["label"]
                    self.used_model = ch["model"]
                    log.info("文本通道命中: %s (model=%s%s)", ch["label"], ch["model"],
                             "，兜底" if idx else "")
                    self._record_cost(ch, reply)
                    return reply
                except Exception as e:
                    # 上下文超限：换通道同样超限，不切兜底/不重试重复发送
                    if _context_limit_error(e):
                        raise RuntimeError(
                            "输入超过模型上下文上限（约 104 万 token），"
                            "已中止且未切兜底重复发送。请缩短剧本/输入"
                            f"文档或分批生成。原始错误：{e}") from e
                    # 主通道明确拒绝图片输入：报错中止，不静默降级纯文本冒充看过
                    if idx == 0 and _has_images(messages) and _image_rejected(e):
                        raise RuntimeError(
                            "DeepSeek 付费套拒绝关键帧图片输入，已中止生成"
                            f"（未降级纯文本）：{e}") from e
                    last_err = e
                    balance_msg = balance_msg or _balance_msg_for(ch, e)
                    if not _retryable(e) or delay:
                        break       # 非可重试错误或已退避过，切下一路
            if idx + 1 < len(self.channels):
                log.warning("文本通道 %s 失败（%s），切兜底 %s",
                            ch["label"], type(last_err).__name__,
                            self.channels[idx + 1]["label"])
        # 全挂了，延迟 3 秒回到主通道再试一次
        time.sleep(3)
        try:
            reply = self._call(0, _messages_for(self.channels[0], messages),
                               tools)
            self.used_fallback = False
            self.used_label = self.channels[0]["label"]
            self.used_model = self.channels[0]["model"]
            self._record_cost(self.channels[0], reply)
            return reply
        except Exception as e:
            last_err = e
            balance_msg = balance_msg or _balance_msg_for(self.channels[0], e)
        if balance_msg:
            raise RuntimeError(balance_msg) from last_err
        if last_err is not None:
            raise last_err
        raise RuntimeError("LLMClient.chat: 未知失败")

    def _record_cost(self, ch: dict, reply: Reply) -> None:
        if not self.cost_context:
            return
        try:
            from . import costs
            pid, ep, stage = self.cost_context
            costs.record_text(pid, ep, stage, ch.get("provider") or "",
                              ch.get("model") or "", reply.usage,
                              account=ch.get("account") or "",
                              key_label=ch.get("key_label") or "global")
        except Exception:  # noqa: BLE001 入账失败不阻塞生成
            pass

    def _call(self, idx: int, messages: list[dict], tools: list[dict]) -> Reply:
        """单次 chat.completions 调用：带工具表，解析回包为 Reply。"""
        ch = self.channels[idx]
        kwargs = {"model": ch["model"], "messages": messages}
        if tools:
            kwargs["tools"] = tools
            kwargs["tool_choice"] = "auto"
        if ch.get("extra_body"):
            kwargs["extra_body"] = ch["extra_body"]
        resp = self._client_for(idx).chat.completions.create(**kwargs)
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
            usage = {"prompt": resp.usage.prompt_tokens or 0,
                     "completion": resp.usage.completion_tokens or 0,
                     "cached": _cached_tokens(resp.usage)}
        finish = ""
        try:
            finish = str(resp.choices[0].finish_reason or "")
        except Exception:  # noqa: BLE001 mock 回包无此字段不阻塞
            pass
        return Reply(text=msg.content or "", tool_calls=calls,
                     usage=usage, finish_reason=finish)


def _balance_msg_for(channel: dict, err: Exception) -> str:
    """通道错误是余额/欠费时返回中文充值提示，否则空串。"""
    status = getattr(err, "status_code", None) or getattr(
        getattr(err, "response", None), "status_code", None)
    label = str(channel.get("label") or channel.get("provider") or "")
    provider = ("火山方舟" if ("火山" in label or "方舟" in label
                              or channel.get("provider") == "ark")
                else "硅基流动" if "硅基" in label
                else "智谱" if "智谱" in label else label or "文本供应商")
    return provider_errors.friendly_error(provider, str(err), status) or ""


def _context_limit_error(err: Exception) -> bool:
    """400 且指向上下文超限：所有通道同上限，切兜底只会重复失败。"""
    status = getattr(err, "status_code", None) or getattr(
        getattr(err, "response", None), "status_code", None)
    if status != 400:
        return False
    msg = str(err).lower()
    return "context" in msg and ("exceed" in msg or "limit" in msg
                                 or "too long" in msg)


def _retryable(err: Exception) -> bool:
    """429 / 5xx / 超时（网络抖动）→ 短暂延迟可重试；余额不足/认证错误/格式错误直接切兜底。"""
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


def _has_images(messages: list[dict]) -> bool:
    return any(isinstance(m.get("content"), list)
               and any(isinstance(p, dict) and p.get("type") == "image_url"
                       for p in m["content"])
               for m in messages)


def _messages_for(channel: dict, messages: list[dict]) -> list[dict]:
    """不支持看图的兜底通道：图片 part 换成明示降级的文字，不假装看过。"""
    if channel.get("supports_vision") or not _has_images(messages):
        return messages
    out = []
    for m in messages:
        if isinstance(m.get("content"), list):
            parts = []
            dropped = 0
            for p in m["content"]:
                if isinstance(p, dict) and p.get("type") == "image_url":
                    dropped += 1
                else:
                    parts.append(p)
            if dropped:
                parts.append({"type": "text", "text":
                              f"（注：原附 {dropped} 张参考视频关键帧图片，"
                              "当前兜底文本通道不支持看图，已降级纯文本，"
                              "画面细节只能依据解析文字材料。）"})
            out.append({**m, "content": parts})
        else:
            out.append(m)
    return out


def _image_rejected(err: Exception) -> bool:
    """4xx 且错误信息指向图片/多模态不支持 → 主通道拒图。"""
    status = getattr(err, "status_code", None) or getattr(
        getattr(err, "response", None), "status_code", None)
    if not (isinstance(status, int) and 400 <= status < 500):
        return False
    msg = str(err).lower()
    return any(k in msg for k in ("image", "vision", "multimodal",
                                  "图片", "图像", "多模态"))


def _cached_tokens(usage) -> int:
    """从 usage 提取缓存命中输入 token（各平台字段名不一）。

    方舟/OpenAI: prompt_tokens_details.cached_tokens；DeepSeek 官方:
    prompt_cache_hit_tokens；部分平台直接 cached_tokens。取不到=0，
    账本按未命中估（偏高明示），不编造命中量。"""
    for attr in ("prompt_cache_hit_tokens", "cached_tokens"):
        v = getattr(usage, attr, None)
        if isinstance(v, (int, float)) and v > 0:
            return int(v)
    details = getattr(usage, "prompt_tokens_details", None)
    if details is not None:
        v = details.get("cached_tokens") if isinstance(details, dict) \
            else getattr(details, "cached_tokens", None)
        if isinstance(v, (int, float)) and v > 0:
            return int(v)
    return 0
