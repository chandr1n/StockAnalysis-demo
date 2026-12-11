#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""把历史会话（user_id 为空）归属到指定用户。

用途: 启用登录前产生的会话默认对所有人不可见；单用户迁移时可一次性
把这些会话划给某个账号。

用法:
    python -m src.infrastructure.persistence.assign_legacy_sessions --username alice
    python -m src.infrastructure.persistence.assign_legacy_sessions --username alice --dry-run

同时处理 MySQL sessions 表与 data/dump/*.json（幂等，只改 user_id 为空的记录）。
"""

import argparse
import json
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

for _stream in (sys.stdout, sys.stderr):
    try:
        if _stream and getattr(_stream, "encoding", "utf-8").lower() not in ("utf-8", "utf8"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(_PROJECT_ROOT, ".env"))

from src.infrastructure.config.env_config import load_mysql_config  # noqa: E402
from src.infrastructure.persistence.user_repository import UserRepository  # noqa: E402


def _assign_mysql(user_id: str, dry_run: bool) -> int:
    import pymysql
    cfg = load_mysql_config()
    with pymysql.connect(host=cfg["host"], port=cfg["port"], user=cfg["user"],
                         password=cfg["password"], database=cfg["database"],
                         charset="utf8mb4", autocommit=True) as conn:
        with conn.cursor() as cur:
            cur.execute("SELECT COUNT(*) FROM sessions WHERE user_id IS NULL")
            count = cur.fetchone()[0]
            if dry_run or count == 0:
                return count
            cur.execute("UPDATE sessions SET user_id = %s WHERE user_id IS NULL", (user_id,))
            return count


def _assign_json(user_id: str, dry_run: bool) -> int:
    dump_dir = os.path.join(_PROJECT_ROOT, "data", "dump")
    if not os.path.isdir(dump_dir):
        return 0
    changed = 0
    for name in os.listdir(dump_dir):
        if not (name.startswith("session_") and name.endswith(".json")):
            continue
        path = os.path.join(dump_dir, name)
        try:
            with open(path, encoding="utf-8") as f:
                data = json.load(f)
        except Exception:
            continue
        if data.get("user_id"):
            continue
        changed += 1
        if dry_run:
            continue
        data["user_id"] = user_id
        tmp = f"{path}.tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)
    return changed


def main() -> int:
    parser = argparse.ArgumentParser(description="把历史会话归属到指定用户")
    parser.add_argument("--username", required=True, help="目标用户名")
    parser.add_argument("--dry-run", action="store_true", help="只统计不修改")
    args = parser.parse_args()

    user = UserRepository().get_by_username(args.username)
    if not user:
        print(f"❌ 用户不存在: {args.username}")
        return 1

    mysql_count = _assign_mysql(user["user_id"], args.dry_run)
    json_count = _assign_json(user["user_id"], args.dry_run)
    action = "待归属" if args.dry_run else "已归属"
    print(f"[legacy] {action}: MySQL {mysql_count} 条，JSON {json_count} 个 → {args.username}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
