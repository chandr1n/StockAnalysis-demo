# -*- coding: utf-8 -*-
"""阶段 4a 测试: 领域模型单元测试。

核心是辩论规则与原 orchestrator 条件边的全序列对拍:
对每个轮次配置，穷举发言次数，逐点比较原 _should_continue_*_debate
与 ddd invest/risk_next_node 的落点。
另含聚合不变量、legacy 导出形状、初始状态一致性测试。
纯领域测试，不依赖任何框架。
"""
import json
import os
import sys

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)

from src.domain.model.agent import AgentRole, DebatePolicy
from src.domain.model.analysis_session import (
    AnalysisSession,
    SessionStatus,
    ANALYST_REPORT_KEYS,
)
from src.domain.model.debate import Debate, DebateKind
from src.domain.service import workflow_policy as wp


def test_debate_rules_parity():
    """辩论条件边全序列对拍（对物化基准: 原项目 orchestrator 的穷举结果）。"""
    baseline = json.load(open(os.path.join(PROJECT_ROOT, "src", "tests", "golden",
                                           "debate_edges_baseline.json"), encoding="utf-8"))
    for key, expected in baseline.items():
        kind, rounds, count = key.split(":")
        rounds, count = int(rounds), int(count)
        if kind == "invest":
            ddd = wp.invest_next_node(count, rounds)
        else:
            ddd = wp.risk_next_node(count, rounds)
        assert ddd == expected, f"辩论不一致: {key} 期望={expected} 实际={ddd}"
    print(f"DEBATE_RULES_PARITY_OK ({len(baseline)} entries vs golden)")


def test_debate_statement_recording():
    d = Debate(DebateKind.INVESTMENT, 1)
    assert d.next_speaker() == "bull_researcher"
    d.record_statement("bull_researcher", "看涨观点A")
    assert d.next_speaker() == "bear_researcher"
    d.record_statement("bear_researcher", "看跌观点B")
    assert d.should_continue() is False
    assert d.next_node() == "research_manager"
    # 与原实现一致: 轮次门禁只在条件边；节点被路由到时仍可记录（不拒绝）
    d.record_statement("bull_researcher", "路由到达的多余发言")
    assert d.count == 3
    # 顺序校验（辩论未结束时）
    d2 = Debate(DebateKind.INVESTMENT, 1)
    try:
        d2.record_statement("bear_researcher", "乱序发言")
        raise AssertionError("乱序发言应被拒绝")
    except ValueError:
        pass

    # 历史拼接格式与原 agents 一致
    d3 = Debate(DebateKind.INVESTMENT, 1)
    d3.record_statement("bull_researcher", "内容X")
    d3.record_statement("bear_researcher", "内容Y")
    assert d3.history_text() == "\n\n【看涨研究员 第1轮】:\n内容X\n\n【看跌研究员 第2轮】:\n内容Y"
    assert d3.side_history_text("bull_researcher") == "\n\n第1轮: 内容X"
    legacy = d3.to_legacy_investment_dict()
    assert legacy == {
        "history": "\n\n【看涨研究员 第1轮】:\n内容X\n\n【看跌研究员 第2轮】:\n内容Y",
        "bull_history": "\n\n第1轮: 内容X",
        "bear_history": "\n\n第2轮: 内容Y",
        "current_response": "内容Y",
        "count": 2,
    }
    print("DEBATE_RECORDING_OK")


def test_session_aggregate_rules():
    policy = DebatePolicy(invest_rounds=1, risk_rounds=1)
    enabled = frozenset({"company_overview_analyst", "market_analyst", "bull_researcher",
                         "bear_researcher", "research_manager", "trader",
                         "aggressive_risk_analyst", "safe_risk_analyst",
                         "neutral_risk_analyst", "risk_manager"})
    s = AnalysisSession(query="测试", enabled_agents=enabled, debate_policy=policy)

    # PENDING 状态不能提交报告
    try:
        s.record_analyst_report("market_analyst", "报告")
        raise AssertionError("PENDING 状态应拒绝提交")
    except ValueError:
        pass

    s.start()
    assert s.status is SessionStatus.RUNNING
    assert s.is_agent_enabled("market_analyst")
    assert not s.is_agent_enabled("sentiment_analyst")  # 未启用

    # 公司概述
    s.record_company_overview(report="概述报告", details="公司详情")
    assert s.company_details == "公司详情"

    # 禁用的分析师不能提交
    try:
        s.record_analyst_report("sentiment_analyst", "不该出现的报告")
        raise AssertionError("禁用分析师提交应被拒绝")
    except ValueError:
        pass

    # 非分析师不能用此方法
    try:
        s.record_analyst_report("risk_manager", "x")
        raise AssertionError("非分析师提交应被拒绝")
    except ValueError:
        pass

    s.record_analyst_report("market_analyst", "市场报告")
    s.record_investment_plan("投资计划")
    s.record_trader_plan("交易计划")
    decision = s.record_final_decision("最终决策内容")
    assert s.status is SessionStatus.COMPLETED
    assert s.final_decision is decision
    assert decision.content == "最终决策内容"

    # COMPLETED 后不能再产出
    try:
        s.record_trader_plan("迟到计划")
        raise AssertionError("COMPLETED 后应拒绝写入")
    except ValueError:
        pass
    print("SESSION_AGGREGATE_OK")


def test_legacy_export_shape():
    """导出字典的字段与原 AgentState 字段一致。"""
    # 原 AgentState 顶层字段（原版已退役，期望值内联——曾与原文件逐字段验证一致）
    expected_fields = {
        "user_query", "company_details", "company_overview_report", "market_report",
        "sentiment_report", "news_report", "fundamentals_report", "shareholder_report",
        "product_report", "investment_debate_state", "investment_plan",
        "trader_investment_plan", "risk_debate_state", "final_trade_decision",
        "mcp_tool_calls", "agent_execution_history", "errors", "warnings",
    }
    s = AnalysisSession(query="q", enabled_agents=frozenset(), debate_policy=DebatePolicy(1, 1))
    s.start()
    exported = set(s.to_legacy_state_dict().keys())
    assert exported == expected_fields, f"导出字段不一致: 多={exported - expected_fields} 少={expected_fields - exported}"

    # 初始辩论字典 = 原 run_analysis 的初始状态（原版已退役，期望值内联——
    # 曾与原 AgentState 实例化结果逐键验证一致）
    expected_inv = {"count": 0, "history": "", "bull_history": "", "bear_history": "", "current_response": ""}
    expected_risk = {"count": 0, "history": "", "aggressive_history": "", "safe_history": "", "neutral_history": "",
                     "current_aggressive_response": "", "current_safe_response": "", "current_neutral_response": ""}
    ddd_init = wp.build_initial_legacy_state("q")
    assert ddd_init["investment_debate_state"] == expected_inv
    assert ddd_init["risk_debate_state"] == expected_risk
    assert ddd_init["user_query"] == "q"
    print("LEGACY_EXPORT_OK")


def test_analyst_report_keys_match_agentstate():
    """报告字段名与原 AgentState 字段一致。"""
    expected_report_keys = {
        "market_report", "sentiment_report", "news_report",
        "fundamentals_report", "shareholder_report", "product_report",
    }
    assert set(ANALYST_REPORT_KEYS.values()) == expected_report_keys
    print("REPORT_KEYS_OK")


if __name__ == "__main__":
    test_debate_rules_parity()
    test_debate_statement_recording()
    test_session_aggregate_rules()
    test_legacy_export_shape()
    test_analyst_report_keys_match_agentstate()
    print("ALL_STAGE4A_TESTS_PASSED")
