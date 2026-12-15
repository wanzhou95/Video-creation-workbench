"""多账号存储：app/data/users.json（已被 .gitignore 的 app/data/ 覆盖，不入库）。

只存加盐哈希（pbkdf2_hmac-sha256），绝不存明文密码。
种子管理员：首次部署时由部署者预置 users.json（仅哈希），或通过环境变量
SEED_ADMIN_USERNAME / SEED_ADMIN_PASSWORD 在首次启动时创建（创建后应移除该变量）。
"""
from __future__ import annotations

import hashlib
import hmac
import json
import os
import secrets
import time
from pathlib import Path

from .config import settings

_ITERATIONS = 200_000
ROLES = ("admin", "user")


def users_file() -> Path:
    override = os.environ.get("AIVIDEO_USERS_FILE", "").strip()
    return Path(override) if override else settings.app_data_dir / "users.json"


def _hash(password: str, salt: str) -> str:
    return hashlib.pbkdf2_hmac("sha256", password.encode(), bytes.fromhex(salt),
                               _ITERATIONS).hex()


def _new_record(username: str, password: str, role: str,
                paid_enabled: bool = True) -> dict:
    salt = secrets.token_hex(16)
    return {"username": username, "salt": salt,
            "password_hash": _hash(password, salt), "role": role,
            "paid_enabled": bool(paid_enabled),
            "created_at": int(time.time())}


def paid_enabled(u: dict) -> bool:
    """付费功能权限：管理员永远允许；存量账号无 paid_enabled 字段默认允许，
    只有显式 False 才禁止（管理员在账号管理里关）。"""
    if u.get("role") == "admin":
        return True
    return u.get("paid_enabled", True) is not False


def get_user(username: str) -> dict | None:
    """按用户名取最新账号记录（权限判定用，避免 session 里的旧状态）。"""
    return next((u for u in load_users() if u.get("username") == username), None)


def load_users() -> list[dict]:
    f = users_file()
    if not f.exists():
        seed_user = os.environ.get("SEED_ADMIN_USERNAME", "").strip()
        seed_pw = os.environ.get("SEED_ADMIN_PASSWORD", "")
        if seed_user and seed_pw:
            save_users([_new_record(seed_user, seed_pw, "admin")])
        else:
            return []
    try:
        data = json.loads(f.read_text(encoding="utf-8"))
        return data.get("users", []) if isinstance(data, dict) else []
    except Exception:
        return []


def save_users(users: list[dict]) -> None:
    f = users_file()
    f.parent.mkdir(parents=True, exist_ok=True)
    tmp = f.with_suffix(".tmp")
    tmp.write_text(json.dumps({"users": users}, ensure_ascii=False, indent=1),
                   encoding="utf-8")
    tmp.replace(f)


def verify(username: str, password: str) -> dict | None:
    for u in load_users():
        if u.get("username") == username:
            if hmac.compare_digest(_hash(password, u["salt"]), u["password_hash"]):
                return {"username": u["username"], "role": u.get("role", "user"),
                        "paid_enabled": paid_enabled(u)}
            return None
    return None


def public(u: dict) -> dict:
    return {"username": u["username"], "role": u.get("role", "user"),
            "paid_enabled": paid_enabled(u),
            "created_at": u.get("created_at")}


def set_paid_enabled(username: str, enabled: bool) -> dict:
    """管理员开关某账号付费功能权限；管理员账号本身不可关。返回公开记录。"""
    users = load_users()
    for u in users:
        if u["username"] == username:
            if u.get("role") == "admin" and not enabled:
                raise ValueError("管理员账号的付费功能永远允许，不能关闭")
            u["paid_enabled"] = bool(enabled)
            save_users(users)
            return public(u)
    raise ValueError("账号不存在")


def set_role(username: str, role: str, actor: str) -> dict:
    """管理员改账号级别（普通 ↔ 管理员）。护栏：不能把自己降级、
    不能降级最后一个管理员；paid_enabled 原值保留（升管理员后永远允许，
    降回普通后恢复按原开关判定）。返回公开记录。"""
    if role not in ROLES:
        raise ValueError("级别只能是 admin（管理员）或 user（普通账号）")
    if username == actor and role != "admin":
        raise ValueError("不能把自己降级为普通账号")
    users = load_users()
    target = next((u for u in users if u["username"] == username), None)
    if target is None:
        raise ValueError("账号不存在")
    if target.get("role") == "admin" and role != "admin" and \
            sum(1 for u in users if u.get("role") == "admin") <= 1:
        raise ValueError("不能降级最后一个管理员")
    target["role"] = role
    save_users(users)
    return public(target)


def create_user(username: str, password: str, role: str = "user",
                paid_enabled: bool = True) -> dict:
    username = username.strip()
    if not username or not password:
        raise ValueError("用户名和密码不能为空")
    if role not in ROLES:
        raise ValueError("角色只能是 admin 或 user")
    users = load_users()
    if any(u["username"] == username for u in users):
        raise ValueError("账号已存在，用户名不能重复")
    rec = _new_record(username, password, role, paid_enabled)
    users.append(rec)
    save_users(users)
    return public(rec)


def delete_user(username: str, actor: str) -> None:
    if username == actor:
        raise ValueError("不能删除自己")
    users = load_users()
    target = next((u for u in users if u["username"] == username), None)
    if target is None:
        raise ValueError("账号不存在")
    if target.get("role") == "admin" and \
            sum(1 for u in users if u.get("role") == "admin") <= 1:
        raise ValueError("不能删除最后一个管理员")
    save_users([u for u in users if u["username"] != username])


def reset_password(username: str, password: str) -> None:
    if not password:
        raise ValueError("密码不能为空")
    users = load_users()
    for u in users:
        if u["username"] == username:
            u["salt"] = secrets.token_hex(16)
            u["password_hash"] = _hash(password, u["salt"])
            save_users(users)
            return
    raise ValueError("账号不存在")
