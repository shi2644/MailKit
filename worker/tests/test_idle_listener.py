"""IDLE 监听器测试：用假 IMAP 客户端验证推送后补拉与重进 IDLE。"""

from __future__ import annotations

import asyncio
from typing import Any

import pytest
from pydantic import SecretStr
from shared.contracts.queue_messages import RawMailMessage
from worker.app.core.config import WorkerSettings
from worker.app.ingest.idle_listener import IdleListener


class FakeIdleClient:
    """假的 aioimaplib 客户端。"""

    def __init__(self) -> None:
        self.idle_starts = 0
        self.idle_done_calls = 0
        self.logout_calls = 0
        self.push_count = 0

    async def wait_hello_from_server(self) -> None:
        return None

    async def login(self, user: str, password: str) -> None:
        return None

    async def select(self, mailbox: str) -> None:
        return None

    async def idle_start(self, timeout: float) -> asyncio.Future[None]:
        self.idle_starts += 1
        future: asyncio.Future[None] = (
            asyncio.get_running_loop().create_future()
        )
        future.set_result(None)
        return future

    async def wait_server_push(self, timeout: float) -> list[bytes]:
        self.push_count += 1
        if self.push_count == 1:
            return [b"* 2 EXISTS"]
        raise asyncio.CancelledError

    def idle_done(self) -> None:
        self.idle_done_calls += 1

    async def logout(self) -> None:
        self.logout_calls += 1


class FakeFetcher:
    """按批次返回原始邮件。"""

    def __init__(self, batches: list[list[tuple[str, bytes]]]) -> None:
        self.batches = batches
        self.calls = 0

    def __enter__(self) -> FakeFetcher:
        return self

    def __exit__(self, *args: object) -> None:
        return None

    def fetch_raw_since(self, last_uid: int, limit: int) -> list[tuple[str, bytes]]:
        self.calls += 1
        return self.batches[min(self.calls, len(self.batches)) - 1]


class FakeQueue:
    """记录入队消息。"""

    def __init__(self) -> None:
        self.messages: list[dict[str, Any]] = []

    async def enqueue(self, topic: str, payload: dict[str, Any]) -> str:
        self.messages.append(payload)
        return str(len(self.messages))


class FakeCursor:
    """内存 UID 游标。"""

    def __init__(self) -> None:
        self.value = 0

    async def get(self) -> int:
        return self.value

    async def set(self, uid: int) -> None:
        self.value = uid


def test_idle_push_triggers_catch_up_and_reenters_idle() -> None:
    """收到推送后应补拉、入队，并重新进入 IDLE。"""
    client = FakeIdleClient()
    fetcher = FakeFetcher([[("1", b"raw-one")], []])
    queue = FakeQueue()
    cursor = FakeCursor()
    settings = WorkerSettings(
        imap_username="cove@qq.com",
        imap_password=SecretStr("auth-code"),
        idle_reissue_seconds=60,
    )
    listener = IdleListener(
        settings,
        queue,  # type: ignore[arg-type]
        cursor,  # type: ignore[arg-type]
        client_factory=lambda **_: client,
        fetcher_factory=lambda _config: fetcher,
    )

    with pytest.raises(asyncio.CancelledError):
        asyncio.run(listener.run_forever())

    assert client.idle_starts == 2
    assert client.idle_done_calls == 2
    assert client.logout_calls == 1
    assert cursor.value == 1
    assert len(queue.messages) == 1
    message = RawMailMessage.from_payload(queue.messages[0])
    assert message.uid == "1"
    assert message.raw_bytes() == b"raw-one"


class StuckIdleClient(FakeIdleClient):
    """模拟 IDLE 卡住：idle_start 返回未完成的 future，推送永不返回。"""

    def __init__(self) -> None:
        super().__init__()
        self._idle_future: asyncio.Future[None] | None = None

    async def idle_start(self, timeout: float) -> asyncio.Future[None]:
        self.idle_starts += 1
        self._idle_future = asyncio.get_running_loop().create_future()
        return self._idle_future

    async def wait_server_push(self, timeout: float) -> list[bytes]:
        self.push_count += 1
        await asyncio.Event().wait()
        return []

    def idle_done(self) -> None:
        self.idle_done_calls += 1
        if self._idle_future is not None and not self._idle_future.done():
            self._idle_future.set_result(None)


def test_periodic_catch_up_runs_when_idle_stalls() -> None:
    """IDLE 卡住时，定时补拉仍应把新邮件写入队列。"""
    client = StuckIdleClient()
    fetcher = FakeFetcher(
        [[("1", b"raw-one")], [("2", b"raw-two")], []]
    )
    queue = FakeQueue()
    cursor = FakeCursor()
    settings = WorkerSettings(
        imap_username="cove@qq.com",
        imap_password=SecretStr("auth-code"),
        idle_reissue_seconds=60,
        catch_up_interval_seconds=1,
    )
    listener = IdleListener(
        settings,
        queue,  # type: ignore[arg-type]
        cursor,  # type: ignore[arg-type]
        client_factory=lambda **_: client,
        fetcher_factory=lambda _config: fetcher,
    )

    async def run() -> None:
        task = asyncio.create_task(listener.run_forever())
        await asyncio.sleep(1.6)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(run())

    assert fetcher.calls >= 2
    assert cursor.value == 2
    assert len(queue.messages) >= 2
    assert client.logout_calls == 1
