"""客户端告警路由：小程序加载失败时写入管理后台告警。"""

from __future__ import annotations

from datetime import UTC, datetime

from fastapi import APIRouter, Depends
from shared.db.models import SystemAlert, User
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.db import get_db_session
from app.schemas.alert import ClientAlertRequest

router = APIRouter(prefix="/client-alerts", tags=["alerts"])

TITLES = {"inbox_load_failure": "收件箱加载失败"}


@router.post("")
async def report_client_alert(
    payload: ClientAlertRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> dict[str, str]:
    """写入/更新一条活动告警，同一 check_code 只保留一条。"""
    now = datetime.now(UTC)
    alert = await session.scalar(
        select(SystemAlert).where(
            SystemAlert.check_code == payload.check_code,
            SystemAlert.status == "active",
        )
    )
    if alert is None:
        alert = SystemAlert(
            check_code=payload.check_code,
            severity="critical",
            title=TITLES.get(payload.check_code, payload.check_code),
            detail=payload.detail[:500],
            status="active",
            first_seen_at=now,
            last_seen_at=now,
        )
        session.add(alert)
    else:
        alert.last_seen_at = now
        alert.detail = payload.detail[:500]
    await session.commit()
    return {"status": "ok"}
