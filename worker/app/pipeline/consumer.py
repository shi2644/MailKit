"""mail.ingested 队列消费外壳。

职责：
- 从 Redis Streams 读取 `mail.ingested`（共享消费者组）；
- 把每条消息交给 processor 处理；
- 成功后才 ack，失败不 ack 并记录日志。

本模块只处理「队列语义」，不写任何业务规则；业务步骤全部在 processor.py。

ack 语义（与 shared/queue/redis_streams.py 对齐）：
- 可恢复错误（数据库或 Redis 暂时不可用等）：不 ack，记录日志，
  PEL 中的消息需要后续实现（XAUTOCLAIM）或人工补处理；
- 不可恢复错误（payload 缺字段、base64 损坏、schema_version 不支持）：
  记录 message_id 与原因后 ack，避免一条坏消息阻塞整个消费者；
- 重复投递按 `(mailbox_id, provider_message_id)` 幂等，视为处理成功并 ack。

日志不记录邮件正文、附件内容或授权码。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from functools import partial

from shared.contracts.status import QueueTopic
from shared.queue.redis_streams import RedisStreamQueue
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from worker.app.core.config import WorkerSettings
from worker.app.pipeline.assessment_publisher import QueueAssessmentPublisher
from worker.app.pipeline.blacklist import UnboundAddressGuard
from worker.app.pipeline.processor import ProcessedEmail, process_inbound

logger = logging.getLogger(__name__)

INITIAL_BACKOFF_SECONDS = 1.0
MAX_BACKOFF_SECONDS = 30.0

MessageHandler = Callable[..., Awaitable[ProcessedEmail]]


class IngestConsumer:
    """`mail.ingested` 消费者。"""

    def __init__(
        self,
        settings: WorkerSettings,
        queue: RedisStreamQueue,
        session_factory: async_sessionmaker[AsyncSession],
        guard: UnboundAddressGuard,
        handler: MessageHandler | None = None,
    ) -> None:
        """初始化消费者。

        Args:
            settings: Worker 配置（消费者组/消费者名/批大小）。
            queue: Redis Streams 队列。
            session_factory: 数据库会话工厂。
            guard: 未绑定地址计数器与黑名单。
            handler: 单封邮件处理函数；默认 `processor.process_inbound`
                并注入研判任务发布器，测试时可替换。
        """
        self._settings = settings
        self._queue = queue
        self._session_factory = session_factory
        self._guard = guard
        self._handler = handler or partial(
            process_inbound, publisher=QueueAssessmentPublisher(queue)
        )

    async def consume_once(self, *, block_ms: int = 5000) -> int:
        """读取并处理一批消息。

        Args:
            block_ms: Redis 阻塞读取毫秒数；0 表示不阻塞。

        Returns:
            处理成功并 ack 的消息数量。
        """
        messages = await self._queue.read(
            QueueTopic.MAIL_INGESTED,
            self._settings.queue_group,
            self._settings.queue_consumer,
            count=self._settings.pipeline_batch_size,
            block_ms=block_ms,
        )

        processed = 0
        for message in messages:
            try:
                async with self._session_factory() as session:
                    result = await self._handler(
                        message.payload,
                        session=session,
                        guard=self._guard,
                    )
            except ValueError as exc:
                logger.warning(
                    "mail_message_invalid",
                    extra={"message_id": message.id, "error": str(exc)},
                )
                await self._queue.ack(
                    QueueTopic.MAIL_INGESTED,
                    self._settings.queue_group,
                    message.id,
                )
                await self._queue.delete(QueueTopic.MAIL_INGESTED, message.id)
                continue
            except Exception:
                logger.exception(
                    "mail_processing_failed",
                    extra={"message_id": message.id},
                )
                continue

            await self._queue.ack(
                QueueTopic.MAIL_INGESTED,
                self._settings.queue_group,
                message.id,
            )
            # 已入库的消息从 Stream 删除，避免 base64 原文长期占用 Redis 内存。
            await self._queue.delete(QueueTopic.MAIL_INGESTED, message.id)
            processed += 1
            logger.info(
                "mail_processed",
                extra={
                    "message_id": message.id,
                    "uid": result.mail.uid,
                    "user_id": result.user.user_id if result.user else None,
                    "email_id": result.email_id,
                    "duplicate": result.duplicate,
                    "test_binding": result.test_binding,
                    "analysis_reused": result.analysis_reused,
                    "assessment_published": result.assessment_published,
                },
            )

        return processed

    async def run_forever(self) -> None:
        """持续消费，直到进程被停止；队列异常时退避重试。"""
        logger.info(
            "pipeline_consumer_started",
            extra={
                "group": self._settings.queue_group,
                "consumer": self._settings.queue_consumer,
            },
        )
        backoff = INITIAL_BACKOFF_SECONDS
        while True:
            try:
                await self.consume_once()
                backoff = INITIAL_BACKOFF_SECONDS
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "pipeline_consumer_error",
                    extra={"error": str(exc)},
                )
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_SECONDS)
