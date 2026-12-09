"""清理过期聊天记忆。

原文保留 90 天，会话与摘要保留 180 天；画像事实与目标不在此脚本内。
建议由服务器 crontab 每天凌晨调用：

    python -m app.scripts.purge_chat_memory
"""

from __future__ import annotations

import asyncio
import logging

from app.core.db import get_session_factory
from app.services.chat_memory_service import purge_expired

logger = logging.getLogger(__name__)


async def purge() -> tuple[int, int]:
    """执行一次清理，返回删除的消息数与会话数。"""
    factory = get_session_factory()
    async with factory() as session:
        return await purge_expired(session)


def main() -> None:
    """命令行入口：执行一次清理并打印结果。"""
    logging.basicConfig(level=logging.INFO)
    messages, sessions = asyncio.run(purge())
    print(f"deleted_messages={messages} deleted_sessions={sessions}")


if __name__ == "__main__":
    main()
