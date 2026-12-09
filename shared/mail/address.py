"""邮箱地址规范化：把同一收件箱的不同写法归一到同一个键。

服务端绑定查重、worker 学习测试邮件别名都会用到，因此放在 shared。
"""

from __future__ import annotations

# 支持 +tag 子地址的主流邮箱域名；同一收件箱的这些写法视为同一邮箱。
PLUS_ALIAS_DOMAINS = {
    "gmail.com",
    "googlemail.com",
    "outlook.com",
    "hotmail.com",
    "live.com",
    "icloud.com",
    "me.com",
    "qq.com",
    "foxmail.com",
    "163.com",
    "126.com",
    "yeah.net",
}

# QQ 数字邮箱与 Foxmail 是同一个账号的两种地址。
QQ_DOMAINS = {"qq.com", "foxmail.com"}


def canonical_mailbox_key(value: str) -> str:
    """把邮箱地址归一化为「物理邮箱」键。

    - 统一小写；
    - Gmail 忽略本地部分中的点号，并忽略 +tag；
    - 常见邮箱忽略 +tag 子地址；
    - 纯数字 QQ 邮箱与同号 Foxmail 视为同一邮箱。

    Args:
        value: 任意写法的邮箱地址。

    Returns:
        用于比较的规范化键；无法拆分时返回小写原文。
    """
    address = value.strip().lower()
    local, separator, domain = address.rpartition("@")
    if not separator or not local or not domain:
        return address

    if domain in QQ_DOMAINS and local.isdigit():
        domain = "qq.com"
    if domain in {"gmail.com", "googlemail.com"}:
        local = local.split("+", 1)[0].replace(".", "")
        domain = "gmail.com"
    elif domain in PLUS_ALIAS_DOMAINS:
        local = local.split("+", 1)[0]

    return f"{local}@{domain}"
