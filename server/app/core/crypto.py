"""OAuth 令牌加密。"""

from __future__ import annotations

from cryptography.fernet import Fernet, InvalidToken

from app.core.config import settings
from app.core.errors import ServiceUnavailableError


class TokenCipher:
    """使用 Fernet 对称加密 OAuth 设备码与刷新令牌。"""

    def __init__(self, key: str) -> None:
        """初始化。

        Args:
            key: urlsafe base64 编码的 32 字节 Fernet 密钥。

        Raises:
            ServiceUnavailableError: 密钥未配置或格式不正确。
        """
        if not key:
            raise ServiceUnavailableError("OAuth 加密密钥未配置")
        try:
            self._fernet = Fernet(key.encode("ascii"))
        except (ValueError, TypeError) as exc:
            raise ServiceUnavailableError("OAuth 加密密钥格式不正确") from exc

    def encrypt(self, plaintext: str) -> str:
        """加密字符串，返回可存库的文本。"""
        return self._fernet.encrypt(plaintext.encode("utf-8")).decode("ascii")

    def decrypt(self, ciphertext: str) -> str:
        """解密字符串。

        Raises:
            ServiceUnavailableError: 密文损坏或密钥不匹配。
        """
        try:
            return self._fernet.decrypt(ciphertext.encode("ascii")).decode("utf-8")
        except (InvalidToken, ValueError, TypeError) as exc:
            raise ServiceUnavailableError("OAuth 凭证无法解密") from exc


def get_token_cipher() -> TokenCipher:
    """返回基于当前配置的加密器。"""
    return TokenCipher(settings.oauth_token_encryption_key.get_secret_value())
