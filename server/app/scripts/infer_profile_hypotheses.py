"""行为推断：从近期活动邮件与日程参与情况生成待确认画像假设。

当前规则：近 60 天有 ≥3 封比赛类活动邮件、且一封都没有加入日程时，
生成一条「最近可能比较忙，暂时不太想参加比赛」的待确认推断。
推断只是假设，用户在画像页或对话里确认后才转为正式事实。

用法（容器内）：
    python -m app.scripts.infer_profile_hypotheses
建议由服务器 crontab 每天凌晨调用。
"""

from __future__ import annotations

import asyncio
import logging
from datetime import UTC, datetime, timedelta
from typing import Any

from shared.db.models import CalendarEvent, Email, EmailAssessment, Mailbox, User
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.db import get_session_factory
from app.services import profile_service

logger = logging.getLogger(__name__)

LOOKBACK_DAYS = 60
MIN_COMPETITIVE_EVENTS = 3
COMPETITIVE_CATEGORIES = {"竞赛", "体育赛事"}
COMPETITIVE_WORDS = ("比赛", "竞赛", "赛事", "挑战赛", "锦标赛")
HYPOTHESIS_LABEL = "最近可能比较忙，暂时不太想参加比赛"
HYPOTHESIS_CONFIDENCE = 0.5


def _is_competitive_event(analysis: Any) -> bool:
    """判断研判 JSON 是否指向比赛类活动。"""
    if not isinstance(analysis, dict):
        return False
    guess = analysis.get("guess")
    if not isinstance(guess, dict) or guess.get("is_event") is not True:
        return False
    interest = guess.get("interest_points")
    if not isinstance(interest, dict):
        return False
    if interest.get("category") in COMPETITIVE_CATEGORIES:
        return True
    tags = interest.get("tags")
    if not isinstance(tags, list):
        return False
    return any(word in str(tag) for tag in tags for word in COMPETITIVE_WORDS)


async def infer_hypotheses(session: AsyncSession, user: User) -> int:
    """为单个用户生成假设，返回新建条数（0 或 1）。"""
    cutoff = datetime.now(UTC) - timedelta(days=LOOKBACK_DAYS)
    rows = (
        await session.execute(
            select(Email.id, EmailAssessment.analysis_json)
            .join(Mailbox, Mailbox.id == Email.mailbox_id)
            .join(EmailAssessment, EmailAssessment.email_id == Email.id)
            .where(
                Mailbox.user_id == user.id,
                Email.received_at >= cutoff,
            )
        )
    ).all()
    competitive = [email_id for email_id, analysis in rows if _is_competitive_event(analysis)]
    if len(competitive) < MIN_COMPETITIVE_EVENTS:
        return 0

    participated = {
        item
        for item in await session.scalars(
            select(CalendarEvent.source_email_id).where(
                CalendarEvent.user_id == user.id,
                CalendarEvent.source_email_id.in_(competitive),
            )
        )
        if item
    }
    if participated:
        return 0

    basis = f"近 {LOOKBACK_DAYS} 天有 {len(competitive)} 封比赛类活动邮件未加入日程"
    fact = await profile_service.record_hypothesis(
        session,
        user,
        category="state",
        key="competitive_participation",
        value={"label": HYPOTHESIS_LABEL, "basis": basis},
        confidence=HYPOTHESIS_CONFIDENCE,
        basis=basis,
        evidence_refs=[("email", email_id) for email_id in competitive],
    )
    if fact is None:
        return 0
    await session.commit()
    return 1


async def infer_for_all_users(session: AsyncSession) -> int:
    """对所有有绑定邮箱的用户执行推断，返回新建条数。"""
    users = list(
        await session.scalars(select(User).join(Mailbox, Mailbox.user_id == User.id).distinct())
    )
    created = 0
    for user in users:
        try:
            created += await infer_hypotheses(session, user)
        except Exception:  # noqa: BLE001 - 单用户失败不影响其他用户
            logger.exception("profile_hypothesis_failed", extra={"user_id": user.id})
            await session.rollback()
    return created


async def infer_all() -> int:
    """打开会话执行一次全量推断。"""
    factory = get_session_factory()
    async with factory() as session:
        return await infer_for_all_users(session)


def main() -> None:
    """命令行入口：执行一次推断并打印结果。"""
    logging.basicConfig(level=logging.INFO)
    created = asyncio.run(infer_all())
    print(f"hypotheses_created={created}")


if __name__ == "__main__":
    main()
