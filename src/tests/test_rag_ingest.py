# -*- coding: utf-8 -*-
"""R2 测试: 摄取链路（RagService + 幂等 + 批量 + 失败隔离）。

使用 FakeEmbedder（8 维）+ 唯一 Milvus 集合，不加载 bge-m3、不依赖 MySQL。
Milvus 不可用时相关用例 SKIP。
"""
import os
import sys
import uuid
from types import SimpleNamespace

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)
os.chdir(PROJECT_ROOT)

from dotenv import load_dotenv
load_dotenv()


def _session(session_id: str, ticker: str = "600519.SH") -> dict:
    return {
        "session_id": session_id,
        "created_at": "2026-10-19T11:00:00",
        "status": "completed",
        "user_query": f"分析公司 {ticker}",
        "company_details": f"公司代码 {ticker}",
        "agents": [
            {"agent_name": "company_overview_analyst", "status": "completed",
             "result": "公司概述：这是一家高端白酒企业。" * 20},
            {"agent_name": "market_analyst", "status": "completed",
             "result": "市场分析：股价处于震荡区间。" * 40},
            {"agent_name": "news_analyst", "status": "failed", "result": "失败"},
        ],
    }


class FakeSessionProvider:
    """模拟 SessionQueryService：list_sessions/load_session。"""

    def __init__(self, sessions, broken_ids=()):
        self._sessions = sessions
        self._broken = set(broken_ids)

    def list_sessions(self):
        return [SimpleNamespace(session_id=s["session_id"], path=f"fake://{s['session_id']}")
                for s in self._sessions]

    def load_session(self, path):
        sid = path.split("fake://")[-1]
        if sid in self._broken:
            raise RuntimeError("模拟加载失败")
        for s in self._sessions:
            if s["session_id"] == sid:
                return s
        return None


def _make_service(collection: str):
    from src.application.rag_service import RagService
    from src.infrastructure.rag.embedder import FakeEmbedder
    from src.infrastructure.rag.milvus_store import MilvusStore
    emb = FakeEmbedder(dim=8)
    store = MilvusStore(dim=8, collection=collection)
    cfg = {
        "top_k": 3, "chunk_size": 300, "chunk_overlap": 50,
        "embed_provider": "local", "embed_model_path": "", "embed_dim": 8,
        "fallback_ollama_model": "", "fallback_ollama_dim": 8,
        "ollama_url": "", "collection": collection,
    }
    return RagService(embedder=emb, store=store, config=cfg), store


def test_ingest_single_and_idempotent():
    collection = f"tradingagents_test_{uuid.uuid4().hex[:8]}"
    service, store = _make_service(collection)
    try:
        if not store.is_available():
            print("SKIP_INGEST_SINGLE (Milvus 不可达)")
            return
        n1 = service.ingest_session(_session("s1"))
        assert n1 > 0, "应写入块"
        assert store.count() == n1

        # 幂等: 重复摄取块数不翻倍
        n2 = service.ingest_session(_session("s1"))
        assert n2 == n1
        assert store.count() == n1, f"幂等失败: {store.count()} vs {n1}"
        print(f"INGEST_SINGLE_OK ({n1} chunks, idempotent)")
    finally:
        store.drop()
        store.close()


def test_ingest_all_and_stats():
    collection = f"tradingagents_test_{uuid.uuid4().hex[:8]}"
    service, store = _make_service(collection)
    sessions = [_session("a1", "600519.SH"), _session("a2", "000001.SZ")]
    service._session_provider = lambda: FakeSessionProvider(sessions)
    try:
        if not store.is_available():
            print("SKIP_INGEST_ALL (Milvus 不可达)")
            return
        stats = service.ingest_all()
        assert stats["total"] == 2 and stats["ok"] == 2, stats
        assert stats["chunks"] > 0
        total = store.count()
        assert total == stats["chunks"]

        # 再跑一遍: 块数不变（幂等批量）
        stats2 = service.ingest_all()
        assert store.count() == total, "批量重跑不应翻倍"
        assert stats2["ok"] == 2
        print(f"INGEST_ALL_OK ({total} chunks, rerun stable)")
    finally:
        store.drop()
        store.close()


def test_ingest_by_id_loader():
    """查询服务提供 load_session_by_id 时优先走该入口（R2 兜底）。"""
    collection = f"tradingagents_test_{uuid.uuid4().hex[:8]}"
    service, store = _make_service(collection)
    session = _session("lid1")
    service._session_provider = lambda: SimpleNamespace(
        load_session_by_id=lambda sid: session if sid == "lid1" else None)
    try:
        if not store.is_available():
            print("SKIP_INGEST_BY_ID (Milvus 不可达)")
            return
        assert service.ingest_session_by_id("lid1") > 0
        assert service.ingest_session_by_id("nope") == 0
        print("INGEST_BY_ID_OK")
    finally:
        store.drop()
        store.close()


def test_repair_ticker():
    """存量块 ticker 为空时，修复只更新元数据（复用向量，不重新编码）。"""
    collection = f"tradingagents_test_{uuid.uuid4().hex[:8]}"
    service, store = _make_service(collection)
    session = _session("r1")
    session["agents"] = [{"agent_name": "market_analyst", "status": "completed",
                          "result": "600519 走势分析。" * 20}]
    try:
        if not store.is_available():
            print("SKIP_REPAIR_TICKER (Milvus 不可达)")
            return
        from src.infrastructure.rag.chunker import chunk_session
        chunks = chunk_session(session, chunk_size=300, overlap=50)
        vecs = service._embedder.encode([c["text"] for c in chunks])
        for c, v in zip(chunks, vecs):
            c["vector"] = v
            c["ticker"] = ""        # 模拟旧规则未识别出 ticker
        assert store.upsert_chunks(chunks) == len(chunks)

        service._session_provider = lambda: FakeSessionProvider([session])
        stats = service.repair_tickers()
        assert stats["sessions"] == 1 and stats["updated"] == len(chunks), stats
        rows = store.query_by_session("r1")
        assert rows and all(r["ticker"] == "600519" for r in rows), [r["ticker"] for r in rows]

        # 幂等: 再修一次不再更新
        stats2 = service.repair_tickers()
        assert stats2["updated"] == 0, stats2
        print(f"REPAIR_TICKER_OK ({len(chunks)} chunks fixed, idempotent)")
    finally:
        store.drop()
        store.close()


def test_failure_isolation():
    collection = f"tradingagents_test_{uuid.uuid4().hex[:8]}"
    service, store = _make_service(collection)
    sessions = [_session("ok1"), _session("bad1")]
    service._session_provider = lambda: FakeSessionProvider(sessions, broken_ids={"bad1"})
    try:
        if not store.is_available():
            print("SKIP_FAILURE (Milvus 不可达)")
            return
        stats = service.ingest_all()
        assert stats["ok"] == 1 and stats["skipped"] == 1, stats
        # 空会话不抛异常
        assert service.ingest_session({}) == 0
        print("FAILURE_ISOLATION_OK")
    finally:
        store.drop()
        store.close()


def test_ingest_switch():
    from src.application.rag_service import should_ingest_on_complete
    os.environ["RAG_ENABLED"] = "false"
    os.environ["RAG_INGEST_ON_COMPLETE"] = "true"
    assert should_ingest_on_complete() is False
    os.environ["RAG_ENABLED"] = "true"
    assert should_ingest_on_complete() is True
    os.environ["RAG_INGEST_ON_COMPLETE"] = "false"
    assert should_ingest_on_complete() is False
    os.environ.pop("RAG_ENABLED")
    os.environ.pop("RAG_INGEST_ON_COMPLETE")
    print("INGEST_SWITCH_OK")


if __name__ == "__main__":
    test_ingest_single_and_idempotent()
    test_ingest_all_and_stats()
    test_ingest_by_id_loader()
    test_repair_ticker()
    test_failure_isolation()
    test_ingest_switch()
    print("ALL_RAG_INGEST_TESTS_PASSED")
