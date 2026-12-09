"""验证码邮件发送。"""

from __future__ import annotations

import asyncio
import smtplib
from email.message import EmailMessage
from typing import Protocol

from app.core.config import settings

_PURPOSE_LABELS = {
    "register": "注册",
    "login": "登录",
    "bind_mailbox": "绑定邮箱",
}


class CodeDeliveryError(Exception):
    """验证码邮件发送失败。"""


class VerificationCodeSender(Protocol):
    """验证码发送接口；测试时注入假实现。"""

    async def send_code(self, email: str, code: str, purpose: str) -> None:
        """发送验证码。

        Args:
            email: 收件邮箱。
            code: 6 位验证码。
            purpose: register / login / bind_mailbox。
        """
        ...


class SmtpCodeSender:
    """通过 SMTP 发送验证码邮件；未配置时调用方返回 503。"""

    async def send_code(self, email: str, code: str, purpose: str) -> None:
        """发送验证码邮件。

        Args:
            email: 收件邮箱。
            code: 6 位验证码。
            purpose: register / login / bind_mailbox。

        Raises:
            CodeDeliveryError: SMTP 未配置或发送失败。
        """
        if not settings.smtp_host or not settings.smtp_from:
            raise CodeDeliveryError("邮件服务未配置")
        await asyncio.to_thread(self._send_sync, email, code, purpose)

    def _send_sync(self, email: str, code: str, purpose: str) -> None:
        """在线程中执行阻塞的 SMTP 发送。"""
        label = _PURPOSE_LABELS.get(purpose, "验证")
        message = EmailMessage()
        message["Subject"] = f"MailKit {label}验证码"
        message["From"] = settings.smtp_from
        message["To"] = email
        message.set_content(
            f"你的验证码是 {code}，10 分钟内有效。\n"
            "如果这不是你的操作，请忽略本邮件。"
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
            raise CodeDeliveryError("验证码邮件发送失败") from exc


def get_code_sender() -> VerificationCodeSender:
    """FastAPI 依赖：返回验证码发送器。"""
    return SmtpCodeSender()
