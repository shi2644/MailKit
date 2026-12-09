"""按 snippet 中的转发头发件人修正历史邮件的发件人字段。

背景：Outlook 式转发头使用「已发送」标签，旧解析器不识别该标签，整封
邮件走了普通邮件回退——`sender_name` / `sender_address` 记成了外层转发
地址，`recipients` 为空。`snippet` 是还原后正文的前 200 字，开头仍保留
原始「发件人:」行，可以按它复原；snippet 中没有发件人行时保持原样。

本脚本只用于修复历史数据；新邮件由修复后的解析器直接还原。

用法（worker 容器内，带 DATABASE_URL/POSTGRES_* 环境）：
    python -m worker.app.repair_senders --dry-run   # 只统计，不写入
    python -m worker.app.repair_senders --apply     # 写入数据库
"""

from __future__ import annotations

import argparse
import asyncio
import logging
import re
from dataclasses import dataclass

from shared.db.models import Email
from shared.db.session import create_engine, create_session_factory
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from worker.app.core.config import WorkerSettings
from worker.app.core.logging import configure_logging
from worker.app.pipeline.parser import extract_addresses, split_sender

logger = logging.getLogger(__name__)

# snippet 是 body_text 压缩空白后的单行文本，标签不在行首，
# 因此用「行首或空白后」作为边界，并把取值限制到下一个转发头标签为止。
_HEADER_LABELS = (
    "发件人",
    "已发送",
    "已发送时间",
    "发送时间",
    "发送日期",
    "收件人",
    "抄送",
    "主题",
    "重要性",
    "from",
    "sent",
    "date",
    "to",
    "cc",
    "subject",
    "importance",
)
_HEADER_STOP = r"(?=\s(?:" + "|".join(_HEADER_LABELS) + r")\s*[:：]|$)"
_SENDER_LINE = re.compile(
    r"(?:^|\s)(?:发件人|from)\s*[:：]\s*(?P<value>.+?)"
    + _HEADER_STOP,
    re.IGNORECASE | re.DOTALL,
)
_RECIPIENT_LINE = re.compile(
    # 只认中文「收件人」，避免英文正文里的 "to:" 误命中。
    r"(?:^|\s)收件人\s*[:：]\s*(?P<value>.+?)" + _HEADER_STOP,
    re.IGNORECASE | re.DOTALL,
)


@dataclass(frozen=True)
class RepairStats:
    """修复统计。"""

    scanned: int = 0
    sender_updated: int = 0
    recipients_updated: int = 0


def sender_from_snippet(
    snippet: str | None,
) -> tuple[str | None, str | None] | None:
    """从 snippet 中提取原始发件人。

    Args:
        snippet: 邮件列表摘要（正文前 200 字）。

    Returns:
        `(姓名, 邮箱)`；没有发件人行或没有邮箱地址时返回 None。
    """
    if not snippet:
        return None
    match = _SENDER_LINE.search(snippet)
    if match is None:
        return None
    name, address = split_sender(match.group("value"))
    if address is None:
        return None
    return name, address


def recipients_from_snippet(
    snippet: str | None,
    sender_address: str | None,
) -> tuple[str, ...]:
    """从 snippet 中提取原始收件人。

    Args:
        snippet: 邮件列表摘要。
        sender_address: 原始发件人地址；相同地址会从收件人中剔除。

    Returns:
        小写去重的收件人地址；snippet 中没有收件人行时返回空元组。
    """
    if not snippet:
        return ()
    match = _RECIPIENT_LINE.search(snippet)
    if match is None:
        return ()
    addresses = extract_addresses([match.group("value")])
    if sender_address:
        addresses = tuple(
            address for address in addresses if address != sender_address
        )
    return addresses


async def repair_emails(session: AsyncSession, *, apply: bool) -> RepairStats:
    """扫描全部邮件，按 snippet 修复发件人与缺失的收件人。

    Args:
        session: 数据库会话；`apply=True` 时由本函数提交。
        apply: False 时只统计不写入（演练）。

    Returns:
        扫描与更新数量。
    """
    scanned = sender_updated = recipients_updated = 0
    rows = await session.scalars(select(Email))
    for email in rows:
        scanned += 1
        parsed = sender_from_snippet(email.snippet)
        sender_address = email.sender_address
        if parsed is not None:
            name, address = parsed
            changed = (email.sender_name or None) != name or (
                (email.sender_address or "").lower() != address
            )
            if changed:
                if apply:
                    email.sender_name = name
                    email.sender_address = address
                sender_updated += 1
            sender_address = address

        if not email.recipients:
            recipients = recipients_from_snippet(email.snippet, sender_address)
            if recipients:
                if apply:
                    email.recipients = list(recipients)
                recipients_updated += 1

    if apply:
        await session.commit()
    return RepairStats(
        scanned=scanned,
        sender_updated=sender_updated,
        recipients_updated=recipients_updated,
    )


def _parse_args() -> argparse.Namespace:
    """解析命令行参数。"""
    parser = argparse.ArgumentParser(
        description="按 snippet 修复历史邮件的发件人字段"
    )
    parser.add_argument(
        "--apply",
        action="store_true",
        help="写入数据库；缺省为演练，只输出统计",
    )
    return parser.parse_args()


async def main() -> int:
    """执行修复。"""
    args = _parse_args()
    settings = WorkerSettings()
    configure_logging(settings.log_level)

    engine = create_engine(settings.resolved_database_url)
    session_factory = create_session_factory(engine)
    try:
        async with session_factory() as session:
            stats = await repair_emails(session, apply=args.apply)
    finally:
        await engine.dispose()

    logger.info(
        "repair_senders_done",
        extra={
            "applied": args.apply,
            "scanned": stats.scanned,
            "sender_updated": stats.sender_updated,
            "recipients_updated": stats.recipients_updated,
        },
    )
    return 0


if __name__ == "__main__":
    raise SystemExit(asyncio.run(main()))
