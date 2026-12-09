"""按当前画像跑收件箱推荐，并按 AI 研判归档低匹配邮件。"""

from __future__ import annotations

import argparse
import asyncio
import json
from datetime import UTC, datetime

from shared.db.models import Email, EmailAction, EmailAssessment, Mailbox, User
from shared.db.session import create_engine, create_session_factory
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.services import email_recommend, profile_service


async def _load_user(session: AsyncSession, email: str) -> User:
    user = await session.scalar(select(User).where(User.login_email == email))
    if user is None:
        raise SystemExit(f"未找到用户：{email}")
    return user


async def run(email: str, *, apply: bool, limit: int) -> None:
    engine = create_engine(settings.resolved_database_url)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            user = await _load_user(session, email)
            snapshot = await profile_service.summary_for_prompt(session, user)
            signals = email_recommend.ProfileSignals.from_snapshot(snapshot)
            aliases = await email_recommend.load_topic_aliases(session)
            now = datetime.now(UTC)
            rows = (
                await session.execute(
                    select(Email, EmailAssessment)
                    .join(Mailbox, Mailbox.id == Email.mailbox_id)
                    .outerjoin(
                        EmailAssessment,
                        EmailAssessment.email_id == Email.id,
                    )
                    .where(
                        Mailbox.user_id == user.id,
                        Email.status.in_(("received", "pending")),
                        Email.activity == "active",
                        Email.not_interested.is_(False),
                    )
                    .order_by(Email.received_at.desc())
                    .limit(limit)
                )
            ).all()

            scored_by_id: dict[str, object] = {}
            critical_ids: set[str] = set()
            for item_email, assessment in rows:
                if email_recommend.is_critical(item_email, assessment):
                    critical_ids.add(item_email.id)
                    continue
                item = email_recommend.score_email(
                    item_email, assessment, signals, now, aliases=aliases
                )
                if item is not None and item.band != "reject":
                    scored_by_id[item_email.id] = item
            ranked = sorted(
                scored_by_id.values(),
                key=lambda item: (item.score, item.email.received_at),
                reverse=True,
            )
            recommended_ids = {item.email.id for item in ranked[:3]}

            archived = 0
            would_archive = 0
            kept = 0
            for item_email, assessment in rows:
                critical = item_email.id in critical_ids
                scored = scored_by_id.get(item_email.id)
                archive = bool(
                    assessment is not None
                    and not critical
                    and item_email.id not in recommended_ids
                )
                if archive:
                    would_archive += 1
                    reason = email_recommend.archive_reason(
                        item_email, assessment, signals, now
                    )
                    if apply:
                        item_email.status = "archived"
                        if item_email.archived_at is None:
                            item_email.archived_at = now
                        item_email.archive_reason_text = reason
                        session.add(
                            EmailAction(
                                email_id=item_email.id,
                                user_id=user.id,
                                action="ai_archive",
                                created_at=now,
                            )
                        )
                        archived += 1
                else:
                    kept += 1
                print(
                    json.dumps(
                        {
                            "subject": item_email.subject[:80],
                            "decision": assessment.decision if assessment else None,
                            "importance": assessment.importance if assessment else None,
                            "urgency": assessment.urgency if assessment else None,
                            "critical": critical,
                            "score": scored.score if scored else None,
                            "topics": sorted(scored.candidate.topics)
                            if scored and scored.candidate
                            else [],
                            "reasons": scored.reasons if scored else [],
                            "archive": archive,
                        },
                        ensure_ascii=False,
                    )
                )
            if apply:
                await session.commit()
            print(
                json.dumps(
                    {
                        "user": email,
                        "total": len(rows),
                        "archived": archived,
                        "would_archive": would_archive,
                        "kept": kept,
                        "applied": apply,
                        "profile_topics": signals.canonical_topics,
                    },
                    ensure_ascii=False,
                )
            )
    finally:
        await engine.dispose()


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--user-email", required=True)
    parser.add_argument("--apply", action="store_true")
    parser.add_argument("--limit", type=int, default=500)
    args = parser.parse_args()
    asyncio.run(run(args.user_email, apply=args.apply, limit=args.limit))


if __name__ == "__main__":
    main()
