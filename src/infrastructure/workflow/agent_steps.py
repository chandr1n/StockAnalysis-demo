"""角色执行步骤: 原各智能体 process() 的编排逻辑（请求构建 → 执行 → 写状态）。

对应原项目: src/agents/{analysts,researchers,managers,risk_management}.py 的
process 方法体。差异: 提示词改从 domain/prompts 取（快照测试守护），其余
（打印、错误文案、状态写入字段）逐字保留。

会话聚合（session）是辩论状态的唯一事实来源；legacy state 字典是
LangGraph 的传输形态，每步从聚合同步。
"""

import copy
from dataclasses import dataclass, field
from typing import Any, Dict, List, Optional

from src.domain.model.analysis_session import AnalysisSession
from src.domain.prompts import PROMPTS_BY_AGENT
from src.infrastructure.llm.agent_executor import AgentExecutor


@dataclass
class StepContext:
    """步骤共享上下文。"""

    session: AnalysisSession
    mcp_manager: Any
    progress_manager: Any = None
    cancel_checker: Optional[Any] = None
    _executors: Dict[str, AgentExecutor] = field(default_factory=dict, repr=False)

    def check_cancel(self) -> None:
        """协作式取消（原 _check_cancel）。"""
        if self.cancel_checker and callable(self.cancel_checker):
            import asyncio
            if self.cancel_checker():
                raise asyncio.CancelledError("分析已被用户取消")

    def executor_for(self, agent_name: str) -> AgentExecutor:
        """按角色取执行器（缓存），系统提示词来自领域层。"""
        if agent_name not in self._executors:
            self._executors[agent_name] = AgentExecutor(
                agent_name=agent_name,
                mcp_manager=self.mcp_manager,
                system_prompt_fn=PROMPTS_BY_AGENT[agent_name].get_system_prompt,
            )
        return self._executors[agent_name]

    def skip_agent(self, agent_name: str) -> None:
        """禁用跳过警告（原 _skip_agent）。"""
        try:
            if self.progress_manager:
                self.progress_manager.add_warning(f"智能体已禁用，本轮跳过", agent_name=agent_name)
        except Exception:
            pass


# =========================================================================
# 第 0 阶段: 公司概述
# =========================================================================

async def step_company_overview(ctx: StepContext, state: Dict[str, Any]) -> Dict[str, Any]:
    """原 CompanyOverviewAnalyst.process。"""
    executor = ctx.executor_for("company_overview_analyst")
    prompts = PROMPTS_BY_AGENT["company_overview_analyst"]
    user_query = state.get('user_query', '') if isinstance(state, dict) else state.user_query
    print(f"🏢 开始获取公司概述信息 - 用户问题: {user_query}")

    if not executor.validate_state(state):
        return state

    try:
        analysis_request = prompts.build_analysis_request(user_query)
        analysis_result = await executor.call_llm_with_context(state, analysis_request, ctx.progress_manager)
        formatted_result = executor.format_output(analysis_result, state)
        if isinstance(state, dict):
            state['company_overview_report'] = formatted_result
            state['company_details'] = analysis_result  # 原始内容，供其他分析师使用
        else:
            state.company_overview_report = formatted_result
            state.company_details = analysis_result

        ctx.session.record_company_overview(formatted_result, analysis_result)
        print("✅ 公司概述信息收集完成")

    except Exception as e:
        error_msg = f"公司概述分析失败: {str(e)}"
        print(f"❌ {error_msg}")
        if isinstance(state, dict):
            if 'errors' not in state:
                state['errors'] = []
            state['errors'].append(error_msg)
            state['company_overview_report'] = f"公司概述分析出现错误: {error_msg}"
            state['company_details'] = f"公司信息获取失败: {error_msg}"
        else:
            state.add_error(error_msg)
            state.company_overview_report = f"公司概述分析出现错误: {error_msg}"
            state.company_details = f"公司信息获取失败: {error_msg}"

    return state


# =========================================================================
# 第 1 阶段: 六分析师（并行）——process 体高度同构，参数化错误文案
# =========================================================================

# 角色 → (过程起始打印的emoji与文案, 成功文案, 失败文案, 错误时报告文案前缀)
# 文案逐字取自原 analysts.py（含原样错别字"股丝"）。
_ANALYST_PRINT = {
    "market_analyst": ("🔍 开始执行市场分析", "✅ 市场分析完成", "市场分析失败", "市场分析出现错误"),
    "product_analyst": ("🏭 开始执行产品业务分析", "✅ 产品业务分析完成", "产品业务分析失败", "产品业务分析出现错误"),
    "sentiment_analyst": ("😊 开始执行情绪分析", "✅ 情绪分析完成", "情绪分析失败", "情绪分析出现错误"),
    "news_analyst": ("📰 开始执行新闻分析", "✅ 新闻分析完成", "新闻分析失败", "新闻分析出现错误"),
    "fundamentals_analyst": ("📊 开始执行基本面分析", "✅ 基本面分析完成", "基本面分析失败", "基本面分析出现错误"),
    "shareholder_analyst": ("📊 开始执行股东结构分析", "✅ 股东结构分析完成", "股东结构分析失败", "股丝结构分析出现错误"),
}


async def step_analyst(ctx: StepContext, agent_name: str, state: Dict[str, Any]) -> Dict[str, Any]:
    """原六个分析师的 process（同构体，错误文案按角色逐字保留）。"""
    from src.domain.model.analysis_session import ANALYST_REPORT_KEYS

    executor = ctx.executor_for(agent_name)
    prompts = PROMPTS_BY_AGENT[agent_name]
    user_query = state.get('user_query', '') if isinstance(state, dict) else state.user_query
    start_msg, ok_msg, fail_label, error_label = _ANALYST_PRINT[agent_name]
    print(f"{start_msg} - 用户问题: {user_query}")

    if not executor.validate_state(state):
        return state

    report_key = ANALYST_REPORT_KEYS[agent_name]
    try:
        analysis_request = prompts.build_analysis_request(user_query)
        analysis_result = await executor.call_llm_with_context(state, analysis_request, ctx.progress_manager)
        formatted_result = executor.format_output(analysis_result, state)
        if isinstance(state, dict):
            state[report_key] = formatted_result
        else:
            setattr(state, report_key, formatted_result)

        ctx.session.record_analyst_report(agent_name, formatted_result)
        print(ok_msg)

    except Exception as e:
        error_msg = f"{fail_label}: {str(e)}"
        print(f"❌ {error_msg}")
        if isinstance(state, dict):
            if 'errors' not in state:
                state['errors'] = []
            state['errors'].append(error_msg)
            state[report_key] = f"{error_label}: {error_msg}"
        else:
            state.add_error(error_msg)
            setattr(state, report_key, f"{error_label}: {error_msg}")

    return state


def _dedupe_records(records: List[Any]) -> List[Any]:
    """按业务键去重（深拷贝分支合并时的重复历史记录）。"""
    seen = set()
    out: List[Any] = []
    for r in records:
        if not isinstance(r, dict):
            out.append(r)
            continue
        key = (r.get("agent_name"), r.get("action"), r.get("tool_name"),
               r.get("timestamp"), str(r.get("tool_args")), r.get("mcp_used"))
        if key in seen:
            continue
        seen.add(key)
        out.append(r)
    return out


async def analysts_parallel_step(ctx: StepContext, state: Dict[str, Any]) -> Dict[str, Any]:
    """原 _analysts_parallel_node 的并发执行与合并（逐字保留）。"""
    from asyncio import gather, create_task, wait, FIRST_COMPLETED

    analyst_names = [
        name for name in [
            "market_analyst",
            "sentiment_analyst",
            "news_analyst",
            "fundamentals_analyst",
            "shareholder_analyst",
            "product_analyst",
        ] if ctx.session.is_agent_enabled(name)
    ]

    # 为避免并发写 state 产生竞态，对每个任务使用深拷贝
    ctx.check_cancel()
    tasks = []
    for name in analyst_names:
        state_copy = copy.deepcopy(state)
        tasks.append(create_task(step_analyst(ctx, name, state_copy)))

    if not tasks:
        return state

    # 协作式取消：轮询检查取消标记，必要时取消剩余任务
    pending = set(tasks)
    done_results = []
    while pending:
        ctx.check_cancel()
        done, pending = await wait(pending, timeout=0.3, return_when=FIRST_COMPLETED)
        for d in done:
            done_results.append(await d)
    results = done_results

    def setter(k: str, v: Any):
        if isinstance(state, dict):
            state[k] = v
        else:
            setattr(state, k, v)

    def getter_from(res, k: str) -> str:
        if isinstance(res, dict):
            return res.get(k, "")
        return getattr(res, k, "")

    report_keys = [
        "market_report",
        "sentiment_report",
        "news_report",
        "fundamentals_report",
        "shareholder_report",
        "product_report",
    ]

    for key in report_keys:
        for res in results:
            val = getter_from(res, key)
            if isinstance(val, str) and val.strip():
                setter(key, val)

    hist_keys = ["agent_execution_history", "mcp_tool_calls", "warnings", "errors"]
    for hkey in hist_keys:
        merged: List[Any] = []
        for res in results:
            part = getter_from(res, hkey)
            if isinstance(part, list):
                merged.extend(part)
        if hkey in ("agent_execution_history", "mcp_tool_calls"):
            # 并行分支的 state 是深拷贝，每个副本都带着合并前已有的
            # 历史记录；直接 extend 会把它们重复累加（7.4 执行统计修复）
            merged = _dedupe_records(merged)
        if merged:
            setter(hkey, merged)

    return state


# =========================================================================
# 第 2 阶段: 投资辩论
# =========================================================================

async def step_bull(ctx: StepContext, state: Dict[str, Any]) -> Dict[str, Any]:
    """原 BullResearcher.process。"""
    executor = ctx.executor_for("bull_researcher")
    prompts = PROMPTS_BY_AGENT["bull_researcher"]
    user_query = state.get('user_query', '') if isinstance(state, dict) else state.user_query

    if not executor.validate_state(state):
        return state

    try:
        debate = ctx.session.invest_debate
        count = debate.count
        current_response = state.get('investment_debate_state', {}).get("current_response", "")

        if count == 0:
            analysis_request = prompts.build_first_round_request(user_query)
        else:
            analysis_request = prompts.build_rebuttal_request(current_response)

        analysis_result = await executor.call_llm_with_context(state, analysis_request, ctx.progress_manager)

        debate.record_statement("bull_researcher", analysis_result)
        state['investment_debate_state'] = debate.to_legacy_investment_dict()

    except Exception as e:
        error_msg = f"看涨研究分析失败: {str(e)}"
        print(f"❌ {error_msg}")
        if isinstance(state, dict):
            if 'errors' not in state:
                state['errors'] = []
            state['errors'].append(error_msg)
        else:
            state.add_error(error_msg)

    return state


async def step_bear(ctx: StepContext, state: Dict[str, Any]) -> Dict[str, Any]:
    """原 BearResearcher.process。"""
    executor = ctx.executor_for("bear_researcher")
    prompts = PROMPTS_BY_AGENT["bear_researcher"]
    user_query = state.get('user_query', '') if isinstance(state, dict) else state.user_query

    if not executor.validate_state(state):
        return state

    try:
        debate = ctx.session.invest_debate
        current_response = state.get('investment_debate_state', {}).get("current_response", "")

        if not current_response or current_response.strip() == "":
            analysis_request = prompts.build_independent_request(user_query)
        else:
            analysis_request = prompts.build_rebuttal_request(current_response)

        analysis_result = await executor.call_llm_with_context(state, analysis_request, ctx.progress_manager)

        debate.record_statement("bear_researcher", analysis_result)
        state['investment_debate_state'] = debate.to_legacy_investment_dict()

    except Exception as e:
        error_msg = f"看跌研究分析失败: {str(e)}"
        print(f"❌ {error_msg}")
        if isinstance(state, dict):
            if 'errors' not in state:
                state['errors'] = []
            state['errors'].append(error_msg)
        else:
            state.add_error(error_msg)

    return state


# =========================================================================
# 第 3 阶段: 管理层
# =========================================================================

async def step_research_manager(ctx: StepContext, state: Dict[str, Any]) -> Dict[str, Any]:
    """原 ResearchManager.process。"""
    executor = ctx.executor_for("research_manager")
    prompts = PROMPTS_BY_AGENT["research_manager"]
    user_query = state.get('user_query', '') if isinstance(state, dict) else state.user_query

    if not executor.validate_state(state):
        return state

    try:
        history = state.get('investment_debate_state', {}).get("history", "")
        decision_request = prompts.build_decision_request(user_query, history)

        decision_result = await executor.call_llm_with_context(state, decision_request, ctx.progress_manager)
        formatted_decision = executor.format_output(decision_result, state)
        if isinstance(state, dict):
            state['investment_plan'] = formatted_decision
        else:
            state.investment_plan = formatted_decision

        ctx.session.record_investment_plan(formatted_decision)

    except Exception as e:
        error_msg = f"投资决策失败: {str(e)}"
        print(f"❌ {error_msg}")
        if isinstance(state, dict):
            if 'errors' not in state:
                state['errors'] = []
            state['errors'].append(error_msg)
            state['investment_plan'] = f"投资决策出现错误: {error_msg}"
        else:
            state.add_error(error_msg)
            state.investment_plan = f"投资决策出现错误: {error_msg}"

    return state


async def step_trader(ctx: StepContext, state: Dict[str, Any]) -> Dict[str, Any]:
    """原 Trader.process。"""
    executor = ctx.executor_for("trader")
    prompts = PROMPTS_BY_AGENT["trader"]
    user_query = state.get('user_query', '') if isinstance(state, dict) else state.user_query

    if not executor.validate_state(state):
        return state

    try:
        investment_plan = state.get('investment_plan', '')
        trading_request = prompts.build_trading_request(user_query, investment_plan)

        trading_result = await executor.call_llm_with_context(state, trading_request, ctx.progress_manager)
        formatted_plan = executor.format_output(trading_result, state)
        if isinstance(state, dict):
            state['trader_investment_plan'] = formatted_plan
        else:
            state.trader_investment_plan = formatted_plan

        ctx.session.record_trader_plan(formatted_plan)

    except Exception as e:
        error_msg = f"交易计划制定失败: {str(e)}"
        print(f"❌ {error_msg}")
        if isinstance(state, dict):
            if 'errors' not in state:
                state['errors'] = []
            state['errors'].append(error_msg)
            state['trader_investment_plan'] = f"交易计划制定出现错误: {error_msg}"
        else:
            state.add_error(error_msg)
            state.trader_investment_plan = f"交易计划制定出现错误: {error_msg}"

    return state


# =========================================================================
# 第 4 阶段: 风险辩论
# =========================================================================

# 风险角色 → 失败文案（原 risk_management.py）
_RISK_FAIL_LABEL = {
    "aggressive_risk_analyst": "激进风险分析失败",
    "safe_risk_analyst": "保守风险分析失败",
    "neutral_risk_analyst": "中性风险分析失败",
}


async def _step_risk_analyst(ctx: StepContext, agent_name: str, state: Dict[str, Any]) -> Dict[str, Any]:
    """原激进/保守/中性风险分析师的 process（同构体）。"""
    executor = ctx.executor_for(agent_name)
    prompts = PROMPTS_BY_AGENT[agent_name]

    if not executor.validate_state(state):
        return state

    try:
        debate = ctx.session.risk_debate
        count = debate.count
        legacy = state.get('risk_debate_state', {})
        current_aggressive = legacy.get("current_aggressive_response", "")
        current_safe = legacy.get("current_safe_response", "")
        current_neutral = legacy.get("current_neutral_response", "")

        if agent_name == "aggressive_risk_analyst":
            if count == 0:
                trader_investment_plan = state.get('trader_investment_plan', '')
                analysis_request = prompts.build_first_round_request(trader_investment_plan)
            else:
                analysis_request = prompts.build_rebuttal_request(current_safe, current_neutral)
        elif agent_name == "safe_risk_analyst":
            analysis_request = prompts.build_analysis_request(current_aggressive, current_neutral)
        else:  # neutral_risk_analyst
            analysis_request = prompts.build_analysis_request(current_aggressive, current_safe)

        analysis_result = await executor.call_llm_with_context(state, analysis_request, ctx.progress_manager)

        debate.record_statement(agent_name, analysis_result)
        state['risk_debate_state'] = debate.to_legacy_risk_dict()

    except Exception as e:
        error_msg = f"{_RISK_FAIL_LABEL[agent_name]}: {str(e)}"
        print(f"❌ {error_msg}")
        if isinstance(state, dict):
            if 'errors' not in state:
                state['errors'] = []
            state['errors'].append(error_msg)
        else:
            state.add_error(error_msg)

    return state


async def step_aggressive_risk(ctx: StepContext, state: Dict[str, Any]) -> Dict[str, Any]:
    return await _step_risk_analyst(ctx, "aggressive_risk_analyst", state)


async def step_safe_risk(ctx: StepContext, state: Dict[str, Any]) -> Dict[str, Any]:
    return await _step_risk_analyst(ctx, "safe_risk_analyst", state)


async def step_neutral_risk(ctx: StepContext, state: Dict[str, Any]) -> Dict[str, Any]:
    return await _step_risk_analyst(ctx, "neutral_risk_analyst", state)


# =========================================================================
# 第 5 阶段: 风险经理
# =========================================================================

async def step_risk_manager(ctx: StepContext, state: Dict[str, Any]) -> Dict[str, Any]:
    """原 RiskManager.process。"""
    executor = ctx.executor_for("risk_manager")
    prompts = PROMPTS_BY_AGENT["risk_manager"]
    user_query = state.get('user_query', '') if isinstance(state, dict) else state.user_query

    if not executor.validate_state(state):
        return state

    try:
        trader_investment_plan = state.get('trader_investment_plan', '')
        history = state.get('risk_debate_state', {}).get("history", "")

        decision_request = prompts.build_decision_request(user_query, trader_investment_plan, history)
        decision_result = await executor.call_llm_with_context(state, decision_request, ctx.progress_manager)
        formatted_decision = executor.format_output(decision_result, state)
        if isinstance(state, dict):
            state['final_trade_decision'] = formatted_decision
        else:
            state.final_trade_decision = formatted_decision

        ctx.session.record_final_decision(formatted_decision)

    except Exception as e:
        error_msg = f"最终风险决策失败: {str(e)}"
        print(f"❌ {error_msg}")
        if isinstance(state, dict):
            if 'errors' not in state:
                state['errors'] = []
            state['errors'].append(error_msg)
            state['final_trade_decision'] = f"最终风险决策出现错误: {error_msg}"
        else:
            state.add_error(error_msg)
            state.final_trade_decision = f"最终风险决策出现错误: {error_msg}"

    return state
