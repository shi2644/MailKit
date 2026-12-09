"""后台模拟测试邮件：生成测试邮件、发送并记录追踪编号。"""

from __future__ import annotations

import asyncio
import secrets
import smtplib
from datetime import UTC, datetime
from email.message import EmailMessage
from email.utils import formataddr, make_msgid
from typing import Protocol

from shared.contracts.simulation import (
    DEFAULT_SIMULATION_KIND,
    SIMULATION_KINDS,
    render_simulation_body,
    simulation_kind,
)
from shared.db.models import EmailSimulationRun
from sqlalchemy.ext.asyncio import AsyncSession

from app.core.config import settings
from app.core.validation import normalize_email


class SimulationDeliveryError(Exception):
    """模拟邮件发送失败。"""


class SimulationSender(Protocol):
    async def send(
        self,
        *,
        target_email: str,
        subject: str,
        body: str,
        sender_name: str,
    ) -> str:
        """发送模拟邮件并返回 Message-ID。"""
        ...


class SmtpSimulationSender:
    """使用主项目 SMTP 配置发送模拟邮件。"""

    async def send(
        self,
        *,
        target_email: str,
        subject: str,
        body: str,
        sender_name: str,
    ) -> str:
        if not settings.smtp_host or not settings.smtp_from:
            raise SimulationDeliveryError("邮件服务未配置")
        return await asyncio.to_thread(
            self._send_sync, target_email, subject, body, sender_name
        )

    def _send_sync(
        self,
        target_email: str,
        subject: str,
        body: str,
        sender_name: str,
    ) -> str:
        domain = settings.smtp_from.rsplit("@", 1)[-1] or "mailkit.local"
        message_id = make_msgid(domain=domain)
        message = EmailMessage()
        message["Subject"] = subject
        message["From"] = formataddr((sender_name, settings.smtp_from))
        message["To"] = target_email
        message["Message-ID"] = message_id
        message.set_content(body)
        try:
            if settings.smtp_use_ssl:
                server = smtplib.SMTP_SSL(
                    settings.smtp_host, settings.smtp_port, timeout=12
                )
            else:
                server = smtplib.SMTP(
                    settings.smtp_host, settings.smtp_port, timeout=12
                )
                server.starttls()
            with server:
                if settings.smtp_username:
                    server.login(
                        settings.smtp_username,
                        settings.smtp_password.get_secret_value(),
                    )
                server.send_message(message)
        except (OSError, smtplib.SMTPException) as exc:
            raise SimulationDeliveryError("模拟邮件发送失败") from exc
        return message_id


def get_simulation_sender() -> SimulationSender:
    return SmtpSimulationSender()


async def send_simulation(
    session: AsyncSession,
    sender: SimulationSender,
    *,
    target_email: str,
    kind: str,
    subject: str,
    body: str,
    created_by: str,
) -> EmailSimulationRun:
    """发送一封模拟测试邮件，并保存追踪记录。"""
    if kind not in SIMULATION_KINDS:
        kind = DEFAULT_SIMULATION_KIND
    definition = simulation_kind(kind)
    target = normalize_email(target_email)
    now = datetime.now(UTC)
    token = f"SIM-{secrets.token_hex(4).upper()}"
    base_subject = (subject or definition["subject"]).strip()[:180]
    actual_subject = f"{base_subject} [{token}]"
    content = (body or "").strip()
    if not content:
        content = render_simulation_body(kind, now)
    content = (
        f"{content}\n\n---\n"
        f"MailKit 模拟测试邮件\n"
        f"类型：{definition['label']}\n"
        f"测试编号：{token}\n"
    )
    run = EmailSimulationRun(
        created_by=created_by,
        target_email=target,
        kind=kind,
        subject=actual_subject,
        token=token,
        status="sending",
        created_at=now,
    )
    session.add(run)
    await session.commit()
    try:
        message_id = await sender.send(
            target_email=target,
            subject=actual_subject,
            body=content,
            sender_name=definition["sender"],
        )
    except Exception as exc:  # noqa: BLE001 - 页面展示失败原因
        run.status = "failed"
        run.error = f"{type(exc).__name__}: {exc}"[:500]
        await session.commit()
        return run
    run.status = "sent"
    run.message_id = message_id
    run.sent_at = datetime.now(UTC)
    await session.commit()
    return run
