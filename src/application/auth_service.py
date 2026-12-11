# -*- coding: utf-8 -*-
"""认证服务：注册、登录、JWT 签发与校验。

安全约定:
- 密码先做 SHA-256 预哈希再 bcrypt，避免 bcrypt 72 字节上限
- JWT HS256，密钥来自 AUTH_SECRET；未配置时生成进程级随机密钥并告警
  （重启后旧 token 失效，生产必须显式配置）
- 用户名 3~32 位，字母/数字/下划线/中文/点/横线；密码 8~64 位
"""

import base64
import hashlib
import os
import re
import secrets
import uuid
from datetime import datetime, timedelta, timezone
from typing import Any, Dict, Optional

import bcrypt
import jwt

from src.infrastructure.persistence.user_repository import UserRepository

_USERNAME_RE = re.compile(r"^[\w一-龥.-]{3,32}$")
_ephemeral_secret: Optional[str] = None


class AuthError(Exception):
    """认证类错误（status 供表现层映射 HTTP 状态码）。"""

    def __init__(self, message: str, status: int = 400):
        super().__init__(message)
        self.status = status


def is_registration_allowed() -> bool:
    """是否开放自助注册（AUTH_ALLOW_REGISTER，默认 true）。"""
    return os.getenv("AUTH_ALLOW_REGISTER", "true").lower() == "true"


def is_auth_enabled() -> bool:
    """AUTH_ENABLED 总开关（默认开启）。

    关闭时 API 以匿名方式运行（user_id=None），仅用于本机开发/测试；
    生产环境必须保持开启，否则会话不隔离。
    """
    return os.getenv("AUTH_ENABLED", "true").lower() == "true"


def _auth_secret() -> str:
    global _ephemeral_secret
    secret = os.getenv("AUTH_SECRET")
    if secret:
        if len(secret.encode("utf-8")) < 32:
            print("⚠️ AUTH_SECRET 长度不足 32 字节，建议使用 64 位随机串")
        return secret
    if _ephemeral_secret is None:
        _ephemeral_secret = secrets.token_hex(32)
        print("⚠️ 未配置 AUTH_SECRET，已生成进程级临时密钥（重启后 token 失效）")
    return _ephemeral_secret


def _token_ttl_hours() -> int:
    try:
        return max(1, int(os.getenv("AUTH_TOKEN_TTL_HOURS", "168")))
    except ValueError:
        return 168


def _hash_password(password: str) -> str:
    pre = base64.b64encode(hashlib.sha256(password.encode("utf-8")).digest())
    return bcrypt.hashpw(pre, bcrypt.gensalt(rounds=12)).decode("utf-8")


def _verify_password(password: str, password_hash: str) -> bool:
    try:
        pre = base64.b64encode(hashlib.sha256(password.encode("utf-8")).digest())
        return bcrypt.checkpw(pre, password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False


def _validate(username: str, password: str) -> str:
    username = (username or "").strip()
    if not _USERNAME_RE.match(username):
        raise AuthError("用户名需为 3~32 位字母、数字、下划线、中文、点或横线")
    if not (8 <= len(password or "") <= 64):
        raise AuthError("密码长度需为 8~64 位")
    return username


class AuthService:
    """注册、登录与 token 校验。"""

    def __init__(self, repo: Optional[UserRepository] = None):
        self._repo = repo or UserRepository()

    # ----- 对外 -----

    def register(self, username: str, password: str) -> Dict[str, Any]:
        username = _validate(username, password)
        user_id = uuid.uuid4().hex
        try:
            user = self._repo.create(user_id, username, _hash_password(password))
        except Exception as e:  # noqa: BLE001
            if "Duplicate" in type(e).__name__ or "Duplicate" in str(e):
                raise AuthError("用户名已存在", status=409)
            raise
        return self._session_payload(user)

    def login(self, username: str, password: str) -> Dict[str, Any]:
        user = self._repo.get_by_username((username or "").strip())
        if not user or not _verify_password(password, user["password_hash"]):
            raise AuthError("用户名或密码错误", status=401)
        return self._session_payload(user)

    def user_from_token(self, token: str) -> Dict[str, Any]:
        try:
            payload = jwt.decode(token, _auth_secret(), algorithms=["HS256"])
        except jwt.ExpiredSignatureError:
            raise AuthError("登录已过期，请重新登录", status=401)
        except jwt.InvalidTokenError:
            raise AuthError("无效的登录凭证", status=401)

        user_id = payload.get("sub")
        user = self._repo.get_by_id(user_id) if user_id else None
        if not user:
            raise AuthError("用户不存在或已停用", status=401)
        return {"user_id": user["user_id"], "username": user["username"]}

    def get_user(self, user_id: str) -> Optional[Dict[str, Any]]:
        user = self._repo.get_by_id(user_id)
        if not user:
            return None
        return {"user_id": user["user_id"], "username": user["username"]}

    # ----- 内部 -----

    def _session_payload(self, user: Dict[str, Any]) -> Dict[str, Any]:
        now = datetime.now(timezone.utc)
        expires = now + timedelta(hours=_token_ttl_hours())
        token = jwt.encode(
            {"sub": user["user_id"], "username": user["username"],
             "iat": int(now.timestamp()), "exp": int(expires.timestamp())},
            _auth_secret(), algorithm="HS256",
        )
        return {
            "token": token,
            "expires_at": expires.isoformat(),
            "user": {"user_id": user["user_id"], "username": user["username"]},
        }


_default_service: Optional[AuthService] = None


def get_auth_service() -> AuthService:
    global _default_service
    if _default_service is None:
        _default_service = AuthService()
    return _default_service
