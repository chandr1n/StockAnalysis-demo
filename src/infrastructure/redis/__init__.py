"""Redis 集成: 初始化与各类调用方法。

模块:
- connection: 连接初始化（懒加载单例、优雅降级、可用性探测）
- operations: kv / cache(JSON) / hash / list / counter 调用方法

降级约定: Redis 未启动、不可达或 REDIS_ENABLED=false 时，
所有调用方法返回默认值（None / False / {} / [] / 0），绝不抛异常——
调用方可以放心使用而无需包裹 try/except。

启用真实服务:
    1. 启动 Redis（如 docker run -d -p 6379:6379 redis:7）
    2. （可选）在 .env 配置 REDIS_HOST/PORT/DB/PASSWORD
"""

from . import connection, operations
from .connection import get_redis, is_available, is_enabled, reset_connection

__all__ = [
    "connection", "operations",
    "get_redis", "is_available", "is_enabled", "reset_connection",
]
