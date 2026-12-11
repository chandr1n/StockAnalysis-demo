"""聚合根: 分析会话。

对应原项目: agent_states.AgentState（贫血数据袋）+ workflow_orchestrator
中散落的状态推进/启停规则。外部只能通过聚合根方法修改内部数据。

不变量:
- 启用的分析师才能提交报告
- 状态机: PENDING → RUNNING → COMPLETED / FAILED
- final_decision 写入后会话转为 COMPLETED
"""

import uuid
from datetime import datetime
from enum import Enum
from typing import Any, Dict, FrozenSet, List, Optional

from .agent import AgentRole, DebatePolicy
from .debate import Debate, DebateKind
from .trade_decision import TradeDecision


class SessionStatus(Enum):
    PENDING = "pending"
    RUNNING = "running"
    COMPLETED = "completed"
    FAILED = "failed"


# 分析师名 → legacy state 报告字段（与 AgentState 字段一一对应）
ANALYST_REPORT_KEYS = {
    "market_analyst": "market_report",
    "sentiment_analyst": "sentiment_report",
    "news_analyst": "news_report",
    "fundamentals_analyst": "fundamentals_report",
    "shareholder_analyst": "shareholder_report",
    "product_analyst": "product_report",
}


class AnalysisSession:
    """一次用户查询触发的完整多智能体分析。"""

    def __init__(
        self,
        query: str,
        enabled_agents: FrozenSet[str],
        debate_policy: DebatePolicy,
        session_id: Optional[str] = None,
    ):
        self.session_id = session_id or (
            f"{datetime.now().strftime('%Y%m%d_%H%M%S_%f')}_{uuid.uuid4().hex[:8]}"
        )
        self.query = query
        self.enabled_agents: FrozenSet[str] = (
            enabled_agents if enabled_agents else frozenset(r.key for r in AgentRole)
        )
        self.debate_policy = debate_policy

        self.status = SessionStatus.PENDING
        self.created_at = datetime.now()

        # 第 0 阶段产出
        self.company_details: str = ""
        self.company_overview_report: str = ""

        # 分析师报告（key 为 legacy 报告字段名）
        self.analyst_reports: Dict[str, str] = {}

        # 管理层产出
        self.investment_plan: str = ""
        self.trader_investment_plan: str = ""

        # 辩论
        self.invest_debate = Debate(DebateKind.INVESTMENT, debate_policy.invest_rounds)
        self.risk_debate = Debate(DebateKind.RISK, debate_policy.risk_rounds)

        # 最终决策
        self.final_decision: Optional[TradeDecision] = None

        # 记录性数据（由执行器经聚合方法写入，导出时原样返回）
        self.errors: List[str] = []
        self.warnings: List[str] = []
        self.mcp_tool_calls: List[Dict[str, Any]] = []
        self.agent_execution_history: List[Dict[str, Any]] = []

    # ----- 生命周期 -----

    def start(self) -> None:
        """PENDING → RUNNING。"""
        if self.status is not SessionStatus.PENDING:
            raise ValueError(f"只有待分析会话可以开始（当前: {self.status}）")
        self.status = SessionStatus.RUNNING

    def is_agent_enabled(self, agent_name: str) -> bool:
        """本轮智能体启停规则（原 _is_active: 空集表示全启用）。"""
        return agent_name in self.enabled_agents

    def fail(self, reason: str) -> None:
        """标记失败并记录错误。"""
        self.status = SessionStatus.FAILED
        self.errors.append(reason)

    # ----- 阶段产出 -----

    def record_company_overview(self, report: str, details: str) -> None:
        """第 0 阶段: 公司概述（details 仅供分析师团队使用）。"""
        self._ensure_running()
        self.company_overview_report = report
        self.company_details = details

    def record_analyst_report(self, agent_name: str, report: str) -> None:
        """分析师提交报告。校验: 属于启用的分析师、报告字段已知。"""
        self._ensure_running()
        if agent_name not in ANALYST_REPORT_KEYS:
            raise ValueError(f"{agent_name} 不是并行分析师，不能用此方法提交报告")
        if not self.is_agent_enabled(agent_name):
            raise ValueError(f"智能体 {agent_name} 已被禁用，不能提交报告")
        self.analyst_reports[ANALYST_REPORT_KEYS[agent_name]] = report

    def record_investment_plan(self, plan: str) -> None:
        """研究经理产出投资计划。"""
        self._ensure_running()
        self.investment_plan = plan

    def record_trader_plan(self, plan: str) -> None:
        """交易员产出交易计划。"""
        self._ensure_running()
        self.trader_investment_plan = plan

    def record_final_decision(self, content: str) -> TradeDecision:
        """风险经理产出最终决策，会话完成。"""
        self._ensure_running()
        self.final_decision = TradeDecision(content=content, occurred_at=datetime.now())
        self.status = SessionStatus.COMPLETED
        return self.final_decision

    # ----- 记录性数据 -----

    def add_error(self, message: str) -> None:
        self.errors.append(message)

    def add_warning(self, message: str) -> None:
        self.warnings.append(message)

    def record_execution(self, agent_name: str, action: str, result: str, mcp_used: bool) -> None:
        self.agent_execution_history.append({
            "agent_name": agent_name,
            "action": action,
            "result": result,
            "mcp_used": mcp_used,
            "timestamp": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        })

    def record_tool_call(self, agent_name: str, tool_name: str, tool_args: Dict, tool_result: Any) -> None:
        self.mcp_tool_calls.append({
            "agent_name": agent_name,
            "tool_name": tool_name,
            "tool_args": tool_args,
            "tool_result": str(tool_result),
            "timestamp": datetime.now().strftime('%Y-%m-%d %H:%M:%S'),
        })

    # ----- legacy state 桥接（阶段 4c 的 LangGraph 传输形态） -----

    def to_legacy_state_dict(self) -> Dict[str, Any]:
        """导出为原 AgentState 字段形态的字典（不含 messages）。"""
        d: Dict[str, Any] = {
            "user_query": self.query,
            "company_details": self.company_details,
            "company_overview_report": self.company_overview_report,
            "market_report": self.analyst_reports.get("market_report", ""),
            "sentiment_report": self.analyst_reports.get("sentiment_report", ""),
            "news_report": self.analyst_reports.get("news_report", ""),
            "fundamentals_report": self.analyst_reports.get("fundamentals_report", ""),
            "shareholder_report": self.analyst_reports.get("shareholder_report", ""),
            "product_report": self.analyst_reports.get("product_report", ""),
            "investment_debate_state": self.invest_debate.to_legacy_investment_dict(),
            "investment_plan": self.investment_plan,
            "trader_investment_plan": self.trader_investment_plan,
            "risk_debate_state": self.risk_debate.to_legacy_risk_dict(),
            "final_trade_decision": self.final_decision.content if self.final_decision else "",
            "mcp_tool_calls": list(self.mcp_tool_calls),
            "agent_execution_history": list(self.agent_execution_history),
            "errors": list(self.errors),
            "warnings": list(self.warnings),
        }
        return d

    @staticmethod
    def enabled_agents_for(all_enabled: bool = True, names: Optional[List[str]] = None) -> FrozenSet[str]:
        """构造启用集合（语义与原 run_analysis 一致: None/空 = 全启用；
        传入名单时过滤掉不存在的角色名）。"""
        valid = {r.key for r in AgentRole}
        if not names:
            return frozenset(valid)
        return frozenset(a for a in names if a in valid)

    # ----- 内部 -----

    def _ensure_running(self) -> None:
        if self.status is not SessionStatus.RUNNING:
            raise ValueError(f"会话未在运行中（当前: {self.status}）")
