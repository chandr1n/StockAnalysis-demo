# -*- coding: utf-8 -*-
"""M2 测试: RabbitMQ 任务队列 + Worker 执行器。

- 任务服务: 提交入库+发消息、查询、取消、并发上限 429
- RabbitMQ 往返: publish → 消费 → 解析
- Worker 处理: 注入假用例，完成/取消两路径（本机无 Redis/无影响，需 RabbitMQ 运行）
零 LLM 费用。
"""
import asyncio
import os
import sys
import tempfile

# 测试专用队列: 与真实 Worker 消费的 ta.analysis 隔离
os.environ["TA_QUEUE_NAME"] = "ta.test.analysis"

PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
sys.path.insert(0, PROJECT_ROOT)

from src.application.task_service import TaskService
from src.infrastructure.persistence.task_repository import TaskRepository
from src.infrastructure.queue import rabbitmq


class FakeUseCase:
    """可编程假用例: 模拟执行与取消响应，并经 progress_tracker 上报进度。"""

    cancel_flag = False

    async def execute(self, command, cancel_checker=None, progress_tracker=None):
        # 模拟两个节点间的取消检查
        if cancel_checker and cancel_checker():
            raise asyncio.CancelledError()
        # 模拟智能体执行并上报进度（验证 7.1 细粒度回写）
        if progress_tracker:
            progress_tracker.start_agent("market_analyst", "分析")
            progress_tracker.complete_agent("market_analyst", "报告", True)
        from src.application.dto import AnalysisResultDto
        return AnalysisResultDto(state={
            "user_query": command.query,
            "final_trade_decision": "假决策",
        })

    async def close(self):
        pass


def make_service(tmp: str, publish_log: list):
    repo = TaskRepository(db_path=os.path.join(tmp, "tasks.db"))
    svc = TaskService(repo=repo, publish=lambda tid: publish_log.append(tid), max_concurrent=2)
    return repo, svc


def test_submit_and_rabbitmq_roundtrip(tmp: str):
    publish_log = []
    repo, svc = make_service(tmp, publish_log)

    task = svc.submit("测试查询", 1, 1)
    assert task["status"] == "queued"
    assert publish_log == [task["task_id"]], "提交应投递消息"

    # 真实 RabbitMQ 往返: publish → consume → parse
    rabbitmq.publish_task(task["task_id"])
    conn, ch = rabbitmq.consume_connection()
    method, props, body = next(ch.consume(rabbitmq.QUEUE, inactivity_timeout=5))
    assert method is not None, "队列中应有消息"
    assert rabbitmq.parse_message(body) == task["task_id"]
    ch.basic_ack(method.delivery_tag)
    ch.close()
    conn.close()
    print("SUBMIT_AND_ROUNDTRIP_OK")


def test_worker_completes_task(tmp: str):
    from src.infrastructure.execution import worker as worker_mod

    repo = TaskRepository(db_path=os.path.join(tmp, "tasks.db"))
    worker_mod.set_use_case_factory(lambda: FakeUseCase())
    worker_mod._repo = repo

    task = repo.create("wtask1", "测试查询", 1, 1)
    worker_mod.handle_message(repo, task["task_id"])

    done = repo.get(task["task_id"])
    assert done["status"] == "completed", done
    assert done["finished_at"]
    # 终态 progress 为完成文案（运行中的智能体级回写见下方单测）
    assert "分析完成" in done["progress"], done
    print("WORKER_COMPLETE_OK (progress =", repr(done["progress"]), ")")


def test_worker_cancel_path(tmp: str):
    from src.infrastructure.execution import worker as worker_mod

    repo = TaskRepository(db_path=os.path.join(tmp, "tasks.db"))
    worker_mod.set_use_case_factory(lambda: FakeUseCase())

    task = repo.create("wtask2", "测试查询", 1, 1)
    # 提交后立即置取消 → execute 内 cancel_checker 命中
    repo.request_cancel(task["task_id"])
    worker_mod.handle_message(repo, task["task_id"])

    done = repo.get(task["task_id"])
    assert done["status"] == "cancelled", done
    print("WORKER_CANCEL_OK")


def test_concurrency_limit(tmp: str):
    """并发上限限制 running 数; queued 排队不占额度。"""
    publish_log = []
    repo, svc = make_service(tmp, publish_log)

    # 模拟两个任务正在运行
    for i in ("r1", "r2"):
        repo.create(i, f"运行中{i}", 1, 1)
        repo.mark_started(i)
    assert repo.count_running() == 2

    try:
        svc.submit("任务三", 1, 1)
        raise AssertionError("运行中满额应拒绝提交")
    except RuntimeError:
        pass

    # queued 不占额度: 排队任务存在时仍可提交（假设有 worker 会空闲）
    repo.mark_finished("r1", "completed")
    svc.submit("任务四", 1, 1)  # 应成功
    print("CONCURRENCY_LIMIT_OK")


def test_task_list():
    repo = TaskRepository()  # 真实库
    tasks = repo.list(5)
    assert isinstance(tasks, list)
    print(f"TASK_LIST_OK ({len(tasks)} tasks)")





def test_notifying_progress_tracker():
    """7.1: 智能体级进度回写单测（回调文案序列）。"""
    from src.infrastructure.execution.worker import NotifyingProgressTracker

    events = []
    tracker = NotifyingProgressTracker(progress_callback=events.append)
    tracker.start_agent("market_analyst", "分析")
    tracker.complete_agent("market_analyst", "报告", True)
    tracker.start_agent("trader", "制定计划")
    tracker.complete_agent("trader", "计划", True)

    assert len(events) == 4, events
    assert "市场分析师 运行中" in events[0] and "0/15" in events[0], events[0]
    assert "市场分析师 ✅" in events[1] and "1/15" in events[1], events[1]
    assert "交易员 运行中" in events[2] and "1/15" in events[2], events[2]
    assert "交易员 ✅" in events[3] and "2/15" in events[3], events[3]
    print("NOTIFYING_TRACKER_OK", events[:2])


if __name__ == "__main__":
    tmp = tempfile.mkdtemp(prefix="ta_m2_")
    test_submit_and_rabbitmq_roundtrip(tmp)
    test_worker_completes_task(tmp)
    test_worker_cancel_path(tmp)
    test_concurrency_limit(tmp)
    test_notifying_progress_tracker()
    test_task_list()
    print("ALL_M2_TESTS_PASSED")
