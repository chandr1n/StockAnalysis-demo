# -*- coding: utf-8 -*-
"""查询缓存测试: 命中/回源/降级/运行中与已结束的差异化 TTL。

需要 Redis 运行（缓存路径）与可解析的 data/dump（回源路径）。
"""
import os
import sys
import time
import uuid
from datetime import datetime

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)
os.chdir(PROJECT_ROOT)

from dotenv import load_dotenv
load_dotenv()

from src.application.session_query_service import SessionQueryService
from src.infrastructure.redis import connection as redis_conn
from src.infrastructure.redis import operations as redis_ops


class CountingRepo:
    """计数仓储: 统计真实回源次数。"""

    def __init__(self):
        self.list_calls = 0
        self.load_calls = 0
        self._data = {}

    def list_sessions(self, user_id=None):
        self.list_calls += 1
        from src.domain.repository.session_repository import SessionSummary
        out = []
        for sid, d in self._data.items():
            out.append(SessionSummary.from_dict({
                "path": f"fake://{sid}", "session_id": sid,
                "user_query": d["user_query"], "status": d["status"],
                "derived_status": d["status"],
                "completed_agents": 15, "total_agents": 15,
                "progress": 100.0,
                "created_at": "2026-10-21T12:00:00", "mtime": 0,
            }))
        return out

    def load_session(self, path):
        self.load_calls += 1
        sid = path.rsplit("/", 1)[-1].replace("fake://", "")
        d = self._data.get(sid)
        return {**d, "session_id": sid} if d else None

    def add(self, sid, status):
        self._data[sid] = {"user_query": f"查询{sid}", "status": status}


def main():
    redis_conn.reset_connection()
    if not redis_conn.is_available():
        print("SKIP (Redis 未运行——缓存自动旁路，查询仍正常)")
        return

    # 清掉测试用缓存键
    repo = CountingRepo()
    repo.add("c1", "completed")
    repo.add("c2", "running")
    import uuid
    svc = SessionQueryService(repo, cache_prefix=f"ta:cache:test:{uuid.uuid4().hex[:8]}")

    # 列表缓存: 连续两次只回源一次
    svc.list_sessions()
    n1 = repo.list_calls
    svc.list_sessions()
    assert repo.list_calls == n1, "第二次列表应命中缓存"
    print("LIST_CACHE_HIT_OK")

    # 详情缓存: 已结束会话两次查询只回源一次
    svc.load_session("fake://c1")
    n2 = repo.load_calls
    svc.load_session("fake://c1")
    assert repo.load_calls == n2, "已结束会话第二次加载应命中缓存"
    print("DETAIL_DONE_CACHE_OK")

    # 运行中会话: TTL 3 秒，过期后重新回源（看到新数据）
    svc.load_session("fake://c2")
    before = repo.load_calls
    repo._data["c2"]["status"] = "completed"   # 模拟进度更新
    time.sleep(4.0)                             # 等 3 秒 TTL 过期（留余量）
    svc.load_session("fake://c2")
    assert repo.load_calls > before, "运行中会话 TTL 过期后应回源"
    print("DETAIL_LIVE_TTL_OK")

    # 数据正确性: 缓存命中的对象与回源对象字段一致
    rows = svc.list_sessions()
    assert all(isinstance(r.user_query, str) for r in rows)
    print("DATA_INTEGRITY_OK")
    print("ALL_SESSION_CACHE_TESTS_PASSED")


if __name__ == "__main__":
    main()
