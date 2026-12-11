"""实体: 智能体（身份与策略，不含执行）。

对应原项目: workflow_orchestrator._initialize_agents 的 15 个智能体名单 +
.env 中 *_MCP_ENABLED 权限开关。执行能力见 infrastructure/llm/agent_executor。
"""

from dataclasses import dataclass
from enum import Enum
from typing import FrozenSet


class AgentTeam(Enum):
    """智能体所属团队（与前端分组一致）。"""

    ANALYSTS = "analysts"          # 分析师团队（并行执行）
    RESEARCHERS = "researchers"    # 研究员团队（投资辩论）
    MANAGEMENT = "management"      # 管理层
    RISK = "risk"                  # 风险管理团队（风险辩论）


class AgentRole(Enum):
    """15 个智能体角色。值为 (系统名, 团队)。"""

    COMPANY_OVERVIEW_ANALYST = ("company_overview_analyst", AgentTeam.ANALYSTS)
    MARKET_ANALYST = ("market_analyst", AgentTeam.ANALYSTS)
    SENTIMENT_ANALYST = ("sentiment_analyst", AgentTeam.ANALYSTS)
    NEWS_ANALYST = ("news_analyst", AgentTeam.ANALYSTS)
    FUNDAMENTALS_ANALYST = ("fundamentals_analyst", AgentTeam.ANALYSTS)
    SHAREHOLDER_ANALYST = ("shareholder_analyst", AgentTeam.ANALYSTS)
    PRODUCT_ANALYST = ("product_analyst", AgentTeam.ANALYSTS)
    BULL_RESEARCHER = ("bull_researcher", AgentTeam.RESEARCHERS)
    BEAR_RESEARCHER = ("bear_researcher", AgentTeam.RESEARCHERS)
    RESEARCH_MANAGER = ("research_manager", AgentTeam.MANAGEMENT)
    TRADER = ("trader", AgentTeam.MANAGEMENT)
    AGGRESSIVE_RISK_ANALYST = ("aggressive_risk_analyst", AgentTeam.RISK)
    SAFE_RISK_ANALYST = ("safe_risk_analyst", AgentTeam.RISK)
    NEUTRAL_RISK_ANALYST = ("neutral_risk_analyst", AgentTeam.RISK)
    RISK_MANAGER = ("risk_manager", AgentTeam.RISK)

    @property
    def key(self) -> str:
        """系统名（与原 orchestrator agents 字典键、.env 变量前缀一致）。"""
        return self.value[0]

    @property
    def team(self) -> AgentTeam:
        return self.value[1]


# 便捷集合
ALL_ROLES: FrozenSet[AgentRole] = frozenset(AgentRole)
ANALYST_ROLES: FrozenSet[AgentRole] = frozenset(
    r for r in AgentRole if r.team is AgentTeam.ANALYSTS
)

# 公司概述分析师（独立于并行六分析师之前的第 0 阶段）
COMPANY_OVERVIEW_ROLE = AgentRole.COMPANY_OVERVIEW_ANALYST


@dataclass(frozen=True)
class Agent:
    """智能体（身份与策略）。"""

    role: AgentRole
    mcp_enabled: bool = False

    @property
    def key(self) -> str:
        return self.role.key

    @property
    def team(self) -> AgentTeam:
        return self.role.team


@dataclass(frozen=True)
class DebatePolicy:
    """辩论轮次策略（值对象）。

    对应原 MAX_DEBATE_ROUNDS / MAX_RISK_DEBATE_ROUNDS 及前端滑块覆盖值。
    """

    invest_rounds: int
    risk_rounds: int

    def __post_init__(self):
        if self.invest_rounds < 0 or self.risk_rounds < 0:
            raise ValueError("辩论轮次不能为负数")
