"""领域服务: 工作流策略——用纯 Python 描述流程规则，不依赖 LangGraph。

对应原项目: workflow_orchestrator.py 中的流程编排规则
（阶段顺序、并行分组、辩论循环条件、禁用跳过）。
infrastructure/workflow 的 LangGraph 适配器负责把本策略"翻译"成 StateGraph。
"""

from dataclasses import dataclass
from typing import FrozenSet, List, Optional, Tuple

from ..model.agent import AgentRole, AgentTeam
from ..model.debate import Debate, DebateKind


@dataclass(frozen=True)
class Stage:
    """一个流程阶段。parallel=True 表示阶段内角色并发执行。"""

    name: str
    roles: Tuple[str, ...]
    parallel: bool = False


# 标准流程（与原 _create_workflow 的图结构一致）:
# 第0阶段 公司概述 → 第1阶段 六分析师并行 → 第2阶段 投资辩论（循环）
# → 第3阶段 研究经理→交易员 → 第4阶段 风险辩论（循环）→ 第5阶段 风险经理
STANDARD_PIPELINE: Tuple[Stage, ...] = (
    Stage("company_overview", (AgentRole.COMPANY_OVERVIEW_ANALYST.key,)),
    Stage("analysts_parallel", tuple(
        r.key for r in AgentRole if r.team is AgentTeam.ANALYSTS
        and r is not AgentRole.COMPANY_OVERVIEW_ANALYST
    ), parallel=True),
    Stage("investment_debate", (
        AgentRole.BULL_RESEARCHER.key, AgentRole.BEAR_RESEARCHER.key,
    )),
    Stage("management", (AgentRole.RESEARCH_MANAGER.key, AgentRole.TRADER.key)),
    Stage("risk_debate", (
        AgentRole.AGGRESSIVE_RISK_ANALYST.key,
        AgentRole.SAFE_RISK_ANALYST.key,
        AgentRole.NEUTRAL_RISK_ANALYST.key,
    )),
    Stage("decision", (AgentRole.RISK_MANAGER.key,)),
)

# 入口角色
ENTRY_ROLE = AgentRole.COMPANY_OVERVIEW_ANALYST.key


def is_agent_active(agent_name: str, enabled: FrozenSet[str]) -> bool:
    """本轮启停规则（原 _is_active: 空集 = 全启用）。"""
    return (not enabled) or (agent_name in enabled)


def invest_next_node(count: int, max_rounds: int) -> str:
    """投资辩论: 已发言 count 次后的下一落点（发言者或下游节点）。"""
    debate = Debate(DebateKind.INVESTMENT, max_rounds)
    for _ in range(count):
        debate.record_skip()
    return debate.next_node()


def risk_next_node(count: int, max_rounds: int) -> str:
    """风险辩论: 已发言 count 次后的下一落点（发言者或下游节点）。"""
    debate = Debate(DebateKind.RISK, max_rounds)
    for _ in range(count):
        debate.record_skip()
    return debate.next_node()


def build_initial_legacy_state(user_query: str) -> dict:
    """构造与原 run_analysis 一致的初始状态字典。"""
    return {
        "user_query": user_query,
        "investment_debate_state": Debate.initial_legacy_investment_dict(),
        "risk_debate_state": Debate.initial_legacy_risk_dict(),
        "messages": [],
    }
