"""告警与自检记录的查询。"""

from __future__ import annotations

from shared.db.models import SelfCheckRun, SystemAlert
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

ALERT_ACTIVE = "active"
LATEST_RUN_LIMIT = 200


class AlertRepository:
    """只读查询活动告警与自检最近结果。"""

    async def list_active_alerts(
        self, session: AsyncSession
    ) -> list[SystemAlert]:
        """返回全部活动告警，最近出现的排在前面。"""
        rows = await session.scalars(
            select(SystemAlert)
            .where(SystemAlert.status == ALERT_ACTIVE)
            .order_by(SystemAlert.last_seen_at.desc())
        )
        return list(rows)

    async def latest_runs(
        self, session: AsyncSession
    ) -> dict[str, SelfCheckRun]:
        """返回每个自检最近一次运行记录，键为自检 code。"""
        rows = await session.scalars(
            select(SelfCheckRun)
            .order_by(SelfCheckRun.checked_at.desc())
            .limit(LATEST_RUN_LIMIT)
        )
        latest: dict[str, SelfCheckRun] = {}
        for run in rows:
            latest.setdefault(run.check_code, run)
        return latest

    async def get_alert(
        self, session: AsyncSession, alert_id: str
    ) -> SystemAlert | None:
        """按 ID 读取单条告警。"""
        return await session.get(SystemAlert, alert_id)

    async def runs_for_check(
        self, session: AsyncSession, check_code: str, limit: int = 20
    ) -> list[SelfCheckRun]:
        """返回某个自检最近的运行记录（新的在前）。"""
        rows = await session.scalars(
            select(SelfCheckRun)
            .where(SelfCheckRun.check_code == check_code)
            .order_by(SelfCheckRun.checked_at.desc())
            .limit(limit)
        )
        return list(rows)
