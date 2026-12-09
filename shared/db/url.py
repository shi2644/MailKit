"""构造数据库连接 URL，避免密码中的特殊字符破坏 URL。"""

from __future__ import annotations

import os
from urllib.parse import quote


def database_url_from_env() -> str:
    """优先使用 DATABASE_URL；否则由 POSTGRES_* 变量拼接。

    Returns:
        SQLAlchemy 异步数据库 URL。

    Raises:
        RuntimeError: 没有 DATABASE_URL，且 POSTGRES_PASSWORD 未设置。
    """
    explicit = os.getenv("DATABASE_URL")
    if explicit:
        return explicit

    user = os.getenv("POSTGRES_USER", "cove")
    password = os.getenv("POSTGRES_PASSWORD", "")
    host = os.getenv("POSTGRES_HOST", "postgres")
    port = os.getenv("POSTGRES_PORT", "5432")
    database = os.getenv("POSTGRES_DB", "cove")

    if not password:
        raise RuntimeError("POSTGRES_PASSWORD 未设置，且没有提供 DATABASE_URL")

    return (
        "postgresql+asyncpg://"
        f"{quote(user, safe='')}:{quote(password, safe='')}"
        f"@{host}:{port}/{database}"
    )
