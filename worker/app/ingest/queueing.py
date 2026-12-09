"""把拉取到的原始邮件写入队列。"""

from __future__ import annotations

import base64
from datetime import UTC, datetime

from shared.contracts.queue_messages import RawMailMessage
from shared.contracts.status import QueueTopic
from shared.queue.redis_streams import RedisStreamQueue

from worker.app.core.config import WorkerSettings
from worker.app.ingest.cursor import RedisCursor


async def enqueue_raw_entries(
    settings: WorkerSettings,
    queue: RedisStreamQueue,
    cursor: RedisCursor,
    last_uid: int,
    entries: list[tuple[str, bytes]],
) -> int:
    """把原始邮件写入 `mail.ingested`，全部成功后推进游标。

    Args:
        settings: Worker 配置。
        queue: Redis 队列。
        cursor: UID 游标。
        last_uid: 本批开始前的最大 UID。
        entries: `(uid, 原始字节)` 列表。

    Returns:
        入队数量。

    Raises:
        Exception: Redis 写入失败时原样抛出，游标不会推进。
    """
    max_uid = last_uid
    ingested_at = datetime.now(UTC).isoformat()
    source = f"qq:{settings.imap_username}"

    for uid, raw in entries:
        message = RawMailMessage(
            source=source,
            mailbox=settings.imap_mailbox,
            uid=uid,
            raw_b64=base64.b64encode(raw).decode("ascii"),
            ingested_at=ingested_at,
            size_bytes=len(raw),
        )
        await queue.enqueue(QueueTopic.MAIL_INGESTED, message.to_payload())
        max_uid = max(max_uid, int(uid))

    # 全部入队成功后才推进游标；失败时下次会重拉，消费者需按 uid 幂等。
    if max_uid > last_uid:
        await cursor.set(max_uid)

    return len(entries)
