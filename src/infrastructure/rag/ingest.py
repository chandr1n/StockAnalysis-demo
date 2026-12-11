#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""RAG 摄取 CLI: 把历史会话回填到 Milvus。

用法:
    python -m src.infrastructure.rag.ingest --backfill            # 回填全部会话
    python -m src.infrastructure.rag.ingest --backfill --limit 10 # 只回填最近 10 个
    python -m src.infrastructure.rag.ingest --backfill --rebuild  # 先删集合再回填
    python -m src.infrastructure.rag.ingest --session-id <id>     # 单个会话

说明:
- 幂等: 重复执行不会重复累加块（会话内先删后写）
- 会话来源: 由 SESSION_STORE 决定（mysql 默认可用，失败回退 json data/dump）
"""

import argparse
import os
import sys

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

# Windows 控制台 UTF-8（打印含中文/emoji）
for _stream in (sys.stdout, sys.stderr):
    try:
        if _stream and getattr(_stream, "encoding", "utf-8").lower() not in ("utf-8", "utf8"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from dotenv import load_dotenv  # noqa: E402

load_dotenv(os.path.join(_PROJECT_ROOT, ".env"))


def main() -> int:
    parser = argparse.ArgumentParser(description="RAG 历史分析摄取")
    group = parser.add_mutually_exclusive_group(required=True)
    group.add_argument("--backfill", action="store_true", help="回填全部历史会话")
    group.add_argument("--session-id", help="只摄取指定会话")
    group.add_argument("--repair-ticker", action="store_true",
                       help="按新规则修正已入库块的 ticker（不重新编码）")
    parser.add_argument("--limit", type=int, default=None, help="回填数量上限")
    parser.add_argument("--rebuild", action="store_true", help="回填前删除整个集合")
    args = parser.parse_args()

    from src.application.rag_service import RagService
    from src.infrastructure.rag.embedder import get_embedder
    from src.infrastructure.rag.milvus_store import get_store

    service = RagService()
    print(f"[rag] 状态: {service.status()}")

    if args.repair_ticker:
        # 修复只读写 Milvus，不需要加载 embedding 模型
        if not service._store.is_available():
            print(f"[rag] ❌ Milvus 未就绪：{service._store.status()}")
            return 1
        stats = service.repair_tickers(limit=args.limit)
        print(f"[rag] ticker 修复结果: 扫描 {stats['chunks']} 块，"
              f"修正 {stats['sessions']} 个会话 / {stats['updated']} 块")
        return 0

    if not service.is_ready():
        print("[rag] ❌ 未就绪：请检查 Milvus（docker start milvus-etcd milvus-minio milvus-standalone）"
              " 与 embedding 模型路径")
        return 1

    if args.rebuild:
        print("[rag] 重建集合…")
        service._store.drop()

    if args.session_id:
        n = service.ingest_session_by_id(args.session_id)
        print(f"[rag] 完成: {args.session_id} → {n} 块")
        return 0 if n else 1

    stats = service.ingest_all(limit=args.limit)
    total_chunks = service._store.count()
    print(f"[rag] 回填结果: 会话 {stats['ok']}/{stats['total']} 成功，"
          f"跳过 {stats['skipped']}，本次写入 {stats['chunks']} 块")
    print(f"[rag] 集合当前总块数: {total_chunks}")
    return 0 if stats["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
