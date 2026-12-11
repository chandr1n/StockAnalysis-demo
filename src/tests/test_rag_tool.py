# -*- coding: utf-8 -*-
"""R3 测试: RAG 工具注册与绑定（无需真实 LLM / MCP / Milvus）。

验证:
- 仅 RAG_AGENTS 名单内智能体拿到工具；总开关关闭时谁都没有
- 工具名/参数 schema 符合约定；检索失败降级为提示文本
- MCP 关闭/未授权时，RAG 工具仍会与 MCP 工具合并返回
- AgentExecutor 在有工具（即使 MCP 禁用）时走带工具的智能体分支
"""
import asyncio
import os
import sys
from types import SimpleNamespace

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)
os.chdir(PROJECT_ROOT)


def _set_rag(enabled: bool):
    os.environ["RAG_ENABLED"] = "true" if enabled else "false"
    os.environ.pop("RAG_AGENTS", None)


def test_rag_tool_registration():
    from src.infrastructure.rag.tool import get_rag_tools, search_historical_analyses
    assert search_historical_analyses.name == "search_historical_analyses"
    assert set(search_historical_analyses.args) == {"query", "ticker", "top_k"}

    _set_rag(True)
    assert len(get_rag_tools("market_analyst")) == 1
    assert len(get_rag_tools("fundamentals_analyst")) == 1
    assert get_rag_tools("trader") == []            # 研究员/交易员不开放
    assert get_rag_tools("bull_researcher") == []

    _set_rag(False)
    assert get_rag_tools("market_analyst") == []
    print("RAG_TOOL_REGISTRATION_OK")


def test_tool_output_and_degrade():
    import src.infrastructure.rag.tool as rag_tool

    _set_rag(True)

    class FakeRetriever:
        def search(self, query, ticker="", top_k=None):
            assert query == "茅台"
            assert ticker == "600519"               # 600519.SH 已归一化
            assert top_k == 3
            return [{"score": 0.9, "text": "历史结论",
                     "agent_name": "market_analyst", "report_date": "2026-10-20"}]

        def format_results(self, hits):
            return "FORMATTED:" + hits[0]["text"]

    old = rag_tool._retriever_factory
    rag_tool.set_retriever_factory(lambda: FakeRetriever())
    try:
        out = rag_tool.search_historical_analyses.invoke(
            {"query": "茅台", "ticker": "600519.SH", "top_k": 3})
        assert out == "FORMATTED:历史结论", out
    finally:
        rag_tool.set_retriever_factory(old)

    # 检索异常 → 提示文本（不抛异常）
    rag_tool.set_retriever_factory(lambda: (_ for _ in ()).throw(RuntimeError("Milvus 未启动")))
    try:
        out = rag_tool.search_historical_analyses.invoke({"query": "茅台"})
        assert "暂不可用" in out, out
    finally:
        rag_tool.set_retriever_factory(old)
        _set_rag(False)
    print("RAG_TOOL_OUTPUT_OK")


def test_mcp_manager_merges_rag_tools():
    from src.infrastructure.mcp.manager import MCPManager

    mgr = MCPManager.__new__(MCPManager)
    mgr.agent_permissions = {"market_analyst": True, "trader": False}
    mgr.client = object()
    mgr.tools = [SimpleNamespace(name="tushare_market_tool")]
    mgr.tools_by_server = {}

    _set_rag(True)
    names = [t.name for t in mgr.get_tools_for_agent("market_analyst")]
    assert "tushare_market_tool" in names
    assert "search_historical_analyses" in names

    # MCP 未授权 + 不在 RAG 名单 → 无工具
    assert mgr.get_tools_for_agent("trader") == []

    # MCP 连接未就绪（client=None）时，分析师仍能拿到 RAG 工具
    mgr.client = None
    mgr.tools = []
    names = [t.name for t in mgr.get_tools_for_agent("market_analyst")]
    assert names == ["search_historical_analyses"], names
    _set_rag(False)
    print("MCP_MANAGER_MERGE_OK")


class FakeLLM:
    model = "fake-model"
    temperature = 0.0
    max_tokens = 100

    def __init__(self):
        self.calls = 0

    async def ainvoke(self, messages):
        self.calls += 1
        return SimpleNamespace(content="无工具结果", tool_calls=None)


class FakeAgent:
    def __init__(self, messages=None):
        self.called = False
        self._messages = messages or [SimpleNamespace(content="RAG 报告")]

    async def ainvoke(self, payload):
        self.called = True
        return {"messages": self._messages}


class FakeManager:
    def __init__(self, tools, messages=None):
        self.llm = FakeLLM()
        self.client = None
        self._tools = tools
        self.agent_obj = FakeAgent(messages)

    def is_agent_mcp_enabled(self, agent_name):
        return False        # MCP 关闭

    def get_tools_for_agent(self, agent_name):
        return list(self._tools)

    def create_agent_with_tools(self, agent_name):
        return self.agent_obj


def test_executor_uses_rag_when_mcp_disabled():
    from src.infrastructure.llm.agent_executor import AgentExecutor
    from src.infrastructure.rag.tool import search_historical_analyses

    fake = FakeManager([search_historical_analyses])
    executor = AgentExecutor("market_analyst", fake,
                             system_prompt_fn=lambda state: "系统提示")
    state = {"user_query": "分析贵州茅台", "company_details": "600519.SH"}
    result = asyncio.run(executor.call_llm_with_context(state, "开始分析"))
    assert fake.agent_obj.called, "有工具时应走智能体分支"
    assert fake.llm.calls == 0, "不应回退到无工具 LLM"
    assert result == "RAG 报告", result
    # 7.4: 一次调用只记一条执行；RAG 不计为 MCP 使用
    hist = state.get("agent_execution_history") or []
    assert len(hist) == 1, hist
    assert hist[0]["mcp_used"] is False, hist

    # 无工具时仍走原有直连 LLM 分支（行为不变）
    fake2 = FakeManager([])
    executor2 = AgentExecutor("market_analyst", fake2,
                              system_prompt_fn=lambda state: "系统提示")
    state2 = {"user_query": "分析贵州茅台"}
    result2 = asyncio.run(executor2.call_llm_with_context(state2, "开始分析"))
    assert not fake2.agent_obj.called
    assert fake2.llm.calls == 1
    assert result2 == "无工具结果"
    assert len(state2.get("agent_execution_history") or []) == 1, state2
    print("EXECUTOR_RAG_BINDING_OK")


def test_tool_calls_recorded_once():
    """7.4: 每个 tool_call_id 只记一条，不再随结果消息重复累加。"""
    from src.infrastructure.llm.agent_executor import AgentExecutor
    from src.infrastructure.rag.tool import search_historical_analyses

    messages = [
        SimpleNamespace(content="", tool_calls=[
            {"name": "search_historical_analyses", "args": {"query": "a"}, "id": "id1"}]),
        SimpleNamespace(content="结果1", tool_call_id="id1"),
        SimpleNamespace(content="", tool_calls=[
            {"name": "search_historical_analyses", "args": {"query": "b"}, "id": "id2"}]),
        SimpleNamespace(content="结果2", tool_call_id="id2"),
        SimpleNamespace(content="最终报告"),
    ]

    class Tracker:
        def __init__(self):
            self.calls = []

        def add_mcp_tool_call(self, **kwargs):
            self.calls.append(kwargs)

    fake = FakeManager([search_historical_analyses], messages=messages)
    executor = AgentExecutor("market_analyst", fake,
                             system_prompt_fn=lambda state: "系统提示")
    state = {"user_query": "分析贵州茅台"}
    tracker = Tracker()
    result = asyncio.run(executor.call_llm_with_context(
        state, "开始分析", progress_tracker=tracker))
    assert result == "最终报告", result
    assert len(state["mcp_tool_calls"]) == 2, state["mcp_tool_calls"]
    assert len(tracker.calls) == 2, tracker.calls
    assert len(state["agent_execution_history"]) == 1
    print("TOOL_CALL_DEDUP_OK")


if __name__ == "__main__":
    test_rag_tool_registration()
    test_tool_output_and_degrade()
    test_mcp_manager_merges_rag_tools()
    test_executor_uses_rag_when_mcp_disabled()
    test_tool_calls_recorded_once()
    print("ALL_RAG_TOOL_TESTS_PASSED")
