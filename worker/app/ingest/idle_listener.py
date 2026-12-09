"""QQ 邮箱 IMAP IDLE 实时监听。

IDLE 是服务端推送：连接保持打开，服务器在收到新邮件时立即通知。
断线或达到服务端 IDLE 时限后，先按 UID 游标补拉，再重新进入 IDLE，
因此不需要定时轮询。

QQ 的 IMAP 已确认支持 IDLE；若连接被服务端关闭，会指数退避重连。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from contextlib import suppress
from typing import Any

import aioimaplib
from shared.mail.mailtool import ImapConfig, ImapMailFetcher
from shared.queue.redis_streams import RedisStreamQueue

from worker.app.core.config import WorkerSettings
from worker.app.ingest.cursor import RedisCursor
from worker.app.ingest.queueing import enqueue_raw_entries

logger = logging.getLogger(__name__)

MIN_IDLE_SECONDS = 60
MAX_BACKOFF_SECONDS = 60.0
INITIAL_BACKOFF_SECONDS = 1.0
COMMAND_TIMEOUT_SECONDS = 30


class IdleListener:
    """IMAP IDLE 实时监听器。"""

    def __init__(
        self,
        settings: WorkerSettings,
        queue: RedisStreamQueue,
        cursor: RedisCursor,
        client_factory: Callable[..., Any] | None = None,
        fetcher_factory: Callable[[ImapConfig], Any] = ImapMailFetcher,
    ) -> None:
        """初始化监听器。

        Args:
            settings: Worker 配置。
            queue: Redis 队列。
            cursor: UID 游标。
            client_factory: 构造 aioimaplib 客户端的可调用对象，测试时可替换。
            fetcher_factory: 补拉时使用的同步 IMAP 客户端工厂。
        """
        self._settings = settings
        self._queue = queue
        self._cursor = cursor
        self._client_factory = client_factory
        self._fetcher_factory = fetcher_factory
        self._idle_seconds = max(MIN_IDLE_SECONDS, settings.idle_reissue_seconds)
        self._catch_up_lock = asyncio.Lock()

    async def run_forever(self) -> None:
        """保持实时监听；连接失败时指数退避重连。

        同时启动一个独立补拉任务：即使 IDLE 推送丢失、连接卡住，
        也会按 `catch_up_interval_seconds` 增量拉取，避免邮件滞留。
        """
        backoff = INITIAL_BACKOFF_SECONDS
        watchdog = asyncio.create_task(self._periodic_catch_up())
        logger.info(
            "idle_listener_started",
            extra={
                "host": self._settings.imap_host,
                "mailbox": self._settings.imap_mailbox,
                "idle_seconds": self._idle_seconds,
                "catch_up_seconds": self._settings.catch_up_interval_seconds,
            },
        )
        try:
            while True:
                try:
                    await self._run_session()
                    backoff = INITIAL_BACKOFF_SECONDS
                except asyncio.CancelledError:
                    raise
                except Exception as exc:
                    logger.warning(
                        "idle_session_failed",
                        extra={
                            "host": self._settings.imap_host,
                            "error": str(exc),
                        },
                    )
                await asyncio.sleep(backoff)
                backoff = min(backoff * 2, MAX_BACKOFF_SECONDS)
        finally:
            watchdog.cancel()
            with suppress(asyncio.CancelledError):
                await watchdog

    async def _run_session(self) -> None:
        """建立一次 IDLE 会话，直到连接断开或进程被停止。"""
        client = self._create_client()
        try:
            await client.wait_hello_from_server()
            await client.login(
                self._settings.imap_username,
                self._settings.imap_password.get_secret_value(),
            )
            await client.select(self._settings.imap_mailbox)
            logger.info(
                "idle_connected",
                extra={"host": self._settings.imap_host, "mailbox": self._settings.imap_mailbox},
            )

            await self._catch_up()
            while True:
                idle_task = await asyncio.wait_for(
                    client.idle_start(timeout=self._idle_seconds),
                    timeout=COMMAND_TIMEOUT_SECONDS,
                )
                try:
                    push = await asyncio.wait_for(
                        client.wait_server_push(
                            timeout=self._idle_seconds
                            + COMMAND_TIMEOUT_SECONDS
                        ),
                        timeout=self._idle_seconds
                        + COMMAND_TIMEOUT_SECONDS,
                    )
                    events = len(push) if isinstance(push, list) else 1
                    logger.info("idle_push_received", extra={"events": events})
                except TimeoutError:
                    logger.info("idle_reissue")
                finally:
                    client.idle_done()
                    # aioimaplib 的 idle task 必须收尾，否则下一次 IDLE
                    # 可能卡在 idle_start，之后再也收不到推送。
                    if idle_task is not None:
                        with suppress(Exception):
                            await asyncio.wait_for(
                                idle_task, timeout=COMMAND_TIMEOUT_SECONDS
                            )

                await self._catch_up()
        finally:
            with suppress(Exception):
                await asyncio.wait_for(client.logout(), timeout=10)

    def _create_client(self) -> Any:
        """创建异步 IMAP 客户端。"""
        if self._client_factory is not None:
            return self._client_factory(
                host=self._settings.imap_host,
                port=self._settings.imap_port,
                timeout=COMMAND_TIMEOUT_SECONDS,
            )
        return aioimaplib.IMAP4_SSL(
            host=self._settings.imap_host,
            port=self._settings.imap_port,
            timeout=COMMAND_TIMEOUT_SECONDS,
        )

    async def _catch_up(self) -> None:
        """按 UID 游标补拉并写入队列；推送与定时补拉串行执行。"""
        async with self._catch_up_lock:
            last_uid = await self._cursor.get()
            config = ImapConfig(
                host=self._settings.imap_host,
                port=self._settings.imap_port,
                username=self._settings.imap_username,
                password=self._settings.imap_password.get_secret_value(),
                mailbox=self._settings.imap_mailbox,
                use_ssl=self._settings.imap_use_ssl,
            )
            entries = await asyncio.to_thread(
                self._fetch_sync, config, last_uid
            )
            count = await enqueue_raw_entries(
                self._settings,
                self._queue,
                self._cursor,
                last_uid,
                entries,
            )
            if count:
                logger.info("idle_catch_up_completed", extra={"count": count})

    async def _periodic_catch_up(self) -> None:
        """定时补拉，防止 IDLE 推送丢失或连接卡住导致邮件滞留。"""
        interval = max(1.0, float(self._settings.catch_up_interval_seconds))
        while True:
            await asyncio.sleep(interval)
            try:
                await self._catch_up()
            except asyncio.CancelledError:
                raise
            except Exception as exc:
                logger.warning(
                    "idle_periodic_catch_up_failed",
                    extra={"error": str(exc)},
                )

    def _fetch_sync(
        self,
        config: ImapConfig,
        last_uid: int,
    ) -> list[tuple[str, bytes]]:
        """在独立连接上执行同步补拉。"""
        with self._fetcher_factory(config) as fetcher:
            return fetcher.fetch_raw_since(
                last_uid=last_uid,
                limit=self._settings.ingest_batch_size,
            )
