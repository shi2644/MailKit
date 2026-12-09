"""密码哈希与校验。"""

from __future__ import annotations

import bcrypt


def hash_password(password: str) -> str:
    """生成 bcrypt 密码哈希。

    Args:
        password: 明文密码。

    Returns:
        bcrypt 哈希字符串，可直接写入 ADMIN_PASSWORD_HASH。
    """
    return bcrypt.hashpw(password.encode("utf-8"), bcrypt.gensalt()).decode("utf-8")


def verify_password(password: str, password_hash: str) -> bool:
    """校验密码。

    Args:
        password: 用户输入的明文密码。
        password_hash: 环境变量中的 bcrypt 哈希。

    Returns:
        密码匹配返回 True；哈希格式非法返回 False。
    """
    try:
        return bcrypt.checkpw(password.encode("utf-8"), password_hash.encode("utf-8"))
    except (ValueError, TypeError):
        return False
