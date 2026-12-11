# -*- coding: utf-8 -*-
"""M3 测试: MySQL 会话仓储。

前提: .env 配置好 MYSQL_* 连接信息（密码）。连接失败时测试明确提示。
覆盖:
- 表/库自动创建
- save → list → load → delete 往返（字段与 JSON 仓储语义一致）
- 与 JSON 仓储的行为一致性（同一会话数据两种后端的摘要对齐）
"""
import json
import os
import sys
import uuid

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)
os.chdir(PROJECT_ROOT)

from dotenv import load_dotenv
load_dotenv()

from src.infrastructure.persistence.mysql_session_repository import (
    MysqlSessionRepository,
)


def _sample(session_id: str, status: str = "completed", n_agents: int = 15) -> dict:
    return {
        "session_id": session_id,
        "created_at": "2026-10-20T12:00:00",
        "updated_at": "2026-10-20T12:30:00",
        "status": status,
        "user_query": "分析贵州茅台股票",
        "active_agents": [f"a{i}" for i in range(n_agents)],
        "agents": [{"agent_name": f"a{i}", "status": status,
                    "start_time": "2026-10-20T12:00:00",
                    "end_time": "2026-10-20T12:10:00",
                    "result": f"结果{i}"} for i in range(n_agents)],
        "final_results": {"final_state": {"final_trade_decision": "持有"}},
        "mcp_calls": [
            {"agent_name": "market_analyst", "tool_name": "call_tool",
             "tool_args": {"query": "茅台行情"}, "tool_result": "行情数据" * 100,
             "timestamp": "2026-10-20T12:01:00"},
            {"agent_name": "news_analyst", "tool_name": "search_tool",
             "tool_args": {"query": "茅台新闻"}, "tool_result": "新闻内容",
             "timestamp": "2026-10-20T12:02:00"},
        ],
        "stages": [{"stage_name": "s1"}],
        "errors": [],
    }


def main():
    repo = MysqlSessionRepository()
    print("MYSQL_CONNECT_OK (库/表已就绪)")

    sid = f"m3test_{uuid.uuid4().hex[:8]}"
    try:
        # 写 → 读往返
        repo.save_session(_sample(sid))
        loaded = repo.load_session(sid)
        assert loaded and loaded["user_query"] == "分析贵州茅台股票"
        assert len(loaded["agents"]) == 15
        # mcp_calls 拆表往返
        assert len(loaded["mcp_calls"]) == 2, loaded.get("mcp_calls")
        assert loaded["mcp_calls"][0]["tool_result"] == "行情数据" * 100
        assert loaded["mcp_calls"][1]["tool_name"] == "search_tool"
        assert loaded["stages"] == [{"stage_name": "s1"}]  # extra 兜底键不丢
        print("ROUNDTRIP_OK")

        # 列表与摘要
        summaries = repo.list_sessions()
        mine = [s for s in summaries if s.session_id == sid]
        assert len(mine) == 1
        s = mine[0]
        assert s.status == "completed"
        assert s.completed_agents == 15 and s.total_agents == 15
        assert abs(s.progress - 100) < 0.01
        print("SUMMARY_OK")

        # 与 JSON 仓储行为一致性: 同一数据两种后端的关键摘要字段
        from src.infrastructure.persistence.json_session_repository import (
            JsonSessionRepository,
        )
        import tempfile
        tmp = tempfile.mkdtemp(prefix="ta_m3_")
        jrepo = JsonSessionRepository(tmp)
        jrepo.save_session(_sample(sid + "j"))
        js = jrepo.list_sessions()[0]
        assert js.status == s.status and js.completed_agents == s.completed_agents
        print("PARITY_WITH_JSON_OK")

        # 删除
        assert repo.delete_session(sid)
        assert repo.load_session(sid) is None
        jrepo.delete_session(sid + "j")
        print("DELETE_OK")
    finally:
        pass

    print("ALL_M3_TESTS_PASSED")


if __name__ == "__main__":
    main()
