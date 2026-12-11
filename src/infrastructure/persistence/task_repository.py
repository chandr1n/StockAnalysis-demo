# -*- coding: utf-8 -*-
"""任务表仓储（SQLite）: 分析任务的持久化事实源。

RabbitMQ 只负责"有新任务"的投递；状态、进度、取消信号、结果都以
本表为准（消息队列不保存状态，这是混合模式的分工）。

并发说明: WAL 模式 + busy_timeout，支持 API 进程与多个 Worker 进程
同时读写（SQLite 单写者，本项目 Worker 数量级 ≤ 数个，足够）。
M3 切 PostgreSQL 时新增同接口实现即可。
"""

import os
import sqlite3
from datetime import datetime
from typing import Any, Dict, List, Optional

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
_DEFAULT_DB = os.path.join(_PROJECT_ROOT, "data", "tasks.db")

_SCHEMA = """
CREATE TABLE IF NOT EXISTS tasks (
    task_id          TEXT PRIMARY KEY,
    user_id          TEXT,
    query            TEXT NOT NULL,
    invest_rounds    INTEGER DEFAULT 1,
    risk_rounds      INTEGER DEFAULT 1,
    status           TEXT DEFAULT 'queued',
    progress         TEXT DEFAULT '',
    session_id       TEXT,
    error            TEXT,
    cancel_requested INTEGER DEFAULT 0,
    created_at       TEXT,
    started_at       TEXT,
    finished_at      TEXT
);
CREATE INDEX IF NOT EXISTS idx_tasks_status ON tasks(status);
"""


class TaskRepository:
    """tasks 表的读写。线程安全: 每次操作独立连接（WAL + busy_timeout）。"""

    def __init__(self, db_path: Optional[str] = None):
        self.db_path = db_path or os.getenv("TA_TASKS_DB") or _DEFAULT_DB
        os.makedirs(os.path.dirname(self.db_path), exist_ok=True)
        with self._connect() as conn:
            conn.executescript(_SCHEMA)
            # 旧库迁移: 增加 user_id 列（幂等）
            cols = {r[1] for r in conn.execute("PRAGMA table_info(tasks)")}
            if "user_id" not in cols:
                conn.execute("ALTER TABLE tasks ADD COLUMN user_id TEXT")

    def _connect(self) -> sqlite3.Connection:
        conn = sqlite3.connect(self.db_path, timeout=10)
        conn.row_factory = sqlite3.Row
        conn.execute("PRAGMA journal_mode=WAL")
        conn.execute("PRAGMA busy_timeout=10000")
        return conn

    # ----- 写 -----

    def create(self, task_id: str, query: str, invest_rounds: int, risk_rounds: int,
               user_id: Optional[str] = None) -> Dict[str, Any]:
        with self._connect() as conn:
            conn.execute(
                "INSERT INTO tasks (task_id, user_id, query, invest_rounds, risk_rounds, "
                "status, created_at) VALUES (?, ?, ?, ?, ?, 'queued', ?)",
                (task_id, user_id, query, invest_rounds, risk_rounds,
                 datetime.now().isoformat()),
            )
        return self.get(task_id)  # type: ignore[return-value]

    def update_fields(self, task_id: str, **fields: Any) -> None:
        if not fields:
            return
        cols = ", ".join(f"{k} = ?" for k in fields)
        with self._connect() as conn:
            conn.execute(f"UPDATE tasks SET {cols} WHERE task_id = ?",
                         (*fields.values(), task_id))

    def mark_started(self, task_id: str) -> None:
        self.update_fields(task_id, status="running", started_at=datetime.now().isoformat())

    def mark_finished(self, task_id: str, status: str,
                      error: Optional[str] = None, session_id: Optional[str] = None) -> None:
        self.update_fields(task_id, status=status, error=error, session_id=session_id,
                           finished_at=datetime.now().isoformat())

    def request_cancel(self, task_id: str, user_id: Optional[str] = None) -> bool:
        """请求取消（user_id 非空时校验归属）。
        - queued: 消息虽已入队，直接置 cancelled（Worker 消费到时按状态跳过）
        - running: 置 cancel_requested，Worker 节点间检查到即协作停止
        任务不存在/无权限/已结束返回 False。
        """
        owner_sql = " AND user_id = ?" if user_id is not None else ""
        owner_param = (user_id,) if user_id is not None else ()
        with self._connect() as conn:
            cur = conn.execute(
                "UPDATE tasks SET status = 'cancelled', finished_at = ? "
                f"WHERE task_id = ? AND status = 'queued'{owner_sql}",
                (datetime.now().isoformat(), task_id, *owner_param),
            )
            if cur.rowcount > 0:
                return True
            cur = conn.execute(
                "UPDATE tasks SET cancel_requested = 1 "
                f"WHERE task_id = ? AND status = 'running'{owner_sql}",
                (task_id, *owner_param),
            )
            return cur.rowcount > 0

    # ----- 读 -----

    def get(self, task_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn:
            row = conn.execute("SELECT * FROM tasks WHERE task_id = ?", (task_id,)).fetchone()
            return dict(row) if row else None

    def get_for_user(self, task_id: str, user_id: Optional[str]) -> Optional[Dict[str, Any]]:
        """按归属查询；user_id 为 None 时等价于 get（匿名/内部）。"""
        if user_id is None:
            return self.get(task_id)
        with self._connect() as conn:
            row = conn.execute(
                "SELECT * FROM tasks WHERE task_id = ? AND user_id = ?",
                (task_id, user_id),
            ).fetchone()
            return dict(row) if row else None

    def list(self, limit: int = 20, user_id: Optional[str] = None) -> List[Dict[str, Any]]:
        with self._connect() as conn:
            if user_id is None:
                rows = conn.execute(
                    "SELECT * FROM tasks ORDER BY created_at DESC LIMIT ?", (limit,)
                ).fetchall()
            else:
                rows = conn.execute(
                    "SELECT * FROM tasks WHERE user_id = ? ORDER BY created_at DESC LIMIT ?",
                    (user_id, limit),
                ).fetchall()
            return [dict(r) for r in rows]

    def count_running(self, user_id: Optional[str] = None) -> int:
        """运行中的任务数（并发上限判断用；queued 属于排队，不占并发额度）。"""
        with self._connect() as conn:
            if user_id is None:
                row = conn.execute(
                    "SELECT COUNT(*) AS n FROM tasks WHERE status = 'running'"
                ).fetchone()
            else:
                row = conn.execute(
                    "SELECT COUNT(*) AS n FROM tasks WHERE status = 'running' AND user_id = ?",
                    (user_id,),
                ).fetchone()
            return int(row["n"])

    def is_cancel_requested(self, task_id: str) -> bool:
        with self._connect() as conn:
            row = conn.execute(
                "SELECT cancel_requested FROM tasks WHERE task_id = ?", (task_id,)
            ).fetchone()
            return bool(row and row["cancel_requested"])
