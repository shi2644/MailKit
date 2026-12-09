"""投递 AI 研判任务（mail.assess）。

职责：把「哪封邮件需要研判」写入队列，供 worker/app/ai 的消费者处理。
这里不调用模型，也不写研判结果。

约定：
- 只在邮件事务提交成功后投递，避免下游读到不存在的 email_id；
- 发布失败视为本次处理失败，由 consumer 不 ack、稍后重试；
- 下游消费者按 email_id 幂等（同一封邮件重复研判时覆盖或跳过由 AI 层决定）。

禁止：把邮件正文放进队列消息；下游按 email_id 回库读取。
"""

from __future__ import annotations

from typing import Protocol

from shared.contracts.queue_messages import AssessmentRequest
from shared.contracts.status import QueueTopic
from shared.queue.redis_streams import RedisStreamQueue


class AssessmentPublisher(Protocol):
    """研判任务发布接口；测试可注入内存实现。"""

    async def publish(self, request: AssessmentRequest) -> str:
        """投递一条研判任务。

        Args:
            request: 研判任务消息。

        Returns:
            Stream 消息 ID。

        Raises:
            Exception: Redis 不可用时原样抛出，由调用方决定重试。
        """
        ...


class QueueAssessmentPublisher:
    """把研判任务写入 `mail.assess` 的 Redis Streams 实现。"""

    def __init__(self, queue: RedisStreamQueue) -> None:
        """初始化发布器。

        Args:
            queue: Redis Streams 队列。
        """
        self._queue = queue

    async def publish(self, request: AssessmentRequest) -> str:
        """投递一条研判任务。

        Args:
            request: 研判任务消息。

        Returns:
            Stream 消息 ID。
        """
        return await self._queue.enqueue(
            QueueTopic.MAIL_ASSESS, request.to_payload()
        )
