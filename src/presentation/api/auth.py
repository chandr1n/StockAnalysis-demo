# -*- coding: utf-8 -*-
"""认证路由与依赖: 注册、登录、当前用户。

鉴权方式: Bearer JWT（HS256）。AUTH_ENABLED=false 时返回匿名用户
（user_id=None），仅用于本机开发/测试，生产必须保持开启。
"""

from typing import Any, Dict, Optional

from fastapi import APIRouter, Depends, HTTPException
from fastapi.security import HTTPAuthorizationCredentials, HTTPBearer
from pydantic import BaseModel, Field

from src.application.auth_service import (
    AuthError,
    get_auth_service,
    is_auth_enabled,
    is_registration_allowed,
)

router = APIRouter(prefix="/api/auth", tags=["auth"])
_bearer = HTTPBearer(auto_error=False)


class AuthRequest(BaseModel):
    username: str = Field(min_length=3, max_length=32)
    password: str = Field(min_length=8, max_length=64)


def get_current_user(
    credentials: Optional[HTTPAuthorizationCredentials] = Depends(_bearer),
) -> Dict[str, Any]:
    """FastAPI 依赖: 解析 Bearer token。"""
    if not is_auth_enabled():
        return {"user_id": None, "username": "local"}
    if credentials is None or not credentials.credentials:
        raise HTTPException(status_code=401, detail="未登录")
    try:
        return get_auth_service().user_from_token(credentials.credentials)
    except AuthError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.get("/config")
def auth_config():
    """前端用于判断是否需要展示登录页。"""
    return {"enabled": is_auth_enabled(), "allow_register": is_registration_allowed()}


@router.post("/register")
def register(req: AuthRequest):
    if not is_registration_allowed():
        raise HTTPException(status_code=403, detail="管理员已关闭自助注册")
    try:
        return get_auth_service().register(req.username, req.password)
    except AuthError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.post("/login")
def login(req: AuthRequest):
    try:
        return get_auth_service().login(req.username, req.password)
    except AuthError as e:
        raise HTTPException(status_code=e.status, detail=str(e))


@router.get("/me")
def me(user: Dict[str, Any] = Depends(get_current_user)):
    return user
