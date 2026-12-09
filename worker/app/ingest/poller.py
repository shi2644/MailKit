"""中心 QQ 邮箱增量拉取（用于单次测试与 IDLE 断线补拉）。

只负责“把新邮件放进队列”，不负责入库、归属写库或 AI 研判。
实时监听由 `idle_listener.py` 负责；本模块不做定时轮询。
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from typing import Any

from shared.mail.mailtool import ImapConfig, ImapMailFetcher
from shared.queue.redis_streams import RedisStreamQueue

from worker.app.core.config import WorkerSettings
from worker.app.ingest.cursor import RedisCursor
from worker.app.ingest.queueing import enqueue_raw_entries

logger = logging.getLogger(__name__)


class IngestPoller:
    """中心邮箱增量拉取器。"""

    def __init__(
        self,
        settings: WorkerSettings,
        queue: RedisStreamQueue,
        cursor: RedisCursor,
        fetcher_factory: Callable[[ImapConfig], Any] = ImapMailFetcher,
    ) -> None:
        """初始化轮询器。

        Args:
            settings: Worker 配置。
            queue: Redis 队列。
            cursor: UID 游标存储。
            fetcher_factory: 构造 IMAP 客户端的可调用对象，测试时可替换。
        """
        self._settings = settings
        self._queue = queue
        self._cursor = cursor
        self._fetcher_factory = fetcher_factory

    async def poll_once(self) -> int:
        """执行一次增量拉取并入队。

        Returns:
            本次拉取并成功入队的邮件数量。

        Raises:
            ImapError: IMAP 连接或拉取失败。
        """
        config = ImapConfig(
            host=self._settings.imap_host,
            port=self._settings.imap_port,
            username=self._settings.imap_username,
            password=self._settings.imap_password.get_secret_value(),
            mailbox=self._settings.imap_mailbox,
            use_ssl=self._settings.imap_use_ssl,
        )

        with self._fetcher_factory(config) as fetcher:
            last_uid = await self._cursor.get()
            entries = fetcher.fetch_raw_since(
                last_uid=last_uid,
                limit=self._settings.ingest_batch_size,
            )
            count = await enqueue_raw_entries(
                self._settings,
                self._queue,
                self._cursor,
                last_uid,
                entries,
            )

        if count:
            logger.info("ingest_fetched", extra={"count": count})
        return count


def check_connection(settings: WorkerSettings) -> int:
    """测试 QQ IMAP 连接并返回邮件总数。

    Args:
        settings: Worker 配置。

    Returns:
        指定文件夹中的邮件数量。

    Raises:
        ImapError: 连接、登录或搜索失败。
    """
    config = ImapConfig(
        host=settings.imap_host,
        port=settings.imap_port,
        username=settings.imap_username,
        password=settings.imap_password.get_secret_value(),
        mailbox=settings.imap_mailbox,
        use_ssl=settings.imap_use_ssl,
    )
    with ImapMailFetcher(config) as fetcher:
        return fetcher.count_messages()
