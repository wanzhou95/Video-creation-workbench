"""付费供应商余额/欠费错误统一映射。

欠费不是可重试错误：重试只会重复失败，必须先充值。各通道（火山方舟
Seedream/DeepSeek/Seedance、Ciyuan、硅基流动、百炼、MiniMax、智谱）
共用本模块把英文原文翻译成中文充值提示，并保留 Request id 供排查。
"""
from __future__ import annotations

import re

_BALANCE_RE = re.compile(
    r"overdue\s+balance|insufficient\s+(?:balance|funds?|credits?|quota|points?)"
    r"|balance\s+(?:is\s+)?(?:insufficient|not\s+enough|too\s+low)"
    r"|not\s+enough\s+(?:balance|credits?|points?|funds?)"
    r"|account\s+(?:is\s+)?(?:in\s+)?arrears|payment\s+required"
    r"|余额不足|账户欠费|已欠费|欠费|积分不足|点数不足|额度不足|余额不够",
    re.IGNORECASE,
)
_REQUEST_ID_RE = re.compile(
    r"(?:request[_\s-]?id|x-request-id)\s*[:=]?\s*([A-Za-z0-9][A-Za-z0-9\-_]{7,})",
    re.IGNORECASE,
)

# 供应商展示名 -> 充值去处
_CONSOLE = {
    "火山方舟": "火山方舟控制台",
    "火山 Seedream": "火山方舟控制台",
    "Seedream": "火山方舟控制台",
    "方舟": "火山方舟控制台",
    "Ciyuan": "Ciyuan 平台",
    "硅基流动": "硅基流动控制台",
    "百炼": "阿里云百炼控制台",
    "阿里云百炼": "阿里云百炼控制台",
    "MiniMax": "MiniMax 开放平台",
    "智谱": "智谱开放平台",
}


def is_balance_error(raw: object = "", status: int | None = None) -> bool:
    """HTTP 402 或文案命中余额/欠费关键词即判定为余额类错误。"""
    if status == 402:
        return True
    return bool(_BALANCE_RE.search(str(raw or "")))


def extract_request_id(raw: object = "") -> str:
    m = _REQUEST_ID_RE.search(str(raw or ""))
    return m.group(1) if m else ""


def balance_message(provider: str, raw: object = "",
                    status: int | None = None) -> str:
    """中文欠费提示：说明充值去处，保留 Request id，不标可重试。"""
    name = (provider or "付费供应商").strip()
    console = _CONSOLE.get(name, f"{name}控制台")
    unit = "积分" if name == "Ciyuan" else "余额"
    msg = f"{name}账户{unit}不足/已欠费，请到{console}充值后重试（充值前重试无效，本次失败不计费）"
    rid = extract_request_id(raw)
    if rid:
        msg += f"（Request id: {rid}）"
    return msg


def friendly_error(provider: str, raw: object = "",
                   status: int | None = None) -> str | None:
    """余额类错误返回中文提示，否则返回 None（调用方保留原错误文案）。"""
    if is_balance_error(raw, status):
        return balance_message(provider, raw, status)
    return None
