"""业务异常。

Service 层只抛这些异常，由 `app.main` 统一映射为 HTTP 响应；
路由和 service 不直接拼 HTTP 状态码。
"""

from __future__ import annotations


class DomainError(Exception):
    """业务错误基类。"""

    status_code = 400

    def __init__(self, message: str) -> None:
        """初始化业务错误。

        Args:
            message: 面向用户的中文错误信息。
        """
        super().__init__(message)
        self.message = message


class UnauthorizedError(DomainError):
    """未登录、凭证无效或已过期。"""

    status_code = 401


class NotFoundError(DomainError):
    """请求的资源不存在。"""

    status_code = 404


class ConflictError(DomainError):
    """资源状态冲突，例如邮箱已注册或已绑定。"""

    status_code = 409


class RateLimitError(DomainError):
    """请求过于频繁。"""

    status_code = 429


class ServiceUnavailableError(DomainError):
    """依赖的外部服务不可用。"""

    status_code = 503
