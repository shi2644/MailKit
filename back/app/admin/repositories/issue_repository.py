"""管理后台：聊天助手问题反馈的查询与处理。"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any

from shared.db.models import AgentIssueReport, User
from sqlalchemy import or_, select
from sqlalchemy.ext.asyncio import AsyncSession

ISSUE_STATUSES = ("open", "resolved", "ignored")
ISSUE_LIMIT = 200


@dataclass(frozen=True)
class IssueReportRow:
    """问题反馈列表/详情行。"""

    id: str
    user_id: str
    user_label: str
    login_email: str | None
    session_id: str | None
    source: str
    issue_text: str
    status: str
    admin_note: str | None
    created_at: datetime
    resolved_at: datetime | None
    messages: list[dict[str, Any]]
    summary: str | None
    trace: dict[str, Any] | None

    @property
    def message_count(self) -> int:
        """反馈快照里保存的消息条数。"""
        return len(self.messages)


def _user_label(user: User) -> str:
    """用户展示名：昵称优先，其次登录邮箱。"""
    return user.display_name or user.login_email or user.id


def _dict(value: object) -> dict[str, Any]:
    """只接受 JSON 对象。"""
    return value if isinstance(value, dict) else {}


def _message_list(value: object) -> list[dict[str, Any]]:
    """只保留快照消息里的对象项。"""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, dict)]


def _row(report: AgentIssueReport, user: User) -> IssueReportRow:
    """ORM 行 → 页面结构。"""
    context = _dict(report.context)
    trace = context.get("trace")
    return IssueReportRow(
        id=report.id,
        user_id=report.user_id,
        user_label=_user_label(user),
        login_email=user.login_email,
        session_id=report.session_id,
        source=report.source,
        issue_text=report.issue_text,
        status=report.status,
        admin_note=report.admin_note,
        created_at=report.created_at,
        resolved_at=report.resolved_at,
        messages=_message_list(context.get("messages")),
        summary=str(context.get("summary") or "") or None,
        trace=trace if isinstance(trace, dict) else None,
    )


class IssueAdminRepository:
    """问题反馈的读写。"""

    async def list_reports(
        self,
        session: AsyncSession,
        *,
        status: str | None = None,
        q: str | None = None,
        limit: int = ISSUE_LIMIT,
    ) -> list[IssueReportRow]:
        """按状态与关键词列出反馈，新的在前。"""
        stmt = (
            select(AgentIssueReport, User)
            .join(User, User.id == AgentIssueReport.user_id)
            .order_by(AgentIssueReport.created_at.desc())
            .limit(limit)
        )
        if status:
            stmt = stmt.where(AgentIssueReport.status == status)
        if q:
            pattern = f"%{q}%"
            stmt = stmt.where(
                or_(
                    AgentIssueReport.issue_text.ilike(pattern),
                    User.login_email.ilike(pattern),
                    User.display_name.ilike(pattern),
                )
            )
        rows = (await session.execute(stmt)).all()
        return [_row(report, user) for report, user in rows]

    async def get_report(
        self,
        session: AsyncSession,
        report_id: str,
    ) -> IssueReportRow | None:
        """按 ID 读取单条反馈。"""
        row = (
            await session.execute(
                select(AgentIssueReport, User)
                .join(User, User.id == AgentIssueReport.user_id)
                .where(AgentIssueReport.id == report_id)
            )
        ).first()
        if row is None:
            return None
        report, user = row
        return _row(report, user)

    async def update_report(
        self,
        session: AsyncSession,
        report_id: str,
        *,
        status: str,
        admin_note: str,
    ) -> bool:
        """更新处理状态与管理员备注。"""
        report = await session.get(AgentIssueReport, report_id)
        if report is None:
            return False
        report.status = status if status in ISSUE_STATUSES else "open"
        report.admin_note = admin_note.strip()[:4000] or None
        report.resolved_at = datetime.now(UTC) if report.status == "resolved" else None
        await session.commit()
        return True
