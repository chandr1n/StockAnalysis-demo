"""任务服务（M2 RabbitMQ 版）: 分析任务的提交、状态查询、取消与列表。

架构（混合模式）:
- SQLite 任务表（infrastructure/persistence/task_repository.py）是事实源:
  状态、进度、取消信号、结果都在表里
- RabbitMQ（infrastructure/queue/rabbitmq.py）只负责"有新任务"的投递,
  由独立的 Worker 进程（infrastructure/execution/worker.py）消费执行

对外方法签名与 M1 一致（submit/get/cancel/list），API 层零改动。
并发上限: 排队+运行中任务数达到 MAX_CONCURRENT_ANALYSIS 时提交被拒（429）。
"""

import os
import uuid
from datetime import datetime
from typing import Any, Callable, Dict, Optional

from src.infrastructure.persistence.task_repository import TaskRepository
from src.infrastructure.queue import rabbitmq


def _default_max_concurrent() -> int:
    return max(1, int(os.getenv("MAX_CONCURRENT_ANALYSIS", "2")))


def _default_max_per_user() -> int:
    return max(1, int(os.getenv("MAX_CONCURRENT_PER_USER", "1")))


class TaskService:
    """面向 API 的任务服务。"""

    def __init__(self, repo: Optional[TaskRepository] = None,
                 publish: Optional[Callable[[str], None]] = None,
                 max_concurrent: Optional[int] = None,
                 max_per_user: Optional[int] = None):
        self._repo = repo or TaskRepository()
        self._publish = publish or rabbitmq.publish_task
        self._max = max_concurrent or _default_max_concurrent()
        self._max_per_user = max_per_user or _default_max_per_user()

    def submit(self, query: str, invest_rounds: Optional[int] = None,
               risk_rounds: Optional[int] = None,
               user_id: Optional[str] = None) -> Dict[str, Any]:
        """提交任务: 入库(queued) + 投递 MQ。超限时抛 RuntimeError（路由转 429）。

        限制两层:
        - 全局 running 数（MAX_CONCURRENT_ANALYSIS）
        - 单用户 running 数（MAX_CONCURRENT_PER_USER，匿名模式不限制）
        """
        if self._repo.count_running() >= self._max:
            raise RuntimeError(
                f"运行中的任务已达上限（{self._max}），请稍后再试")
        if user_id is not None and self._repo.count_running(user_id) >= self._max_per_user:
            raise RuntimeError(
                f"你已有 {self._max_per_user} 个任务在运行，请等待完成后再提交")

        task_id = uuid.uuid4().hex[:12]
        invest = invest_rounds if invest_rounds is not None \
            else int(os.getenv("MAX_DEBATE_ROUNDS", "3"))
        risk = risk_rounds if risk_rounds is not None \
            else int(os.getenv("MAX_RISK_DEBATE_ROUNDS", "2"))

        task = self._repo.create(task_id, query, invest, risk, user_id=user_id)
        # 投递失败 → 任务留 queued，Worker 的兜底扫描或重试提交可恢复
        self._publish(task_id)
        return task

    def get(self, task_id: str, user_id: Optional[str] = None) -> Optional[Dict[str, Any]]:
        return self._repo.get_for_user(task_id, user_id)

    def cancel(self, task_id: str, user_id: Optional[str] = None) -> bool:
        return self._repo.request_cancel(task_id, user_id=user_id)

    def list(self, limit: int = 20, user_id: Optional[str] = None) -> list:
        return self._repo.list(limit, user_id=user_id)

    @property
    def max_concurrent(self) -> int:
        return self._max


# 模块级单例（API 进程内共享）
_default_service: Optional[TaskService] = None


def get_task_service() -> TaskService:
    global _default_service
    if _default_service is None:
        _default_service = TaskService()
    return _default_service
