# -*- coding: utf-8 -*-
"""RabbitMQ 队列封装: 分析任务的投递与消费参数。

设计:
- 队列 durable + 消息 persistent: broker 重启消息不丢
- basic_qos(prefetch_count=1): 公平分发——忙的 Worker 不再接新任务
- 发布用短连接（提交频率低，简单可靠）; Worker 持长连接消费

配置（环境变量）:
    RABBITMQ_HOST=127.0.0.1  RABBITMQ_PORT=5672
    RABBITMQ_USER=guest      RABBITMQ_PASSWORD=guest
"""

import json
import os
from typing import Any, Callable, Dict, Optional

import pika

# 队列名可用 TA_QUEUE_NAME 覆盖（测试用独立队列，避免与真实 Worker 互相消费）
QUEUE = os.getenv("TA_QUEUE_NAME", "ta.analysis")


def _params() -> pika.ConnectionParameters:
    return pika.ConnectionParameters(
        host=os.getenv("RABBITMQ_HOST", "127.0.0.1"),
        port=int(os.getenv("RABBITMQ_PORT", "5672")),
        credentials=pika.PlainCredentials(
            os.getenv("RABBITMQ_USER", "guest"),
            os.getenv("RABBITMQ_PASSWORD", "guest"),
        ),
        socket_timeout=5,
        blocked_connection_timeout=5,
    )


def publish_task(task_id: str, payload: Optional[Dict[str, Any]] = None) -> None:
    """发布一条任务消息（durable + persistent）。失败抛异常，由调用方决定降级。"""
    conn = pika.BlockingConnection(_params())
    try:
        ch = conn.channel()
        ch.queue_declare(queue=QUEUE, durable=True)
        body = json.dumps({"task_id": task_id, **(payload or {})}, ensure_ascii=False)
        ch.basic_publish(
            exchange="",
            routing_key=QUEUE,
            body=body.encode("utf-8"),
            properties=pika.BasicProperties(delivery_mode=2),  # persistent
        )
    finally:
        conn.close()


def consume_connection() -> pika.BlockingConnection:
    """Worker 消费用连接（调用方自行 channel/basic_qos/basic_consume）。"""
    conn = pika.BlockingConnection(_params())
    ch = conn.channel()
    ch.queue_declare(queue=QUEUE, durable=True)
    ch.basic_qos(prefetch_count=1)  # 公平分发
    return conn, ch


def parse_message(body: Any) -> str:
    """消息体 → task_id。"""
    return json.loads(body)["task_id"]
