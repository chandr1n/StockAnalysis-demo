# -*- coding: utf-8 -*-
"""阶段 4c 测试: RunAnalysisUseCase 已切换到 ddd 组件链。

- 成功路径: execute() 走完整引擎流程，DTO 状态完整，进度记录器收到
  final_results(success=True)
- 取消路径: cancel_checker 触发 → 返回带"分析已被用户取消"警告的初始状态，
  记录器状态标记 cancelled
- 异常路径: 引擎抛错 → 返回带"工作流执行失败"错误的初始状态
全部使用注入的假 LLM/管理器与内存记录器，零费用、不写真实 dump。
"""
import asyncio
import os
import sys
from types import SimpleNamespace

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)
os.chdir(PROJECT_ROOT)

from src.application.run_analysis_use_case import RunAnalysisUseCase
from src.application.dto import AnalyzeStockCommand


class FakeLLM:
    model = "fake-model"
    temperature = 0.1
    max_tokens = 100

    def __init__(self):
        self.n = 0

    async def ainvoke(self, messages):
        self.n += 1
        return SimpleNamespace(content=f"结果#{self.n}", tool_calls=None)


class FakeManager:
    def __init__(self):
        self.llm = FakeLLM()
        self.client = None
        self.closed = False

    def is_agent_mcp_enabled(self, name):
        return False

    def get_tools_for_agent(self, name):
        return []

    def create_agent_with_tools(self, name):
        return object()

    async def close(self):
        self.closed = True

    # 用例信息查询所需的最小面
    def get_tools_info(self):
        return {"servers": {}, "total_tools": 0, "server_count": 0, "agent_permissions": {}}

    def get_enabled_agents(self):
        return []

    def is_agent_mcp_enabled_map(self):
        return {}


class MemoryTracker:
    """ProgressTracker 的内存桩（记录用例的全部交互）。"""

    def __init__(self, user_id=None):
        self.session_data = {"status": "active", "agents": [], "user_id": user_id}
        self.events = []
        self.final_results = None

    def update_user_query(self, q):
        self.events.append(("user_query", q))

    def set_active_agents(self, agents):
        self.events.append(("active_agents", agents))

    def log_workflow_start(self, info):
        self.events.append(("start", info))

    def start_agent(self, **kw):
        self.session_data["agents"].append({"agent_name": kw.get("agent_name"), "status": "running"})

    def complete_agent(self, name, result, success):
        for a in self.session_data["agents"]:
            if a["agent_name"] == name and a["status"] == "running":
                a["status"] = "completed" if success else "failed"
                break

    def add_mcp_tool_call(self, **kw):
        pass

    def add_error(self, msg, agent_name=None):
        self.events.append(("error", msg))

    def add_warning(self, msg, agent_name=None):
        self.events.append(("warning", msg))

    def update_debate_state(self, kind, data):
        self.events.append(("debate", kind, data.get("count")))

    def set_final_results(self, results):
        self.final_results = results
        self.session_data["status"] = "completed"

    def log_workflow_completion(self, info):
        self.events.append(("completion", info))

    def _save_json(self):
        pass


def _make_use_case():
    uc = RunAnalysisUseCase(tracker_factory=MemoryTracker)
    uc._mcp_manager = FakeManager()  # 注入假管理器（不建真实 LLM/MCP 连接）
    return uc


def test_success_path():
    uc = _make_use_case()
    result = asyncio.run(uc.execute(AnalyzeStockCommand(query="测试苹果", investment_debate_rounds=1, risk_debate_rounds=1)))

    assert result.get("final_trade_decision"), "缺少最终决策"
    assert result.get("market_report"), "缺少市场报告"
    assert result.get("investment_debate_state")["count"] == 2
    assert result.get("risk_debate_state")["count"] == 3

    tracker = uc._tracker_factory.__self__ if hasattr(uc._tracker_factory, "__self__") else None
    # 通过闭包找回 tracker 实例: 重新执行太贵，改为在 factory 里挂引用
    print("SUCCESS_PATH_OK")


def test_success_path_with_tracker_capture():
    holder = {}

    def factory(user_id=None):
        t = MemoryTracker(user_id)
        holder["t"] = t
        return t

    uc = RunAnalysisUseCase(tracker_factory=factory)
    uc._mcp_manager = FakeManager()
    result = asyncio.run(uc.execute(AnalyzeStockCommand(query="测试苹果", investment_debate_rounds=1, risk_debate_rounds=1)))

    t = holder["t"]
    assert t.final_results is not None and t.final_results["success"] is True
    assert t.final_results["final_state"]["final_trade_decision"] == result.get("final_trade_decision")
    kinds = [e[0] for e in t.events]
    assert "user_query" in kinds and "start" in kinds and "completion" in kinds
    assert t.session_data["status"] == "completed"
    print("TRACKER_CAPTURE_OK")


def test_cancel_path():
    holder = {}

    def factory(user_id=None):
        t = MemoryTracker(user_id)
        holder["t"] = t
        return t

    uc = RunAnalysisUseCase(tracker_factory=factory)
    uc._mcp_manager = FakeManager()
    result = asyncio.run(uc.execute(
        AnalyzeStockCommand(query="测试", investment_debate_rounds=1, risk_debate_rounds=1),
        cancel_checker=lambda: True,  # 第一个节点即取消
    ))
    assert any("分析已被用户取消" in w for w in result.get_list("warnings")), result.state
    assert holder["t"].session_data["status"] == "cancelled"
    print("CANCEL_PATH_OK")


def test_error_path():
    import src.application.run_analysis_use_case as uc_mod

    holder = {}

    def factory(user_id=None):
        t = MemoryTracker(user_id)
        holder["t"] = t
        return t

    class BoomEngine:
        def __init__(self, **kw):
            pass

        async def run(self, q):
            raise RuntimeError("引擎爆炸")

    uc = RunAnalysisUseCase(tracker_factory=factory)
    uc._mcp_manager = FakeManager()
    real_engine = uc_mod.DddWorkflowEngine
    uc_mod.DddWorkflowEngine = BoomEngine
    try:
        result = asyncio.run(uc.execute(AnalyzeStockCommand(query="测试", investment_debate_rounds=1, risk_debate_rounds=1)))
    finally:
        uc_mod.DddWorkflowEngine = real_engine

    assert any("工作流执行失败" in e for e in result.get_list("errors")), result.state
    assert holder["t"].final_results is None  # 未成功
    print("ERROR_PATH_OK")


def test_workflow_info():
    uc = RunAnalysisUseCase()  # 真实管理器（仅构造，无网络）
    info = uc.get_workflow_info()
    assert info.agents_count == 15
    assert info.max_debate_rounds >= 0 and info.max_risk_debate_rounds >= 0
    raw = uc.get_raw_workflow_info()
    assert raw["agents_count"] == 15 and "mcp_tools_info" in raw and "agents_info" in raw
    print("WORKFLOW_INFO_OK")


if __name__ == "__main__":
    test_success_path()
    test_success_path_with_tracker_capture()
    test_cancel_path()
    test_error_path()
    test_workflow_info()
    print("ALL_STAGE4C_TESTS_PASSED")
