# -*- coding: utf-8 -*-
"""M1 API 层测试: 全路由冒烟 + 分析任务生命周期（假用例注入，零费用）。

覆盖:
- /healthz、/api/status
- /api/sessions、/api/sessions/{id}（读真实黄金样本数据）
- /api/export md（真实导出）
- /api/analysis 提交 → 状态 → 取消/完成（注入假用例，秒级完成）
- 参数校验: 空查询 422、不存在任务 404、并发上限 429
"""
import os
import sys

# 测试专用队列: 与真实 Worker 消费的 ta.analysis 隔离
os.environ["TA_QUEUE_NAME"] = "ta.test.analysis"
# 本套件验证路由/任务生命周期，不验证认证；关闭认证以复用存量会话
os.environ["AUTH_ENABLED"] = "false"

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)
os.chdir(PROJECT_ROOT)

from fastapi.testclient import TestClient

from src.infrastructure.queue import rabbitmq
from src.presentation.api.main import app

client = TestClient(app)

GOLDEN_ID = "session_20261019_125352_466522_bc646c0f"


def test_healthz_and_status():
    r = client.get("/healthz")
    assert r.status_code == 200 and r.json()["status"] == "ok"

    r = client.get("/api/status")
    assert r.status_code == 200
    body = r.json()
    for key in ("mcp_enabled", "llm_model", "max_debate_rounds", "session_count", "max_concurrent"):
        assert key in body, f"/api/status 缺少字段 {key}"
    print("STATUS_OK")


def test_rag_status():
    r = client.get("/api/rag/status")
    assert r.status_code == 200
    body = r.json()
    for key in ("enabled", "agents", "embedding", "store"):
        assert key in body, f"/api/rag/status 缺少字段 {key}"
    assert isinstance(body["agents"], list)
    assert {"available", "chunks", "sessions", "collection"} <= set(body["store"].keys())
    assert {"provider", "dimension", "model_exists"} <= set(body["embedding"].keys())
    assert {"enabled", "hit", "miss", "hit_rate"} <= set(body["cache"].keys())
    # 只读探测：不加载模型
    assert body["embedding"]["loaded"] in (True, False)
    print("RAG_STATUS_OK")


def test_sessions():
    r = client.get("/api/sessions?limit=5")
    assert r.status_code == 200
    items = r.json()
    assert len(items) >= 1
    assert {"session_id", "query", "status", "progress"} <= set(items[0].keys())
    # 用列表返回的真实 session_id（不带 session_ 前缀）测详情
    real_id = items[0]["session_id"]
    r = client.get(f"/api/sessions/{real_id}")
    assert r.status_code == 200
    assert r.json()["session_id"] == real_id

    r = client.get("/api/sessions/not_exist")
    assert r.status_code == 404
    print("SESSIONS_OK")


def test_export_md():
    items = client.get("/api/sessions?limit=1").json()
    real_id = items[0]["session_id"]
    r = client.get(f"/api/export/{real_id}?fmt=md")
    assert r.status_code == 200
    assert "markdown" in r.headers["content-type"]
    print("EXPORT_MD_OK")


def test_analysis_submit_and_cancel():
    """M2 语义: 提交 → queued（消息入 RabbitMQ 队列）→ 取消 → cancelled。
    执行由 Worker 进程负责（完成路径见 test_m2_queue）。"""
    r = client.post("/api/analysis", json={"query": "API测试查询", "invest_rounds": 1, "risk_rounds": 1})
    assert r.status_code == 200
    task_id = r.json()["task_id"]

    body = client.get(f"/api/analysis/{task_id}").json()
    assert body["status"] == "queued", body

    # 真实 RabbitMQ: 队列中应有该任务的消息
    conn, ch = rabbitmq.consume_connection()
    method, props, msg_body = next(ch.consume(rabbitmq.QUEUE, inactivity_timeout=5))
    assert method is not None and rabbitmq.parse_message(msg_body) == task_id
    ch.basic_ack(method.delivery_tag)
    ch.close()
    conn.close()

    # 排队中的任务可直接取消
    assert client.post(f"/api/analysis/{task_id}/cancel").status_code == 200
    assert client.get(f"/api/analysis/{task_id}").json()["status"] == "cancelled"

    # 不存在的任务
    assert client.get("/api/analysis/nope").status_code == 404
    assert client.post("/api/analysis/nope/cancel").status_code == 404
    print("ANALYSIS_SUBMIT_CANCEL_OK")


def test_tasks_list():
    r = client.get("/api/tasks?limit=5")
    assert r.status_code == 200
    assert isinstance(r.json(), list)
    print("TASKS_LIST_OK")


def test_concurrency_limit_429():
    """并发上限限制 running: 预置运行中任务占满 → 提交 429。"""
    import uuid
    from src.infrastructure.persistence.task_repository import TaskRepository
    repo = TaskRepository()
    ids = [uuid.uuid4().hex[:12], uuid.uuid4().hex[:12]]
    for i in ids:
        repo.create(i, "占位", 1, 1)
        repo.mark_started(i)

    r = client.post("/api/analysis", json={"query": "任务三"})
    assert r.status_code == 429, r.json()

    # 清理占位
    for i in ids:
        repo.mark_finished(i, "cancelled")
    print("CONCURRENCY_429_OK")


if __name__ == "__main__":
    test_healthz_and_status()
    test_rag_status()
    test_sessions()
    test_export_md()
    test_analysis_submit_and_cancel()
    test_tasks_list()
    test_concurrency_limit_429()
    print("ALL_API_TESTS_PASSED")
