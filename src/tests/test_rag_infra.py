# -*- coding: utf-8 -*-
"""R1 测试: RAG 基础设施（分块 / ticker 提取 / Milvus 存取 / 检索格式化）。

- 分块与 ticker: 纯单元，无外部依赖
- Milvus 链路: 使用 FakeEmbedder（8 维）+ 唯一测试集合；Milvus 不可用则 SKIP
- 真实 bge-m3: 仅在 RAG_TEST_REAL_EMBED=1 时运行（加载约 14s）
"""
import os
import sys
import uuid

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)
os.chdir(PROJECT_ROOT)

from dotenv import load_dotenv
load_dotenv()


def _sample_session(session_id="sess_test_1", ticker_text="600519.SH"):
    return {
        "session_id": session_id,
        "created_at": "2026-10-19T11:00:00",
        "status": "completed",
        "user_query": "分析贵州茅台股票",
        "company_details": f"贵州茅台（{ticker_text}）是中国高端白酒龙头。",
        "agents": [
            {"agent_name": "company_overview_analyst", "status": "completed",
             "result": "=== company_overview_analyst 分析报告 ===\n贵州茅台，代码 600519.SH，主营白酒。\n\n"
                       "公司总部位于贵州仁怀，员工规模约三万人。\n=== 报告结束 ==="},
            {"agent_name": "market_analyst", "status": "completed",
             "result": "=== market_analyst 分析报告 ===\n" + ("技术面分析：" + "股价在均线附近震荡。" * 80) + "\n=== 报告结束 ==="},
            {"agent_name": "news_analyst", "status": "failed",
             "result": "失败结果不应入库"},
        ],
    }


def test_extract_ticker():
    from src.infrastructure.rag.chunker import extract_ticker
    cases = [
        ({"company_details": "贵州茅台 600519.SH", "agents": []}, "600519"),
        ({"user_query": "分析腾讯 00700.HK", "agents": []}, "00700"),
        ({"user_query": "分析苹果", "company_details": "股票代码：AAPL", "agents": []}, "AAPL"),
        ({"user_query": "茅台（600519）怎么样", "agents": []}, "600519"),
        ({"user_query": "分析一下这家公司", "agents": []}, None),
        # MCP 参数（最可信）：正文只有公司名也能拿到代码
        ({"user_query": "分析一下茅台", "agents": [],
          "mcp_calls": [{"tool_args": {"params": {"stockCode": "600519"}}}]}, "600519"),
        # 裸代码兜底：同代码多次出现才采用
        ({"user_query": "分析贵州茅台股票",
          "agents": [{"agent_name": "market_analyst", "result": "600519 走势 " * 6}]}, "600519"),
        # 产业链多个代码各出现一次 → 不猜测
        ({"user_query": "分析华为的股票",
          "agents": [{"agent_name": "market_analyst",
                      "result": "关注 688515 与 688234 两只产业链标的"}]}, None),
    ]
    for session, expected in cases:
        got = extract_ticker(session)
        assert got == expected, f"{session} → 期望 {expected}, 实际 {got}"
    print("EXTRACT_TICKER_OK")


def test_split_text():
    from src.infrastructure.rag.chunker import split_text
    text = "\n\n".join(f"第{i}段。" + "内容" * 80 for i in range(5))
    chunks = split_text(text, chunk_size=300, overlap=50)
    assert len(chunks) > 1
    assert all(len(c) <= 320 for c in chunks), [len(c) for c in chunks]
    # 超长单段滑窗
    long_chunks = split_text("长" * 1000, chunk_size=300, overlap=50)
    assert len(long_chunks) >= 4
    assert split_text("", 300, 50) == []
    print(f"SPLIT_TEXT_OK (chunks={len(chunks)})")


def test_chunk_session():
    from src.infrastructure.rag.chunker import chunk_session
    chunks = chunk_session(_sample_session(), chunk_size=300, overlap=50)
    assert chunks, "应产出块"
    assert all({"id", "text", "session_id", "ticker", "agent_name",
                "report_date", "chunk_index"} <= set(c) for c in chunks)
    assert all(c["ticker"] == "600519" for c in chunks)
    assert all(c["report_date"] == "2026-10-19" for c in chunks)
    assert not any("news_analyst" in c["agent_name"] for c in chunks), "失败智能体不应入库"
    assert not any("=== 报告结束 ===" in c["text"] for c in chunks), "头尾标记应清理"
    ids = [c["id"] for c in chunks]
    assert len(ids) == len(set(ids)), "块 ID 应唯一"
    print(f"CHUNK_SESSION_OK ({len(chunks)} chunks)")


def test_chunk_ids_unique_for_repeated_agents():
    """同一角色多次运行时块 ID 不能相互覆盖。"""
    from src.infrastructure.rag.chunker import chunk_session
    session = {
        "session_id": "dup1", "created_at": "2026-10-19T10:00:00",
        "user_query": "分析 600519.SH",
        "agents": [
            {"agent_name": "bull_researcher", "status": "completed", "result": "看涨观点。" * 60},
            {"agent_name": "bull_researcher", "status": "completed", "result": "第二次看涨。" * 60},
        ],
    }
    chunks = chunk_session(session, 300, 50)
    ids = [c["id"] for c in chunks]
    assert len(ids) == len(set(ids)), "重复角色的块 ID 冲突"
    assert any("#2" in i for i in ids), ids
    print(f"CHUNK_DUP_AGENT_OK ({len(chunks)} chunks, unique ids)")


def test_milvus_roundtrip():
    from src.infrastructure.rag.milvus_store import MilvusStore
    from src.infrastructure.rag.embedder import FakeEmbedder
    from src.infrastructure.rag.chunker import chunk_session

    collection = f"tradingagents_test_{uuid.uuid4().hex[:8]}"
    emb = FakeEmbedder(dim=8)
    store = MilvusStore(dim=8, collection=collection)
    try:
        if not store.is_available():
            print("SKIP_MILVUS (Milvus 不可达)")
            return
        assert store.ensure_collection()

        chunks = chunk_session(_sample_session(), chunk_size=300, overlap=50)
        vecs = emb.encode([c["text"] for c in chunks])
        for c, v in zip(chunks, vecs):
            c["vector"] = v
        written = store.upsert_chunks(chunks)
        assert written == len(chunks), f"写入 {written}/{len(chunks)}"

        # 用同一文本检索（FakeEmbedder 确定性 → 应命中自身）
        hits = store.search(emb.encode([chunks[0]["text"]])[0], top_k=3)
        assert hits, "应检索到结果"
        assert hits[0]["score"] > 0.99

        # ticker 过滤
        filtered = store.search(emb.encode(["任意查询"])[0], ticker="600519", top_k=3)
        assert filtered and all(h["ticker"] == "600519" for h in filtered)

        # 幂等删除
        assert store.delete_session("sess_test_1")
        assert store.count() == 0
        print(f"MILVUS_ROUNDTRIP_OK ({len(chunks)} chunks)")
    finally:
        store.drop()
        store.close()


def test_retriever_format_with_fakes():
    from src.infrastructure.rag.retriever import Retriever
    from src.infrastructure.rag.embedder import FakeEmbedder
    from src.infrastructure.rag.milvus_store import MilvusStore
    from src.infrastructure.rag.chunker import chunk_session
    import uuid as _uuid

    collection = f"tradingagents_test_{_uuid.uuid4().hex[:8]}"
    emb = FakeEmbedder(dim=8)
    store = MilvusStore(dim=8, collection=collection)
    try:
        if not store.is_available():
            print("SKIP_RETRIEVER (Milvus 不可达)")
            return
        store.ensure_collection()
        chunks = chunk_session(_sample_session(), chunk_size=300, overlap=50)
        for c, v in zip(chunks, emb.encode([c["text"] for c in chunks])):
            c["vector"] = v
        store.upsert_chunks(chunks)

        r = Retriever(embedder=emb, store=store, config={
            "top_k": 3, "embed_provider": "local", "embed_model_path": "",
            "embed_dim": 8, "fallback_ollama_model": "", "fallback_ollama_dim": 8,
            "ollama_url": "", "collection": collection, "cache_enabled": False,
        })
        text = r.search_text(chunks[0]["text"][:60], ticker="600519")
        assert "历史分析资料" in text or "相似度" in text or "未找到" in text
        assert "行情工具" in text, "应包含'非实时数据'提示"
        print("RETRIEVER_FORMAT_OK")
    finally:
        store.drop()
        store.close()


def test_search_cache():
    """检索结果缓存: 同 query/ticker（归一化后）/top_k 命中，不重复编码。"""
    from src.infrastructure.rag.retriever import Retriever
    from src.infrastructure.rag.embedder import FakeEmbedder

    class CountingEmbedder(FakeEmbedder):
        def __init__(self):
            super().__init__(8)
            self.calls = 0

        def encode(self, texts):
            self.calls += 1
            return super().encode(texts)

    class FakeStore:
        def __init__(self):
            self.calls = 0

        def is_available(self):
            return True

        def search(self, vector, ticker=None, top_k=5):
            self.calls += 1
            return [{"text": "命中", "score": 0.9, "ticker": ticker or "",
                     "agent_name": "market_analyst", "report_date": "2026-10-20",
                     "session_id": "s1"}]

    class FakeCache:
        def __init__(self):
            self.data = {}
            self.sets = 0

        def get(self, key):
            return self.data.get(key)

        def set(self, key, hits):
            self.sets += 1
            self.data[key] = hits

    emb, store, cache = CountingEmbedder(), FakeStore(), FakeCache()
    r = Retriever(embedder=emb, store=store, cache=cache,
                  config={"top_k": 5, "collection": "c"})
    a = r.search("茅台", ticker="600519.SH")
    b = r.search("茅台", ticker="600519")          # 归一化后同一缓存键
    assert a == b
    assert emb.calls == 1 and store.calls == 1, (emb.calls, store.calls)
    assert cache.sets == 1

    r.search("茅台", ticker="600519", top_k=3)      # 不同 top_k → 未命中
    assert store.calls == 2
    assert cache.sets == 2

    # 空结果不缓存（避免 Milvus 故障时污染缓存）
    store.search = lambda *a, **k: []
    r.search("空查询")
    assert cache.sets == 2
    print("SEARCH_CACHE_OK")


def test_rag_switch():
    from src.infrastructure.config.env_config import (
        is_rag_enabled, rag_agents, is_agent_rag_enabled, DEFAULT_RAG_AGENTS)
    os.environ.pop("RAG_ENABLED", None)
    assert is_rag_enabled() is False, "默认应关闭"
    os.environ["RAG_ENABLED"] = "true"
    os.environ.pop("RAG_AGENTS", None)
    assert rag_agents() == DEFAULT_RAG_AGENTS
    assert len(DEFAULT_RAG_AGENTS) == 7
    assert is_agent_rag_enabled("market_analyst") is True
    assert is_agent_rag_enabled("bull_researcher") is False, "研究员不开放"
    os.environ["RAG_AGENTS"] = "market_analyst"
    assert is_agent_rag_enabled("news_analyst") is False
    os.environ.pop("RAG_ENABLED")
    os.environ.pop("RAG_AGENTS")
    print("RAG_SWITCH_OK")


def test_real_embedder_optional():
    if os.getenv("RAG_TEST_REAL_EMBED") != "1":
        print("SKIP_REAL_EMBED (设置 RAG_TEST_REAL_EMBED=1 运行)")
        return
    from src.infrastructure.rag.embedder import Embedder
    emb = Embedder()
    assert emb.is_ready(), emb.status()
    vecs = emb.encode(["贵州茅台的毛利率和现金流表现如何", "新能源汽车电池产业链"])
    assert len(vecs) == 2 and len(vecs[0]) == emb.dimension
    import numpy as np
    a, b = np.array(vecs)
    assert (a @ a) > 0.99, "应已归一化"
    print(f"REAL_EMBED_OK ({emb.status()})")


if __name__ == "__main__":
    test_extract_ticker()
    test_split_text()
    test_chunk_session()
    test_chunk_ids_unique_for_repeated_agents()
    test_milvus_roundtrip()
    test_retriever_format_with_fakes()
    test_search_cache()
    test_rag_switch()
    test_real_embedder_optional()
    print("ALL_RAG_INFRA_TESTS_PASSED")
