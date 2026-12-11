# -*- coding: utf-8 -*-
"""阶段 1 冒烟测试: 应用层可导入、DTO 行为正确、CLI 可启动到参数解析。

不调用 LLM / MCP，不产生费用。
"""
import sys
import os
import subprocess

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)


def test_import_and_dto():
    from src.application.run_analysis_use_case import RunAnalysisUseCase
    from src.application.dto import AnalyzeStockCommand, AnalysisResultDto, WorkflowInfoDto

    r = AnalysisResultDto(state={"a": 1})
    assert r.get("a") == 1
    assert r.get("b", "x") == "x"
    assert r.get_list("c") == []
    assert r.get_list("a") == []  # 非 list 返回空列表

    c = AnalyzeStockCommand(query="q")
    assert c.active_agents is None
    assert c.investment_debate_rounds is None

    c2 = AnalyzeStockCommand(query="q", active_agents=("market_analyst",), investment_debate_rounds=2)
    assert c2.active_agents == ("market_analyst",)

    print("IMPORT_AND_DTO_OK")


def test_orchestrator_constructible():
    """验证转发链路: RunAnalysisUseCase 能构建原 WorkflowOrchestrator（含 LangGraph 图编译）。"""
    from src.application.run_analysis_use_case import RunAnalysisUseCase

    config = os.path.join(PROJECT_ROOT, "mcp_config.json")
    if not os.path.exists(config):
        config = os.path.join(PROJECT_ROOT, "mcp_config.json.example")
    uc = RunAnalysisUseCase(config)
    info = uc.get_workflow_info()
    assert info.agents_count == 15, f"expected 15 agents, got {info.agents_count}"
    assert info.mcp_total_tools >= 0
    print(f"ORCHESTRATOR_OK agents={info.agents_count} mcp_tools={info.mcp_total_tools} "
          f"debate_defaults=({info.max_debate_rounds},{info.max_risk_debate_rounds})")


def test_cli_version():
    """CLI 能跑通 --version 与 --help（不触发分析）。"""
    cli = os.path.join(PROJECT_ROOT, "src", "presentation", "cli", "main.py")
    env = dict(os.environ)
    env["PYTHONPATH"] = PROJECT_ROOT
    for flag in ["--version", "--help"]:
        p = subprocess.run([sys.executable, cli, flag], capture_output=True, text=True,
                           encoding="utf-8", errors="replace", env=env, cwd=PROJECT_ROOT)
        assert p.returncode == 0, f"{flag} failed: {p.stderr}"
    print("CLI_OK")


if __name__ == "__main__":
    test_import_and_dto()
    test_orchestrator_constructible()
    test_cli_version()
    print("ALL_STAGE1_TESTS_PASSED")
