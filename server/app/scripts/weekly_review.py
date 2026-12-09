"""每周邮件活跃度审查。

把已归档、且已过最后活动时间、且 AI 判定重要性为 low 的邮件标记为
低活跃（activity=low）。低活跃邮件默认不再出现在收件箱已归档列表。

用法（容器内）：
    python -m app.scripts.weekly_review
建议由服务器 crontab 在每周日凌晨调用。
"""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime

from shared.db.models import Email, EmailAssessment
from sqlalchemy import select

from app.core.db import get_session_factory
from app.services.email_service import LOCAL_TZ, _latest_activity

logger = logging.getLogger(__name__)


async def review() -> int:
    """执行一次审查，返回标记为低活跃的邮件数量。"""
    factory = get_session_factory()
    marked = 0
    async with factory() as session:
        rows = await session.execute(
            select(Email, EmailAssessment.importance)
            .join(EmailAssessment, EmailAssessment.email_id == Email.id)
            .where(Email.status == "archived", Email.activity == "active")
        )
        now = datetime.now(LOCAL_TZ)
        for email, importance in rows:
            if importance != "low":
                continue
            latest = _latest_activity(email)
            if latest is not None and latest < now:
                email.activity = "low"
                marked += 1
        if marked:
            await session.commit()
    logger.info("weekly_review_done", extra={"marked": marked})
    return marked


def main() -> None:
    logging.basicConfig(level=logging.INFO)
    count = asyncio.run(review())
    print(f"marked_low_activity={count}")


if __name__ == "__main__":
    main()
