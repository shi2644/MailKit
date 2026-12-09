"""用已存的 AI 研判结果重算四象限结论。

不调用大模型：直接读取 `email_assessments.analysis_json`（缺失时回退到
`emails.analysis_json`）里的 `missed_impact` 与时间字段，按当前分档规则
重新计算 importance / urgency / decision，并应用课程、考试、老师/助教
发件人的规则加分。适用于重要性策略调整后的批量重判。

用法（容器内）：
    python -m worker.app.ai.reassess
    python -m worker.app.ai.reassess --dry-run
    python -m worker.app.ai.reassess --limit 100

日志与输出只包含数量统计与等级迁移，不包含邮件内容。
"""

from __future__ import annotations

import argparse
import asyncio
import logging
from dataclasses import dataclass, field
from datetime import UTC

from shared.db.models import Email, EmailAssessment
from shared.db.session import create_engine, create_session_factory
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession
from sqlalchemy.orm import load_only

from worker.app.ai.pipeline import (
    STATUS_SUCCESS,
    apply_derivation,
    derive_assessment,
)
from worker.app.core.config import WorkerSettings

logger = logging.getLogger(__name__)

#: 每处理多少条提交一次，避免长事务占用连接。
BATCH_SIZE = 200


@dataclass
class ReassessStats:
    """一次重判的统计结果。"""

    processed: int = 0
    #: 重要性等级发生变化的条数。
    changed: int = 0
    #: 命中课程/考试/老师规则、分数被加分的条数。
    boosted: int = 0
    skipped: int = 0
    #: 旧重要性 → 新重要性 → 数量。
    transitions: dict[tuple[str, str], int] = field(default_factory=dict)


async def reassess_assessments(
    session: AsyncSession,
    *,
    limit: int = 0,
    dry_run: bool = False,
) -> ReassessStats:
    """重算全部成功研判记录的派生字段。

    Args:
        session: 数据库会话；非 dry-run 时由本函数提交。
        limit: 最多处理多少条；0 表示全部。
        dry_run: 只统计，不写库。

    Returns:
        处理数量、重要性变化数量与等级迁移统计。
    """
    statement = (
        select(EmailAssessment, Email)
        .join(Email, Email.id == EmailAssessment.email_id)
        # 只取判重所需的列，不把邮件正文读进内存。
        .options(
            load_only(
                Email.id,
                Email.received_at,
                Email.analysis_json,
                Email.sender_name,
                Email.sender_address,
            )
        )
        .where(EmailAssessment.status == STATUS_SUCCESS)
        .order_by(EmailAssessment.assessed_at)
    )
    if limit > 0:
        statement = statement.limit(limit)

    stats = ReassessStats()
    rows = (await session.execute(statement)).all()
    for index, (assessment, email) in enumerate(rows, start=1):
        data = assessment.analysis_json or email.analysis_json
        if not isinstance(data, dict):
            stats.skipped += 1
            continue

        received_at = email.received_at
        if received_at.tzinfo is None:
            received_at = received_at.replace(tzinfo=UTC)
        try:
            derived = derive_assessment(
                data,
                received_at=received_at.isoformat(),
                sender_name=email.sender_name or "",
                sender_address=email.sender_address or "",
            )
        except (AttributeError, KeyError, TypeError, ValueError):
            # 旧版分析 JSON 可能缺少必要字段；跳过并计数，不中断整批。
            stats.skipped += 1
            continue

        if derived.importance != assessment.importance:
            key = (assessment.importance, derived.importance)
            stats.transitions[key] = stats.transitions.get(key, 0) + 1
            stats.changed += 1
        if derived.boost:
            stats.boosted += 1

        if not dry_run:
            apply_derivation(assessment, data, derived)
            # 详情页读取 emails.analysis_json，同步刷新，避免两处结论不一致。
            email.analysis_json = assessment.analysis_json

        stats.processed += 1
        if not dry_run and index % BATCH_SIZE == 0:
            await session.commit()

    if not dry_run:
        await session.commit()
    return stats


def _parse_args() -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(
        description="用已存 AI 研判结果重算邮件四象限结论"
    )
    parser.add_argument(
        "--dry-run",
        action="store_true",
        help="只统计等级迁移，不写库",
    )
    parser.add_argument(
        "--limit",
        type=int,
        default=0,
        help="最多处理多少条，0 表示全部",
    )
    return parser.parse_args()


async def main() -> int:
    """执行重判并输出统计。"""
    args = _parse_args()
    settings = WorkerSettings()
    logging.basicConfig(level=settings.log_level)

    engine = create_engine(settings.resolved_database_url)
    factory = create_session_factory(engine)
    try:
        async with factory() as session:
            stats = await reassess_assessments(
                session, limit=args.limit, dry_run=args.dry_run
            )
    finally:
        await engine.dispose()

    for (old, new), count in sorted(stats.transitions.items()):
        print(f"{old} -> {new}: {count}")
    print(
        f"processed={stats.processed} changed={stats.changed} "
        f"boosted={stats.boosted} skipped={stats.skipped} "
        f"dry_run={args.dry_run}"
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
