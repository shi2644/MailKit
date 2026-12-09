"""管理后台：助手异常留痕查询。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime

from shared.db.models import AgentFailure, User
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

FAILURE_LIMIT = 300


@dataclass(frozen=True)
class FailureRow:
    """一条助手异常。"""

    id: str
    user_id: str | None
    user_label: str
    login_email: str | None
    session_id: str | None
    source: str
    stage: str
    request_text: str
    reason: str
    detail: str | None
    created_at: datetime


class FailureAdminRepository:
    """异常记录只读查询。"""

    async def list_failures(
        self,
        session: AsyncSession,
        *,
        source: str | None = None,
        stage: str | None = None,
        q: str | None = None,
        limit: int = FAILURE_LIMIT,
    ) -> list[FailureRow]:
        """按最近时间倒序列出异常，可按来源/阶段/关键词筛选。"""
        stmt = (
            select(AgentFailure, User)
            .outerjoin(User, User.id == AgentFailure.user_id)
            .order_by(AgentFailure.created_at.desc())
            .limit(limit)
        )
        if source:
            stmt = stmt.where(AgentFailure.source == source)
        if stage:
            stmt = stmt.where(AgentFailure.stage == stage)
        if q:
            pattern = f"%{q}%"
            stmt = stmt.where(
                or_(
                    AgentFailure.request_text.ilike(pattern),
                    AgentFailure.reason.ilike(pattern),
                    User.login_email.ilike(pattern),
                    User.display_name.ilike(pattern),
                )
            )
        rows = (await session.execute(stmt)).all()
        return [
            FailureRow(
                id=failure.id,
                user_id=failure.user_id,
                user_label=(
                    user.display_name or user.login_email or user.id
                    if user is not None
                    else "未绑定用户"
                ),
                login_email=user.login_email if user is not None else None,
                session_id=failure.session_id,
                source=failure.source,
                stage=failure.stage,
                request_text=failure.request_text,
                reason=failure.reason,
                detail=failure.detail,
                created_at=failure.created_at,
            )
            for failure, user in rows
        ]
