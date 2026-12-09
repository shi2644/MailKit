"""单封邮件处理的业务编排——「处理一封邮件」的唯一入口。

输入：mail.ingested 的一条队列消息体。
输出：数据库中的邮件记录 + 必要时一条 mail.assess 研判任务。

实现进度：
- [x] 1. 解码与校验：从队列消息中取出 RawMailMessage；
- [x] 2. 第一层处理：还原原始邮件，提取外层发件人（parser.parse_forwarded_mail）；
- [x] 3. 归属：原始收件人 → 绑定用户；未绑定则计数、黑名单与留档（resolve_inbound）；
- [x] 4. 入库：绑定用户的完整邮件写入 emails（storage.save_email）；
- [x] 5. 哈希去重：原始正文 SHA-256 命中缓存则复用分析结果，
      未命中则投递研判任务（analysis.py / assessment_publisher.py），
      AI 研判本身的消费者尚未实现；
- [x] 6. 返回处理结果（ProcessedEmail）。

错误约定：
- 可恢复错误（数据库/Redis 暂时不可用）：直接抛出，consumer 不 ack；
- 不可恢复错误（消息体非法、base64 损坏、解析失败）：抛 ValueError，
  由 consumer 记录并 ack/丢弃；
- 日志不得包含邮件原文、附件内容或授权码；本模块当前不写日志。
"""

from __future__ import annotations

from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any

from shared.contracts.queue_messages import (
    RAW_MAIL_SCHEMA_VERSION,
    AssessmentRequest,
    RawMailMessage,
)
from shared.db.models import Email
from sqlalchemy.ext.asyncio import AsyncSession

from worker.app.pipeline.analysis import apply_analysis_cache
from worker.app.pipeline.assessment_publisher import AssessmentPublisher
from worker.app.pipeline.blacklist import UnboundAddressGuard
from worker.app.pipeline.parser import ForwardedMail, parse_forwarded_mail
from worker.app.pipeline.storage import (
    BoundUser,
    find_bound_user,
    find_bound_user_by_display_ids,
    save_blacklist_entry,
    save_email,
    save_unbound_email,
    student_ids_from_display_name,
)
from worker.app.pipeline.test_binding import handle_test_binding


def decode_raw_mail(payload: dict[str, Any]) -> RawMailMessage:
    """从 mail.ingested 队列消息体中取出原始邮件对象。

    只做解码与契约校验，不解析邮件内容、不访问数据库。

    Args:
        payload: Redis Streams 中 mail.ingested 的消息体。

    Returns:
        原始邮件对象；调用 `raw_bytes()` 可得到 RFC822 原始字节。

    Raises:
        ValueError: 必填字段缺失、类型不正确，或 schema_version 不受支持。
    """
    message = RawMailMessage.from_payload(payload)
    if message.schema_version != RAW_MAIL_SCHEMA_VERSION:
        raise ValueError(f"不支持的原始邮件消息版本：{message.schema_version}")
    return message


def process_first_layer(payload: dict[str, Any]) -> ForwardedMail:
    """第一层处理：从队列消息还原原始邮件与归属线索。

    提取外层发件人（用户已绑定的邮箱，供后续匹配 user_id）、
    正文中的原始发件人与原始正文。不访问数据库、不写队列。

    Args:
        payload: Redis Streams 中 mail.ingested 的消息体。

    Returns:
        第一层处理结果；`user_id` 为 None，由后续归属步骤填充。

    Raises:
        ValueError: 消息体非法、schema_version 不受支持或 base64 损坏。
    """
    raw_mail = decode_raw_mail(payload)
    return parse_forwarded_mail(raw_mail.uid, raw_mail.raw_bytes())


@dataclass(frozen=True)
class Resolution:
    """收件人归属结果。

    Attributes:
        mail: 第一层处理结果；命中用户时 `user_id` 已填充。
        user: 命中的绑定用户信息；未绑定时为 None。
        blacklisted_addresses: 当前已在黑名单中的地址。
    """

    mail: ForwardedMail
    user: BoundUser | None
    blacklisted_addresses: tuple[str, ...] = ()


async def resolve_inbound(
    forwarded: ForwardedMail,
    *,
    session: AsyncSession,
    guard: UnboundAddressGuard,
) -> Resolution:
    """检查外层发件人地址，返回绑定用户或执行未绑定保护。

    归属地址只取外层发件人：即 QQ 邮箱抬头显示的发件人，也就是用户绑定的邮箱。
    转发头块里的「收件人」是原始邮件内容，经常等于原发件人，不参与归属或黑名单。

    同一邮箱可能有学号与姓名两种地址（如 `test@example.com` 与
    `alias@example.com`）：先按地址/别名精确匹配；未命中时，
    从外层显示名（如 `Haoyu Shi (SSE,202600000)`）提取学号，
    在**同一域名**内找唯一对应的绑定邮箱。

    注意：普通邮件不写别名。地址关联只能由绑定测试邮件建立
    （见 `test_binding.py`），避免陌生邮件污染归属关系。

    未绑定分支：
    - 地址已在黑名单：跳过；
    - 否则 Redis 计数（6 小时内 3 次），保存邮件到 unbound_emails；
    - 第 3 次命中时写入 email_blacklist，并加入 Redis 黑名单。

    Args:
        forwarded: 第一层处理结果。
        session: 数据库会话；未绑定分支由本函数提交。
        guard: 未绑定地址计数器与黑名单。

    Returns:
        归属结果；命中用户时 `mail.user_id` 已填充。
    """
    address = forwarded.forwarder_address.strip().lower()
    if not address:
        return Resolution(mail=forwarded, user=None)

    bound = await find_bound_user(session, (address,))
    if bound is not None:
        return Resolution(
            mail=replace(forwarded, user_id=bound.user_id),
            user=bound,
        )

    if forwarded.forwarder_name and "@" in address:
        domain = address.rsplit("@", 1)[1]
        bound = await find_bound_user_by_display_ids(
            session,
            domain,
            student_ids_from_display_name(forwarded.forwarder_name),
        )
        if bound is not None:
            return Resolution(
                mail=replace(forwarded, user_id=bound.user_id),
                user=bound,
            )

    if await guard.is_blacklisted(address):
        # 黑名单只用于抑制重复计数与噪声，邮件本身仍要留档，
        # 否则解绑期间收到、之后又无法归属的邮件会永久丢失。
        await save_unbound_email(session, forwarded, address)
        await session.commit()
        return Resolution(
            mail=forwarded,
            user=None,
            blacklisted_addresses=(address,),
        )

    count, just_blacklisted = await guard.register(address)
    await save_unbound_email(session, forwarded, address)
    if just_blacklisted:
        await save_blacklist_entry(session, address, count)

    await session.commit()
    return Resolution(
        mail=forwarded,
        user=None,
        blacklisted_addresses=(address,) if just_blacklisted else (),
    )


@dataclass(frozen=True)
class ProcessedEmail:
    """一封队列邮件的最终处理结果。

    Attributes:
        mail: 第一层处理结果；命中用户时 `user_id` 已填充。
        user: 命中的绑定用户；未绑定时为 None。
        email_id: 入库后的 `emails.id`；未命中用户或重复投递时见 `duplicate`。
        duplicate: 是否因 `(mailbox_id, provider_message_id)` 已存在而跳过插入。
        blacklisted_addresses: 本次触发黑名单的地址。
        body_sha256: 原始正文哈希；未命中用户或测试邮件时为 None。
        analysis_reused: 是否按哈希复用了已有 AI 分析结果。
        assessment_published: 本次是否投递了 AI 研判任务。
    """

    mail: ForwardedMail
    user: BoundUser | None
    email_id: str | None = None
    duplicate: bool = False
    blacklisted_addresses: tuple[str, ...] = ()
    #: 是否命中绑定测试邮件（测试邮件不作为普通邮件入库）。
    test_binding: bool = False
    body_sha256: str | None = None
    analysis_reused: bool = False
    assessment_published: bool = False


async def process_inbound(
    payload: dict[str, Any],
    *,
    session: AsyncSession,
    guard: UnboundAddressGuard,
    publisher: AssessmentPublisher | None = None,
) -> ProcessedEmail:
    """处理一封 `mail.ingested` 邮件：还原 → 归属 → 入库 → 哈希去重。

    命中绑定用户时，把还原后的完整邮件（正文、发件人、收件人、附件）
    写入 `emails` / `email_attachments`；重复投递按唯一键幂等。
    入库后按原始正文 SHA-256 查分析缓存：命中则直接复用分析结果，
    未命中则在事务提交后投递 `mail.assess` 研判任务。
    未命中用户时走 `resolve_inbound` 的未绑定保护分支。

    Args:
        payload: Redis Streams 中 mail.ingested 的消息体。
        session: 数据库会话；成功路径由本函数提交。
        guard: 未绑定地址计数器与黑名单。
        publisher: 研判任务发布器；为 None 时不投递（测试用），
            生产由 consumer 注入。

    Returns:
        处理结果，供 consumer 记录指标。

    Raises:
        ValueError: 消息体非法或 MIME 无法解析（不可恢复）。
    """
    forwarded = process_first_layer(payload)

    test_result = await handle_test_binding(session, forwarded)
    if test_result is not None:
        return ProcessedEmail(
            mail=forwarded,
            user=test_result.user,
            test_binding=True,
        )

    resolution = await resolve_inbound(forwarded, session=session, guard=guard)

    if resolution.user is None:
        return ProcessedEmail(
            mail=resolution.mail,
            user=None,
            blacklisted_addresses=resolution.blacklisted_addresses,
        )

    email_id, created = await save_email(session, resolution.mail, resolution.user)
    email = await session.get(Email, email_id)
    if email is None:
        # 同一事务内刚 flush 的记录必然可读；读不到说明数据异常。
        raise ValueError("邮件刚入库却无法读取")
    outcome = await apply_analysis_cache(session, resolution.mail, email)
    await session.commit()

    request = None
    if outcome.needs_assessment:
        request = AssessmentRequest(
            email_id=email_id,
            user_id=resolution.user.user_id,
            body_sha256=outcome.body_sha256,
            requested_at=datetime.now(UTC).isoformat(),
        )
    published = False
    if request is not None and publisher is not None:
        # 发布失败直接抛出：consumer 不 ack，重投后按幂等键补发。
        await publisher.publish(request)
        published = True

    return ProcessedEmail(
        mail=resolution.mail,
        user=resolution.user,
        email_id=email_id,
        duplicate=not created,
        blacklisted_addresses=resolution.blacklisted_addresses,
        body_sha256=outcome.body_sha256,
        analysis_reused=outcome.cache_hit,
        assessment_published=published,
    )
