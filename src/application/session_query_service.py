"""查询服务: 列出/读取历史分析会话。

对应原项目: src/core/data_persistence.py 中被前端直接调用的读取部分 +
原 web_app.py 的会话文件扫描。

表现层只通过本服务读会话，不直接触碰文件与仓储实现。
仓储实现在此组装（组合根职责，阶段 6 可收敛到统一入口）。
"""

import os
from typing import Any, Dict, List, Optional

from src.domain.repository.session_repository import (
    SessionRepository,
    SessionSummary,
)
from src.infrastructure.persistence.json_session_repository import (
    JsonSessionRepository,
)

# 项目根目录（本文件位于 <root>/src/application/）
_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

# 模块级单例（表现层进程内共享；仓储为无状态读实现，安全）
_default_service: Optional["SessionQueryService"] = None
_backend_notice: Optional[str] = None

# ===== 查询缓存（Redis，不可用时自动直查） =====
# 前端每 5 秒轮询列表与详情；缓存让绝大部分轮询不打到后端存储。
# 失效策略: 短 TTL 自然过期（运行中 3 秒；已结束 600 秒），
# 不做主动失效——写入方（JSON/Worker）与查询方解耦，协议最简。
_CACHE_PREFIX = "ta:cache:sessions"
_TTL_LIST = 3
_TTL_DETAIL_DONE = 600
_TTL_DETAIL_LIVE = 3


def _cache_enabled() -> bool:
    try:
        from src.infrastructure.redis.connection import is_available
        return is_available()
    except Exception:
        return False


class SessionQueryService:
    """会话查询用例（带 Redis 查询缓存）。"""

    def __init__(self, repository: SessionRepository, cache_prefix: Optional[str] = None):
        self._repo = repository
        self._cache_prefix = cache_prefix or "ta:cache:sessions"

    def list_sessions(self, user_id: Optional[str] = None) -> List[SessionSummary]:
        """会话摘要，按修改时间降序（缓存 TTL 3 秒）。

        user_id 非空时只返回该用户的会话；None 表示不筛选（内部/匿名模式）。
        """
        cache_key = f"{self._cache_prefix}:list:{user_id or 'all'}"
        if _cache_enabled():
            try:
                from src.infrastructure.redis import operations as ops
                cached = ops.cache_get_json(cache_key)
                if cached is not None:
                    return [SessionSummary.from_dict(d) for d in cached]
            except Exception:
                pass

        result = self._repo.list_sessions(user_id=user_id)

        if _cache_enabled():
            try:
                from src.infrastructure.redis import operations as ops
                ops.cache_put_json(cache_key, [s.to_dict() for s in result],
                                   ttl=_TTL_LIST)
            except Exception:
                pass
        return result

    def list_completed_sessions(self, user_id: Optional[str] = None) -> List[SessionSummary]:
        """已完成会话（按原始 status 字段过滤，与原历史会话下拉行为一致）。"""
        return [s for s in self.list_sessions(user_id=user_id) if s.status == "completed"]

    def load_session_by_id(self, session_id: str) -> Optional[Dict[str, Any]]:
        """按 session_id 加载完整会话（列表缓存/可见性异常时仍可兜底）。

        顺序: 列表摘要定位 → 仓储直接按 ID 加载（MySQL 支持）→
        data/dump 文件名兜底（JSON 模式）。
        """
        if not session_id:
            return None
        try:
            for summary in self.list_sessions():
                if summary.session_id == session_id:
                    data = self.load_session(summary.path)
                    if data is not None:
                        return data
        except Exception:
            pass

        try:
            data = self.load_session(session_id)
            if data is not None:
                return data
        except Exception:
            pass

        try:
            from src.infrastructure.persistence.json_session_repository import (
                JsonSessionRepository,
            )
            dump_dir = os.path.join(_PROJECT_ROOT, "data", "dump")
            path = os.path.join(dump_dir, f"session_{session_id}.json")
            return JsonSessionRepository(dump_dir).load_session(path)
        except Exception:
            return None

    def load_session(self, path: str) -> Optional[Dict[str, Any]]:
        """按路径加载完整会话记录。

        缓存 TTL: 已结束的会话 600 秒（数据不变）；运行中 3 秒（跟随进度）。
        """
        cache_key = f"{self._cache_prefix}:detail:{path}"
        if _cache_enabled():
            try:
                from src.infrastructure.redis import operations as ops
                cached = ops.cache_get_json(cache_key)
                if cached is not None:
                    return cached
            except Exception:
                pass

        data = self._repo.load_session(path)

        if _cache_enabled() and data is not None:
            try:
                status = (data.get("status") or "").lower()
                ttl = _TTL_DETAIL_DONE if status in ("completed", "cancelled", "failed") \
                    else _TTL_DETAIL_LIVE
                from src.infrastructure.redis import operations as ops
                ops.cache_put_json(cache_key, data, ttl=ttl)
            except Exception:
                pass
        return data


def get_session_query_service(dump_dir: Optional[str] = None) -> SessionQueryService:
    """获取查询服务单例。

    后端选择（.env 的 SESSION_STORE）:
    - json（默认）: data/dump/ 文件
    - mysql: MySQL（infrastructure/persistence/mysql_session_repository.py）；
      连接失败自动回退 json 并打印提示
    """
    global _default_service, _backend_notice
    if _default_service is not None and dump_dir is None:
        return _default_service

    from src.infrastructure.config.env_config import session_store

    backend = session_store()
    if backend == "mysql":
        try:
            from src.infrastructure.persistence.mysql_session_repository import (
                MysqlSessionRepository,
            )
            repo = MysqlSessionRepository()
            _backend_notice = "mysql"
            _default_service = SessionQueryService(repo)
            return _default_service
        except Exception as e:
            _backend_notice = f"mysql 连接失败，已回退 json: {e}"
            print(f"⚠️ {_backend_notice}")

    if dump_dir is None:
        dump_dir = os.path.join(_PROJECT_ROOT, "data", "dump")
    _backend_notice = "json"
    _default_service = SessionQueryService(JsonSessionRepository(dump_dir))
    return _default_service


def backend_notice() -> Optional[str]:
    """当前实际使用的后端说明（供状态面板展示）。"""
    return _backend_notice
