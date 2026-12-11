"""LangGraph 图状态定义。

对应原项目: src/agent_states.py 的 AgentState（langgraph MessagesState 子类）。
字段一一对应。注意: MessagesState 是 TypedDict 语义，实例即纯 dict——
本模块同样以 dict 为运行时形态（与原行为一致，见 tests/test_stage4a_domain.py）。
"""

from typing import Annotated, Dict, Any, List
from typing_extensions import TypedDict
from langgraph.graph import add_messages


class DddAgentState(TypedDict):
    """智能体间传递的核心状态（与原 AgentState 字段一一对应）。"""

    messages: Annotated[list, add_messages]

    # 基础信息
    user_query: str
    company_details: str

    # 分析师报告
    company_overview_report: str
    market_report: str
    sentiment_report: str
    news_report: str
    fundamentals_report: str
    shareholder_report: str
    product_report: str

    # 投资辩论与管理层
    investment_debate_state: Dict[str, Any]
    investment_plan: str
    trader_investment_plan: str

    # 风险辩论与决策
    risk_debate_state: Dict[str, Any]
    final_trade_decision: str

    # 记录性数据
    mcp_tool_calls: List[Dict[str, Any]]
    agent_execution_history: List[Dict[str, Any]]
    errors: List[str]
    warnings: List[str]
