# -*- coding: utf-8 -*-
"""历史分析检索工具（RAG）——以本地 LangChain 工具形式供分析师调用。

设计:
- 本地工具（非 MCP server），不产生任何 API 费用；RAG_ENABLED 独立开关
- 仅注册给 RAG_AGENTS 名单内的智能体（默认 7 个分析师）
- 未就绪/检索失败时返回可读提示文本，绝不抛异常打断分析
"""

from typing import List, Optional

from langchain_core.tools import tool

from src.infrastructure.config.env_config import (
    is_agent_rag_enabled,
    load_rag_config,
)
from src.infrastructure.rag.chunker import normalize_ticker
from src.infrastructure.rag.retriever import get_retriever

TOOL_NAME = "search_historical_analyses"

# 可替换的检索器工厂（测试注入假实现）
_retriever_factory = get_retriever


@tool
def search_historical_analyses(query: str, ticker: str = "", top_k: int = 5) -> str:
    """检索本地历史分析报告（过往会话中分析师的结论与论据）。

    适用场景: 需要参考过去对同一家公司/同一主题做过的分析、结论或风险提示时。
    注意事项:
    - 资料是历史快照，不是实时行情；实时价格、最新新闻、财务数据仍须用行情工具获取。
    - query 要具体（公司名 + 主题），例如 "贵州茅台 基本面 上一次分析结论"。
    - ticker 可选，A 股如 600519（也接受 600519.SH），港股 00700，美股 AAPL。
    - top_k 为返回条数，默认 5，范围 1~10。
    """
    cfg = load_rag_config()
    try:
        k = int(top_k or cfg["top_k"])
    except (TypeError, ValueError):
        k = cfg["top_k"]
    k = max(1, min(k, 10))

    try:
        retriever = _retriever_factory()
        hits = retriever.search(query, ticker=normalize_ticker(ticker) or "", top_k=k)
        if not hits:
            return "未找到相关历史分析资料。"
        return retriever.format_results(hits)
    except Exception as e:  # noqa: BLE001
        return f"历史分析检索暂不可用：{e}"


def get_rag_tools(agent_name: str) -> List:
    """返回该智能体可用的 RAG 工具（不在名单内返回空列表）。"""
    if not is_agent_rag_enabled(agent_name):
        return []
    print(f"智能体 {agent_name} 可使用历史分析检索工具（RAG）")
    return [search_historical_analyses]


def set_retriever_factory(factory) -> None:
    """测试用: 注入检索器工厂。"""
    global _retriever_factory
    _retriever_factory = factory
