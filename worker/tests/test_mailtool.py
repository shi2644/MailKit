"""IMAP 邮件解析测试；不连接真实邮箱。"""

import imaplib
import re
from email.message import EmailMessage

import pytest
from shared.mail.mailtool import (
    CHUNKED_FETCH_THRESHOLD_BYTES,
    RAW_FETCH_CHUNK_BYTES,
    ImapConfig,
    ImapMailFetcher,
    parse_mail,
)


def _build_message() -> EmailMessage:
    """构造一封包含纯文本、HTML 和附件的测试邮件。"""
    message = EmailMessage()
    message["Message-ID"] = "<test-message@example.com>"
    message["Subject"] = "测试邮件"
    message["From"] = "张老师 <teacher@example.com>"
    message["To"] = "罗雨欣 <student@example.com>"
    message["Date"] = "Wed, 16 Sep 2026 09:12:00 +0800"
    message.set_content("这是纯文本正文。")
    message.add_alternative("<html><body><p>这是 HTML 正文。</p></body></html>", subtype="html")
    message.add_attachment(
        b"fake-pdf-content",
        maintype="application",
        subtype="pdf",
        filename="奖学金申请表.pdf",
    )
    return message


def test_parse_mail_extracts_basic_fields() -> None:
    """解析邮件头与纯文本正文。"""
    mail = parse_mail("42", _build_message().as_bytes())

    assert mail.uid == "42"
    assert mail.message_id == "<test-message@example.com>"
    assert mail.subject == "测试邮件"
    assert "teacher@example.com" in mail.sender
    assert "student@example.com" in mail.recipients
    assert "这是纯文本正文" in mail.body_text
    assert mail.received_at is not None
    assert mail.received_at.year == 2026


def test_parse_mail_extracts_html_and_attachment_metadata() -> None:
    """解析 HTML 正文与附件元数据，不读取附件内容。"""
    mail = parse_mail("43", _build_message().as_bytes())

    assert "这是 HTML 正文" in mail.body_html
    assert len(mail.attachments) == 1

    attachment = mail.attachments[0]
    assert "奖学金申请表.pdf" in attachment.filename
    assert attachment.content_type == "application/pdf"
    assert attachment.size_bytes > 0


def test_imap_config_hides_password_in_repr() -> None:
    """配置对象的 repr 不包含密码。"""
    config = ImapConfig(
        host="imap.example.com",
        username="me@example.com",
        password="super-secret",
    )

    assert "super-secret" not in repr(config)


def test_fetch_latest_rejects_invalid_limit() -> None:
    """limit 越界时在建立连接前抛出 ValueError。"""
    config = ImapConfig(
        host="imap.example.com",
        username="me@example.com",
        password="secret",
    )
    fetcher = ImapMailFetcher(config)

    with pytest.raises(ValueError):
        fetcher.fetch_latest(limit=0)


class FakeConnection:
    """假的 IMAP 连接：只响应 search、RFC822.SIZE 与 BODY FETCH。"""

    def __init__(
        self,
        bodies: dict[bytes, bytes],
        fail_full: bool = False,
        fail_chunks: int = 0,
    ) -> None:
        self._bodies = bodies
        self._fail_full = fail_full
        # 前 N 次分块请求抛出 abort，模拟服务器断开连接。
        self._fail_chunks = fail_chunks
        self.chunk_requests: list[tuple[int, int]] = []

    def select(self, mailbox: str, readonly: bool = True):
        return "OK", [b"1"]

    def uid(self, command: str, *args):
        if command == "search":
            uids = b" ".join(sorted(self._bodies))
            return "OK", [uids]
        if command != "fetch":
            raise AssertionError(f"unexpected command: {command}")

        uid = args[0]
        fmt = args[1].decode() if isinstance(args[1], bytes) else args[1]
        if fmt == "(RFC822.SIZE)":
            items = [
                f"1 (UID {key.decode()} RFC822.SIZE {len(value)})".encode()
                for key, value in sorted(self._bodies.items())
            ]
            return "OK", items

        body = self._bodies[uid]

        match = re.search(r"<(\d+)\.(\d+)>", fmt)
        if match is None:
            if self._fail_full:
                raise imaplib.IMAP4.abort("socket error: EOF")
            return "OK", [(b"1 (UID BODY[]", body)]

        if self._fail_chunks > 0:
            self._fail_chunks -= 1
            raise imaplib.IMAP4.abort("socket error: EOF")
        offset = int(match.group(1))
        chunk = body[offset:offset + int(match.group(2))]
        self.chunk_requests.append((offset, len(chunk)))
        return "OK", [(b"1 (UID BODY[]", chunk)]


class _StubFetcher(ImapMailFetcher):
    """用假连接替换网络层的 fetcher；`_reconnect` 切换到下一个连接。"""

    def __init__(self, config: ImapConfig, connections: list[FakeConnection]) -> None:
        super().__init__(config)
        self._test_connections = list(connections)
        self._connection = self._test_connections[0]

    def _reconnect(self) -> None:
        self._test_connections.pop(0)
        self._connection = self._test_connections[0]


def _config() -> ImapConfig:
    """测试用 IMAP 配置。"""
    return ImapConfig(
        host="imap.example.com",
        username="me@example.com",
        password="secret",
    )


def test_fetch_raw_since_uses_chunked_fetch_for_large_mail() -> None:
    """超过阈值的大邮件应分块读取并能正确拼接。"""
    body = b"x" * (CHUNKED_FETCH_THRESHOLD_BYTES + RAW_FETCH_CHUNK_BYTES + 123)
    connection = FakeConnection({b"42": body})
    fetcher = _StubFetcher(_config(), [connection])

    entries = fetcher.fetch_raw_since(last_uid=41, limit=5)

    assert entries == [("42", body)]
    assert [request[0] for request in connection.chunk_requests] == [
        0,
        RAW_FETCH_CHUNK_BYTES,
        2 * RAW_FETCH_CHUNK_BYTES,
        3 * RAW_FETCH_CHUNK_BYTES,
    ]


def test_fetch_raw_since_reconnects_after_full_fetch_abort() -> None:
    """整封读取被服务器断开后，应重连并改为分块读取。"""
    body = b"y" * 5000
    broken = FakeConnection({b"7": body}, fail_full=True)
    healthy = FakeConnection({b"7": body})
    fetcher = _StubFetcher(_config(), [broken, healthy])

    entries = fetcher.fetch_raw_since(last_uid=6, limit=5)

    assert entries == [("7", body)]
    assert healthy.chunk_requests == [(0, len(body))]


def test_fetch_raw_since_resumes_chunk_after_reconnect(monkeypatch) -> None:
    """分块过程中连接断开时，重连后从已下载偏移继续。"""
    monkeypatch.setattr("shared.mail.mailtool.time.sleep", lambda _s: None)
    body = b"z" * (2 * RAW_FETCH_CHUNK_BYTES + 10)
    broken = FakeConnection({b"8": body}, fail_chunks=1)
    healthy = FakeConnection({b"8": body})
    fetcher = _StubFetcher(_config(), [broken, healthy])

    entries = fetcher.fetch_raw_since(last_uid=7, limit=5)

    assert entries == [("8", body)]

