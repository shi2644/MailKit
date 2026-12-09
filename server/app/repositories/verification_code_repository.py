"""验证码数据库读写。"""

from __future__ import annotations

from datetime import datetime

from shared.db.models import VerificationCode
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import AsyncSession


async def create_code(
    session: AsyncSession,
    email: str,
    purpose: str,
    code_hash: str,
    expires_at: datetime,
) -> VerificationCode:
    """创建一条验证码记录。"""
    code = VerificationCode(
        email=email,
        purpose=purpose,
        code_hash=code_hash,
        expires_at=expires_at,
    )
    session.add(code)
    await session.flush()
    return code


async def latest_code(
    session: AsyncSession,
    email: str,
    purpose: str,
) -> VerificationCode | None:
    """取最近一条验证码（含已消费），用于发送频率限制。"""
    return await session.scalar(
        select(VerificationCode)
        .where(
            VerificationCode.email == email,
            VerificationCode.purpose == purpose,
        )
        .order_by(VerificationCode.created_at.desc())
        .limit(1)
    )


async def latest_pending_code(
    session: AsyncSession,
    email: str,
    purpose: str,
) -> VerificationCode | None:
    """取最近一条未消费验证码。"""
    return await session.scalar(
        select(VerificationCode)
        .where(
            VerificationCode.email == email,
            VerificationCode.purpose == purpose,
            VerificationCode.consumed_at.is_(None),
        )
        .order_by(VerificationCode.created_at.desc())
        .limit(1)
    )


async def count_codes_since(
    session: AsyncSession,
    email: str,
    purpose: str,
    since: datetime,
) -> int:
    """统计时间窗口内发送的验证码数量。"""
    count = await session.scalar(
        select(func.count())
        .select_from(VerificationCode)
        .where(
            VerificationCode.email == email,
            VerificationCode.purpose == purpose,
            VerificationCode.created_at >= since,
        )
    )
    return int(count or 0)
