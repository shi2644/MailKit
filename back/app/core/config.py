"""管理后台配置。"""

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from shared.db.url import database_url_from_env


class Settings(BaseSettings):
    """管理后台配置。

    所有配置均通过环境变量提供；本地开发可放在 `.env`。
    """

    app_name: str = "MailKit Admin"
    environment: str = "development"
    database_url: str | None = None
    admin_email: str
    admin_password_hash: str
    session_secret: str
    session_https_only: bool = False
    # 容器日志归档目录（compose 挂载的持久卷）与保留策略。
    log_archive_dir: str = "/srv/logs"
    # 每天凌晨该整点（UTC+8）执行归档与压缩，平时不占用资源。
    log_archive_run_hour: int = 2
    log_compress_after_days: int = 30
    # 主项目内部接口：后台发起模拟测试邮件时使用。
    api_internal_url: str = "http://api:8000"
    internal_api_token: str = ""

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def resolved_database_url(self) -> str:
        """返回显式 DATABASE_URL，或由 POSTGRES_* 拼接的 URL。"""
        return self.database_url or database_url_from_env()

    @field_validator("session_secret")
    @classmethod
    def validate_session_secret(cls, value: str) -> str:
        """会话密钥至少 32 个字符，避免弱签名。"""
        if len(value) < 32:
            raise ValueError("SESSION_SECRET 至少需要 32 个字符")
        return value


settings = Settings()
