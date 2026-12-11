# -*- coding: utf-8 -*-
"""Redis 各类调用方法（统一降级语义: Redis 不可用时返回默认值，不抛异常）。

键名规范: 前缀 `ta:`（TradingAgents），避免与其他使用同一 Redis 的应用冲突。
    ta:kv:<name>          基础键值
    ta:cache:<name>       业务缓存（带 TTL）
    ta:hash:<name>        哈希
    ta:list:<name>        列表
    ta:counter:<name>     计数器

用法示例:
    from src.infrastructure.redis import kv, cache, structures

    kv.set("last_query", "分析苹果公司股票")
    kv.get("last_query")                      # → "分析苹果公司股票"（或 None）

    cache.put_json("session:latest", {...}, ttl=300)
    cache.get_json("session:latest")          # → dict（或 None）

    structures.counter_incr("analysis:total") # → 1（Redis 不可用时 → 0）
"""

import json
from typing import Any, Dict, List, Optional

from .connection import get_redis, is_available

PREFIX = "ta"


def _k(scope: str, name: str) -> str:
    return f"{PREFIX}:{scope}:{name}"


def _r():
    """可用时返回客户端，否则 None。"""
    return get_redis() if is_available() else None


# ============================================================
# 基础键值（KV）
# ============================================================
def kv_set(name: str, value: str, ttl: Optional[int] = None) -> bool:
    """写字符串。ttl 单位秒。成功 True；Redis 不可用 False。"""
    r = _r()
    if r is None:
        return False
    try:
        r.set(_k("kv", name), value, ex=ttl)
        return True
    except Exception:
        return False


def kv_get(name: str) -> Optional[str]:
    """读字符串；不存在或不可用返回 None。"""
    r = _r()
    if r is None:
        return None
    try:
        return r.get(_k("kv", name))
    except Exception:
        return None


def kv_delete(name: str) -> bool:
    r = _r()
    if r is None:
        return False
    try:
        return bool(r.delete(_k("kv", name)))
    except Exception:
        return False


def kv_exists(name: str) -> bool:
    r = _r()
    if r is None:
        return False
    try:
        return bool(r.exists(_k("kv", name)))
    except Exception:
        return False


# ============================================================
# JSON 缓存（对象直接存取，适合会话/状态快照）
# ============================================================
def cache_put_json(name: str, obj: Any, ttl: int = 600) -> bool:
    """序列化为 JSON 存储，默认 TTL 10 分钟。"""
    try:
        return kv_set(_raw_name("cache", name), json.dumps(obj, ensure_ascii=False), ttl=ttl)
    except (TypeError, ValueError):
        return False


def cache_get_json(name: str) -> Optional[Any]:
    raw = kv_get(_raw_name("cache", name))
    if raw is None:
        return None
    try:
        return json.loads(raw)
    except (TypeError, ValueError):
        return None


def cache_delete(name: str) -> bool:
    return kv_delete(_raw_name("cache", name))


def _raw_name(scope: str, name: str) -> str:
    """cache_* 对外的 name 不带 scope 前缀（内部再拼），保持调用方键名干净。"""
    return name if name.startswith(f"{scope}:") else f"{scope}:{name}"


# ============================================================
# 哈希（对象字段级读写）
# ============================================================
def hash_set(name: str, mapping: Dict[str, Any], ttl: Optional[int] = None) -> bool:
    r = _r()
    if r is None:
        return False
    try:
        r.hset(_k("hash", name), mapping=mapping)
        if ttl:
            r.expire(_k("hash", name), ttl)
        return True
    except Exception:
        return False


def hash_get(name: str, field: str) -> Optional[str]:
    r = _r()
    if r is None:
        return None
    try:
        return r.hget(_k("hash", name), field)
    except Exception:
        return None


def hash_get_all(name: str) -> Dict[str, str]:
    r = _r()
    if r is None:
        return {}
    try:
        return r.hgetall(_k("hash", name)) or {}
    except Exception:
        return {}


# ============================================================
# 列表（最近记录、队列）
# ============================================================
def list_push(name: str, value: str, keep_last: Optional[int] = 100) -> bool:
    """左插入（新的在前）。keep_last: 只保留最近 N 条（0/NONE = 不裁剪）。"""
    r = _r()
    if r is None:
        return False
    try:
        key = _k("list", name)
        r.lpush(key, value)
        if keep_last:
            r.ltrim(key, 0, keep_last - 1)
        return True
    except Exception:
        return False


def list_range(name: str, start: int = 0, end: int = -1) -> List[str]:
    r = _r()
    if r is None:
        return []
    try:
        return r.lrange(_k("list", name), start, end) or []
    except Exception:
        return []


# ============================================================
# 计数器
# ============================================================
def counter_incr(name: str, amount: int = 1) -> int:
    """自增并返回新值；Redis 不可用时返回 0。"""
    r = _r()
    if r is None:
        return 0
    try:
        return int(r.incrby(_k("counter", name), amount))
    except Exception:
        return 0


def counter_get(name: str) -> int:
    r = _r()
    if r is None:
        return 0
    try:
        v = r.get(_k("counter", name))
        return int(v) if v is not None else 0
    except Exception:
        return 0
