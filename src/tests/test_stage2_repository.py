# -*- coding: utf-8 -*-
"""阶段 2 测试: JSON 仓储兼容性 + 查询服务行为。

- 能无损读取原项目 data/dump/ 全部会话
- 黄金样本可读、关键字段齐全
- 仓储写出的文件与原格式兼容（可被 json 直接解析、字段结构一致）
- 状态推断规则与原 web_app 逻辑一致
- Web（AppTest）重构后无回归
不调用 LLM / MCP，不产生费用。
"""
import sys
import os
import json
import shutil
import tempfile
from datetime import datetime

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)

DUMP_DIR = os.path.join(PROJECT_ROOT, "data", "dump")


def test_repo_reads_all_original_dumps():
    from src.infrastructure.persistence.json_session_repository import JsonSessionRepository

    repo = JsonSessionRepository(DUMP_DIR)
    originals = [f for f in os.listdir(DUMP_DIR) if f.startswith("session_") and f.endswith(".json")]
    # 与原 web_app 行为一致: 解析失败的文件静默跳过
    # （data/dump 中 session_20250807_143228.json 为损坏 JSON，原代码同样跳过）
    readable = 0
    for f in originals:
        try:
            with open(os.path.join(DUMP_DIR, f), encoding="utf-8") as fh:
                json.load(fh)
            readable += 1
        except Exception:
            pass
    summaries = repo.list_sessions()
    assert len(summaries) == readable, f"应读取{readable}个会话，实际{len(summaries)}"

    # 排序: 最新在前
    mtimes = [s.mtime for s in summaries]
    assert mtimes == sorted(mtimes, reverse=True), "摘要应按修改时间降序"

    # 字段齐全
    s = summaries[0]
    for field in ("path", "session_id", "user_query", "status", "derived_status",
                  "completed_agents", "total_agents", "progress", "created_at", "mtime"):
        assert hasattr(s, field), f"SessionSummary 缺字段 {field}"
    print(f"READ_ALL_OK ({len(summaries)} sessions)")


def test_golden_samples_readable():
    from src.application.session_query_service import get_session_query_service

    svc = get_session_query_service(DUMP_DIR)
    golden = [
        "session_20261019_112310_477171_ec4773e6.json",
        "session_20261019_125352_466522_bc646c0f.json",
        "session_20261019_144152_112326_fc69b9d7.json",
    ]
    for name in golden:
        path = os.path.join(DUMP_DIR, name)
        data = svc.load_session(path)
        assert data is not None, f"黄金样本读取失败: {name}"
        for key in ("session_id", "created_at", "status", "user_query", "agents", "final_results"):
            assert key in data, f"黄金样本缺字段 {key}: {name}"
    # 完成会话过滤
    completed = svc.list_completed_sessions()
    assert all(s.status == "completed" for s in completed)
    assert len(completed) >= 3
    print(f"GOLDEN_OK (completed={len(completed)})")


def test_write_compat_and_status_rules():
    from src.infrastructure.persistence.json_session_repository import JsonSessionRepository

    tmp = tempfile.mkdtemp(prefix="ddd_repo_test_")
    try:
        repo = JsonSessionRepository(tmp)
        base = {
            "session_id": "test0001",
            "created_at": datetime.now().isoformat(),
            "updated_at": datetime.now().isoformat(),
            "status": "completed",
            "user_query": "测试查询",
            "active_agents": [f"a{i}" for i in range(15)],
            "agents": [{"agent_name": f"a{i}", "status": "completed", "result": "r"} for i in range(15)],
            "final_results": {"final_state": {}},
        }

        # 写入 → 读回一致
        path = repo.save_session(base)
        read_back = json.load(open(path, encoding="utf-8"))
        assert read_back == base, "写读不一致"

        summaries = repo.list_sessions()
        assert len(summaries) == 1 and summaries[0].derived_status == "completed"

        # 状态推断规则（与原 web_app 一致，注意 completed_agents>=total 优先于 cancelled）:
        def write_status(name, status, agents, active=15):
            d = dict(base)
            d["session_id"] = name
            d["status"] = status
            d["agents"] = agents
            d["active_agents"] = [f"a{i}" for i in range(active)]
            repo.save_session(d)

        partial = [{"agent_name": "x", "status": "completed"}] * 3
        # raw=cancelled 且未完成 → cancelled（3 < 15，不触发 completed 优先规则）
        write_status("test0002", "cancelled", partial)
        # 有 running 智能体 → running
        write_status("test0003", "active",
                     [{"agent_name": "x", "status": "completed"}] * 3 + [{"agent_name": "y", "status": "running"}])
        # 无 running、未完成 → running
        write_status("test0004", "active", [{"agent_name": "x", "status": "completed"}] * 3)
        # 未知状态且无 agents → 原始值
        write_status("test0005", "weird", [])

        by_id = {s.session_id: s for s in repo.list_sessions()}
        assert by_id["test0002"].derived_status == "cancelled"
        assert by_id["test0003"].derived_status == "running"
        assert by_id["test0004"].derived_status == "running"
        assert by_id["test0005"].derived_status == "weird"
        print("WRITE_COMPAT_AND_STATUS_RULES_OK")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def test_load_session_by_id():
    """7.4/R2: 按 ID 加载（列表缓存/可见性异常时的兜底）。"""
    from src.application.session_query_service import SessionQueryService
    from src.infrastructure.persistence.json_session_repository import JsonSessionRepository

    tmp = tempfile.mkdtemp()
    try:
        repo = JsonSessionRepository(tmp)
        repo.save_session({"session_id": "abc123", "status": "completed",
                           "agents": [{"agent_name": "x", "status": "completed", "result": "r"}]})
        svc = SessionQueryService(repo, cache_prefix=f"test:id:{os.getpid()}")
        data = svc.load_session_by_id("abc123")
        assert data and data["session_id"] == "abc123", data
        assert svc.load_session_by_id("missing") is None
        print("LOAD_BY_ID_OK")
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# 前端冒烟测试已归并至 test_app_simple.py（前端为 HTTP 客户端版，需配合 API 运行）


if __name__ == "__main__":
    test_repo_reads_all_original_dumps()
    test_golden_samples_readable()
    test_write_compat_and_status_rules()
    test_load_session_by_id()
    print("ALL_STAGE2_TESTS_PASSED")
