"""管理员 API Key 池（2026-12-21 定版，批1：存储+指派+取key注入+账本标签）。

口径：
- 管理员维护带标签的 key 池（通道第一批 ark / ciyuan），加密存服务端
  app/data/key_pool.json（app/data 已 gitignore）；主密钥服务端首次
  写入时生成存 app/data/key_pool_master.key，同样不进 git/前端/日志。
  主密钥丢失 = 池内 key 无法解密，需管理员重新录入（明示报错，不静默）。
- 按「账号 + 通道」指派；取 key 按项目主人账号（管理员代点也用主人
  指派），无项目场景按登录/记录 owner 账号。
- 未指派：回落开关开（默认开，行为与接池前一致）走 .env 全局 key，
  账本标 key_label=global；开关关则明确报错拦截，绝不静默用别人的 key。
- 指派的 key 已删除：明确报错（不自动回落全局），等管理员重新指派。
- 异步视频任务落盘 account + key_label/key_id/key_fingerprint；
  轮询/恢复按提交时同一把 key 取（resolve_ref），key 已删/已换
  （指纹不符）明示报错，不自动重生、不换 key 查别人的任务。
- 任何接口只返回尾号掩码，永不返回明文；审计留痕只记标签/账号/动作。
- 硅基/智谱等兜底通道保留全局 key，不进池（批1范围）。

加密：requirements 无 cryptography，不新增重依赖；用标准库
HMAC-SHA256 计数器流 + Encrypt-then-MAC（nonce 随机、标签全长校验）。
"""
from __future__ import annotations

import base64
import hashlib
import hmac
import json
import os
import secrets
import threading
import time
import uuid
from dataclasses import dataclass
from pathlib import Path

from .config import settings

CHANNELS = ("ark", "ciyuan")
CHANNEL_LABELS = {"ark": "火山方舟（文本+Seedream图）", "ciyuan": "Ciyuan（Seedance视频）"}
GLOBAL_LABEL = "global"

_LOCK = threading.RLock()
# 测试可 monkeypatch 这两个路径做隔离；None = app/data 下默认位置
_STORE_PATH: Path | None = None
_MASTER_PATH: Path | None = None


class KeyPoolError(ValueError):
    """key 池取 key/配置错误：文案可直接给用户看（不含任何 key 明文）。"""


@dataclass(frozen=True)
class ResolvedKey:
    key: str
    label: str
    source: str            # assigned | global
    account: str
    channel: str
    key_id: str = ""
    tail: str = ""
    fingerprint: str = ""

    def ref(self) -> dict:
        """落盘用引用（任务/账本）：只有标签与指纹，绝无明文。"""
        return {"account": self.account, "key_label": self.label,
                "key_id": self.key_id, "key_source": self.source,
                "key_fingerprint": self.fingerprint, "key_channel": self.channel}


def _store_path() -> Path:
    return _STORE_PATH or (settings.app_data_dir / "key_pool.json")


def _master_path() -> Path:
    return _MASTER_PATH or (settings.app_data_dir / "key_pool_master.key")


def _empty() -> dict:
    return {"version": 1, "fallback_enabled": True, "keys": [],
            "assignments": {}, "audit": []}


def _load() -> dict:
    p = _store_path()
    if not p.is_file():
        return _empty()
    try:
        data = json.loads(p.read_text(encoding="utf-8"))
    except Exception as e:  # noqa: BLE001 损坏明示，不静默当空池用全局key
        raise KeyPoolError(f"key 池文件损坏无法读取（{p.name}）：{type(e).__name__}，"
                           "请管理员检查 app/data 后重试") from e
    if not isinstance(data, dict):
        raise KeyPoolError("key 池文件格式异常，请管理员检查 app/data/key_pool.json")
    base = _empty()
    base.update({k: data[k] for k in base if k in data})
    return base


def _save(data: dict) -> None:
    p = _store_path()
    p.parent.mkdir(parents=True, exist_ok=True)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(json.dumps(data, ensure_ascii=False, indent=2) + "\n",
                   encoding="utf-8")
    os.replace(tmp, p)


def _master(create: bool = False) -> bytes:
    p = _master_path()
    if p.is_file():
        raw = p.read_text(encoding="utf-8").strip()
        try:
            return base64.b64decode(raw)
        except Exception as e:
            raise KeyPoolError("key 池主密钥文件损坏，池内 key 无法解密；"
                               "请管理员恢复主密钥或重新录入 key") from e
    if not create:
        raise KeyPoolError("key 池主密钥缺失（app/data/key_pool_master.key），"
                           "池内 key 无法解密；请管理员恢复主密钥或重新录入 key")
    p.parent.mkdir(parents=True, exist_ok=True)
    secret = secrets.token_bytes(32)
    tmp = p.with_suffix(p.suffix + ".tmp")
    tmp.write_text(base64.b64encode(secret).decode() + "\n", encoding="utf-8")
    os.replace(tmp, p)
    return secret


def _keystream(master: bytes, nonce: bytes, n: int) -> bytes:
    out = b""
    counter = 0
    while len(out) < n:
        out += hmac.new(master, nonce + counter.to_bytes(4, "big"),
                        hashlib.sha256).digest()
        counter += 1
    return out[:n]


def _encrypt(secret: str) -> str:
    master = _master(create=True)
    nonce = secrets.token_bytes(16)
    plain = secret.encode("utf-8")
    ct = bytes(a ^ b for a, b in zip(plain, _keystream(master, nonce, len(plain))))
    tag = hmac.new(master, b"keypool-v1" + nonce + ct, hashlib.sha256).digest()
    enc = lambda b: base64.b64encode(b).decode()  # noqa: E731
    return f"v1:{enc(nonce)}:{enc(ct)}:{enc(tag)}"


def _decrypt(cipher: str) -> str:
    try:
        ver, nonce_b, ct_b, tag_b = cipher.split(":", 3)
        if ver != "v1":
            raise ValueError(ver)
        nonce = base64.b64decode(nonce_b)
        ct = base64.b64decode(ct_b)
        tag = base64.b64decode(tag_b)
    except Exception as e:
        raise KeyPoolError("key 池密文格式异常，请管理员重新录入该 key") from e
    master = _master()
    expect = hmac.new(master, b"keypool-v1" + nonce + ct, hashlib.sha256).digest()
    if not hmac.compare_digest(tag, expect):
        raise KeyPoolError("key 池解密校验失败（主密钥不匹配或密文损坏），"
                           "请管理员恢复主密钥或重新录入 key")
    plain = bytes(a ^ b for a, b in zip(ct, _keystream(master, nonce, len(ct))))
    return plain.decode("utf-8")


def _fingerprint(secret: str) -> str:
    """换 key 检测指纹（HMAC 截断，不可逆推明文）。"""
    return hmac.new(_master(), b"fp:" + secret.encode("utf-8"),
                    hashlib.sha256).hexdigest()[:16]


def _tail(secret: str) -> str:
    return secret[-4:] if len(secret) > 4 else "****"


def _audit(data: dict, actor: str, action: str, **detail) -> None:
    data.setdefault("audit", []).append(
        {"ts": time.time(), "actor": actor or "", "action": action, **detail})
    data["audit"] = data["audit"][-500:]


def _check_channel(channel: str) -> str:
    ch = (channel or "").strip().lower()
    if ch not in CHANNELS:
        raise KeyPoolError(f"未知 key 通道 {channel!r}（可用: {'/'.join(CHANNELS)}）")
    return ch


def _public_key(rec: dict, assignments: dict) -> dict:
    assigned = sorted(a for a, m in assignments.items()
                      if isinstance(m, dict) and rec["id"] in m.values())
    return {"id": rec["id"], "label": rec["label"], "channel": rec["channel"],
            "tail": rec.get("tail") or "", "masked": "…" + (rec.get("tail") or ""),
            "created_at": rec.get("created_at"), "updated_at": rec.get("updated_at"),
            "created_by": rec.get("created_by") or "",
            "assigned_accounts": assigned}


def public_state() -> dict:
    """管理员接口数据源：只尾号掩码，永不含明文/密文。"""
    with _LOCK:
        data = _load()
        return {"fallback_enabled": bool(data.get("fallback_enabled", True)),
                "channels": [{"id": c, "label": CHANNEL_LABELS[c]} for c in CHANNELS],
                "keys": [_public_key(r, data.get("assignments") or {})
                         for r in data.get("keys") or []],
                "assignments": data.get("assignments") or {},
                "audit": list(reversed((data.get("audit") or [])[-50:]))}


def add_key(label: str, channel: str, secret: str, *, actor: str = "") -> dict:
    label = (label or "").strip()
    secret = (secret or "").strip()
    ch = _check_channel(channel)
    if not label:
        raise KeyPoolError("key 标签不能为空（如 Ark-1、次元-主号）")
    if label == GLOBAL_LABEL:
        raise KeyPoolError("标签 global 保留给 .env 全局 key，不能用作池内标签")
    if not secret:
        raise KeyPoolError("key 明文不能为空")
    with _LOCK:
        data = _load()
        if any(r["label"] == label for r in data["keys"]):
            raise KeyPoolError(f"key 标签「{label}」已存在，标签须唯一")
        now = time.time()
        rec = {"id": "k_" + uuid.uuid4().hex[:12], "label": label, "channel": ch,
               "cipher": _encrypt(secret), "tail": _tail(secret),
               "created_at": now, "updated_at": now, "created_by": actor or ""}
        data["keys"].append(rec)
        _audit(data, actor, "add_key", label=label, channel=ch, tail=rec["tail"])
        _save(data)
        return _public_key(rec, data["assignments"])


def update_key(key_id: str, *, label: str | None = None,
               secret: str | None = None, actor: str = "") -> dict:
    """换 key 明文 and/or 改标签（仅管理员，留痕）。换明文后旧异步任务
    按指纹检测明示报错，不会拿新 key 查旧任务。"""
    with _LOCK:
        data = _load()
        rec = next((r for r in data["keys"] if r["id"] == key_id), None)
        if rec is None:
            raise KeyPoolError("要修改的 key 不存在（可能已删除）")
        changed = []
        if label is not None and label.strip() and label.strip() != rec["label"]:
            new_label = label.strip()
            if new_label == GLOBAL_LABEL:
                raise KeyPoolError("标签 global 保留给 .env 全局 key")
            if any(r["label"] == new_label and r["id"] != key_id
                   for r in data["keys"]):
                raise KeyPoolError(f"key 标签「{new_label}」已存在，标签须唯一")
            changed.append(f"label:{rec['label']}->{new_label}")
            rec["label"] = new_label
        if secret is not None and secret.strip():
            s = secret.strip()
            rec["cipher"] = _encrypt(s)
            rec["tail"] = _tail(s)
            changed.append("secret_rotated")
        if not changed:
            raise KeyPoolError("没有要修改的内容（标签未变且未提供新 key）")
        rec["updated_at"] = time.time()
        _audit(data, actor, "update_key", label=rec["label"],
               channel=rec["channel"], tail=rec["tail"], changed=changed)
        _save(data)
        return _public_key(rec, data["assignments"])


def delete_key(key_id: str, *, actor: str = "") -> dict:
    """删 key（仅管理员，留痕）。指派记录保留悬空：之后该账号取 key
    明示报错等重新指派，不静默回落全局/别人的 key；旧异步任务同理。"""
    with _LOCK:
        data = _load()
        rec = next((r for r in data["keys"] if r["id"] == key_id), None)
        if rec is None:
            raise KeyPoolError("要删除的 key 不存在（可能已删除）")
        data["keys"] = [r for r in data["keys"] if r["id"] != key_id]
        _audit(data, actor, "delete_key", label=rec["label"],
               channel=rec["channel"], tail=rec.get("tail") or "")
        _save(data)
        return {"ok": True, "label": rec["label"], "channel": rec["channel"]}


def assign(account: str, channel: str, key_id: str | None, *,
           actor: str = "") -> dict:
    """给账号按通道指派 key；key_id 空 = 取消指派（回落规则生效）。"""
    account = (account or "").strip()
    ch = _check_channel(channel)
    if not account:
        raise KeyPoolError("指派账号不能为空")
    with _LOCK:
        data = _load()
        label = ""
        if key_id:
            rec = next((r for r in data["keys"] if r["id"] == key_id), None)
            if rec is None:
                raise KeyPoolError("要指派的 key 不存在（可能已删除）")
            if rec["channel"] != ch:
                raise KeyPoolError(
                    f"key「{rec['label']}」是 {rec['channel']} 通道，不能指派给 {ch} 通道")
            label = rec["label"]
        slot = data["assignments"].setdefault(account, {})
        if key_id:
            slot[ch] = key_id
        else:
            slot.pop(ch, None)
            if not slot:
                data["assignments"].pop(account, None)
        _audit(data, actor, "assign", account=account, channel=ch, label=label)
        _save(data)
        return {"ok": True, "account": account, "channel": ch,
                "key_id": key_id or None, "key_label": label}


def set_fallback(enabled: bool, *, actor: str = "") -> dict:
    with _LOCK:
        data = _load()
        data["fallback_enabled"] = bool(enabled)
        _audit(data, actor, "set_fallback", enabled=bool(enabled))
        _save(data)
        return {"ok": True, "fallback_enabled": bool(enabled)}


def fallback_enabled() -> bool:
    with _LOCK:
        return bool(_load().get("fallback_enabled", True))


def _resolved_from_rec(rec: dict, account: str) -> ResolvedKey:
    secret = _decrypt(rec["cipher"])
    return ResolvedKey(key=secret, label=rec["label"], source="assigned",
                       account=account or "", channel=rec["channel"],
                       key_id=rec["id"], tail=rec.get("tail") or _tail(secret),
                       fingerprint=_fingerprint(secret))


def resolve(account: str | None, channel: str, global_key: str = "") -> ResolvedKey:
    """按账号+通道取 key。未指派+回落开 → 全局 key（label=global）；
    未指派+回落关 / 指派 key 已删 → KeyPoolError 明示拦截。"""
    ch = _check_channel(channel)
    acct = (account or "").strip()
    with _LOCK:
        data = _load()
        key_id = ((data.get("assignments") or {}).get(acct) or {}).get(ch) if acct else None
        if key_id:
            rec = next((r for r in data["keys"] if r["id"] == key_id), None)
            if rec is None:
                raise KeyPoolError(
                    f"账号「{acct}」指派的 {CHANNEL_LABELS[ch]} key 已被管理员删除，"
                    "已拦截生成（未使用全局或他人 key）；请联系管理员重新指派")
            if rec["channel"] != ch:
                raise KeyPoolError(
                    f"账号「{acct}」的 {ch} 指派指向 {rec['channel']} 通道 key，"
                    "配置异常，已拦截生成；请联系管理员修正指派")
            return _resolved_from_rec(rec, acct)
        if data.get("fallback_enabled", True):
            return ResolvedKey(key=global_key or "", label=GLOBAL_LABEL,
                               source="global", account=acct, channel=ch)
        raise KeyPoolError(
            f"账号「{acct or '（无账号）'}」未指派 {CHANNEL_LABELS[ch]} key，"
            "且全局回落已关闭，已拦截生成（未使用全局或他人 key）；"
            "请联系管理员指派 key")


def resolve_ref(ref: dict | None, channel: str, global_key: str = "") -> ResolvedKey:
    """异步任务轮询/恢复：按提交时落盘的引用取同一把 key。

    ref 为空 = 批1之前的旧任务（当时只有全局 key）→ 用全局 key，
    不拿当前指派去查旧任务。ref 指的 key 已删/已换 → 明示报错。"""
    ch = _check_channel(channel)
    ref = ref or {}
    account = str(ref.get("account") or "")
    if not ref.get("key_id") and not ref.get("key_label"):
        return ResolvedKey(key=global_key or "", label=GLOBAL_LABEL,
                           source="global", account=account, channel=ch)
    if ref.get("key_source") == "global" or ref.get("key_label") == GLOBAL_LABEL:
        return ResolvedKey(key=global_key or "", label=GLOBAL_LABEL,
                           source="global", account=account, channel=ch)
    with _LOCK:
        data = _load()
        rec = None
        if ref.get("key_id"):
            rec = next((r for r in data["keys"] if r["id"] == ref["key_id"]), None)
        if rec is None and ref.get("key_label"):
            hits = [r for r in data["keys"]
                    if r["label"] == ref["key_label"] and r["channel"] == ch]
            rec = hits[0] if len(hits) == 1 else None
        label = ref.get("key_label") or (rec or {}).get("label") or "?"
        if rec is None:
            raise KeyPoolError(
                f"该任务由 key「{label}」提交，该 key 已被管理员删除，"
                "无法用其它 key 查询该任务（平台只认提交账号）；"
                "不要重新生成，请联系管理员恢复该 key 或去平台后台核对")
        if rec["channel"] != ch:
            raise KeyPoolError(
                f"该任务记录的 key「{label}」通道与 {ch} 不符，配置异常；"
                "不要重新生成，请联系管理员核对")
        resolved = _resolved_from_rec(rec, account)
        fp = str(ref.get("key_fingerprint") or "")
        if fp and fp != resolved.fingerprint:
            raise KeyPoolError(
                f"该任务由 key「{label}」的旧值提交，该 key 已被管理员更换，"
                "新 key 查不到旧任务；不要重新生成，"
                "请联系管理员换回旧 key 或去平台后台核对")
        return resolved


def _probe_http(url: str, secret: str) -> int:
    """零费用探活：GET 模型列表（不生成、不扣费）。返回 HTTP 状态码；
    网络错误抛 OSError。测试 monkeypatch 本函数，绝不真发。"""
    import urllib.error
    import urllib.request
    req = urllib.request.Request(
        url, headers={"Authorization": f"Bearer {secret}"}, method="GET")
    try:
        with urllib.request.urlopen(req, timeout=10) as resp:  # noqa: S310 固定平台域名
            return int(resp.status)
    except urllib.error.HTTPError as e:
        return int(e.code)


def _probe(channel: str, secret: str) -> dict:
    ch = _check_channel(channel)
    base = (settings.ark_base_url if ch == "ark"
            else settings.ciyuanart_base_url).rstrip("/")
    try:
        status = _probe_http(base + "/models", secret)
    except Exception as e:  # noqa: BLE001 网络层失败明示，不含明文
        return {"ok": False, "channel": ch, "status": None,
                "message": f"探活请求失败（{type(e).__name__}），"
                           "网络或平台不可达，未判定 key 有效性"}
    if status == 200:
        return {"ok": True, "channel": ch, "status": status,
                "message": "探活通过：平台接受该 key（GET /models，未生成、未扣费）"}
    if status in (401, 403):
        return {"ok": False, "channel": ch, "status": status,
                "message": f"探活未通过：平台拒绝该 key（HTTP {status}），"
                           "请核对 key 是否填错/已失效"}
    return {"ok": False, "channel": ch, "status": status,
            "message": f"探活未判定：平台返回 HTTP {status}，"
                       "不能确认 key 有效性（未生成、未扣费）"}


def probe_secret(channel: str, secret: str, *, actor: str = "") -> dict:
    """保存前可选探活（管理员填的明文只用于本次请求，不落盘、不回显）。"""
    secret = (secret or "").strip()
    if not secret:
        raise KeyPoolError("探活 key 明文不能为空")
    out = _probe(channel, secret)
    out["tail"] = _tail(secret)
    with _LOCK:
        data = _load()
        _audit(data, actor, "probe_secret", channel=out["channel"],
               tail=out["tail"], ok=out["ok"], status=out["status"])
        _save(data)
    return out


def probe_key(key_id: str, *, actor: str = "") -> dict:
    """对池内已有 key 探活（解密只在服务端内存，响应只尾号）。"""
    with _LOCK:
        data = _load()
        rec = next((r for r in data["keys"] if r["id"] == key_id), None)
        if rec is None:
            raise KeyPoolError("要探活的 key 不存在（可能已删除）")
        secret = _decrypt(rec["cipher"])
        label, channel, tail = rec["label"], rec["channel"], rec.get("tail") or ""
    out = _probe(channel, secret)
    out.update({"label": label, "tail": tail})
    with _LOCK:
        data = _load()
        _audit(data, actor, "probe_key", label=label, channel=channel,
               tail=tail, ok=out["ok"], status=out["status"])
        _save(data)
    return out


def configured(account: str | None, channel: str, global_key: str = "") -> bool:
    """该账号该通道现在能否取到非空 key（预览就绪判断用，不抛错）。"""
    try:
        return bool(resolve(account, channel, global_key).key)
    except KeyPoolError:
        return False


def account_for_pid(pid: str) -> str:
    """项目主人账号（short-drama.json owner）；无项目/存量无 owner 返回空串。"""
    if not pid or "/" in pid or "\\" in pid or pid in (".", ".."):
        return ""
    cfg = settings.projects_root / pid / "short-drama.json"
    try:
        data = json.loads(cfg.read_text(encoding="utf-8"))
        return str(data.get("owner") or "")
    except Exception:  # noqa: BLE001 无配置即无主人，回落规则处理
        return ""
