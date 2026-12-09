"""`mail.ingested` 消费者 ack 语义测试；使用假队列与桩处理器。"""

import asyncio
from types import SimpleNamespace

from shared.queue.redis_streams import QueueMessage
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from worker.app.pipeline.consumer import IngestConsumer
from worker.app.pipeline.parser import ForwardedMail, RestoredMail
from worker.app.pipeline.processor import ProcessedEmail


class FakeQueue:
    """内存版队列：按顺序返回消息并记录 ack / delete。"""

    def __init__(self, messages: list[QueueMessage]) -> None:
        self._messages = list(messages)
        self.acked: list[str] = []
        self.deleted: list[str] = []

    async def read(self, topic, group, consumer, count=10, block_ms=5000):
        batch = self._messages[:count]
        self._messages = self._messages[count:]
        return batch

    async def ack(self, topic, group, message_id):
        self.acked.append(message_id)

    async def delete(self, topic, message_id):
        self.deleted.append(message_id)


def _message(message_id: str) -> QueueMessage:
    """构造一条队列消息。"""
    return QueueMessage(
        id=message_id,
        topic="mail.ingested",
        payload={"uid": message_id},
    )


def _result(user: bool = True) -> ProcessedEmail:
    """构造一个处理结果。"""
    mail = ForwardedMail(
        uid="900",
        forwarder_address="user@example.com",
        original=RestoredMail(
            sender_name="Alice",
            sender_address="alice@example.com",
            subject="hello",
            body_text="body",
        ),
        user_id="user-1" if user else None,
    )
    return ProcessedEmail(
        mail=mail,
        user=None,
        email_id="email-1" if user else None,
        duplicate=False,
    )


def _settings() -> SimpleNamespace:
    """消费者所需的最小配置。"""
    return SimpleNamespace(
        queue_group="cove-worker",
        queue_consumer="pipeline-test",
        pipeline_batch_size=10,
    )


def _factory():
    """创建无表的内存 SQLite 会话工厂。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def test_consumer_acks_processed_message() -> None:
    """处理成功应 ack 并返回处理数量。"""

    async def run() -> None:
        engine, factory = _factory()
        queue = FakeQueue([_message("1-0")])

        async def handler(payload, *, session, guard):
            return _result()

        consumer = IngestConsumer(_settings(), queue, factory, guard=None, handler=handler)
        processed = await consumer.consume_once(block_ms=0)

        assert processed == 1
        assert queue.acked == ["1-0"]
        assert queue.deleted == ["1-0"]
        await engine.dispose()

    asyncio.run(run())


def test_consumer_acks_invalid_message() -> None:
    """不可恢复的 ValueError 应 ack，避免坏消息阻塞队列。"""

    async def run() -> None:
        engine, factory = _factory()
        queue = FakeQueue([_message("2-0")])

        async def handler(payload, *, session, guard):
            raise ValueError("原始邮件消息格式不正确")

        consumer = IngestConsumer(_settings(), queue, factory, guard=None, handler=handler)
        processed = await consumer.consume_once(block_ms=0)

        assert processed == 0
        assert queue.acked == ["2-0"]
        assert queue.deleted == ["2-0"]
        await engine.dispose()

    asyncio.run(run())


def test_consumer_keeps_message_on_recoverable_error() -> None:
    """数据库/Redis 等可恢复错误不 ack，等待后续重投。"""

    async def run() -> None:
        engine, factory = _factory()
        queue = FakeQueue([_message("3-0"), _message("3-1")])

        async def handler(payload, *, session, guard):
            if payload["uid"] == "3-0":
                raise RuntimeError("database unavailable")
            return _result()

        consumer = IngestConsumer(_settings(), queue, factory, guard=None, handler=handler)
        processed = await consumer.consume_once(block_ms=0)

        assert processed == 1
        assert queue.acked == ["3-1"]
        # 失败消息 3-0 既不 ack 也不删除；只有成功的 3-1 被清理。
        assert queue.deleted == ["3-1"]
        await engine.dispose()

    asyncio.run(run())
