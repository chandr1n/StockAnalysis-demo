#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""分析执行器: 独立进程，从 RabbitMQ 消费任务并执行（M2）。

用法:
    python -m src.infrastructure.execution.worker               # 1 并发
    python -m src.infrastructure.execution.worker --concurrency 3   # 3 并发线程
    python -m src.infrastructure.execution.worker --once        # 处理一条后退出（测试）

说明:
- 每个并发线程持独立的 RabbitMQ 连接（pika 连接不可跨线程）
- prefetch=1 公平分发; basic_ack 在任务终态回写后执行（处理崩溃重投）
- 取消: cancel_checker 查任务表 cancel_requested（API 置位），在智能体
  节点间生效——复用现有协作式取消机制
- 用例工厂可替换（tests 注入假实现）
"""

import argparse
import asyncio
import json
import os
import sys
import threading
from typing import Any, Callable, Optional

_PROJECT_ROOT = os.path.dirname(os.path.dirname(os.path.dirname(os.path.dirname(os.path.abspath(__file__)))))
if _PROJECT_ROOT not in sys.path:
    sys.path.insert(0, _PROJECT_ROOT)

# Windows 控制台 GBK 兼容（业务打印含 emoji）
for _stream in (sys.stdout, sys.stderr):
    try:
        if _stream and getattr(_stream, "encoding", "utf-8").lower() not in ("utf-8", "utf8"):
            _stream.reconfigure(encoding="utf-8", errors="replace")
    except Exception:
        pass

from dotenv import load_dotenv  # noqa: E402

load_dotenv()

from src.application.dto import AnalyzeStockCommand  # noqa: E402
from src.infrastructure.persistence.task_repository import TaskRepository  # noqa: E402
from src.infrastructure.persistence.progress_tracker import ProgressTracker  # noqa: E402
from src.infrastructure.queue import rabbitmq  # noqa: E402

# 智能体显示名（进度文案用）
AGENT_DISPLAY = {
    "company_overview_analyst": "公司概述分析师", "market_analyst": "市场分析师",
    "sentiment_analyst": "情绪分析师", "news_analyst": "新闻分析师",
    "fundamentals_analyst": "基本面分析师", "shareholder_analyst": "股东分析师",
    "product_analyst": "产品分析师", "bull_researcher": "看涨研究员",
    "bear_researcher": "看跌研究员", "research_manager": "研究经理",
    "trader": "交易员", "aggressive_risk_analyst": "激进风险分析师",
    "safe_risk_analyst": "保守风险分析师", "neutral_risk_analyst": "中性风险分析师",
    "risk_manager": "风险经理",
}


class NotifyingProgressTracker(ProgressTracker):
    """带任务表回写 + MySQL 镜像的进度跟踪器（观察者子类，原 ProgressTracker 不动）。

    每次保存（_save_json，含智能体开始/完成/最终结果）时:
    ① 原有 JSON 写入（data/dump/，与原项目互通，实时进度数据源）
    ② MySQL 镜像 UPSERT（SESSION_STORE=mysql 时前端从库中可见实时进度）
    ③ 人读进度文案回调 → Worker → UPDATE tasks.progress
    ②③失败静默吞掉，不影响分析。
    """

    def __init__(self, progress_callback, **kwargs):
        super().__init__(**kwargs)
        self._cb = progress_callback
        self._total = 15
        self._done = 0
        self._mysql_repo = None
        try:
            from src.infrastructure.persistence.mysql_session_repository import (
                MysqlSessionRepository,
            )
            self._mysql_repo = MysqlSessionRepository()
        except Exception:
            self._mysql_repo = None

    def _save_json(self):
        super()._save_json()
        # MySQL 镜像（运行中也可从数据库轮询实时进度）
        if self._mysql_repo is not None:
            try:
                self._mysql_repo.save_session(self.session_data)
            except Exception:
                pass

    def _notify(self, text: str):
        try:
            self._cb(text)
        except Exception:
            pass

    def start_agent(self, agent_name: str, action: str = "", **kwargs):
        super().start_agent(agent_name, action)
        display = AGENT_DISPLAY.get(agent_name, agent_name)
        self._notify(f"进度 {self._done}/{self._total}：{display} 运行中")

    def complete_agent(self, agent_name: str, result: str = "", success: bool = True):
        super().complete_agent(agent_name, result, success)
        self._done += 1
        display = AGENT_DISPLAY.get(agent_name, agent_name)
        mark = "✅" if success else "❌"
        self._notify(f"进度 {self._done}/{self._total}：{display} {mark}")

    def set_final_results(self, results):
        super().set_final_results(results)
        self._notify("分析完成")

# 可替换的用例工厂（测试注入假实现）
_use_case_factory: Callable[[], Any] = lambda: _default_use_case_factory()


def _default_use_case_factory():
    from src.application.run_analysis_use_case import RunAnalysisUseCase
    return RunAnalysisUseCase()


def set_use_case_factory(factory: Callable[[], Any]) -> None:
    global _use_case_factory
    _use_case_factory = factory


# ===== 常驻事件循环（关键修复） =====
# openai/langchain 的全局异步资源会绑定进程内第一个事件循环:
# 1) 循环随 asyncio.run 关闭后，后续任何 LLM 调用报 "Event loop is closed"
#    （同一进程第二个任务必失败）
# 2) 进程内多个事件循环并发时，全局 asyncio 原语报
#    "bound to a different event loop"
# 解法: 进程级唯一常驻循环（run_forever），所有任务（无论哪个消费线程
# 领取）都作为协程提交到它上并发执行——单循环多协程正是 asyncio 的
# 并发设计；IO 密集的 LLM 调用不受单循环限制。
_loop: Optional[asyncio.AbstractEventLoop] = None
_loop_lock = threading.Lock()


def _shared_loop() -> asyncio.AbstractEventLoop:
    global _loop
    with _loop_lock:
        if _loop is None or _loop.is_closed():
            _loop = asyncio.new_event_loop()
            threading.Thread(target=_loop.run_forever, daemon=True,
                             name="worker-event-loop").start()
        return _loop


def run_coro(coro: Any) -> Any:
    """把任务协程提交到进程唯一的常驻循环上执行并等待结果。"""
    return asyncio.run_coroutine_threadsafe(coro, _shared_loop()).result(timeout=None)


def handle_message(repo: TaskRepository, task_id: str) -> None:
    """处理一条任务消息: 领取 → 执行 → 回写终态。"""
    task = repo.get(task_id)
    if not task or task["status"] != "queued":
        print(f"[worker] 跳过任务 {task_id}（不存在/已取消/非 queued）")
        return

    repo.mark_started(task_id)
    repo.update_fields(task_id, progress="初始化…")
    print(f"[worker] ▶ 开始任务 {task_id}: {task['query']}")

    def cancel_checker():
        return repo.is_cancel_requested(task_id)

    session_id = None

    # 细粒度进度回写: 智能体级事件 → 任务表 progress（7.1）
    def on_progress(text: str):
        repo.update_fields(task_id, progress=text)

    try:
        tracker = NotifyingProgressTracker(
            progress_callback=on_progress, user_id=task.get("user_id"))
        use_case = _use_case_factory()
        command = AnalyzeStockCommand(
            query=task["query"],
            investment_debate_rounds=task["invest_rounds"],
            risk_debate_rounds=task["risk_rounds"],
            user_id=task.get("user_id"),
        )
        result = run_coro(use_case.execute(
            command, cancel_checker=cancel_checker, progress_tracker=tracker))

        if cancel_checker():
            repo.mark_finished(task_id, "cancelled")
        else:
            # 优先用本任务自己的会话 ID（并发下不能再取「全局最新会话」）
            session_id = getattr(tracker, "session_id", None) or _latest_session_id()
            repo.mark_finished(task_id, "completed", session_id=session_id)
            decision = result.get("final_trade_decision", "")
            repo.update_fields(task_id, progress=f"分析完成，最终决策 {len(decision)} 字")
            print(f"[worker] ✅ 任务 {task_id} 完成")
            # RAG 自动摄取（失败不影响任务终态）
            _maybe_ingest_rag(session_id)

    except asyncio.CancelledError:
        repo.mark_finished(task_id, "cancelled")
        print(f"[worker] ⏹️ 任务 {task_id} 已取消")
    except Exception as e:  # noqa: BLE001
        if cancel_checker():
            repo.mark_finished(task_id, "cancelled")
        else:
            repo.mark_finished(task_id, "failed", error=str(e))
            print(f"[worker] ❌ 任务 {task_id} 失败: {e}")


def _latest_session_id() -> Optional[str]:
    """取最新会话 ID（结果会话由 use case 写入 data/dump）。"""
    from src.application.session_query_service import get_session_query_service
    sessions = get_session_query_service().list_sessions()
    return sessions[0].session_id if sessions else None


def _maybe_ingest_rag(session_id: Optional[str]) -> None:
    """任务完成后自动摄取到 RAG（RAG_ENABLED 且 RAG_INGEST_ON_COMPLETE 时）。

    失败只打印日志——摄取是附加能力，不能影响任务终态与 ack。
    """
    if not session_id:
        return
    try:
        from src.application.rag_service import should_ingest_on_complete, get_rag_service
        if not should_ingest_on_complete():
            return
        n = get_rag_service().ingest_session_by_id(session_id)
        print(f"[worker] RAG 摄取完成: {session_id} → {n} 块")
    except Exception as e:  # noqa: BLE001
        print(f"[worker] ⚠️ RAG 摄取失败（不影响任务）: {e}")


def run_worker(concurrency: int = 1, once: bool = False) -> None:
    """启动消费。concurrency 个线程，各持独立连接。

    长任务心跳保活（pika 标准模式）: 分析动辄数分钟，若在消费回调里
    同步执行，连接会因无心跳流量被服务器断开（StreamLostError）。
    因此回调只负责起执行线程，回调线程循环 process_data_events 保持
    心跳，执行完成后再 ack。
    """
    repo = TaskRepository()
    # 僵尸清理: Worker 上次被杀时遗留的 running 行永远无人认领，
    # 启动时统一标记为 failed（计划书风险清单 #2 的落地）
    zombie = [t for t in repo.list(100) if t["status"] == "running"]
    for t in zombie:
        repo.mark_finished(t["task_id"], "failed", error="执行器中断（Worker 重启）")
        print(f"[worker] 清理僵尸任务 {t['task_id']} → failed")
    if zombie:
        print(f"[worker] 共清理 {len(zombie)} 个僵尸任务")

    once_event = threading.Event()

    def thread_main():
        conn, ch = rabbitmq.consume_connection()

        def on_message(ch, method, props, body):
            task_id = rabbitmq.parse_message(body)
            executor = threading.Thread(target=handle_message,
                                        args=(repo, task_id), daemon=True)
            executor.start()
            while executor.is_alive():
                # 处理心跳/其他帧，防止长任务期间连接被服务器关闭
                ch.connection.process_data_events(time_limit=1)
                executor.join(timeout=1)
            try:
                ch.basic_ack(delivery_tag=method.delivery_tag)
            except Exception as e:
                print(f"[worker] ack 失败（连接已断，消息将重投;重投会被状态防御跳过）: {e}")
            if once:
                once_event.set()
                ch.stop_consuming()

        print(f"[worker] 消费线程启动（队列: {rabbitmq.QUEUE}）")
        ch.basic_consume(queue=rabbitmq.QUEUE, on_message_callback=on_message)
        ch.start_consuming()

    threads = [threading.Thread(target=thread_main, daemon=True)
               for _ in range(max(1, concurrency))]
    for t in threads:
        t.start()
    if once:
        once_event.wait(timeout=600)
        print("[worker] --once 处理完成，退出")
    else:
        for t in threads:
            t.join()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="TradingAgents 分析执行器")
    parser.add_argument("--concurrency", type=int, default=1, help="并发消费线程数（默认 1）")
    parser.add_argument("--once", action="store_true", help="处理一条任务后退出（测试用）")
    args = parser.parse_args()
    run_worker(concurrency=args.concurrency, once=args.once)
