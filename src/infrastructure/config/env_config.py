"""配置读取: .env 环境变量（LLM 配置、智能体 MCP 权限）。

对应原项目: src/mcp_manager.py 的 _init_llm / _load_agent_permissions 中
散落的 os.getenv 调用，收敛到此处。
本模块只负责读取与默认值，不做打印（打印顺序由调用方保持与原项目一致）。
"""

import os

# 智能体名 → MCP 权限环境变量（与原 mcp_manager 逐字一致）
AGENT_MCP_ENV_MAPPING = {
    "company_overview_analyst": "COMPANY_OVERVIEW_ANALYST_MCP_ENABLED",
    "market_analyst": "MARKET_ANALYST_MCP_ENABLED",
    "sentiment_analyst": "SENTIMENT_ANALYST_MCP_ENABLED",
    "news_analyst": "NEWS_ANALYST_MCP_ENABLED",
    "fundamentals_analyst": "FUNDAMENTALS_ANALYST_MCP_ENABLED",
    "shareholder_analyst": "SHAREHOLDER_ANALYST_MCP_ENABLED",
    "product_analyst": "PRODUCT_ANALYST_MCP_ENABLED",
    "bull_researcher": "BULL_RESEARCHER_MCP_ENABLED",
    "bear_researcher": "BEAR_RESEARCHER_MCP_ENABLED",
    "research_manager": "RESEARCH_MANAGER_MCP_ENABLED",
    "trader": "TRADER_MCP_ENABLED",
    "aggressive_risk_analyst": "AGGRESSIVE_RISK_ANALYST_MCP_ENABLED",
    "safe_risk_analyst": "SAFE_RISK_ANALYST_MCP_ENABLED",
    "neutral_risk_analyst": "NEUTRAL_RISK_ANALYST_MCP_ENABLED",
    "risk_manager": "RISK_MANAGER_MCP_ENABLED",
}


def load_llm_config() -> dict:
    """读取 LLM 配置（与原 _init_llm 的取值语义一致）。"""
    return {
        "api_key": os.getenv("LLM_API_KEY"),
        "base_url": os.getenv("LLM_BASE_URL"),
        "model_name": os.getenv("LLM_MODEL"),
        "temperature": float(os.getenv("LLM_TEMPERATURE", "0.1")),
        "max_tokens": int(os.getenv("LLM_MAX_TOKENS", "4000")),
    }


def load_agent_permissions() -> dict:
    """读取智能体 MCP 权限（未设置的环境变量默认 False，与原实现一致）。"""
    permissions = {}
    for agent_name, env_var in AGENT_MCP_ENV_MAPPING.items():
        env_value = os.getenv(env_var)
        if env_value is not None:
            permissions[agent_name] = env_value.lower() == "true"
        else:
            permissions[agent_name] = False
    return permissions


def is_mcp_enabled() -> bool:
    """MCP 总开关（MCP_ENABLED 环境变量，默认开启）。

    false 时完全不连接 MCP 服务器——不产生任何真实数据调用花销，
    所有智能体降级为无工具模式（LLM 基于内部知识分析）。
    """
    return os.getenv("MCP_ENABLED", "true").lower() == "true"


def load_mysql_config() -> dict:
    """MySQL 连接配置（会话入库用，M3）。

    .env 示例:
        MYSQL_HOST=127.0.0.1
        MYSQL_PORT=3306
        MYSQL_USER=root
        MYSQL_PASSWORD=你的密码
        MYSQL_DATABASE=tradingagents
    """
    return {
        "host": os.getenv("MYSQL_HOST", "127.0.0.1"),
        "port": int(os.getenv("MYSQL_PORT", "3306")),
        "user": os.getenv("MYSQL_USER", "root"),
        "password": os.getenv("MYSQL_PASSWORD", ""),
        "database": os.getenv("MYSQL_DATABASE", "tradingagents"),
    }


def session_store() -> str:
    """会话查询后端: 'mysql' 或 'json'（SESSION_STORE 环境变量，默认 json）。

    mysql 模式下若连接失败会自动回退 json（见 query service 装配）。
    """
    return os.getenv("SESSION_STORE", "json").lower()


# ===== RAG（历史分析检索） =====

# 默认仅开放给分析师团队（7 个）
DEFAULT_RAG_AGENTS = (
    "company_overview_analyst", "market_analyst", "sentiment_analyst",
    "news_analyst", "fundamentals_analyst", "shareholder_analyst",
    "product_analyst",
)


def is_rag_enabled() -> bool:
    """RAG 总开关（RAG_ENABLED，默认关闭；独立于 MCP_ENABLED）。"""
    return os.getenv("RAG_ENABLED", "false").lower() == "true"


def rag_agents() -> tuple:
    """允许使用 RAG 工具的智能体名单（RAG_AGENTS，逗号分隔）。

    未配置时默认分析师团队；配置为空字符串时视为不开放。
    """
    raw = os.getenv("RAG_AGENTS")
    if raw is None:
        return DEFAULT_RAG_AGENTS
    return tuple(a.strip() for a in raw.split(",") if a.strip())


def is_agent_rag_enabled(agent_name: str) -> bool:
    return is_rag_enabled() and agent_name in rag_agents()


def load_rag_config() -> dict:
    """RAG 基础设施配置（embedding / Milvus / 检索参数）。"""
    return {
        "milvus_uri": os.getenv("RAG_MILVUS_URI", "http://127.0.0.1:19530"),
        "collection": os.getenv("RAG_COLLECTION", "tradingagents_history"),
        "top_k": int(os.getenv("RAG_TOP_K", "5")),
        "embed_provider": os.getenv("RAG_EMBED_PROVIDER", "local").lower(),
        "embed_model_path": os.getenv("RAG_EMBED_MODEL_PATH", "D:/models/bge-m3"),
        "embed_dim": int(os.getenv("RAG_EMBED_DIM", "1024")),
        "fallback_ollama_model": os.getenv("RAG_EMBED_FALLBACK_MODEL", "nomic-embed-text"),
        "fallback_ollama_dim": int(os.getenv("RAG_EMBED_FALLBACK_DIM", "768")),
        "ollama_url": os.getenv("RAG_OLLAMA_URL", "http://127.0.0.1:11434"),
        "ingest_on_complete": os.getenv("RAG_INGEST_ON_COMPLETE", "true").lower() == "true",
        "chunk_size": int(os.getenv("RAG_CHUNK_SIZE", "500")),
        "chunk_overlap": int(os.getenv("RAG_CHUNK_OVERLAP", "100")),
        # 检索结果缓存（Redis，不可用时自动跳过）
        "cache_enabled": os.getenv("RAG_CACHE_ENABLED", "true").lower() == "true",
        "cache_ttl": int(os.getenv("RAG_CACHE_TTL", "600")),
    }
