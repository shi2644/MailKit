"""邮件列表与详情路由。"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, Query
from fastapi.responses import Response
from shared.db.models import User
from sqlalchemy.ext.asyncio import AsyncSession

from app.api.deps import get_current_user
from app.core.db import get_db_session
from app.schemas.email import (
    ArchiveDigestListResponse,
    ArchiveDigestSummary,
    EmailActionRequest,
    EmailActionResponse,
    EmailDetailResponse,
    EmailDigestResponse,
    EmailFeedbackRequest,
    EmailListResponse,
)
from app.services import email_service

router = APIRouter(prefix="/emails", tags=["emails"])


@router.get("", response_model=EmailListResponse)
async def list_emails(
    mailbox_id: str | None = Query(default=None),
    limit: int = Query(default=200, ge=1, le=200),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> EmailListResponse:
    """列出当前用户已入库的邮件。"""
    items, total = await email_service.list_emails(
        session, user, mailbox_id=mailbox_id, limit=limit
    )
    return EmailListResponse(items=items, total=total)


@router.get("/digest", response_model=EmailDigestResponse)
async def email_digest(
    days: int = Query(default=30, ge=1, le=365),
    digest_id: str | None = Query(default=None),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> EmailDigestResponse:
    """返回最近一次或指定的一次归档简报。"""
    return await email_service.build_digest(
        session, user, days=days, digest_id=digest_id
    )


@router.get("/digests", response_model=ArchiveDigestListResponse)
async def email_digests(
    limit: int = Query(default=20, ge=1, le=50),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> ArchiveDigestListResponse:
    """返回归档简报历史，供卡片列表展示。"""
    digests = await email_service.list_archive_digests(
        session, user, limit=limit
    )
    return ArchiveDigestListResponse(
        items=[
            ArchiveDigestSummary(
                id=item.id,
                title=item.title,
                summary=item.summary,
                email_count=item.email_count,
                generated_at=item.created_at,
                window_start=item.window_start,
                window_end=item.window_end,
            )
            for item in digests
        ]
    )


@router.get("/{email_id}", response_model=EmailDetailResponse)
async def get_email(
    email_id: str,
    include_body: bool = Query(default=True),
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> EmailDetailResponse:
    """读取一封邮件的研判与附件元数据；正文可按需省略。"""
    return await email_service.get_email(
        session, user, email_id, include_body=include_body
    )


@router.post("/{email_id}/actions", response_model=EmailActionResponse)
async def apply_email_action(
    email_id: str,
    payload: EmailActionRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> EmailActionResponse:
    """对邮件执行操作：归档、待办、完成、删除等。"""
    result = await email_service.apply_action(session, user, email_id, payload.action)
    return EmailActionResponse(
        status=result.status,
        schedule_created=result.schedule_created,
        missing_time=result.missing_time,
    )


@router.post("/{email_id}/feedback", response_model=EmailActionResponse)
async def submit_email_feedback(
    email_id: str,
    payload: EmailFeedbackRequest,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> EmailActionResponse:
    """记录对研判结果的纠正，并按类型联动邮件状态。"""
    status = await email_service.record_feedback(
        session, user, email_id, payload.feedback_type, payload.note
    )
    return EmailActionResponse(status=status)


@router.get("/{email_id}/attachments/{attachment_id}")
async def download_attachment(
    email_id: str,
    attachment_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    """下载附件内容；只能下载属于当前用户的邮件附件。"""
    attachment = await email_service.get_attachment(
        session, user, email_id, attachment_id
    )
    filename = attachment.filename or "attachment"
    disposition = f"inline; filename*=UTF-8''{quote(filename)}"
    return Response(
        content=attachment.content,
        media_type=attachment.content_type or "application/octet-stream",
        headers={"Content-Disposition": disposition},
    )


@router.get("/{email_id}/original.eml")
async def download_original_eml(
    email_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    """下载整封邮件的 .eml 文件（原文渲染失败时的兜底通道）。"""
    content, filename = await email_service.get_original_eml(
        session, user, email_id
    )
    disposition = f"attachment; filename*=UTF-8''{quote(filename)}"
    return Response(
        content=content,
        media_type="message/rfc822",
        headers={"Content-Disposition": disposition},
    )


@router.get("/{email_id}/original.text")
async def download_original_text(
    email_id: str,
    user: User = Depends(get_current_user),
    session: AsyncSession = Depends(get_db_session),
) -> Response:
    """下载整封邮件的纯文本（复制纯文本的兜底通道）。"""
    content, filename = await email_service.get_original_text(
        session, user, email_id
    )
    disposition = f"attachment; filename*=UTF-8''{quote(filename)}"
    return Response(
        content=content.encode("utf-8"),
        media_type="text/plain; charset=utf-8",
        headers={"Content-Disposition": disposition},
    )
