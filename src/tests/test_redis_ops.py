# -*- coding: utf-8 -*-
"""Redis 集成测试。

场景 A（必测）: Redis 不可用时（当前本机未运行）所有方法安全降级
场景 B（条件测）: 若本机有可用 Redis，则验证真实读写往返
"""
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)

from src.infrastructure.redis import (
    connection, operations as ops,
    get_redis, is_available,
)


def test_disabled_via_switch():
    os.environ["REDIS_ENABLED"] = "false"
    connection.reset_connection()
    try:
        assert get_redis() is None
        assert is_available() is False
        assert ops.kv_get("x") is None
        assert ops.counter_incr("x") == 0
        print("DISABLED_OK")
    finally:
        os.environ["REDIS_ENABLED"] = "true"
        connection.reset_connection()


def test_graceful_degradation_without_server():
    connection.reset_connection()
    if is_available():
        print("SKIP_DEGRADATION (本机有可用 Redis，降级场景由 switch 用例覆盖)")
        return
    # 不可用: 所有操作安全返回默认值
    assert ops.kv_set("k", "v") is False
    assert ops.kv_get("k") is None
    assert ops.kv_exists("k") is False
    assert ops.cache_put_json("j", {"a": 1}) is False
    assert ops.cache_get_json("j") is None
    assert ops.hash_get_all("h") == {}
    assert ops.list_range("l") == []
    assert ops.counter_incr("c") == 0
    assert ops.counter_get("c") == 0
    print("DEGRADATION_OK (全部安全返回默认值)")


def test_real_roundtrip_if_available():
    connection.reset_connection()
    if not is_available():
        print("SKIP_REAL (本机无 Redis 服务)")
        return
    import uuid
    tag = uuid.uuid4().hex[:6]
    assert ops.kv_set(f"probe{tag}", "hello", ttl=60)
    assert ops.kv_get(f"probe{tag}") == "hello"
    assert ops.cache_put_json(f"probe{tag}", {"股票": "苹果", "轮次": 1}, ttl=60)
    assert ops.cache_get_json(f"probe{tag}")["股票"] == "苹果"
    assert ops.counter_incr(f"probe{tag}") == 1
    ops.kv_delete(f"probe{tag}")
    ops.cache_delete(f"probe{tag}")
    print("REAL_ROUNDTRIP_OK")


if __name__ == "__main__":
    test_disabled_via_switch()
    test_graceful_degradation_without_server()
    test_real_roundtrip_if_available()
    print("ALL_REDIS_TESTS_PASSED")
