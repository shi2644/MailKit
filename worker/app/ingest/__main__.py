"""中心邮箱接入 Worker 入口。

用法：
    python -m worker.app.ingest            # IMAP IDLE 实时监听
    python -m worker.app.ingest --once     # 只拉取一次后退出
    python -m worker.app.ingest --check    # 只测试 IMAP 连接与邮件数量

未配置 IMAP 用户名/授权码时退出码为 2。
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from contextlib import suppress

from shared.contracts.status import QueueTopic
from shared.db.session import create_engine, create_session_factory
from shared.mail.mailtool import ImapError
from shared.queue.redis_streams import RedisStreamQueue

from worker.app.core.config import WorkerSettings
from worker.app.core.logging import configure_logging
from worker.app.ingest.cursor import RedisCursor
from worker.app.ingest.idle_listener import IdleListener
from worker.app.ingest.poller import IngestPoller, check_connection
from worker.app.selfcheck import SelfCheckRunner, build_default_checks

logger = logging.getLogger(__name__)


def _parse_args() -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(description="MailKit 中心邮箱接入 Worker")
    parser.add_argument(
        "--check",
        action="store_true",
        help="只测试 QQ IMAP 连接并统计邮件数量",
    )
    parser.add_argument(
        "--once",
        action="store_true",
        help="执行一次增量拉取后退出",
    )
    return parser.parse_args()


async def main() -> int:
    """启动轮询器，直到进程被停止。"""
    args = _parse_args()
    settings = WorkerSettings()
    configure_logging(settings.log_level)

    if not settings.imap_username or not settings.imap_password.get_secret_value():
        logger.error("IMAP_USERNAME / IMAP_PASSWORD 未配置，worker 退出")
        return 2

    if args.check:
        try:
            count = check_connection(settings)
        except ImapError as exc:
            logger.error("imap_check_failed", extra={"error": str(exc)})
            return 1
        logger.info(
            "imap_check_ok",
            extra={
                "host": settings.imap_host,
                "mailbox": settings.imap_mailbox,
                "count": count,
            },
        )
        return 0

    queue = RedisStreamQueue(settings.redis_url)
    cursor = RedisCursor(settings.redis_url)
    engine = None

    try:
        await queue.ensure_group(QueueTopic.MAIL_INGESTED, settings.queue_group)
        poller = IngestPoller(settings, queue, cursor)
        if args.once:
            count = await poller.poll_once()
            logger.info("ingest_once_completed", extra={"count": count})
        else:
            engine = create_engine(settings.resolved_database_url)
            session_factory = create_session_factory(engine)
            selfcheck = SelfCheckRunner(
                settings.self_check_interval_seconds,
                session_factory,
                build_default_checks(settings, cursor),
            )
            selfcheck_task = asyncio.create_task(selfcheck.run_forever())
            listener = IdleListener(settings, queue, cursor)
            try:
                await listener.run_forever()
            finally:
                selfcheck_task.cancel()
                with suppress(asyncio.CancelledError):
                    await selfcheck_task
    except (KeyboardInterrupt, asyncio.CancelledError):
        logger.info("ingest_worker_stopped")
    finally:
        await queue.close()
        await cursor.close()
        if engine is not None:
            await engine.dispose()

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
