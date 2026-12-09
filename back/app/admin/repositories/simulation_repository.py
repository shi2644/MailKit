"""后台模拟测试邮件：运行记录与处理状态。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime, timedelta

from shared.contracts.simulation import simulation_kind
from shared.db.models import Email, EmailAssessment, EmailSimulationRun, Mailbox, User
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

RUN_LIMIT = 80
ARRIVAL_WAIT = timedelta(minutes=15)


@dataclass(frozen=True)
class SimulationRunRow:
    id: str
    target_email: str
    kind: str
    kind_label: str
    subject: str
    status: str
    stage: str
    error: str | None
    email_id: str | None
    importance: str | None
    urgency: str | None
    decision: str | None
    summary: str | None
    created_at: datetime
    sent_at: datetime | None


def _aware(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value if value.tzinfo is not None else value.replace(tzinfo=UTC)


class SimulationAdminRepository:
    """负责模拟记录关联、状态推导和地址候选。"""

    async def _link_runs(self, session: AsyncSession) -> None:
        rows = list(
            await session.scalars(
                select(EmailSimulationRun)
                .where(
                    EmailSimulationRun.status == "sent",
                    EmailSimulationRun.email_id.is_(None),
                )
                .order_by(EmailSimulationRun.created_at.desc())
                .limit(RUN_LIMIT)
            )
        )
        changed = False
        for run in rows:
            email = await session.scalar(
                select(Email)
                .where(Email.subject.ilike(f"%{run.token}%"))
                .order_by(Email.received_at.desc())
                .limit(1)
            )
            if email is not None:
                run.email_id = email.id
                changed = True
        if changed:
            await session.commit()

    async def list_runs(
        self, session: AsyncSession, *, limit: int = RUN_LIMIT
    ) -> list[SimulationRunRow]:
        await self._link_runs(session)
        rows = (
            await session.execute(
                select(
                    EmailSimulationRun,
                    Email,
                    EmailAssessment,
                )
                .outerjoin(Email, Email.id == EmailSimulationRun.email_id)
                .outerjoin(EmailAssessment, EmailAssessment.email_id == Email.id)
                .order_by(EmailSimulationRun.created_at.desc())
                .limit(limit)
            )
        ).all()
        now = datetime.now(UTC)
        result: list[SimulationRunRow] = []
        for run, email, assessment in rows:
            if run.status == "failed":
                stage = "发送失败"
            elif run.status == "sending" and email is None:
                stage = "发送中"
            elif email is None:
                sent_at = _aware(run.sent_at)
                stage = (
                    "未到达"
                    if sent_at is not None and now - sent_at > ARRIVAL_WAIT
                    else "等待到达"
                )
            elif assessment is not None:
                if email.status == "archived":
                    stage = "已归档"
                elif email.status == "handled":
                    stage = "已完成"
                elif email.status == "pending":
                    stage = "待处理"
                else:
                    stage = "已研判"
            else:
                stage = "已到达待研判"
            definition = simulation_kind(run.kind)
            result.append(
                SimulationRunRow(
                    id=run.id,
                    target_email=run.target_email,
                    kind=run.kind,
                    kind_label=definition["label"],
                    subject=run.subject,
                    status=run.status,
                    stage=stage,
                    error=run.error,
                    email_id=email.id if email is not None else None,
                    importance=assessment.importance if assessment else None,
                    urgency=assessment.urgency if assessment else None,
                    decision=assessment.decision if assessment else None,
                    summary=assessment.summary if assessment else None,
                    created_at=run.created_at,
                    sent_at=run.sent_at,
                )
            )
        return result

    async def target_options(self, session: AsyncSession) -> list[str]:
        addresses = set(
            await session.scalars(
                select(Mailbox.address).where(Mailbox.status == "active")
            )
        )
        logins = set(await session.scalars(select(User.login_email)))
        return sorted(
            item for item in addresses | logins if isinstance(item, str) and item
        )
