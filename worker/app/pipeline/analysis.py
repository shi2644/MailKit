"""AI 研判去重：原始正文 SHA-256 与已分析结果复用。

处理位置在邮件入库之后、`mail.assess` 研判之前：

1. 摘取**转发前**的原始正文（`forwarded.original.body_text`），
   规范化后计算 SHA-256，写入 `emails.body_sha256`；
2. 哈希命中 `email_analysis_cache` 时，把已有分析 JSON 复制到
   `emails.analysis_json`（来源标记 `cache`），不再进入 AI 研判；
3. 未命中时保持空结果，由 processor 投递 `mail.assess` 任务。

AI 研判流程（尚未实现）分析完成后应调用 `store_analysis_result`
回写缓存，之后的相同内容邮件即可直接复用。
"""

from __future__ import annotations

import hashlib
from dataclasses import dataclass

from shared.db.models import Email, EmailAnalysisCache
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession

from worker.app.pipeline.parser import ForwardedMail

#: `emails.analysis_source` 的取值：哈希命中复用 / AI 研判产生。
ANALYSIS_SOURCE_CACHE = "cache"
ANALYSIS_SOURCE_AI = "ai"


@dataclass(frozen=True)
class AnalysisOutcome:
    """哈希步骤的处理结果。

    Attributes:
        body_sha256: 原始正文的 SHA-256。
        cache_hit: 是否复用了已有分析结果。
        needs_assessment: 是否需要投递 AI 研判任务。
    """

    body_sha256: str
    cache_hit: bool
    needs_assessment: bool


def normalize_body_text(body_text: str) -> str:
    """规范化正文，避免换行风格差异导致相同内容哈希不同。

    Args:
        body_text: 还原后的原始正文。

    Returns:
        统一换行为 `\\n` 并去除首尾空白的正文。
    """
    return body_text.replace("\r\n", "\n").replace("\r", "\n").strip()


def original_body_sha256(forwarded: ForwardedMail) -> str:
    """按转发前的原始正文计算 SHA-256。

    正文为空时（如只有 HTML 正文的邮件）改用主题兜底，
    避免所有空正文邮件命中同一条缓存。

    Args:
        forwarded: 第一层处理结果，使用还原后的原始正文。

    Returns:
        小写十六进制哈希。
    """
    body = normalize_body_text(forwarded.original.body_text)
    if not body:
        body = f"subject:{forwarded.original.subject.strip()}"
    return hashlib.sha256(body.encode("utf-8")).hexdigest()


async def apply_analysis_cache(
    session: AsyncSession,
    forwarded: ForwardedMail,
    email: Email,
) -> AnalysisOutcome:
    """为刚入库的邮件登记正文哈希，并尝试复用已有分析结果。

    重复投递时以首次写入的哈希与结果为准，不重复入队或覆盖。

    Args:
        session: 数据库会话；写入随调用方事务提交。
        forwarded: 第一层处理结果。
        email: 刚入库的邮件记录。

    Returns:
        本封邮件的哈希与复用/研判决策。
    """
    body_hash = email.body_sha256 or original_body_sha256(forwarded)
    if email.body_sha256 is None:
        email.body_sha256 = body_hash

    if email.analysis_source is not None:
        return AnalysisOutcome(
            body_sha256=body_hash,
            cache_hit=email.analysis_source == ANALYSIS_SOURCE_CACHE,
            needs_assessment=False,
        )

    cache = await session.scalar(
        select(EmailAnalysisCache).where(
            EmailAnalysisCache.body_sha256 == body_hash
        )
    )
    if cache is not None and cache.analysis is not None:
        email.analysis_json = cache.analysis
        email.analysis_source = ANALYSIS_SOURCE_CACHE
        cache.hit_count = (cache.hit_count or 0) + 1
        return AnalysisOutcome(
            body_sha256=body_hash, cache_hit=True, needs_assessment=False
        )

    return AnalysisOutcome(
        body_sha256=body_hash, cache_hit=False, needs_assessment=True
    )


async def store_analysis_result(
    session: AsyncSession,
    *,
    body_sha256: str,
    analysis: dict[str, object],
    model_version: str = "",
) -> EmailAnalysisCache:
    """写入或更新一条分析缓存；由 AI 研判流程分析完成后调用。

    Args:
        session: 数据库会话；事务由调用方提交。
        body_sha256: 原始正文哈希。
        analysis: 分析结果 JSON。
        model_version: 产出分析的模型版本，便于后续失效判断。

    Returns:
        新建或更新后的缓存记录。
    """
    entry = await session.scalar(
        select(EmailAnalysisCache).where(
            EmailAnalysisCache.body_sha256 == body_sha256
        )
    )
    if entry is None:
        entry = EmailAnalysisCache(
            body_sha256=body_sha256,
            analysis=analysis,
            model_version=model_version,
        )
        session.add(entry)
        return entry

    entry.analysis = analysis
    if model_version:
        entry.model_version = model_version
    return entry
