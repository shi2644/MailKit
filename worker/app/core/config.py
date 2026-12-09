"""Worker 配置。"""

from __future__ import annotations

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from shared.db.url import database_url_from_env


class WorkerSettings(BaseSettings):
    """Worker 运行配置，全部来自环境变量。

    QQ IMAP 使用授权码而不是账号密码；未配置时 worker 会拒绝启动。
    """

    app_name: str = "MailKit Worker"
    environment: str = "production"

    database_url: str | None = None
    redis_url: str = "redis://redis:6379/0"
    queue_group: str = "cove-worker"
    queue_consumer: str = "worker-1"

    idle_reissue_seconds: int = 1500
    # 即使 IDLE 推送丢失/连接卡住，也每 5 分钟增量补拉一次。
    catch_up_interval_seconds: float = 300.0
    ingest_batch_size: int = 20
    pipeline_batch_size: int = 10
    # 自检运行周期；当前只含邮件的 UID 拉取核查。
    self_check_interval_seconds: float = 180.0

    # AI 研判（OpenAI 兼容接口，例如 DeepSeek）；未配置 Key 时不消费队列。
    llm_base_url: str = "https://api.deepseek.com"
    llm_api_key: SecretStr = SecretStr("")
    llm_model: str = "deepseek-chat"
    llm_timeout_seconds: float = 120.0
    # 研判语言：当前支持中文（zh）；后续可扩展英文/其他语言模式。
    analysis_language: str = "zh"
    assess_group: str = "cove-ai"
    assess_consumer: str = "worker-ai-1"

    imap_host: str = "imap.qq.com"
    imap_port: int = 993
    imap_username: str = ""
    imap_password: SecretStr = SecretStr("")
    imap_mailbox: str = "INBOX"
    imap_use_ssl: bool = True

    log_level: str = "INFO"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def resolved_database_url(self) -> str:
        """返回显式 DATABASE_URL，或由 POSTGRES_* 拼接的 URL。"""
        return self.database_url or database_url_from_env()
