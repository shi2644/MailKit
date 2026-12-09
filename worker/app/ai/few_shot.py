"""按关键词选择人工确认的 few-shot 示例；服务关闭时不注入。"""

from __future__ import annotations

import logging
import re
from typing import Any

from shared.db.models import GoldExample, LearningSetting
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError
from sqlalchemy.ext.asyncio import AsyncSession

logger = logging.getLogger(__name__)

MAX_EXAMPLES = 2
MAX_CANDIDATES = 30
_SPLIT = re.compile(r"[,，、;；\s]+")


def _keywords(gold: GoldExample) -> list[str]:
    """取类别与关键词，忽略空值。"""
    raw = f"{gold.category},{gold.keywords}"
    return [item for item in _SPLIT.split(raw) if item]


async def load_few_shot_examples(
    session: AsyncSession,
    subject: str,
    body_text: str,
    *,
    exclude_email_id: str | None = None,
) -> list[dict[str, Any]]:
    """挑选与当前邮件最匹配的已确认示例。

    Args:
        session: 数据库会话。
        subject: 邮件主题。
        body_text: 邮件正文（只取前 2000 字匹配关键词）。
        exclude_email_id: 需要排除的邮件 ID（评测时避免把当前金标准当作示例）。

    Returns:
        最多 2 份金标准 JSON；服务关闭、表不存在或无匹配时返回空列表。
    """
    try:
        setting = await session.get(LearningSetting, 1)
        if setting is None or not setting.enabled:
            return []
        candidates = (
            await session.scalars(
                select(GoldExample)
                .where(
                    GoldExample.status == "approved",
                    GoldExample.is_few_shot.is_(True),
                )
                .order_by(GoldExample.updated_at.desc())
                .limit(MAX_CANDIDATES)
            )
        ).all()
    except SQLAlchemyError:
        # 表缺失或数据库异常时不影响主研判，回滚避免污染后续事务。
        await session.rollback()
        logger.warning("few_shot_unavailable")
        return []

    text = f"{subject}\n{body_text[:2000]}"
    scored: list[tuple[int, GoldExample]] = []
    for candidate in candidates:
        if exclude_email_id and candidate.email_id == exclude_email_id:
            continue
        keywords = _keywords(candidate)
        score = sum(1 for keyword in keywords if keyword in text)
        if score:
            scored.append((score, candidate))
    scored.sort(key=lambda item: (item[0], item[1].updated_at), reverse=True)
    return [dict(item[1].label_json) for item in scored[:MAX_EXAMPLES]]
