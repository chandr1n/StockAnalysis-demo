# -*- coding: utf-8 -*-
"""历史分析检索: 查询 → embedding → Milvus topK → 格式化文本。

降级语义:
- embedding/Milvus 未就绪 → 返回明确提示文本（不抛异常）
- ticker 过滤无结果 → 自动退化为纯语义检索一次（结果仍标注 ticker 未知）
"""

import hashlib
from typing import Any, Dict, List, Optional

from src.infrastructure.config.env_config import load_rag_config
from src.infrastructure.rag.chunker import AGENT_DISPLAY, normalize_ticker
from src.infrastructure.rag.embedder import Embedder, get_embedder
from src.infrastructure.rag.milvus_store import MilvusStore, get_store


class RedisSearchCache:
    """检索结果 Redis 缓存（不可用时自动跳过，不影响主流程）。"""

    def __init__(self, config: dict):
        self._enabled = bool(config.get("cache_enabled", True))
        self._ttl = int(config.get("cache_ttl", 600))

    def _ops(self):
        if not self._enabled:
            return None
        try:
            from src.infrastructure.redis import operations as ops
            from src.infrastructure.redis.connection import is_available
            return ops if is_available() else None
        except Exception:  # noqa: BLE001
            return None

    def get(self, key: str) -> Optional[List[Dict[str, Any]]]:
        ops = self._ops()
        if ops is None:
            return None
        try:
            value = ops.cache_get_json(f"rag:search:{key}")
            if value is None:
                ops.counter_incr("rag:search:miss")
            else:
                ops.counter_incr("rag:search:hit")
            return value
        except Exception:  # noqa: BLE001
            return None

    def set(self, key: str, hits: List[Dict[str, Any]]) -> None:
        ops = self._ops()
        if ops is None:
            return
        try:
            ops.cache_put_json(f"rag:search:{key}", hits, ttl=self._ttl)
        except Exception:  # noqa: BLE001
            pass


class Retriever:
    def __init__(self, embedder: Optional[Embedder] = None,
                 store: Optional[MilvusStore] = None,
                 config: Optional[dict] = None,
                 cache=None):
        self._cfg = config or load_rag_config()
        self._embedder = embedder or get_embedder(self._cfg)
        self._store = store or get_store(self._cfg, dim=self._embedder.dimension)
        self._cache = cache if cache is not None else RedisSearchCache(self._cfg)

    # ----- 能力 -----

    def is_ready(self) -> bool:
        return self._embedder.is_ready() and self._store.is_available()

    def status(self) -> str:
        return f"embedding={self._embedder.status()}; store={self._store.status()}; 块数={self._store.count()}"

    # ----- 检索 -----

    def _cache_key(self, query: str, ticker: str, k: int) -> str:
        raw = f"{self._cfg.get('collection', '')}|{ticker}|{k}|{query.strip()}"
        return hashlib.sha1(raw.encode("utf-8")).hexdigest()

    def search(self, query: str, ticker: str = "", top_k: Optional[int] = None) -> List[Dict[str, Any]]:
        if not query.strip():
            return []
        k = top_k or self._cfg["top_k"]
        ticker = normalize_ticker(ticker) or "" if ticker else ""

        cache_key = self._cache_key(query, ticker, k)
        cached = self._cache.get(cache_key)
        if cached is not None:
            return cached

        vec = self._embedder.encode([query])
        if not vec:
            return []
        hits = self._store.search(vec[0], ticker=ticker or None, top_k=k)
        if not hits and ticker:
            # ticker 过滤无命中 → 退化为纯语义检索
            hits = self._store.search(vec[0], ticker=None, top_k=k)
        if hits:
            self._cache.set(cache_key, hits)
        return hits

    def format_results(self, hits: List[Dict[str, Any]]) -> str:
        """转成适合注入 LLM 上下文的文本（带来源标注）。"""
        if not hits:
            return "未找到相关历史分析资料。"
        lines = []
        for i, h in enumerate(hits, 1):
            display = AGENT_DISPLAY.get(h.get("agent_name", ""), h.get("agent_name", ""))
            date = h.get("report_date") or "未知日期"
            score = h.get("score", 0.0)
            text = (h.get("text") or "").strip()
            lines.append(f"[{i}] {date} · {display} · 相似度 {score:.3f}\n{text}")
        lines.append(
            "（以上为历史分析资料，仅供观点参考；实时行情与最新数据请使用行情工具获取。）"
        )
        return "\n\n".join(lines)

    def search_text(self, query: str, ticker: str = "", top_k: Optional[int] = None) -> str:
        """便捷入口: 检索 + 格式化。未就绪时返回明确提示。"""
        if not self._embedder.is_ready():
            return f"RAG 未就绪：{self._embedder.status()}"
        if not self._store.is_available():
            return f"RAG 未就绪：{self._store.status()}"
        return self.format_results(self.search(query, ticker, top_k))


_default_retriever: Optional[Retriever] = None


def get_retriever() -> Retriever:
    global _default_retriever
    if _default_retriever is None:
        _default_retriever = Retriever()
    return _default_retriever
