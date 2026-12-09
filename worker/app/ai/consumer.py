"""AI 研判消费者骨架。

消费 `mail.assess` 队列，把消息交给注入的研判处理器；消费者只负责
读取、调用、ack 与错误日志，不包含具体模型调用。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from typing import Any

from shared.contracts.status import QueueTopic
from shared.queue.redis_streams import RedisStreamQueue

logger = logging.getLogger(__name__)

AssessmentHandler = Callable[[dict[str, Any]], Awaitable[None]]


class AssessmentConsumer:
    """研判队列消费者。"""

    def __init__(
        self,
        queue: RedisStreamQueue,
        group: str,
        consumer: str,
        handler: AssessmentHandler,
    ) -> None:
        """初始化消费者。

        Args:
            queue: Redis 队列。
            group: 消费者组。
            consumer: 消费者名称。
            handler: 处理单条研判任务的协程函数。
        """
        self._queue = queue
        self._group = group
        self._consumer = consumer
        self._handler = handler

    async def run_forever(self) -> None:
        """持续消费；处理失败不 ack，交由队列重试。"""
        await self._queue.ensure_group(QueueTopic.MAIL_ASSESS, self._group)
        logger.info("assessment_consumer_started", extra={"group": self._group})
        while True:
            messages = await self._queue.read(
                QueueTopic.MAIL_ASSESS,
                group=self._group,
                consumer=self._consumer,
                count=5,
                block_ms=5000,
            )
            for message in messages:
                try:
                    await self._handler(message.payload)
                except Exception:
                    logger.exception(
                        "assessment_failed",
                        extra={"message_id": message.id},
                    )
                    continue
                await self._queue.ack(
                    QueueTopic.MAIL_ASSESS,
                    self._group,
                    message.id,
                )
            if not messages:
                await asyncio.sleep(0)
