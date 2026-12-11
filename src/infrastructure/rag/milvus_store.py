# -*- coding: utf-8 -*-
"""Milvus 向量库封装（历史分析检索）。

集合: 默认 `tradingagents_history`（与同机其他项目集合隔离）。
字段: id(PK) / vector / text / session_id / ticker / agent_name / report_date / chunk_index

降级: Milvus 不可达时所有方法返回空/False，不抛异常（RAG 未就绪）。
"""

import time
from typing import Any, Dict, List, Optional

from src.infrastructure.config.env_config import load_rag_config


class MilvusStore:
    """历史分析向量存储。"""

    def __init__(self, config: Optional[dict] = None, dim: Optional[int] = None,
                 collection: Optional[str] = None):
        self._cfg = config or load_rag_config()
        self._dim = dim or self._cfg["embed_dim"]
        self._collection = collection or self._cfg["collection"]
        self._client = None
        self._error: Optional[str] = None

    # ----- 连接与建表 -----

    def is_available(self) -> bool:
        if self._client is not None:
            return True
        try:
            from pymilvus import MilvusClient
            self._client = MilvusClient(uri=self._cfg["milvus_uri"])
            self._client.list_collections()   # 连通性探测
            return True
        except Exception as e:  # noqa: BLE001
            self._error = str(e)
            self._client = None
            return False

    def status(self) -> str:
        if self.is_available():
            return f"milvus:{self._cfg['milvus_uri']}/{self._collection} ({self._dim}d)"
        return f"未就绪（{self._error or 'Milvus 不可达'}）"

    def ensure_collection(self) -> bool:
        """集合不存在则创建（含 FLAT/COSINE 索引）；维度不匹配时报错提示重建。"""
        if not self.is_available():
            return False
        try:
            from pymilvus import DataType
            if self._client.has_collection(self._collection):
                desc = self._client.describe_collection(self._collection)
                for f in desc.get("fields", []):
                    if f.get("name") == "vector":
                        existing_dim = f.get("params", {}).get("dim")
                        if existing_dim and int(existing_dim) != int(self._dim):
                            raise RuntimeError(
                                f"集合 {self._collection} 维度 {existing_dim} 与当前 embedding "
                                f"维度 {self._dim} 不一致，请删除集合并重建（或设置新的 RAG_COLLECTION）")
                return True

            schema = self._client.create_schema(auto_id=False, enable_dynamic_field=False)
            schema.add_field("id", DataType.VARCHAR, is_primary=True, max_length=256)
            schema.add_field("vector", DataType.FLOAT_VECTOR, dim=self._dim)
            schema.add_field("text", DataType.VARCHAR, max_length=8192)
            schema.add_field("session_id", DataType.VARCHAR, max_length=128)
            schema.add_field("ticker", DataType.VARCHAR, max_length=32)
            schema.add_field("agent_name", DataType.VARCHAR, max_length=64)
            schema.add_field("report_date", DataType.VARCHAR, max_length=32)
            schema.add_field("chunk_index", DataType.INT64)

            index_params = self._client.prepare_index_params()
            index_params.add_index(field_name="vector", index_type="FLAT",
                                   metric_type="COSINE")
            self._client.create_collection(self._collection, schema=schema,
                                           index_params=index_params)
            print(f"[rag] Milvus 集合已创建: {self._collection} ({self._dim}d)")
            return True
        except Exception as e:  # noqa: BLE001
            self._error = str(e)
            print(f"[rag] ⚠️ 集合准备失败: {e}")
            return False

    # ----- 写 -----

    def upsert_chunks(self, chunks: List[Dict[str, Any]]) -> int:
        """写入/更新块。chunk 需含 id/text/vector + metadata 字段。返回成功条数。"""
        if not chunks or not self.ensure_collection():
            return 0
        try:
            self._client.upsert(collection_name=self._collection, data=chunks)
            # 写入后 flush，保证随后检索立即可见（摄取为批量操作，开销可接受）
            self._client.flush(self._collection)
            return len(chunks)
        except Exception as e:  # noqa: BLE001
            self._error = str(e)
            print(f"[rag] ⚠️ 写入失败: {e}")
            return 0

    def delete_session(self, session_id: str) -> bool:
        """删除某会话的全部块（重摄取幂等）。"""
        if not self.ensure_collection():
            return False
        try:
            self._client.delete(
                collection_name=self._collection,
                filter=f'session_id == "{_escape(session_id)}"',
            )
            self._client.flush(self._collection)
            return True
        except Exception as e:  # noqa: BLE001
            print(f"[rag] ⚠️ 删除失败: {e}")
            return False

    # ----- 读 -----

    def search(self, vector: List[float], ticker: Optional[str] = None,
               top_k: int = 5) -> List[Dict[str, Any]]:
        """向量检索；ticker 非空时按元数据过滤。"""
        if not vector or not self.ensure_collection():
            return []
        expr = f'ticker == "{_escape(ticker)}"' if ticker else None
        try:
            res = self._client.search(
                collection_name=self._collection,
                data=[vector],
                limit=top_k,
                filter=expr,
                output_fields=["text", "session_id", "ticker", "agent_name",
                               "report_date", "chunk_index"],
                search_params={"metric_type": "COSINE"},
            )
            hits = []
            for hit in (res[0] if res else []):
                entity = hit.get("entity", hit)
                hits.append({
                    "id": hit.get("id"),
                    "score": float(hit.get("distance", 0.0)),
                    "text": entity.get("text", ""),
                    "session_id": entity.get("session_id", ""),
                    "ticker": entity.get("ticker", ""),
                    "agent_name": entity.get("agent_name", ""),
                    "report_date": entity.get("report_date", ""),
                })
            return hits
        except Exception as e:  # noqa: BLE001
            print(f"[rag] ⚠️ 检索失败: {e}")
            return []

    def query_by_session(self, session_id: str) -> List[Dict[str, Any]]:
        """取某会话全部块（含向量，用于元数据修复时免重新编码）。"""
        if not self.ensure_collection():
            return []
        try:
            return self._client.query(
                collection_name=self._collection,
                filter=f'session_id == "{_escape(session_id)}"',
                output_fields=["id", "vector", "text", "session_id", "ticker",
                               "agent_name", "report_date", "chunk_index"],
                limit=16384,
            )
        except Exception as e:  # noqa: BLE001
            print(f"[rag] ⚠️ 查询会话失败 {session_id}: {e}")
            return []

    def session_count(self) -> int:
        """已入库的不同会话数（查询上限 16384 块，超出时按 16384 计）。"""
        if not self.ensure_collection():
            return 0
        try:
            rows = self._client.query(
                collection_name=self._collection, filter="",
                output_fields=["session_id"], limit=16384,
                consistency_level="Strong",
            )
            return len({r.get("session_id") for r in rows})
        except Exception:
            return 0

    def count(self) -> int:
        if not self.ensure_collection():
            return 0
        try:
            rows = self._client.query(collection_name=self._collection,
                                      output_fields=["count(*)"])
            return int(rows[0]["count(*)"]) if rows else 0
        except Exception:
            return 0

    def drop(self) -> bool:
        """删除整个集合（测试/重建用）。"""
        if not self.is_available():
            return False
        try:
            if self._client.has_collection(self._collection):
                self._client.drop_collection(self._collection)
            return True
        except Exception:
            return False

    def close(self):
        if self._client is not None:
            try:
                self._client.close()
            except Exception:
                pass
            self._client = None


def _escape(value: str) -> str:
    return str(value).replace("\\", "\\\\").replace('"', '\\"')


_default_store: Optional[MilvusStore] = None


def get_store(config: Optional[dict] = None, dim: Optional[int] = None) -> MilvusStore:
    global _default_store
    if _default_store is None:
        _default_store = MilvusStore(config, dim=dim)
    return _default_store
