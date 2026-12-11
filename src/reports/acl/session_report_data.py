"""防腐层: 分析会话记录 → 报告上下文自有模型。

分析上下文的会话 JSON（data/dump/session_*.json）属于分析上下文的内部
形态；报告上下文只通过本模块的 ReportData 消费它，隔离结构变化。

当前状态: json_to_markdown/md2pdf/md2docx 三个转换器仍直接读会话文件
（逐字迁移保证行为零漂移，渲染重构记入 BACKLOG）。本模块先行定义
报告侧模型与提取规则，供渲染重构迁移时使用，并作为会话结构的"知情权"归属。
"""

from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

# 关键智能体（"关键分析"导出口径，与原转换器一致）
KEY_AGENT_NAMES = {"research_manager", "trader", "risk_manager"}

# 智能体名 → 报告章节标题（与原转换器 title_mapping 一致）
SECTION_TITLES = {
    "company_overview_analyst": "公司概述分析",
    "market_analyst": "市场技术分析",
    "sentiment_analyst": "市场情绪分析",
    "news_analyst": "新闻信息分析",
    "fundamentals_analyst": "基本面分析",
    "shareholder_analyst": "股东结构分析",
    "bull_researcher": "看涨观点",
    "bear_researcher": "看跌观点",
    "product_analyst": "产品分析",
    "research_manager": "研究经理",
    "trader": "交易执行",
    "aggressive_risk_analyst": "进取型风险分析",
    "safe_risk_analyst": "稳健型风险分析",
    "risk_manager": "风险管理",
}


@dataclass(frozen=True)
class AgentSection:
    """报告中的一个智能体章节。"""

    agent_name: str
    title: str          # 章节标题（未清洗，清洗属渲染职责）
    content: str        # 分析结果全文
    mcp_calls: List[Dict[str, Any]] = field(default_factory=list)


@dataclass(frozen=True)
class ReportData:
    """报告数据模型（报告上下文的输入契约）。"""

    session_id: str
    query: str
    sections: List[AgentSection]
    stages: List[Any]
    errors: List[str]
    warnings: List[str]
    mcp_calls: List[Dict[str, Any]]

    @classmethod
    def from_session(cls, data: Dict[str, Any], key_agents_only: bool = False,
                     include_mcp_calls: bool = False) -> "ReportData":
        """从会话记录提取报告模型。

        提取规则与原 JSONToMarkdownConverter._generate_markdown 的
        过滤口径逐字一致: 只取 status=completed 的智能体；
        key_agents_only 进一步限定研究经理/交易员/风险经理。
        """
        sections: List[AgentSection] = []
        mcp_calls_all = data.get("mcp_calls", []) if include_mcp_calls else []
        for agent in data.get("agents", []):
            if agent.get("status") != "completed":
                continue
            name = agent.get("agent_name", "Unknown Agent")
            if key_agents_only and name not in KEY_AGENT_NAMES:
                continue
            sections.append(AgentSection(
                agent_name=name,
                title=SECTION_TITLES.get(name, name),
                content=agent.get("result") or "",
                mcp_calls=[c for c in mcp_calls_all if c.get("agent_name") == name],
            ))
        return cls(
            session_id=data.get("session_id", "Unknown"),
            query=data.get("user_query", ""),
            sections=sections,
            stages=data.get("stages", []),
            errors=data.get("errors", []),
            warnings=data.get("warnings", []),
            mcp_calls=mcp_calls_all,
        )

    @property
    def cover_title(self) -> str:
        """封面标题（与原转换器一致: 优先用户查询）。"""
        return self.query if self.query else f"交易分析报告 - {self.session_id}"
