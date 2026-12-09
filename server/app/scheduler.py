"""后端定时器：每 30 秒生成日程提醒、早晚报和周期订阅。"""

from __future__ import annotations

import asyncio
import logging

from app.core.db import get_session_factory
from app.services import reminder_service

logger = logging.getLogger(__name__)
TICK_SECONDS = 30


async def run() -> None:
    factory = get_session_factory()
    logger.info("reminder_scheduler_started")
    while True:
        try:
            async with factory() as session:
                await reminder_service.tick(session)
        except Exception as exc:  # noqa: BLE001 - 定时器不退出
            logger.warning(
                "reminder_scheduler_tick_failed",
                extra={"error": type(exc).__name__},
            )
        await asyncio.sleep(TICK_SECONDS)


if __name__ == "__main__":
    asyncio.run(run())
