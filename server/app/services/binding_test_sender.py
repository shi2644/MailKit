"""绑定测试邮件发送：从服务器邮箱向用户邮箱投递一封带测试编号的邮件。"""

from __future__ import annotations

import asyncio
import smtplib
from email.message import EmailMessage
from typing import Protocol

from app.core.config import settings


class BindingTestDeliveryError(Exception):
    """测试邮件发送失败。"""


class BindingTestSender(Protocol):
    """测试邮件发送接口；测试时注入假实现。"""

    async def send_test(self, email: str, token: str) -> None:
        """发送绑定测试邮件。

        Args:
            email: 用户待绑定的邮箱地址。
            token: 测试编号（MAILCUE-TEST-<32 位十六进制>）。
        """
        ...


class SmtpBindingTestSender:
    """通过 SMTP 发送绑定测试邮件；未配置时调用方返回 503。"""

    async def send_test(self, email: str, token: str) -> None:
        """发送测试邮件。

        Raises:
            BindingTestDeliveryError: SMTP 未配置或发送失败。
        """
        if not settings.smtp_host or not settings.smtp_from:
            raise BindingTestDeliveryError("邮件服务未配置")
        await asyncio.to_thread(self._send_sync, email, token)

    def _send_sync(self, email: str, token: str) -> None:
        """在线程中执行阻塞的 SMTP 发送。"""
        message = EmailMessage()
        # 主题保持纯 ASCII，便于转发后仍能稳定提取测试编号。
        message["Subject"] = f"MailKit binding test {token}"
        message["From"] = settings.smtp_from
        message["To"] = email
        message.set_content(
            "这是 MailKit 的邮箱绑定测试邮件。\n\n"
            f"测试编号：{token}\n\n"
            "收到本邮件说明你的邮箱已成功转发到 MailKit。\n"
            "如果这不是你的操作，请忽略本邮件。\n"
        )

        try:
            if settings.smtp_use_ssl:
                server = smtplib.SMTP_SSL(
                    settings.smtp_host,
                    settings.smtp_port,
                    timeout=10,
                )
            else:
                server = smtplib.SMTP(
                    settings.smtp_host,
                    settings.smtp_port,
                    timeout=10,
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
            raise BindingTestDeliveryError("测试邮件发送失败") from exc


def get_binding_test_sender() -> BindingTestSender:
    """FastAPI 依赖：返回绑定测试邮件发送器。"""
    return SmtpBindingTestSender()
