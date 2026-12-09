"""附件下载路由。

图片按 inline 返回以便预览；其他类型强制下载，避免浏览器执行
不可信的 HTML/SVG 内容。
"""

from __future__ import annotations

from urllib.parse import quote

from fastapi import APIRouter, Depends, HTTPException, Response
from sqlalchemy.ext.asyncio import AsyncSession

from back.app.admin.auth import require_admin
from back.app.admin.repositories.analytics_repository import (
    IMAGE_CONTENT_TYPES,
    AnalyticsRepository,
)
from back.app.core.db import get_session

router = APIRouter()
repository = AnalyticsRepository()


@router.get("/attachments/{attachment_id}")
async def download_attachment(
    attachment_id: str,
    _: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """返回附件内容。

    Args:
        attachment_id: 附件 ID。
        _: 管理员登录校验。
        session: 数据库会话。

    Returns:
        附件二进制响应；图片 inline，其他类型强制下载。
    """
    item = await repository.get_attachment(session, attachment_id)
    if item is None:
        raise HTTPException(status_code=404, detail="附件不存在")

    is_image = item.content_type in IMAGE_CONTENT_TYPES
    disposition = "inline" if is_image else "attachment"
    encoded_name = quote(item.filename)

    return Response(
        content=item.content,
        media_type=item.content_type,
        headers={
            "Content-Disposition": f"{disposition}; filename*=UTF-8''{encoded_name}",
            "X-Content-Type-Options": "nosniff",
            "Cache-Control": "private, max-age=300",
        },
    )
