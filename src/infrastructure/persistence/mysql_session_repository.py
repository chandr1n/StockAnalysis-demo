# -*- coding: utf-8 -*-
"""MySQL 会话仓储: SessionRepository 接口的 MySQL 实现（M3b 拆表建模）。

表结构（自动创建，库不存在时自动建库）:

    sessions（元数据 + 智能体报告，单行 ~百 KB）
        session_id      VARCHAR(64) PK
        user_query      VARCHAR(500)
        status          VARCHAR(20)
        created_at / updated_at DATETIME
        active_agents   JSON      启用的智能体名列表
        agent_runs      JSON      15 份报告 [{agent_name,status,start,end,result}]
        completed_agents INT, total_agents INT, progress FLOAT
        final_state     JSON      最终决策/辩论统计
        extra           JSON      其余键（stages/actions/errors/warnings/debates...）

    mcp_calls（每次工具调用一行，全文保留，单行最大 MEDIUMTEXT 16MB）
        id BIGINT AI PK, session_id(索引), agent_name, tool_name,
        tool_args JSON, tool_result MEDIUMTEXT, seq INT, timestamp

设计说明:
- 拆表解决"单行 96MB"病态: 任何单行 <1MB，排序/检索/入库无压力，
  超大会话（数千次工具调用）也可入库
- load_session 组装回与 data/dump 字段级一致的完整 dict（上层无感知）
- save_session 在单个事务内写两表
"""

import json
from datetime import datetime
from typing import Any, Dict, List, Optional

import pymysql

from src.domain.repository.session_repository import (
    SessionRepository,
    SessionSummary,
)
from src.infrastructure.config.env_config import load_mysql_config

# data 中有专属列的键（其余进 extra 兜底列）
_OWNED_KEYS = {
    "session_id", "user_id", "user_query", "status", "created_at", "updated_at",
    "active_agents", "agents", "final_results", "mcp_calls",
}


class MysqlSessionRepository(SessionRepository):
    """以 MySQL 为存储的会话仓储（拆表建模）。"""

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self._cfg = config or load_mysql_config()
        self._ensure_database()

    def _connect(self, with_db: bool = True) -> pymysql.Connection:
        return pymysql.connect(
            host=self._cfg["host"], port=self._cfg["port"],
            user=self._cfg["user"], password=self._cfg["password"],
            database=self._cfg["database"] if with_db else None,
            charset="utf8mb4", autocommit=False,
            connect_timeout=10, read_timeout=60, write_timeout=60,
        )

    def _ensure_database(self) -> None:
        """库和表不存在时自动创建（幂等）。"""
        with self._connect(with_db=False) as conn:
            with conn.cursor() as cur:
                cur.execute(
                    f"CREATE DATABASE IF NOT EXISTS `{self._cfg['database']}` "
                    "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
                )
        with self._connect() as conn:
            with conn.cursor() as cur:
                # 旧结构迁移检测: M3a 单表无 agent_runs 列 → 丢弃重建
                # （数据可由 migrate_json_to_mysql 随时重导，无损失）
                cur.execute(
                    "SELECT COUNT(*) FROM information_schema.columns "
                    "WHERE table_schema = %s AND table_name = 'sessions' "
                    "AND column_name = 'agent_runs'",
                    (self._cfg["database"],),
                )
                if cur.fetchone()[0] == 0:
                    cur.execute("DROP TABLE IF EXISTS sessions")
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS sessions (
                        session_id       VARCHAR(64) PRIMARY KEY,
                        user_id          VARCHAR(64) NULL,
                        user_query       VARCHAR(500),
                        status           VARCHAR(20),
                        created_at       DATETIME,
                        updated_at       DATETIME,
                        active_agents    JSON,
                        agent_runs       JSON,
                        completed_agents INT DEFAULT 0,
                        total_agents     INT DEFAULT 0,
                        progress         FLOAT DEFAULT 0,
                        final_state      JSON,
                        extra            JSON
                    )
                """)
                # 兼容旧库: 补充 user_id 列与索引（幂等）
                cur.execute(
                    "SELECT COUNT(*) FROM information_schema.columns "
                    "WHERE table_schema = %s AND table_name = 'sessions' "
                    "AND column_name = 'user_id'",
                    (self._cfg["database"],),
                )
                if cur.fetchone()[0] == 0:
                    try:
                        cur.execute(
                            "ALTER TABLE sessions ADD COLUMN user_id VARCHAR(64) NULL AFTER session_id")
                    except Exception:
                        pass  # 多进程同时启动时另一进程可能已加列
                cur.execute(
                    "SELECT COUNT(*) FROM information_schema.statistics "
                    "WHERE table_schema = %s AND table_name = 'sessions' "
                    "AND index_name = 'idx_sessions_user'",
                    (self._cfg["database"],),
                )
                if cur.fetchone()[0] == 0:
                    try:
                        cur.execute("ALTER TABLE sessions ADD INDEX idx_sessions_user (user_id)")
                    except Exception:
                        pass
                cur.execute("""
                    CREATE TABLE IF NOT EXISTS mcp_calls (
                        id           BIGINT AUTO_INCREMENT PRIMARY KEY,
                        session_id   VARCHAR(64) NOT NULL,
                        agent_name   VARCHAR(64),
                        tool_name    VARCHAR(128),
                        tool_args    JSON,
                        tool_result  MEDIUMTEXT,
                        seq          INT,
                        ts           DATETIME,
                        INDEX idx_mcp_session (session_id),
                        INDEX idx_mcp_agent (session_id, agent_name)
                    )
                """)

    # ----- data ↔ 表 的拆解与组装 -----

    # final_state 中与子表/顶层重复的大对象（原项目双重存储设计所致），
    # 入库时剔除、加载时按原结构恢复
    _FINAL_STATE_DROP_KEYS = ("mcp_tool_calls", "agent_execution_history", "messages")

    @classmethod
    def _compact_final_results(cls, data: Dict[str, Any]) -> str:
        """final_results 瘦身: final_state 里剔除与 mcp_calls 子表等重复的大对象。"""
        fr = data.get("final_results", {})
        if isinstance(fr, dict) and "final_state" in fr:
            fs = {k: v for k, v in fr["final_state"].items()
                  if k not in cls._FINAL_STATE_DROP_KEYS}
            compact = {**fr, "final_state": fs}
            return json.dumps(compact, ensure_ascii=False)
        return json.dumps(fr, ensure_ascii=False)

    @classmethod
    def _split(cls, data: Dict[str, Any]) -> Dict[str, Any]:
        """完整会话 dict → sessions 行字段。"""
        agents = data.get("agents", [])
        completed = len([a for a in agents if a.get("status") == "completed"])
        total = len(data.get("active_agents", [])) or 15
        progress = (completed / total) * 100 if total > 0 else 0
        extra = {k: v for k, v in data.items() if k not in _OWNED_KEYS}
        return {
            "user_id": data.get("user_id"),
            "user_query": (data.get("user_query") or "")[:500],
            "status": data.get("status") or "active",
            "created_at": data.get("created_at"),
            "updated_at": data.get("updated_at"),
            "active_agents": json.dumps(data.get("active_agents", []), ensure_ascii=False),
            "agent_runs": json.dumps(agents, ensure_ascii=False),
            "completed_agents": completed,
            "total_agents": total,
            "progress": progress,
            "final_state": cls._compact_final_results(data),
            "extra": json.dumps(extra, ensure_ascii=False),
        }

    @staticmethod
    def _assemble(session_row: Dict[str, Any], active_agents: str, agent_runs: str,
                  final_state: str, extra: str,
                  mcp_calls: List[Dict[str, Any]]) -> Dict[str, Any]:
        """表数据 → 与 data/dump 字段级一致的完整会话 dict（含 final_state 恢复）。"""
        data = json.loads(extra) if extra else {}
        data["session_id"] = session_row["session_id"]
        data["user_id"] = session_row.get("user_id")
        data["user_query"] = session_row.get("user_query") or ""
        data["status"] = session_row.get("status") or ""
        data["created_at"] = str(session_row.get("created_at") or "")
        data["updated_at"] = str(session_row.get("updated_at") or "")
        data["active_agents"] = json.loads(active_agents) if active_agents else []
        data["mcp_calls"] = [
            {
                "agent_name": c.get("agent_name"),
                "tool_name": c.get("tool_name"),
                "tool_args": json.loads(c["tool_args"]) if c.get("tool_args") else {},
                "tool_result": c.get("tool_result"),
                "timestamp": str(c.get("ts") or ""),
            }
            for c in mcp_calls
        ]
        # final_state 恢复: 入库时剔除的大键按原结构补回
        # （mcp_tool_calls 与 mcp_calls 同源，原项目本就是同一份数据的两个键）
        fr = json.loads(final_state) if final_state else {}
        if isinstance(fr, dict) and "final_state" in fr:
            fs = fr["final_state"]
            fs.setdefault("mcp_tool_calls", data["mcp_calls"])
            fs.setdefault("agent_execution_history", [])
            fs.setdefault("messages", [])
            fr["final_state"] = fs
        data["final_results"] = fr
        return data

    def _to_summary(self, row: Dict[str, Any]) -> SessionSummary:
        created = row.get("created_at")
        return SessionSummary(
            path=f"mysql://{self._cfg['database']}/sessions/{row['session_id']}",
            session_id=row["session_id"],
            user_query=(row.get("user_query") or "").strip(),
            status=(row.get("status") or "").lower(),
            derived_status=row.get("status") or "unknown",
            completed_agents=int(row.get("completed_agents") or 0),
            total_agents=int(row.get("total_agents") or 0),
            progress=float(row.get("progress") or 0),
            created_at=created if isinstance(created, datetime) else None,
            mtime=created.timestamp() if isinstance(created, datetime) else 0.0,
        )

    # ----- SessionRepository 接口 -----

    def list_sessions(self, user_id: Optional[str] = None) -> List[SessionSummary]:
        # 只取元数据列（不拖 agent_runs/final_state 大 JSON），避免排序内存溢出
        sql = ("SELECT session_id, user_id, user_query, status, created_at, "
               "completed_agents, total_agents, progress FROM sessions")
        params: tuple = ()
        if user_id is not None:
            sql += " WHERE user_id = %s"
            params = (user_id,)
        sql += " ORDER BY created_at DESC"
        with self._connect() as conn, conn.cursor(pymysql.cursors.DictCursor) as cur:
            cur.execute(sql, params)
            return [self._to_summary(r) for r in cur.fetchall()]

    def load_session(self, path: str) -> Optional[Dict[str, Any]]:
        """path 兼容两种形态: mysql:// 协议路径 或 session_id。"""
        session_id = path
        if path.startswith("mysql://"):
            session_id = path.rstrip("/").rsplit("/", 1)[-1]
        with self._connect() as conn, conn.cursor(pymysql.cursors.DictCursor) as cur:
            cur.execute(
                "SELECT session_id, user_id, user_query, status, created_at, updated_at, "
                "active_agents, agent_runs, final_state, extra "
                "FROM sessions WHERE session_id = %s",
                (session_id,),
            )
            row = cur.fetchone()
            if row is None:
                return None
            cur.execute(
                "SELECT agent_name, tool_name, tool_args, tool_result, seq, ts "
                "FROM mcp_calls WHERE session_id = %s ORDER BY seq",
                (session_id,),
            )
            mcp_calls = cur.fetchall()

        agent_runs = row.get("agent_runs") or "[]"
        data = self._assemble(
            row,
            row.get("active_agents") or "[]",
            agent_runs,
            row.get("final_state") or "{}",
            row.get("extra") or "{}",
            mcp_calls,
        )
        data["agents"] = json.loads(agent_runs) if agent_runs else []
        fr = data.get("final_results")
        data["final_results"] = json.loads(fr) if isinstance(fr, str) else (fr or {})
        return data

    def save_session(self, data: Dict[str, Any]) -> str:
        """拆表保存（单事务）: UPSERT sessions + 重建 mcp_calls。返回 session_id。"""
        session_id = str(data.get("session_id") or datetime.now().strftime("%Y%m%d_%H%M%S"))
        fields = self._split(data)
        mcp_calls = data.get("mcp_calls", [])

        conn = self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute(
                    """
                    INSERT INTO sessions
                        (session_id, user_id, user_query, status, created_at, updated_at,
                         active_agents, agent_runs, completed_agents, total_agents,
                         progress, final_state, extra)
                    VALUES (%(session_id)s, %(user_id)s, %(user_query)s, %(status)s,
                            %(created_at)s, %(updated_at)s, %(active_agents)s,
                            %(agent_runs)s, %(completed_agents)s, %(total_agents)s,
                            %(progress)s, %(final_state)s, %(extra)s)
                    ON DUPLICATE KEY UPDATE
                        user_id=COALESCE(VALUES(user_id), user_id),
                        user_query=VALUES(user_query), status=VALUES(status),
                        updated_at=VALUES(updated_at), active_agents=VALUES(active_agents),
                        agent_runs=VALUES(agent_runs),
                        completed_agents=VALUES(completed_agents),
                        total_agents=VALUES(total_agents), progress=VALUES(progress),
                        final_state=VALUES(final_state), extra=VALUES(extra)
                    """,
                    {**fields, "session_id": session_id},
                )
                # 工具调用子表: 会话内全量重建（调用次数 2000+）
                # 注意: pymysql 的 executemany 会把多行重写为单条巨型 INSERT，
                # 大会话（96MB）会超 max_allowed_packet 导致连接被服务端断开，
                # 因此分批（每批 100 行 ≈ 5MB）+ 逐批提交。
                cur.execute("DELETE FROM mcp_calls WHERE session_id = %s", (session_id,))
                if mcp_calls:
                    rows = []
                    for seq, c in enumerate(mcp_calls, 1):
                        rows.append((
                            session_id, c.get("agent_name"), c.get("tool_name"),
                            json.dumps(c.get("tool_args") or {}, ensure_ascii=False),
                            str(c.get("tool_result") or ""), seq, c.get("timestamp"),
                        ))
                    BATCH = 100
                    for i in range(0, len(rows), BATCH):
                        batch = rows[i:i + BATCH]
                        cur.executemany(
                            "INSERT INTO mcp_calls (session_id, agent_name, tool_name, "
                            "tool_args, tool_result, seq, ts) "
                            "VALUES (%s, %s, %s, %s, %s, %s, %s)",
                            batch,
                        )
                        conn.commit()
            conn.commit()
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
        return session_id

    def delete_session(self, session_id: str) -> bool:
        conn = self._connect()
        try:
            with conn.cursor() as cur:
                cur.execute("DELETE FROM mcp_calls WHERE session_id = %s", (session_id,))
                cur.execute("DELETE FROM sessions WHERE session_id = %s", (session_id,))
                deleted = cur.rowcount > 0
            conn.commit()
            return deleted
        except Exception:
            conn.rollback()
            raise
        finally:
            conn.close()
