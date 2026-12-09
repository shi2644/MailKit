"""应用配置。"""

from __future__ import annotations

from pydantic import SecretStr
from pydantic_settings import BaseSettings, SettingsConfigDict
from shared.db.url import database_url_from_env


class Settings(BaseSettings):
    """服务配置。

    所有配置项均可通过环境变量覆盖；本地开发可放在 `.env`。
    """

    app_name: str = "MailKit API"
    environment: str = "development"

    database_url: str | None = None

    auth_secret_key: SecretStr = SecretStr("")
    access_token_ttl_seconds: int = 15 * 60
    refresh_token_ttl_seconds: int = 30 * 24 * 60 * 60

    # 小程序 wx.login() code 换 openid/unionid。
    wechat_mini_app_id: str = ""
    wechat_mini_app_secret: SecretStr = SecretStr("")
    # wechat_demo 调 /internal/* 的服务间令牌；留空时内部接口关闭。
    internal_api_token: SecretStr = SecretStr("")

    verification_code_ttl_seconds: int = 10 * 60
    verification_code_resend_seconds: int = 60
    verification_code_hourly_limit: int = 5
    verification_code_max_attempts: int = 5

    smtp_host: str = ""
    smtp_port: int = 465
    smtp_username: str = ""
    smtp_password: SecretStr = SecretStr("")
    smtp_from: str = ""
    smtp_use_ssl: bool = True

    # Outlook / Microsoft 365 自动转发规则（Graph API）
    microsoft_client_id: str = ""
    microsoft_tenant: str = "common"
    microsoft_scopes: str = "offline_access User.Read MailboxSettings.ReadWrite"
    microsoft_login_base_url: str = "https://login.microsoftonline.com"
    graph_base_url: str = "https://graph.microsoft.com/v1.0"
    # 自动转发到中心邮箱的地址；未设置时回退到 SMTP_USERNAME
    central_forward_address: str = ""
    auto_forward_rule_name: str = "MailKit 自动转发"
    # Fernet 密钥，用于加密 OAuth 设备码与刷新令牌
    oauth_token_encryption_key: SecretStr = SecretStr("")

    # CalDAV 自动同步：内部地址供 API 写入，公开地址给手机系统日历添加账户。
    caldav_internal_url: str = "http://radicale:5232"
    caldav_public_url: str = ""
    caldav_htpasswd_path: str = "/srv/caldav-data/htpasswd"

    # 日程文本解析（schedule-json-extract skill，OpenAI 兼容接口）。
    llm_base_url: str = "https://api.deepseek.com"
    llm_api_key: SecretStr = SecretStr("")
    llm_model: str = "deepseek-chat"
    llm_timeout_seconds: float = 120.0

    # 搜索语义重排：用现有 LLM 对召回候选做匹配判定；失败自动回退。
    search_rerank_enabled: bool = True
    search_rerank_timeout_seconds: float = 8.0
    search_rerank_max_candidates: int = 20

    # 腾讯云一句话识别（16k 中文）。
    tencent_asr_secret_id: SecretStr = SecretStr("")
    tencent_asr_secret_key: SecretStr = SecretStr("")
    tencent_asr_region: str = "ap-guangzhou"
    tencent_asr_engine: str = "16k_zh"

    model_config = SettingsConfigDict(env_file=".env", extra="ignore")

    @property
    def resolved_database_url(self) -> str:
        """返回显式 DATABASE_URL，或由 POSTGRES_* 拼接的 URL。"""
        return self.database_url or database_url_from_env()


settings = Settings()
