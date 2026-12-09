"""队列消息契约。

下游消费者依赖这里的字段名与版本号；新增字段保持向后兼容。
"""

from __future__ import annotations

import base64
from dataclasses import dataclass
from typing import Any

RAW_MAIL_SCHEMA_VERSION = 1
ASSESS_SCHEMA_VERSION = 1


@dataclass(frozen=True)
class RawMailMessage:
    """`mail.ingested` 队列中的原始邮件消息。"""

    source: str
    mailbox: str
    uid: str
    raw_b64: str
    ingested_at: str
    size_bytes: int
    schema_version: int = RAW_MAIL_SCHEMA_VERSION

    def to_payload(self) -> dict[str, Any]:
        """转换成可写入 Redis Stream 的字典。

        Returns:
            字段名稳定的 JSON 兼容字典。
        """
        return {
            "schema_version": self.schema_version,
            "source": self.source,
            "mailbox": self.mailbox,
            "uid": self.uid,
            "raw_b64": self.raw_b64,
            "ingested_at": self.ingested_at,
            "size_bytes": self.size_bytes,
        }

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> RawMailMessage:
        """从队列消息还原对象。

        Args:
            payload: 队列中的字典。

        Returns:
            原始邮件消息。

        Raises:
            ValueError: 缺少必填字段或类型不正确。
        """
        try:
            return cls(
                source=str(payload["source"]),
                mailbox=str(payload["mailbox"]),
                uid=str(payload["uid"]),
                raw_b64=str(payload["raw_b64"]),
                ingested_at=str(payload["ingested_at"]),
                size_bytes=int(payload["size_bytes"]),
                schema_version=int(
                    payload.get("schema_version", RAW_MAIL_SCHEMA_VERSION)
                ),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("原始邮件消息格式不正确") from exc

    def raw_bytes(self) -> bytes:
        """解码原始邮件字节。

        Returns:
            原始 RFC822 字节。

        Raises:
            ValueError: base64 内容损坏。
        """
        try:
            return base64.b64decode(self.raw_b64)
        except (ValueError, TypeError) as exc:
            raise ValueError("原始邮件 base64 内容损坏") from exc


@dataclass(frozen=True)
class AssessmentRequest:
    """`mail.assess` 队列中的 AI 研判任务；不含邮件正文。

    下游按 `email_id` 回库读取内容，按 `body_sha256` 判断是否可以
    复用已有分析结果，并保证同一封邮件重复研判幂等。
    """

    email_id: str
    user_id: str
    body_sha256: str
    requested_at: str
    schema_version: int = ASSESS_SCHEMA_VERSION

    def to_payload(self) -> dict[str, Any]:
        """转换成可写入 Redis Stream 的字典。

        Returns:
            字段名稳定的 JSON 兼容字典。
        """
        return {
            "schema_version": self.schema_version,
            "email_id": self.email_id,
            "user_id": self.user_id,
            "body_sha256": self.body_sha256,
            "requested_at": self.requested_at,
        }

    @classmethod
    def from_payload(cls, payload: dict[str, Any]) -> AssessmentRequest:
        """从队列消息还原对象。

        Args:
            payload: 队列中的字典。

        Returns:
            研判任务。

        Raises:
            ValueError: 缺少必填字段或类型不正确。
        """
        try:
            return cls(
                email_id=str(payload["email_id"]),
                user_id=str(payload["user_id"]),
                body_sha256=str(payload["body_sha256"]),
                requested_at=str(payload["requested_at"]),
                schema_version=int(
                    payload.get("schema_version", ASSESS_SCHEMA_VERSION)
                ),
            )
        except (KeyError, TypeError, ValueError) as exc:
            raise ValueError("研判任务消息格式不正确") from exc

