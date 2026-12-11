# -*- coding: utf-8 -*-
"""用户仓储（MySQL）：注册、按用户名/ID 查询。

表随首次使用自动创建；密码哈希由应用层生成，本类只负责存取。
"""

from datetime import datetime
from typing import Any, Dict, Optional

import pymysql

from src.infrastructure.config.env_config import load_mysql_config


class UserRepository:
    """users 表的读写。"""

    def __init__(self, config: Optional[Dict[str, Any]] = None):
        self._cfg = config or load_mysql_config()
        self._ensure_table()

    def _connect(self, with_db: bool = True) -> pymysql.Connection:
        return pymysql.connect(
            host=self._cfg["host"], port=self._cfg["port"],
            user=self._cfg["user"], password=self._cfg["password"],
            database=self._cfg["database"] if with_db else None,
            charset="utf8mb4", autocommit=True,
            connect_timeout=10, read_timeout=30, write_timeout=30,
        )

    def _ensure_table(self) -> None:
        with self._connect(with_db=False) as conn, conn.cursor() as cur:
            cur.execute(
                f"CREATE DATABASE IF NOT EXISTS `{self._cfg['database']}` "
                "CHARACTER SET utf8mb4 COLLATE utf8mb4_unicode_ci"
            )
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("""
                CREATE TABLE IF NOT EXISTS users (
                    user_id       VARCHAR(64) PRIMARY KEY,
                    username      VARCHAR(64) NOT NULL UNIQUE,
                    password_hash VARCHAR(255) NOT NULL,
                    created_at    DATETIME NOT NULL
                )
            """)

    # ----- 写 -----

    def create(self, user_id: str, username: str, password_hash: str) -> Dict[str, Any]:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute(
                "INSERT INTO users (user_id, username, password_hash, created_at) "
                "VALUES (%s, %s, %s, %s)",
                (user_id, username, password_hash, datetime.now()),
            )
        return {"user_id": user_id, "username": username}

    def delete(self, user_id: str) -> bool:
        with self._connect() as conn, conn.cursor() as cur:
            cur.execute("DELETE FROM users WHERE user_id = %s", (user_id,))
            return cur.rowcount > 0

    # ----- 读 -----

    def get_by_username(self, username: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn, conn.cursor(pymysql.cursors.DictCursor) as cur:
            cur.execute(
                "SELECT user_id, username, password_hash, created_at "
                "FROM users WHERE username = %s",
                (username,),
            )
            return cur.fetchone()

    def get_by_id(self, user_id: str) -> Optional[Dict[str, Any]]:
        with self._connect() as conn, conn.cursor(pymysql.cursors.DictCursor) as cur:
            cur.execute(
                "SELECT user_id, username, password_hash, created_at "
                "FROM users WHERE user_id = %s",
                (user_id,),
            )
            return cur.fetchone()
