"""输入校验工具。"""

from __future__ import annotations

import re

from shared.mail.address import canonical_mailbox_key

__all__ = ["canonical_mailbox_key", "normalize_email"]

_EMAIL_PATTERN = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def normalize_email(value: str) -> str:
    """校验并归一化邮箱地址。

    Args:
        value: 用户输入的邮箱地址。

    Returns:
        去除首尾空白并转小写后的地址。

    Raises:
        ValueError: 格式不正确或长度超过 254。
    """
    normalized = value.strip().lower()
    if len(normalized) > 254 or not _EMAIL_PATTERN.fullmatch(normalized):
        raise ValueError("邮箱格式不正确")
    return normalized
