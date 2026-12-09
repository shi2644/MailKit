"""基于 Redis Streams 的轻量任务队列。

生产者和消费者共用这一层，保证消息格式与 ack 语义一致。
"""

from __future__ import annotations

import json
import logging
from dataclasses import dataclass
from typing import Any

from redis.asyncio import Redis
from redis.exceptions import ResponseError

logger = logging.getLogger(__name__)


@dataclass(frozen=True)
class QueueMessage:
    """一条队列消息。"""

    id: str
    topic: str
    payload: dict[str, Any]


class RedisStreamQueue:
    """Redis Streams 队列封装。"""

    def __init__(self, redis_url: str, prefix: str = "cove:stream") -> None:
        """初始化队列。

        Args:
            redis_url: Redis 连接地址，例如 `redis://redis:6379/0`。
            prefix: Stream key 前缀。
        """
        self._redis = Redis.from_url(redis_url, decode_responses=True)
        self._prefix = prefix.rstrip(":")

    def _key(self, topic: str) -> str:
        """返回主题对应的 Stream key。"""
        return f"{self._prefix}:{topic}"

    async def ensure_group(self, topic: str, group: str) -> None:
        """创建消费者组；已存在时忽略。

        Args:
            topic: 队列主题。
            group: 消费者组名称。
        """
        try:
            await self._redis.xgroup_create(
                self._key(topic), group, id="0", mkstream=True
            )
        except ResponseError as exc:
            if "BUSYGROUP" not in str(exc):
                raise

    async def enqueue(self, topic: str, payload: dict[str, Any]) -> str:
        """写入一条消息。

        Args:
            topic: 队列主题。
            payload: 可 JSON 序列化的消息体。

        Returns:
            Stream 消息 ID。
        """
        message_id = await self._redis.xadd(
            self._key(topic),
            {"payload": json.dumps(payload, ensure_ascii=False)},
            maxlen=10000,
            approximate=True,
        )
        return str(message_id)

    async def read(
        self,
        topic: str,
        group: str,
        consumer: str,
        count: int = 10,
        block_ms: int = 5000,
    ) -> list[QueueMessage]:
        """读取未确认消息。

        Args:
            topic: 队列主题。
            group: 消费者组。
            consumer: 当前消费者名称。
            count: 单次最多读取条数。
            block_ms: 阻塞毫秒数；0 表示不阻塞。

        Returns:
            消息列表；无消息时为空列表。
        """
        response = await self._redis.xreadgroup(
            group,
            consumer,
            {self._key(topic): ">"},
            count=count,
            block=block_ms,
        )
        messages: list[QueueMessage] = []
        for _stream, entries in response or []:
            for message_id, fields in entries:
                raw = fields.get("payload", "{}")
                try:
                    payload = json.loads(raw)
                except json.JSONDecodeError:
                    logger.warning(
                        "queue_payload_invalid",
                        extra={"topic": topic, "message_id": str(message_id)},
                    )
                    continue
                messages.append(
                    QueueMessage(
                        id=str(message_id),
                        topic=topic,
                        payload=payload,
                    )
                )
        return messages

    async def ack(self, topic: str, group: str, message_id: str) -> None:
        """确认消息已处理。

        Args:
            topic: 队列主题。
            group: 消费者组。
            message_id: Stream 消息 ID。
        """
        await self._redis.xack(self._key(topic), group, message_id)

    async def delete(self, topic: str, message_id: str) -> None:
        """删除已确认的消息条目，释放 Stream 占用的内存。

        必须在 ack 之后调用；未确认的消息留在 PEL 中，不应删除。

        Args:
            topic: 队列主题。
            message_id: Stream 消息 ID。
        """
        await self._redis.xdel(self._key(topic), message_id)

    async def close(self) -> None:
        """关闭 Redis 连接。"""
        await self._redis.aclose()
