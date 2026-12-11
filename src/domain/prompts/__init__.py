"""提示词模板: 按智能体角色组织，属于领域知识。

对应原项目: src/agents/*.py 中内嵌的各类 prompt 字符串。
全部逐字迁移（原则 P4），快照断言见 tests/test_stage3_prompts.py。

注册表: 智能体名 → 提示词模块（阶段 4 的领域智能体经此取提示词）。
"""

from . import (
    company_overview_analyst,
    market_analyst,
    sentiment_analyst,
    news_analyst,
    fundamentals_analyst,
    shareholder_analyst,
    product_analyst,
    bull_researcher,
    bear_researcher,
    research_manager,
    trader,
    aggressive_risk_analyst,
    safe_risk_analyst,
    neutral_risk_analyst,
    risk_manager,
)

# 智能体名 → 提示词模块
PROMPTS_BY_AGENT = {
    "company_overview_analyst": company_overview_analyst,
    "market_analyst": market_analyst,
    "sentiment_analyst": sentiment_analyst,
    "news_analyst": news_analyst,
    "fundamentals_analyst": fundamentals_analyst,
    "shareholder_analyst": shareholder_analyst,
    "product_analyst": product_analyst,
    "bull_researcher": bull_researcher,
    "bear_researcher": bear_researcher,
    "research_manager": research_manager,
    "trader": trader,
    "aggressive_risk_analyst": aggressive_risk_analyst,
    "safe_risk_analyst": safe_risk_analyst,
    "neutral_risk_analyst": neutral_risk_analyst,
    "risk_manager": risk_manager,
}

__all__ = ["PROMPTS_BY_AGENT"]
