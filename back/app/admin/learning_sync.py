"""数据学习后台任务：按开关定期把高影响/低置信邮件加入复核队列。"""

from __future__ import annotations

import asyncio
import logging

from back.app.admin.repositories.learning_repository import LearningRepository
from back.app.core.db import SessionLocal

logger = logging.getLogger(__name__)

FIRST_DELAY_SECONDS = 60
INTERVAL_SECONDS = 300


class LearningSyncTask:
    """周期同步复核队列；服务关闭时单次同步会直接返回。"""

    def __init__(self, interval_seconds: int = INTERVAL_SECONDS) -> None:
        """初始化任务。

        Args:
            interval_seconds: 两轮同步之间的间隔秒数。
        """
        self._interval = interval_seconds
        self._repository = LearningRepository()

    async def run_forever(self) -> None:
        """先等待一个短周期，再持续同步。"""
        await asyncio.sleep(FIRST_DELAY_SECONDS)
        while True:
            try:
                async with SessionLocal() as session:
                    added = await self._repository.sync_review_queue(session)
                    if added:
                        logger.info("learning_review_synced", extra={"added": added})
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("learning_review_sync_failed")
            await asyncio.sleep(self._interval)
