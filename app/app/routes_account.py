"""账号/health router（第 6f 步自 main.py 搬出）：健康检查 + 登录会话 + 管理员账号管理。

逐字搬运，只改 @app. -> @router.；会话/鉴权/付费口径在 web_common，
账号数据在 users，语义零改动。main 在原注册位置 include，路由顺序不变。
"""
from __future__ import annotations

import secrets
import time

from fastapi import APIRouter, HTTPException, Request, Response
from pydantic import BaseModel

from . import key_pool
from .config import settings
from .media import active_provider, provider_ready
from .skills import STAGES
from . import users as user_store
from .web_common import (SESSION_TTL, _current_user, _load_sessions, _paid_allowed,
                         _require_admin, _save_sessions, _session_cookie_name)

router = APIRouter()


@router.get("/api/health")
def health(request: Request):
    """自检：给前端/CLI 看配置是否齐、阶段清单、视频适配就绪度。不触碰任何密钥明文。
    已登录时 ark/ciyuan 就绪按该账号 key 池指派判断（全局空但已指派不误报未配置，
    回落关且未指派不误报已配置）；未登录保持全局口径。"""
    _user = _current_user(request)
    _acct = _user["username"] if _user else None
    _ark_ready = (key_pool.configured(_acct, "ark", settings.ark_api_key)
                  if _acct else settings.volcengine_image_configured)
    _ciyuan_ready = (key_pool.configured(_acct, "ciyuan",
                                         settings.ciyuanart_api_key)
                     if _acct else settings.ciyuanart_configured)
    return {
        "ok": True,
        "llm_configured": (bool(settings.text_channels(account=_acct))
                           if _acct else settings.text_configured()),
        "llm_model": settings.text_model_label(),
        "llm_fallback_model": settings.text_fallback_label(),
        "skills_root_exists": settings.skills_root.exists(),
        "projects_root": str(settings.projects_root),
        "stages": list(STAGES.keys()),
        "video_enabled": provider_ready(),
        "active_video_provider": active_provider(),
        "admin_password_configured": bool(user_store.load_users()),  # 账号体系已启用
        "auth_mode": "accounts",
        "session_ttl_days": SESSION_TTL // 86400,
        # 媒体适配层已接：True 只代表「可生产」，真正发起计费仍要过 /produce 闸门
        "video": {
            "minimax": {
                "model": settings.minimax_video_model or None,
                "resolutions": settings.minimax_video_resolutions or None,
                "base_url": settings.minimax_video_base_url or "api.minimax.io/v2(默认)",
                "key_configured": settings.minimax_configured,
            },
            "seedance": {
                "model": settings.seedance_model or None,
                "key_configured": settings.seedance_configured,
            },
            "seedance-2.5": {
                "provider": "ciyuan",
                "model": settings.ciyuanart_seedance_model,
                "base_url": settings.ciyuanart_base_url,
                "key_configured": _ciyuan_ready,
            },
            "wan3": {
                "model": settings.wan3_model,
                "base_url": settings.wan3_api_host,
                "key_configured": settings.wan3_configured,
                "adapter": "app/wan3_adapter.py",
                "resolutions": ["480P", "720P", "1080P"],
                "note": "百炼万相3.0（HTTP 异步：提交→轮询→下载）；首帧图用 base64 data URI 传入",
            },
        },
        "speech": {
            "minimax": {
                "model": settings.minimax_speech_model or None,
                "base_url": settings.minimax_speech_url or None,
                "enabled": settings.minimax_speech_configured,
            },
        },
        "image": {
            "provider": settings.image_provider,
            "volcengine": {
                "model": settings.seedream_image_model,
                "enabled": _ark_ready,
                "price_per_image": 0.12,
            },
            "siliconflow": {
                "model": settings.siliconflow_image_model,
                "enabled": bool(settings.siliconflow_api_key),
            },
            "minimax": {
                "model": settings.minimax_image_model or None,
                "base_url": settings.minimax_image_url or None,
                "enabled": settings.minimax_image_configured,
            },
        },
    }


@router.get("/api/session")
def get_session(request: Request):
    """当前登录状态：authed + username + role（前端头像菜单据此显示账号管理）。"""
    user = _current_user(request)
    if user:
        return {"authed": True, "username": user["username"], "role": user["role"],
                "paid_enabled": _paid_allowed(user)}
    return {"authed": False}


class LoginIn(BaseModel):
    username: str = ""
    password: str


@router.post("/api/login")
def login(body: LoginIn, response: Response):
    """用户名+密码登录：校验通过写 cookie session（多 session 并存）。"""
    user = user_store.verify(body.username.strip(), body.password)
    if not user:
        raise HTTPException(401, "用户名或密码错误")
    token = secrets.token_urlsafe(32)
    sessions = _load_sessions()
    sessions[token] = {"username": user["username"], "role": user["role"],
                       "created_at": time.time()}
    _save_sessions(sessions)
    response.set_cookie(_session_cookie_name(), token, httponly=True, samesite="lax",
                        max_age=SESSION_TTL)
    return {"ok": True, "username": user["username"], "role": user["role"],
            "paid_enabled": user.get("paid_enabled", True)}


@router.post("/api/logout")
def logout(request: Request, response: Response):
    """登出：只删当前 session，不影响其他设备/账号。"""
    response.delete_cookie(_session_cookie_name())
    cookie = request.cookies.get(_session_cookie_name())
    if cookie:
        sessions = _load_sessions()
        sessions.pop(cookie, None)
        _save_sessions(sessions)
    return {"ok": True}


class UserIn(BaseModel):
    username: str
    password: str
    role: str = "user"
    paid_enabled: bool = True


class PasswordIn(BaseModel):
    password: str
    current_password: str | None = None


class RoleIn(BaseModel):
    role: str


@router.get("/api/admin/users")
def admin_list_users(request: Request):
    _require_admin(request)
    return [user_store.public(u) for u in user_store.load_users()]


@router.post("/api/admin/users")
def admin_create_user(body: UserIn, request: Request):
    _require_admin(request)
    try:
        return user_store.create_user(body.username, body.password, body.role,
                                      body.paid_enabled)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.delete("/api/admin/users/{username}")
def admin_delete_user(username: str, request: Request):
    actor = _require_admin(request)
    try:
        user_store.delete_user(username, actor["username"])
    except ValueError as e:
        raise HTTPException(400, str(e))
    sessions = {t: v for t, v in _load_sessions().items() if v["username"] != username}
    _save_sessions(sessions)
    return {"ok": True}


@router.post("/api/admin/users/{username}/password")
def admin_reset_password(username: str, body: PasswordIn, request: Request):
    """管理员改任意账号密码；改自己密码须验当前密码。
    改完该账号全部旧 session 失效，须用新密码重新登录。"""
    actor = _require_admin(request)
    if username == actor["username"]:
        if not body.current_password or not user_store.verify(
                username, body.current_password):
            raise HTTPException(400, "改自己的密码需输入正确的当前密码")
    try:
        user_store.reset_password(username, body.password)
    except ValueError as e:
        raise HTTPException(400, str(e))
    sessions = {t: v for t, v in _load_sessions().items()
                if v["username"] != username}
    _save_sessions(sessions)
    return {"ok": True}


class PaidIn(BaseModel):
    paid_enabled: bool


@router.put("/api/admin/users/{username}/paid")
def admin_set_paid(username: str, body: PaidIn, request: Request):
    """管理员开关某账号付费功能权限（普通账号调用 403；管理员账号不可关）。"""
    _require_admin(request)
    try:
        return user_store.set_paid_enabled(username, body.paid_enabled)
    except ValueError as e:
        raise HTTPException(400, str(e))


@router.put("/api/admin/users/{username}/role")
def admin_set_role(username: str, body: RoleIn, request: Request):
    """管理员改账号级别（普通 ↔ 管理员），对已登录 session 立即生效；
    不能把自己降级、不能降级最后一个管理员。"""
    actor = _require_admin(request)
    try:
        return user_store.set_role(username, body.role, actor["username"])
    except ValueError as e:
        raise HTTPException(400, str(e))


# --- 管理员 key 池（2026-12-21 定版批1后端；UI 批2）---
# 普通账号一律 403；响应永不含 key 明文/密文，只尾号掩码。

class KeyPoolKeyIn(BaseModel):
    label: str
    channel: str
    secret: str


class KeyPoolKeyPatch(BaseModel):
    label: str | None = None
    secret: str | None = None


class KeyPoolAssignIn(BaseModel):
    account: str
    channel: str
    key_id: str | None = None


class KeyPoolFallbackIn(BaseModel):
    enabled: bool


@router.get("/api/admin/key-pool")
def admin_key_pool_state(request: Request):
    _require_admin(request)
    try:
        return key_pool.public_state()
    except key_pool.KeyPoolError as e:
        raise HTTPException(400, str(e))


@router.post("/api/admin/key-pool/keys")
def admin_key_pool_add(body: KeyPoolKeyIn, request: Request):
    actor = _require_admin(request)
    try:
        return key_pool.add_key(body.label, body.channel, body.secret,
                                actor=actor["username"])
    except key_pool.KeyPoolError as e:
        raise HTTPException(400, str(e))


@router.put("/api/admin/key-pool/keys/{key_id}")
def admin_key_pool_update(key_id: str, body: KeyPoolKeyPatch,
                          request: Request):
    actor = _require_admin(request)
    try:
        return key_pool.update_key(key_id, label=body.label,
                                   secret=body.secret,
                                   actor=actor["username"])
    except key_pool.KeyPoolError as e:
        raise HTTPException(400, str(e))


@router.delete("/api/admin/key-pool/keys/{key_id}")
def admin_key_pool_delete(key_id: str, request: Request):
    actor = _require_admin(request)
    try:
        return key_pool.delete_key(key_id, actor=actor["username"])
    except key_pool.KeyPoolError as e:
        raise HTTPException(400, str(e))


@router.put("/api/admin/key-pool/assignments")
def admin_key_pool_assign(body: KeyPoolAssignIn, request: Request):
    actor = _require_admin(request)
    try:
        return key_pool.assign(body.account, body.channel, body.key_id,
                               actor=actor["username"])
    except key_pool.KeyPoolError as e:
        raise HTTPException(400, str(e))


@router.put("/api/admin/key-pool/fallback")
def admin_key_pool_fallback(body: KeyPoolFallbackIn, request: Request):
    actor = _require_admin(request)
    try:
        return key_pool.set_fallback(body.enabled, actor=actor["username"])
    except key_pool.KeyPoolError as e:
        raise HTTPException(400, str(e))


class KeyPoolProbeIn(BaseModel):
    channel: str
    secret: str


@router.post("/api/admin/key-pool/probe")
def admin_key_pool_probe_secret(body: KeyPoolProbeIn, request: Request):
    """保存前可选探活：明文只用于本次零费用 GET /models，不落盘不回显。"""
    actor = _require_admin(request)
    try:
        return key_pool.probe_secret(body.channel, body.secret,
                                     actor=actor["username"])
    except key_pool.KeyPoolError as e:
        raise HTTPException(400, str(e))


@router.post("/api/admin/key-pool/keys/{key_id}/probe")
def admin_key_pool_probe_key(key_id: str, request: Request):
    actor = _require_admin(request)
    try:
        return key_pool.probe_key(key_id, actor=actor["username"])
    except key_pool.KeyPoolError as e:
        raise HTTPException(400, str(e))
