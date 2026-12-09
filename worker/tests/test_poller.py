"""轮询器测试：用假 IMAP/队列/游标验证入队与游标推进。"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from pydantic import SecretStr
from shared.contracts.queue_messages import RawMailMessage
from shared.contracts.status import QueueTopic
from shared.mail.mailtool import ImapConfig
from worker.app.core.config import WorkerSettings
from worker.app.ingest.poller import IngestPoller


class FakeFetcher:
    """假的 IMAP 客户端。"""

    def __init__(self, entries: list[tuple[str, bytes]]) -> None:
        self.entries = entries
        self.calls: list[tuple[int, int]] = []

    def __enter__(self) -> FakeFetcher:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def fetch_raw_since(self, last_uid: int, limit: int) -> list[tuple[str, bytes]]:
        self.calls.append((last_uid, limit))
        return self.entries


class FakeQueue:
    """假的 Redis 队列。"""

    def __init__(self) -> None:
        self.messages: list[tuple[str, dict[str, Any]]] = []

    async def enqueue(self, topic: str, payload: dict[str, Any]) -> str:
        self.messages.append((topic, payload))
        return str(len(self.messages))


class FailingQueue(FakeQueue):
    """模拟 Redis 写入失败。"""

    async def enqueue(self, topic: str, payload: dict[str, Any]) -> str:
        raise RuntimeError("redis down")


class FakeCursor:
    """假的 UID 游标。"""

    def __init__(self, value: int) -> None:
        self.value = value
        self.saved: int | None = None

    async def get(self) -> int:
        return self.value

    async def set(self, uid: int) -> None:
        self.saved = uid


def _settings() -> WorkerSettings:
    """构造测试配置。"""
    return WorkerSettings(
        imap_username="cove@qq.com",
        imap_password=SecretStr("auth-code"),
        ingest_batch_size=20,
    )


def test_poll_once_enqueues_raw_mail_and_advances_cursor() -> None:
    """拉取到的原始邮件应完整入队，最后推进游标。"""
    fetcher = FakeFetcher([("101", b"raw-one"), ("102", b"raw-two")])
    queue = FakeQueue()
    cursor = FakeCursor(100)
    poller = IngestPoller(
        _settings(),
        queue,  # type: ignore[arg-type]
        cursor,  # type: ignore[arg-type]
        fetcher_factory=lambda _config: fetcher,
    )

    count = asyncio.run(poller.poll_once())

    assert count == 2
    assert fetcher.calls == [(100, 20)]
    assert cursor.saved == 102

    topic, payload = queue.messages[0]
    assert topic == QueueTopic.MAIL_INGESTED
    message = RawMailMessage.from_payload(payload)
    assert message.source == "qq:cove@qq.com"
    assert message.mailbox == "INBOX"
    assert message.uid == "101"
    assert message.size_bytes == len(b"raw-one")
    assert message.raw_bytes() == b"raw-one"


def test_poll_once_does_not_advance_cursor_when_enqueue_fails() -> None:
    """入队失败时不推进游标，下一次会重新拉取。"""
    fetcher = FakeFetcher([("101", b"raw-one")])
    cursor = FakeCursor(100)
    poller = IngestPoller(
        _settings(),
        FailingQueue(),  # type: ignore[arg-type]
        cursor,  # type: ignore[arg-type]
        fetcher_factory=lambda _config: fetcher,
    )

    with pytest.raises(RuntimeError, match="redis down"):
        asyncio.run(poller.poll_once())

    assert cursor.saved is None


def test_fetcher_factory_receives_imap_config() -> None:
    """工厂应拿到完整 IMAP 配置。"""
    received: list[ImapConfig] = []
    fetcher = FakeFetcher([])
    poller = IngestPoller(
        _settings(),
        FakeQueue(),  # type: ignore[arg-type]
        FakeCursor(0),  # type: ignore[arg-type]
        fetcher_factory=lambda config: received.append(config) or fetcher,
    )

    asyncio.run(poller.poll_once())

    assert received[0].host == "imap.qq.com"
    assert received[0].username == "cove@qq.com"
    assert received[0].password == "auth-code"
    assert received[0].mailbox == "INBOX"
