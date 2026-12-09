"""单封邮件处理进程入口。

用法：
    python -m worker.app.pipeline          # 持续消费 mail.ingested
    python -m worker.app.pipeline --once   # 处理当前积压后退出（验证用）

配置：DATABASE_URL、REDIS_URL、QUEUE_GROUP、QUEUE_CONSUMER，均来自
worker/app/core/config.py。

部署：与 worker-ingest 共用同一镜像，作为独立 Compose 服务运行
（worker-pipeline），避免「接入」与「处理」互相拖慢。
"""

from __future__ import annotations

import argparse
import asyncio
import logging

from shared.contracts.status import QueueTopic
from shared.db.session import create_engine, create_session_factory
from shared.queue.redis_streams import RedisStreamQueue

from worker.app.core.config import WorkerSettings
from worker.app.core.logging import configure_logging
from worker.app.pipeline.blacklist import UnboundAddressGuard
from worker.app.pipeline.consumer import IngestConsumer

logger = logging.getLogger(__name__)

ONCE_BLOCK_MS = 1000
ONCE_MAX_MESSAGES = 1000


def _parse_args() -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(description="MailKit 单封邮件处理 Worker")
    parser.add_argument(
        "--once",
        action="store_true",
        help="处理队列中现有消息后退出",
    )
    return parser.parse_args()


async def main() -> int:
    """启动消费者，直到进程被停止。"""
    args = _parse_args()
    settings = WorkerSettings()
    configure_logging(settings.log_level)

    engine = create_engine(settings.resolved_database_url)
    session_factory = create_session_factory(engine)
    queue = RedisStreamQueue(settings.redis_url)
    guard = UnboundAddressGuard(settings.redis_url)
    consumer = IngestConsumer(settings, queue, session_factory, guard)

    try:
        await queue.ensure_group(QueueTopic.MAIL_INGESTED, settings.queue_group)
        if args.once:
            total = 0
            while total < ONCE_MAX_MESSAGES:
                count = await consumer.consume_once(block_ms=ONCE_BLOCK_MS)
                if count == 0:
                    break
                total += count
            logger.info("pipeline_once_completed", extra={"count": total})
        else:
            await consumer.run_forever()
    except (KeyboardInterrupt, asyncio.CancelledError):
        logger.info("pipeline_worker_stopped")
    finally:
        await queue.close()
        await guard.close()
        await engine.dispose()

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
