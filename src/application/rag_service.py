# -*- coding: utf-8 -*-
"""RAG 摄取用例: 会话报告 → 分块 → 向量化 → Milvus。

职责边界:
- application 层负责编排（读会话、调用 infrastructure 的分块/向量/存储）
- 不含检索逻辑（检索接口在 infrastructure/rag/retriever.py）

幂等: 同一会话重复摄取时先删除旧块再写入（块数不会翻倍）。
失败隔离: 单会话失败只记录并跳过，不影响批量任务与其他会话。
"""

import os
from typing import Any, Callable, Dict, Optional

from src.infrastructure.config.env_config import (
    is_rag_enabled,
    load_rag_config,
    rag_agents,
)
from src.infrastructure.rag.chunker import chunk_session, extract_ticker
from src.infrastructure.rag.embedder import Embedder, get_embedder
from src.infrastructure.rag.milvus_store import MilvusStore, get_store


class RagService:
    """会话摄取服务。"""

    def __init__(self, embedder: Optional[Embedder] = None,
                 store: Optional[MilvusStore] = None,
                 config: Optional[dict] = None,
                 session_provider: Optional[Callable[[], Any]] = None):
        self._cfg = config or load_rag_config()
        self._embedder = embedder or get_embedder(self._cfg)
        self._store = store or get_store(self._cfg, dim=self._embedder.dimension)
        self._session_provider = session_provider

    # ----- 能力 -----

    def is_ready(self) -> bool:
        return self._embedder.is_ready() and self._store.is_available()

    def status(self) -> str:
        return f"embedding={self._embedder.status()}; store={self._store.status()}"

    # ----- 单会话摄取 -----

    def ingest_session(self, session: Dict[str, Any]) -> int:
        """摄取一个会话，返回写入块数（0 表示跳过/失败）。"""
        if not session:
            return 0
        if not self._embedder.is_ready():
            print(f"[rag] 跳过摄取：{self._embedder.status()}")
            return 0
        if not self._store.is_available():
            print(f"[rag] 跳过摄取：{self._store.status()}")
            return 0

        session_id = str(session.get("session_id") or "")
        try:
            chunks = chunk_session(
                session,
                chunk_size=self._cfg.get("chunk_size", 500),
                overlap=self._cfg.get("chunk_overlap", 100),
            )
            if not chunks:
                return 0

            vectors = self._embedder.encode([c["text"] for c in chunks])
            if not vectors or len(vectors) != len(chunks):
                print(f"[rag] 跳过摄取 {session_id}：向量化失败")
                return 0
            for chunk, vector in zip(chunks, vectors):
                chunk["vector"] = vector

            # 幂等: 先删旧块（新会话首次摄取时为空操作）
            self._store.delete_session(session_id)
            written = self._store.upsert_chunks(chunks)
            print(f"[rag] 已摄取 {session_id}：{written} 块（ticker={chunks[0].get('ticker') or '未知'}）")
            return written
        except Exception as e:  # noqa: BLE001
            print(f"[rag] ⚠️ 摄取失败 {session_id}: {e}")
            return 0

    def ingest_session_by_id(self, session_id: str) -> int:
        """按 session_id 摄取（从查询服务定位并加载完整会话）。"""
        svc = self._get_session_service()
        # 查询服务提供按 ID 加载（含缓存/可见性兜底）；测试桩可只实现 list/load
        loader = getattr(svc, "load_session_by_id", None)
        if callable(loader):
            try:
                data = loader(session_id)
                return self.ingest_session(data) if data else 0
            except Exception as e:  # noqa: BLE001
                print(f"[rag] ⚠️ 加载会话失败 {session_id}: {e}")
                return 0
        try:
            for summary in svc.list_sessions():
                if summary.session_id == session_id:
                    data = svc.load_session(summary.path)
                    return self.ingest_session(data) if data else 0
        except Exception as e:  # noqa: BLE001
            print(f"[rag] ⚠️ 加载会话失败 {session_id}: {e}")
        return 0

    # ----- 批量回填 -----

    def ingest_all(self, limit: Optional[int] = None) -> Dict[str, int]:
        """回填全部会话。返回统计: total/ok/skipped/chunks。"""
        svc = self._get_session_service()
        stats = {"total": 0, "ok": 0, "skipped": 0, "chunks": 0}
        try:
            summaries = svc.list_sessions()
        except Exception as e:  # noqa: BLE001
            print(f"[rag] ⚠️ 会话列表获取失败: {e}")
            return stats
        if limit:
            summaries = summaries[:limit]
        stats["total"] = len(summaries)

        for i, summary in enumerate(summaries, 1):
            try:
                data = svc.load_session(summary.path)
                written = self.ingest_session(data) if data else 0
            except Exception as e:  # noqa: BLE001
                print(f"[rag] ⚠️ 回填失败 {summary.session_id}: {e}")
                written = 0
            if written:
                stats["ok"] += 1
                stats["chunks"] += written
            else:
                stats["skipped"] += 1
            if i % 10 == 0 or i == len(summaries):
                print(f"[rag] 进度 {i}/{len(summaries)}，累计 {stats['chunks']} 块")
        return stats

    # ----- 元数据修复 -----

    def repair_tickers(self, limit: Optional[int] = None) -> Dict[str, int]:
        """按当前提取规则修正已入库块的 ticker（复用已有向量，不重新编码）。

        用于分块/提取规则升级后的存量数据修复。返回统计: sessions/updated/chunks。
        """
        svc = self._get_session_service()
        stats = {"sessions": 0, "updated": 0, "chunks": 0}
        try:
            summaries = svc.list_sessions()
        except Exception as e:  # noqa: BLE001
            print(f"[rag] ⚠️ 会话列表获取失败: {e}")
            return stats
        if limit:
            summaries = summaries[:limit]

        for summary in summaries:
            try:
                data = svc.load_session(summary.path)
                if not data:
                    continue
                ticker = extract_ticker(data)
                if not ticker:
                    continue
                rows = self._store.query_by_session(summary.session_id)
                if not rows:
                    continue
                stats["chunks"] += len(rows)
                stale = [r for r in rows if str(r.get("ticker") or "") != ticker]
                if not stale:
                    continue
                for row in stale:
                    row["ticker"] = ticker
                if self._store.upsert_chunks(stale):
                    stats["sessions"] += 1
                    stats["updated"] += len(stale)
                    print(f"[rag] ticker 修复 {summary.session_id} → {ticker}（{len(stale)} 块）")
            except Exception as e:  # noqa: BLE001
                print(f"[rag] ⚠️ ticker 修复失败 {summary.session_id}: {e}")
        return stats

    # ----- 内部 -----

    def _get_session_service(self):
        if self._session_provider is not None:
            return self._session_provider()
        from src.application.session_query_service import get_session_query_service
        return get_session_query_service()


def should_ingest_on_complete() -> bool:
    """Worker 完成钩子的判定: RAG 开启且配置允许自动摄取。"""
    try:
        cfg = load_rag_config()
        return is_rag_enabled() and cfg.get("ingest_on_complete", True)
    except Exception:
        return False


def get_rag_status() -> Dict[str, Any]:
    """RAG 运行状态（供前端状态面板；不加载 embedding 模型）。"""
    cfg = load_rag_config()
    embedder = get_embedder(cfg)
    store = get_store(cfg, dim=embedder.dimension)

    model_path = str(cfg.get("embed_model_path") or "")
    model_exists = bool(model_path) and os.path.isdir(model_path)
    available = store.is_available()

    hit = miss = 0
    try:
        from src.infrastructure.redis import operations as ops
        hit = ops.counter_get("rag:search:hit")
        miss = ops.counter_get("rag:search:miss")
    except Exception:  # noqa: BLE001
        pass
    total = hit + miss

    return {
        "enabled": is_rag_enabled(),
        "agents": list(rag_agents()),
        "ingest_on_complete": cfg.get("ingest_on_complete", True),
        "top_k": cfg.get("top_k", 5),
        "embedding": {
            "provider": cfg.get("embed_provider", "local"),
            "model": os.path.basename(model_path.rstrip("/\\")) if model_path else "",
            "model_path": model_path,
            "model_exists": model_exists,
            "dimension": embedder.dimension,
            "loaded": embedder.status().startswith(("local:", "ollama:")),
            "status": embedder.status(),
        },
        "store": {
            "uri": cfg.get("milvus_uri", ""),
            "collection": cfg.get("collection", ""),
            "available": available,
            "chunks": store.count() if available else 0,
            "sessions": store.session_count() if available else 0,
        },
        "cache": {
            "enabled": bool(cfg.get("cache_enabled", True)),
            "ttl": cfg.get("cache_ttl", 600),
            "hit": hit,
            "miss": miss,
            "hit_rate": round(hit / total, 3) if total else None,
        },
    }


_default_service: Optional[RagService] = None


def get_rag_service() -> RagService:
    global _default_service
    if _default_service is None:
        _default_service = RagService()
    return _default_service
