"""Worker 日志配置。

日志只记录邮箱 ID、UID、数量与错误类型，不记录邮件正文、附件或授权码。
"""

from __future__ import annotations

import logging


def configure_logging(level: str = "INFO") -> None:
    """配置标准输出日志。

    Args:
        level: 日志级别名称，例如 `INFO`。
    """
    logging.basicConfig(
        level=getattr(logging, level.upper(), logging.INFO),
        format="%(asctime)s %(levelname)s %(name)s %(message)s",
    )
