# -*- coding: utf-8 -*-
"""阶段 4b 测试: DddWorkflowEngine 全流程干跑（假 LLM，零费用）。

验证:
- 图可构建、可执行完整流程（公司概述 → 6分析师并行 → 投资辩论 →
  管理层 → 风险辩论 → 风险经理）
- 执行顺序正确（辩论方按规则交替，管理层/风控顺序不变）
- 辩论状态推进正确（轮次、历史标签、current_response）
- 最终产物字段齐全（reports/investment_plan/trader_plan/final_decision）
"""
import asyncio
import os
import sys
from types import SimpleNamespace

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)
os.chdir(PROJECT_ROOT)

from src.domain.model.analysis_session import AnalysisSession
from src.domain.model.agent import DebatePolicy
from src.infrastructure.workflow.langgraph_engine import DddWorkflowEngine


class FakeLLM:
    model = "fake-model"
    temperature = 0.1
    max_tokens = 100

    def __init__(self):
        self.prompts = []  # 按调用顺序记录完整提示词

    async def ainvoke(self, messages):
        self.prompts.append(messages[0].content if hasattr(messages[0], "content") else str(messages[0]))
        return SimpleNamespace(content=f"结果#{len(self.prompts)}", tool_calls=None)


class FakeManager:
    """MCP 全禁用的桩管理器（15 个角色全部走无工具路径）。"""

    def __init__(self):
        self.llm = FakeLLM()
        self.client = None

    def is_agent_mcp_enabled(self, agent_name):
        return False

    def get_tools_for_agent(self, agent_name):
        return []

    def create_agent_with_tools(self, agent_name):
        return object()


# 各角色系统提示词中的独有片段（用于从完整提示词推断执行顺序）
ROLE_MARKERS = {
    "company_overview_analyst": "负责为后续分析师提供准确的公司基础信息",
    "market_analyst": "专门负责分析股票市场的整体趋势和技术指标",
    "sentiment_analyst": "专门分析社交媒体、新闻评论和投资者情绪",
    "news_analyst": "专门分析影响股票价格的新闻事件和信息",
    "fundamentals_analyst": "专门分析公司的财务状况和内在价值",
    "shareholder_analyst": "专门分析股东构成和大宗交易情况",
    "product_analyst": "专门分析公司的主营业务、产品线和商业模式",
    "bull_researcher": "构建强有力的看涨投资论证",
    "bear_researcher": "识别投资风险和构建看跌论证",
    "research_manager": "评估研究团队的辩论结果并做出最终的投资决策",
    "trader": "将投资决策转化为具体的交易执行计划",
    "aggressive_risk_analyst": "倾向于承担较高风险以追求更高的投资回报",
    "safe_risk_analyst": "优先考虑资本保护和风险控制",
    "neutral_risk_analyst": "致力于平衡风险和收益的考量",
    "risk_manager": "评估风险团队的辩论结果并做出最终的风险管理决策",
}


def run_engine(invest_rounds=1, risk_rounds=1):
    fake = FakeManager()
    session = AnalysisSession(
        query="测试查询",
        enabled_agents=frozenset(),  # 空 = 全启用
        debate_policy=DebatePolicy(invest_rounds=invest_rounds, risk_rounds=risk_rounds),
    )
    session.start()
    engine = DddWorkflowEngine(session=session, mcp_manager=fake)
    final_state = asyncio.run(engine.run("测试查询"))
    return fake, session, final_state


def test_full_flow():
    fake, session, state = run_engine()

    # 1) 15 次 LLM 调用全部发生
    assert len(fake.llm.prompts) == 15, f"应调用15次LLM，实际{len(fake.llm.prompts)}"

    # 2) 每个角色的系统提示词都出现过
    joined = "\n===CALL===\n".join(fake.llm.prompts)
    for role, marker in ROLE_MARKERS.items():
        assert marker in joined, f"缺少角色 {role} 的提示词"

    # 3) 执行顺序: 公司概述最先；bull 在分析师后、bear 在 bull 后；
    #    管理层与风控依次推进
    def first_idx(marker):
        for i, p in enumerate(fake.llm.prompts):
            if marker in p:
                return i
        raise AssertionError(f"未找到标记: {marker}")

    all_analysts = [first_idx(ROLE_MARKERS[r]) for r in
                    ["company_overview_analyst", "market_analyst", "sentiment_analyst",
                     "news_analyst", "fundamentals_analyst", "shareholder_analyst", "product_analyst"]]
    assert first_idx(ROLE_MARKERS["company_overview_analyst"]) == 0 or min(all_analysts) == first_idx(ROLE_MARKERS["company_overview_analyst"])
    assert max(all_analysts) < first_idx(ROLE_MARKERS["bull_researcher"]), "辩论应在分析师之后"
    seq = ["bull_researcher", "bear_researcher", "research_manager", "trader",
           "aggressive_risk_analyst", "safe_risk_analyst", "neutral_risk_analyst", "risk_manager"]
    idxs = [first_idx(ROLE_MARKERS[r]) for r in seq]
    assert idxs == sorted(idxs), f"执行顺序错误: {list(zip(seq, idxs))}"

    # 4) 最终产物字段齐全
    for key in ("company_overview_report", "market_report", "sentiment_report", "news_report",
                "fundamentals_report", "shareholder_report", "product_report",
                "investment_plan", "trader_investment_plan", "final_trade_decision"):
        assert state.get(key), f"最终状态缺少 {key}"

    # 4b) 执行统计（7.4）: 15 个角色各记一条，无工具时 mcp_used 全为 False
    hist = state.get("agent_execution_history") or []
    assert len(hist) == 15, f"执行记录应为15条，实际{len(hist)}"
    assert all(h.get("mcp_used") is False for h in hist)
    assert len({h["agent_name"] for h in hist}) == 15

    # 5) 辩论状态推进正确
    inv = state["investment_debate_state"]
    assert inv["count"] == 2, f"投资辩论应2次发言，实际{inv['count']}"
    assert "【看涨研究员 第1轮】" in inv["history"]
    assert "【看跌研究员 第2轮】" in inv["history"]
    assert inv["current_response"].startswith("结果#")
    risk = state["risk_debate_state"]
    assert risk["count"] == 3
    assert "【激进风险分析师 第1轮】" in risk["history"]

    # 6) 聚合与 legacy 一致
    assert session.invest_debate.count == 2 and session.risk_debate.count == 3
    assert session.final_decision is not None
    assert state["final_trade_decision"] == session.final_decision.content
    print("ENGINE_FULL_FLOW_OK")


def test_zero_rounds_flow():
    """轮次为 0（原行为）: 首个辩论方节点仍执行一次发言，
    条件边跳过后续发言者直接进入下游。"""
    fake, session, state = run_engine(invest_rounds=0, risk_rounds=0)

    # invest: bull 执行（count 0→1），bear 被条件边跳过
    assert state["investment_debate_state"]["count"] == 1
    assert "【看涨研究员 第1轮】" in state["investment_debate_state"]["history"]
    # risk: aggressive 执行（count 0→1），safe/neutral 被跳过
    assert state["risk_debate_state"]["count"] == 1
    # 调用次数: 1公司 + 6分析师 + 1bull + 1经理 + 1交易员 + 1aggressive + 1风控经理 = 12
    assert len(fake.llm.prompts) == 12, f"零轮次应12次调用，实际{len(fake.llm.prompts)}"
    assert state.get("final_trade_decision")
    print("ENGINE_ZERO_ROUNDS_OK")


def test_partial_disable_flow():
    """禁用部分智能体: 分析师并行只跑启用的；被禁用分析师无报告字段产出。"""
    fake = FakeManager()
    enabled = {"company_overview_analyst", "market_analyst", "bull_researcher",
               "bear_researcher", "research_manager", "trader",
               "aggressive_risk_analyst", "safe_risk_analyst", "neutral_risk_analyst",
               "risk_manager"}
    session = AnalysisSession(
        query="测试查询",
        enabled_agents=frozenset(enabled),
        debate_policy=DebatePolicy(1, 1),
    )
    session.start()
    engine = DddWorkflowEngine(session=session, mcp_manager=fake)
    state = asyncio.run(engine.run("测试查询"))

    # 5 个分析师被禁用: 调用次数 = 1公司 + 1市场 + 2辩论 + 2管理 + 3风控 + 1风控经理 = 10
    assert len(fake.llm.prompts) == 10, f"应10次调用，实际{len(fake.llm.prompts)}"
    assert state.get("market_report"), "启用的市场分析师应有报告"
    for key in ("sentiment_report", "news_report", "fundamentals_report",
                "shareholder_report", "product_report"):
        assert not state.get(key), f"禁用的 {key} 不应有报告"
    assert state.get("final_trade_decision")
    print("ENGINE_PARTIAL_DISABLE_OK")


if __name__ == "__main__":
    test_full_flow()
    test_zero_rounds_flow()
    test_partial_disable_flow()
    print("ALL_STAGE4B_TESTS_PASSED")
