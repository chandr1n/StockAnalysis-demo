#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""存量迁移: 把 data/dump/*.json 的历史会话导入 MySQL（M3）。

用法:
    python -m src.infrastructure.persistence.migrate_json_to_mysql

说明:
- 幂等: 按 session_id UPSERT，重复执行只更新
- 损坏的 JSON 文件自动跳过（与现有读取行为一致）
- 原项目 data/dump/ 文件不被修改
"""

import glob
import json
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(_PROJECT_ROOT, ".env"))

from src.infrastructure.persistence.mysql_session_repository import (  # noqa: E402
    MysqlSessionRepository,
)


def main() -> None:
    dump_dir = os.path.join(_PROJECT_ROOT, "data", "dump")
    # 拆表建模后（M3b），超大 JSON 被拆为 sessions 一行 + mcp_calls 数千行，
    # 单行远小于包限制——任意大会话均可入库，无需调 max_allowed_packet。
    files = sorted(glob.glob(os.path.join(dump_dir, "session_*.json")))
    repo = MysqlSessionRepository()
    ok = skipped = 0
    for f in files:
        try:
            with open(f, encoding="utf-8") as fh:
                data = json.load(fh)
            repo.save_session(data)
            ok += 1
        except Exception as e:
            skipped += 1
            print(f"⚠️ 跳过 {os.path.basename(f)}: {e}")
    print(f"迁移完成: 成功 {ok} 个，跳过 {skipped} 个")


if __name__ == "__main__":
    main()
