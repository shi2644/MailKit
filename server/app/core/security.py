"""验证码哈希、访问令牌与刷新令牌工具。"""

from __future__ import annotations

import hashlib
import hmac
import secrets
from datetime import UTC, datetime, timedelta
from typing import Any

import jwt

from app.core.config import settings

_CODE_PREFIX = "pbkdf2_sha256"
_CODE_ITERATIONS = 120_000
_ACCESS_TOKEN_TYPE = "access"


def hash_verification_code(code: str) -> str:
    """生成带盐的验证码哈希。

    验证码只有 6 位数字，不能直接存明文或裸哈希；
    使用 PBKDF2 + 随机盐，数据库泄露时增加离线爆破成本。

    Args:
        code: 6 位数字验证码。

    Returns:
        `pbkdf2_sha256$迭代次数$盐$哈希` 格式的字符串。
    """
    salt = secrets.token_bytes(16)
    digest = hashlib.pbkdf2_hmac("sha256", code.encode(), salt, _CODE_ITERATIONS)
    return f"{_CODE_PREFIX}${_CODE_ITERATIONS}${salt.hex()}${digest.hex()}"


def verify_verification_code(code: str, stored: str) -> bool:
    """校验验证码与哈希是否匹配。

    Args:
        code: 用户提交的明文验证码。
        stored: 数据库中的哈希字符串。

    Returns:
        匹配返回 True；格式非法或哈希不存在返回 False。
    """
    try:
        prefix, iterations, salt_hex, digest_hex = stored.split("$")
        if prefix != _CODE_PREFIX:
            return False
        digest = hashlib.pbkdf2_hmac(
            "sha256",
            code.encode(),
            bytes.fromhex(salt_hex),
            int(iterations),
        )
    except (TypeError, ValueError):
        return False

    return hmac.compare_digest(digest.hex(), digest_hex)


def generate_refresh_token() -> str:
    """生成刷新令牌原文；只返回给客户端一次。"""
    return secrets.token_urlsafe(48)


def hash_refresh_token(token: str) -> str:
    """刷新令牌只存 SHA-256 哈希。"""
    return hashlib.sha256(token.encode()).hexdigest()


def create_access_token(user_id: str, session_id: str) -> str:
    """签发短期访问令牌。

    Args:
        user_id: 用户 ID。
        session_id: 登录会话 ID，用于校验会话是否被撤销。

    Returns:
        HS256 签名的 JWT。

    Raises:
        RuntimeError: AUTH_SECRET_KEY 未配置。
    """
    secret = settings.auth_secret_key.get_secret_value()
    if not secret:
        raise RuntimeError("AUTH_SECRET_KEY 未配置")

    now = datetime.now(UTC)
    payload = {
        "sub": user_id,
        "sid": session_id,
        "type": _ACCESS_TOKEN_TYPE,
        "iat": int(now.timestamp()),
        "exp": int(
            (
                now + timedelta(seconds=settings.access_token_ttl_seconds)
            ).timestamp()
        ),
    }
    return jwt.encode(payload, secret, algorithm="HS256")


def decode_access_token(token: str) -> dict[str, Any]:
    """解析并校验访问令牌。

    Args:
        token: Bearer 访问令牌。

    Returns:
        令牌载荷。

    Raises:
        RuntimeError: AUTH_SECRET_KEY 未配置。
        ValueError: 签名、有效期或令牌类型不合法。
    """
    secret = settings.auth_secret_key.get_secret_value()
    if not secret:
        raise RuntimeError("AUTH_SECRET_KEY 未配置")

    try:
        payload = jwt.decode(token, secret, algorithms=["HS256"])
    except jwt.PyJWTError as exc:
        raise ValueError("访问令牌无效") from exc

    if payload.get("type") != _ACCESS_TOKEN_TYPE:
        raise ValueError("访问令牌类型不正确")
    return payload
