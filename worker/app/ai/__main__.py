"""AI 研判 Worker 入口：消费 mail.assess，调用大模型并把结果写库。

用法：
    python -m worker.app.ai

未配置 LLM_API_KEY 时进程保持等待、不消费队列，接入 Key 后重启即可
处理积压的研判任务。
"""

from __future__ import annotations

import asyncio
import logging
from contextlib import suppress

from shared.db.session import create_engine, create_session_factory
from shared.queue.redis_streams import RedisStreamQueue

from worker.app.ai.consumer import AssessmentConsumer
from worker.app.ai.learning_evaluator import LearningEvaluator
from worker.app.ai.pipeline import process_assessment
from worker.app.core.config import WorkerSettings
from worker.app.core.logging import configure_logging

logger = logging.getLogger(__name__)

WAIT_SECONDS = 3600


async def main() -> int:
    """启动研判消费者；未配置大模型时保持等待。"""
    settings = WorkerSettings()
    configure_logging(settings.log_level)

    if not settings.llm_api_key.get_secret_value():
        logger.warning("llm_not_configured")
        while True:
            await asyncio.sleep(WAIT_SECONDS)

    engine = create_engine(settings.resolved_database_url)
    session_factory = create_session_factory(engine)
    queue = RedisStreamQueue(settings.redis_url)

    async def handler(payload: dict[str, object]) -> None:
        async with session_factory() as session:
            await process_assessment(
                payload, session=session, settings=settings
            )

    consumer = AssessmentConsumer(
        queue,
        settings.assess_group,
        settings.assess_consumer,
        handler,
    )
    evaluator = LearningEvaluator(settings, session_factory)
    evaluator_task = asyncio.create_task(evaluator.run_forever())
    try:
        await consumer.run_forever()
    except (KeyboardInterrupt, asyncio.CancelledError):
        logger.info("assessment_worker_stopped")
    finally:
        evaluator_task.cancel()
        with suppress(asyncio.CancelledError):
            await evaluator_task
        await queue.close()
        await engine.dispose()

    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
