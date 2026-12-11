"""LangGraph 适配器: 把 domain/service/workflow_policy 的流程规则翻译为 StateGraph。

对应原项目: src/workflow_orchestrator.py 的 _create_workflow 与各节点包装。
差异:
- 节点内的实际工作在 workflow/agent_steps（提示词来自 domain/prompts）
- 启停检查读聚合（session.is_agent_enabled）
- 辩论条件边委托给 domain 的 Debate 规则（wp.invest_next_node / risk_next_node）
- 跳过推进（禁用辩论角色时 count+1）写聚合
替换工作流框架时只需改本目录。
"""

import asyncio
import copy
from typing import Any, Dict, Optional

from langgraph.graph import StateGraph, END

from src.domain.model.analysis_session import AnalysisSession
from src.domain.service import workflow_policy as wp
from .state import DddAgentState
from . import agent_steps as steps
from .agent_steps import StepContext


class DddWorkflowEngine:
    """把流程策略翻译为 LangGraph 图并执行。"""

    def __init__(
        self,
        session: AnalysisSession,
        mcp_manager: Any,
        progress_manager: Optional[Any] = None,
        cancel_checker: Optional[Any] = None,
    ):
        self.session = session
        self.mcp_manager = mcp_manager
        self.max_debate_rounds = session.debate_policy.invest_rounds
        self.max_risk_debate_rounds = session.debate_policy.risk_rounds
        self.ctx = StepContext(
            session=session,
            mcp_manager=mcp_manager,
            progress_manager=progress_manager,
            cancel_checker=cancel_checker,
        )
        self.workflow = self._create_workflow()

    # ----- 图构建（结构与原 _create_workflow 一致） -----

    def _create_workflow(self) -> Any:
        workflow = StateGraph(DddAgentState)

        workflow.add_node("company_overview_analyst", self._node_company_overview)
        workflow.add_node("analysts_parallel", self._node_analysts_parallel)
        workflow.add_node("bull_researcher", self._node_bull)
        workflow.add_node("bear_researcher", self._node_bear)
        workflow.add_node("research_manager", self._node_research_manager)
        workflow.add_node("trader", self._node_trader)
        workflow.add_node("aggressive_risk_analyst", self._node_aggressive_risk)
        workflow.add_node("safe_risk_analyst", self._node_safe_risk)
        workflow.add_node("neutral_risk_analyst", self._node_neutral_risk)
        workflow.add_node("risk_manager", self._node_risk_manager)

        # 第零阶段 → 分析师并行
        workflow.set_entry_point("company_overview_analyst")
        workflow.add_edge("company_overview_analyst", "analysts_parallel")
        workflow.add_edge("analysts_parallel", "bull_researcher")

        # 投资辩论（条件边委托领域规则）
        workflow.add_conditional_edges(
            "bull_researcher",
            self._should_continue_investment_debate,
            {
                "bear_researcher": "bear_researcher",
                "research_manager": "research_manager"
            }
        )
        workflow.add_conditional_edges(
            "bear_researcher",
            self._should_continue_investment_debate,
            {
                "bull_researcher": "bull_researcher",
                "research_manager": "research_manager"
            }
        )

        # 管理层
        workflow.add_edge("research_manager", "trader")

        # 风险辩论
        workflow.add_edge("trader", "aggressive_risk_analyst")
        workflow.add_conditional_edges(
            "aggressive_risk_analyst",
            self._should_continue_risk_debate,
            {
                "safe_risk_analyst": "safe_risk_analyst",
                "risk_manager": "risk_manager"
            }
        )
        workflow.add_conditional_edges(
            "safe_risk_analyst",
            self._should_continue_risk_debate,
            {
                "neutral_risk_analyst": "neutral_risk_analyst",
                "risk_manager": "risk_manager"
            }
        )
        workflow.add_conditional_edges(
            "neutral_risk_analyst",
            self._should_continue_risk_debate,
            {
                "aggressive_risk_analyst": "aggressive_risk_analyst",
                "risk_manager": "risk_manager"
            }
        )

        workflow.add_edge("risk_manager", END)
        return workflow.compile()

    # ----- 条件边（打印文案与原一致，规则委托领域层） -----

    def _should_continue_investment_debate(self, state) -> str:
        count = (state.get('investment_debate_state', {}) if isinstance(state, dict)
                 else state.investment_debate_state).get("count", 0)
        per = 2
        current_round = (count + 1) // per + ((count + 1) % per)
        print(f"🤔 投资辩论判断: 当前发言次数={count}, 当前轮数={current_round}, 最大轮数={self.max_debate_rounds}")
        node = wp.invest_next_node(count, self.max_debate_rounds)
        if node == "research_manager":
            print(f"🏁 投资辩论结束({self.max_debate_rounds}轮完成)，进入研究经理")
        elif node == "bear_researcher":
            print(f"📉 继续投资辩论 - 看跌研究员 (第{current_round}轮)")
        else:
            print(f"📈 继续投资辩论 - 看涨研究员 (第{current_round}轮)")
        return node

    def _should_continue_risk_debate(self, state) -> str:
        count = (state.get('risk_debate_state', {}) if isinstance(state, dict)
                 else state.risk_debate_state).get("count", 0)
        per = 3
        current_round = (count + 1) // per + ((count + 1) % per > 0)
        print(f"🤔 风险辩论判断: 当前发言次数={count}, 当前轮数={current_round}, 最大轮数={self.max_risk_debate_rounds}")
        node = wp.risk_next_node(count, self.max_risk_debate_rounds)
        if node == "risk_manager":
            print(f"🏁 风险辩论结束({self.max_risk_debate_rounds}轮完成)，进入风险经理")
        elif node == "safe_risk_analyst":
            print(f"🛡️ 继续风险辩论 - 保守风险分析师 (第{current_round}轮)")
        elif node == "neutral_risk_analyst":
            print(f"⚖️ 继续风险辩论 - 中性风险分析师 (第{current_round}轮)")
        else:
            print(f"⚡ 继续风险辩论 - 激进风险分析师 (第{current_round}轮)")
        return node

    # ----- 节点包装（启停检查 / 跳过推进 / 打印，与原节点函数一致） -----

    async def _node_company_overview(self, state: DddAgentState):
        print("🏢 第0阶段：公司概述分析师")
        self.ctx.check_cancel()
        if not self.session.is_agent_enabled("company_overview_analyst"):
            self.ctx.skip_agent("company_overview_analyst")
            self.ctx.check_cancel()
            return state
        return await steps.step_company_overview(self.ctx, state)

    async def _node_analysts_parallel(self, state: DddAgentState):
        return await steps.analysts_parallel_step(self.ctx, state)

    async def _node_bull(self, state: DddAgentState):
        print("📈 多头研究员")
        self.ctx.check_cancel()
        if not self.session.is_agent_enabled("bull_researcher"):
            # 跳过但推进一轮，避免条件边返回未映射的节点（原行为）
            self._increment_investment_round(state)
            self.ctx.skip_agent("bull_researcher")
            self.ctx.check_cancel()
            return state
        return await steps.step_bull(self.ctx, state)

    async def _node_bear(self, state: DddAgentState):
        print("📉 空头研究员")
        self.ctx.check_cancel()
        if not self.session.is_agent_enabled("bear_researcher"):
            self._increment_investment_round(state)
            self.ctx.skip_agent("bear_researcher")
            self.ctx.check_cancel()
            return state
        return await steps.step_bear(self.ctx, state)

    async def _node_research_manager(self, state: DddAgentState):
        print("🧑‍💼 研究经理")
        self.ctx.check_cancel()
        if not self.session.is_agent_enabled("research_manager"):
            self.ctx.skip_agent("research_manager")
            self.ctx.check_cancel()
            return state
        return await steps.step_research_manager(self.ctx, state)

    async def _node_trader(self, state: DddAgentState):
        print("👨‍💻 交易员")
        self.ctx.check_cancel()
        if not self.session.is_agent_enabled("trader"):
            self.ctx.skip_agent("trader")
            self.ctx.check_cancel()
            return state
        return await steps.step_trader(self.ctx, state)

    async def _node_aggressive_risk(self, state: DddAgentState):
        print("🔥 激进风险分析师")
        self.ctx.check_cancel()
        if not self.session.is_agent_enabled("aggressive_risk_analyst"):
            self._increment_risk_round(state)
            self.ctx.skip_agent("aggressive_risk_analyst")
            self.ctx.check_cancel()
            return state
        return await steps.step_aggressive_risk(self.ctx, state)

    async def _node_safe_risk(self, state: DddAgentState):
        print("🛡️ 保守风险分析师")
        self.ctx.check_cancel()
        if not self.session.is_agent_enabled("safe_risk_analyst"):
            self._increment_risk_round(state)
            self.ctx.skip_agent("safe_risk_analyst")
            self.ctx.check_cancel()
            return state
        return await steps.step_safe_risk(self.ctx, state)

    async def _node_neutral_risk(self, state: DddAgentState):
        print("⚖️ 中立风险分析师")
        self.ctx.check_cancel()
        if not self.session.is_agent_enabled("neutral_risk_analyst"):
            self._increment_risk_round(state)
            self.ctx.skip_agent("neutral_risk_analyst")
            self.ctx.check_cancel()
            return state
        return await steps.step_neutral_risk(self.ctx, state)

    async def _node_risk_manager(self, state: DddAgentState):
        print("🛡️ 风险管理器")
        self.ctx.check_cancel()
        if not self.session.is_agent_enabled("risk_manager"):
            self.ctx.skip_agent("risk_manager")
            self.ctx.check_cancel()
            return state
        return await steps.step_risk_manager(self.ctx, state)

    # ----- 跳过推进（与原 _increment_*_round 行为一致） -----

    def _increment_investment_round(self, state) -> None:
        try:
            if isinstance(state, dict):
                inv = state.get('investment_debate_state', {})
                inv['count'] = int(inv.get('count', 0)) + 1
                state['investment_debate_state'] = inv
            else:
                inv = getattr(state, 'investment_debate_state', {}) or {}
                inv['count'] = int(inv.get('count', 0)) + 1
                state.investment_debate_state = inv
        except Exception:
            pass

        try:
            # 聚合同步推进（跳过不产生发言）
            self.session.invest_debate.record_skip()
        except Exception:
            pass

        try:
            if self.ctx.progress_manager:
                self.ctx.progress_manager.update_debate_state("investment", {"count": state.get('investment_debate_state', {}).get('count', 0) if isinstance(state, dict) else 0})
        except Exception:
            pass

    def _increment_risk_round(self, state) -> None:
        try:
            if isinstance(state, dict):
                rsk = state.get('risk_debate_state', {})
                rsk['count'] = int(rsk.get('count', 0)) + 1
                state['risk_debate_state'] = rsk
            else:
                rsk = getattr(state, 'risk_debate_state', {}) or {}
                rsk['count'] = int(rsk.get('count', 0)) + 1
                state.risk_debate_state = rsk
        except Exception:
            pass

        try:
            self.session.risk_debate.record_skip()
        except Exception:
            pass

        try:
            if self.ctx.progress_manager:
                self.ctx.progress_manager.update_debate_state("risk", {"count": state.get('risk_debate_state', {}).get('count', 0) if isinstance(state, dict) else 0})
        except Exception:
            pass

    # ----- 执行 -----

    async def run(self, user_query: str) -> Dict[str, Any]:
        """从初始状态执行完整流程，返回最终状态字典。"""
        initial_state = wp.build_initial_legacy_state(user_query)
        return await self.workflow.ainvoke(initial_state)
