# -*- coding: utf-8 -*-
"""Redis 连接初始化与管理。

配置来源（环境变量，均有默认值）:
    REDIS_HOST=127.0.0.1
    REDIS_PORT=6379
    REDIS_DB=0
    REDIS_PASSWORD=（空）
    REDIS_ENABLED=true        ← 总开关，false 时视为不可用（类似 MCP_ENABLED）

设计:
- 懒加载单例: 首次调用 get_redis() 才建立连接
- 优雅降级: Redis 未启动/不可达时 get_redis() 返回 None，
  所有调用方法（kv/structures/cache）据此安全返回默认值，不抛异常
- 可用性探测结果缓存 30 秒，避免每次操作都做 ping

依赖: redis-py（当前环境已装 8.1.0）。未安装时同样走降级路径。
"""

import os
from typing import Optional

try:
    import redis as redis_lib
except ImportError:  # 未安装 redis-py
    redis_lib = None

_CLIENT: Optional["redis_lib.Redis"] = None
_PROBED_AT: float = 0.0
_PROBE_OK: bool = False
_PROBE_TTL_SECONDS = 30.0


def _config() -> dict:
    """从环境变量读取连接配置。"""
    return {
        "host": os.getenv("REDIS_HOST", "127.0.0.1"),
        "port": int(os.getenv("REDIS_PORT", "6379")),
        "db": int(os.getenv("REDIS_DB", "0")),
        "password": os.getenv("REDIS_PASSWORD") or None,
        "socket_timeout": 2,
        "socket_connect_timeout": 2,
        "decode_responses": True,  # 返回 str 而非 bytes
    }


def is_enabled() -> bool:
    """总开关（REDIS_ENABLED，默认 true）。"""
    return os.getenv("REDIS_ENABLED", "true").lower() == "true"


def get_redis():
    """获取 Redis 客户端单例；不可用时返回 None（调用方据此降级）。"""
    global _CLIENT
    if not is_enabled() or redis_lib is None:
        return None
    if _CLIENT is None:
        try:
            _CLIENT = redis_lib.Redis(**_config())
        except Exception:
            _CLIENT = None
            return None
    return _CLIENT


def is_available() -> bool:
    """Redis 是否真实可用（能 ping 通）。结果缓存 30 秒。"""
    import time
    global _PROBED_AT, _PROBE_OK
    now = time.time()
    if now - _PROBED_AT < _PROBE_TTL_SECONDS:
        return _PROBE_OK
    client = get_redis()
    ok = False
    if client is not None:
        try:
            ok = bool(client.ping())
        except Exception:
            ok = False
    _PROBED_AT, _PROBE_OK = now, ok
    return ok


def reset_connection() -> None:
    """重置单例与探测缓存（配置变更/测试后调用）。"""
    global _CLIENT, _PROBED_AT, _PROBE_OK
    _CLIENT = None
    _PROBED_AT, _PROBE_OK = 0.0, False
