"""共享邮件接入能力：IMAP 客户端与 MIME 解析。"""

from shared.mail.mailtool import (
    ImapConfig,
    ImapError,
    ImapMailFetcher,
    Mail,
    MailAttachment,
    fetch_latest_mails,
    parse_mail,
)

__all__ = [
    "ImapConfig",
    "ImapError",
    "ImapMailFetcher",
    "Mail",
    "MailAttachment",
    "fetch_latest_mails",
    "parse_mail",
]
