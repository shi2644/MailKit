"""processor 队列解码步骤测试；不连接 Redis 与数据库。"""

import base64

import pytest
from shared.contracts.queue_messages import RawMailMessage
from worker.app.pipeline.parser import ForwardedMail
from worker.app.pipeline.processor import decode_raw_mail, process_first_layer

RAW = b"From: a@example.com\r\nSubject: hi\r\n\r\nbody"

FORWARDED_RAW = """From: forwarder@example.com
To: cove@qq.com
Subject: Fwd: meeting notes
MIME-Version: 1.0
Content-Type: text/plain; charset=utf-8

请见下方。

发件人: Alice <alice@example.com>
发送时间: 2026年11月12日 09:12
主题: meeting notes

原始正文。
""".encode()


def _payload(**overrides: object) -> dict[str, object]:
    """构造一条合法的 mail.ingested 消息体。"""
    payload: dict[str, object] = {
        "schema_version": 1,
        "source": "qq:cove@qq.com",
        "mailbox": "INBOX",
        "uid": "42",
        "raw_b64": base64.b64encode(RAW).decode("ascii"),
        "ingested_at": "2026-11-14T03:20:00+00:00",
        "size_bytes": len(RAW),
    }
    payload.update(overrides)
    return payload


def test_decode_raw_mail_returns_raw_message() -> None:
    """合法消息体应还原为 RawMailMessage 与原始字节。"""
    message = decode_raw_mail(_payload())

    assert isinstance(message, RawMailMessage)
    assert message.uid == "42"
    assert message.raw_bytes() == RAW


def test_decode_raw_mail_rejects_missing_field() -> None:
    """缺少必填字段时应报 ValueError。"""
    payload = _payload()
    del payload["raw_b64"]

    with pytest.raises(ValueError):
        decode_raw_mail(payload)


def test_decode_raw_mail_rejects_unknown_schema_version() -> None:
    """未知 schema_version 应报 ValueError。"""
    with pytest.raises(ValueError):
        decode_raw_mail(_payload(schema_version=99))


def test_process_first_layer_returns_forwarded_mail() -> None:
    """第一层处理应还原原始邮件并给出转发者地址。"""
    payload = _payload(raw_b64=base64.b64encode(FORWARDED_RAW).decode("ascii"))

    message = process_first_layer(payload)

    assert isinstance(message, ForwardedMail)
    assert message.forwarder_address == "forwarder@example.com"
    assert message.user_id is None
    assert message.original.sender_address == "alice@example.com"
    assert "原始正文。" in message.original.body_text
