"""助手异常留痕：记录无法返回或返回空内容的情况。"""

from __future__ import annotations

import logging

from shared.db.models import AgentFailure

from app.core.db import get_session_factory

logger = logging.getLogger(__name__)


async def record_failure(
    *,
    user_id: str | None,
    session_id: str | None,
    source: str,
    stage: str,
    request_text: str,
    reason: str,
    detail: str | None = None,
) -> bool:
    """独立会话写入异常记录；失败不影响主请求。"""
    try:
        factory = get_session_factory()
        async with factory() as session:
            session.add(
                AgentFailure(
                    user_id=user_id,
                    session_id=session_id,
                    source=(source or "app")[:20],
                    stage=(stage or "orchestrate")[:30],
                    request_text=(request_text or "")[:2000],
                    reason=(reason or "unknown")[:500],
                    detail=(detail or "")[:4000] or None,
                )
            )
            await session.commit()
        return True
    except Exception as exc:  # noqa: BLE001 - 留痕失败不能影响用户请求
        logger.warning(
            "agent_failure_record_failed",
            extra={"error_type": type(exc).__name__},
        )
        return False
