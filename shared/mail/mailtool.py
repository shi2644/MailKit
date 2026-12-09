"""IMAP 邮件读取工具。

职责：
- 定义轻量的 `Mail` / `MailAttachment` 对象；
- 通过 IMAP（SSL 或 STARTTLS）登录邮箱，只读拉取邮件；
- 解析 RFC822 邮件为标准对象，不持久化、不标记已读、不下载附件内容。

边界：
- 不负责 OAuth、转发、数据库写入、AI 研判；
- 不把邮箱密码、邮件正文写入日志。
"""

from __future__ import annotations

import imaplib
import logging
import re
import time
from dataclasses import dataclass, field
from datetime import datetime
from email import message_from_bytes
from email.header import decode_header
from email.message import Message
from email.utils import getaddresses, parsedate_to_datetime
from typing import Self

logger = logging.getLogger(__name__)

#: 超大邮件分块读取的单块字节数。
RAW_FETCH_CHUNK_BYTES = 1024 * 1024
#: 超过该大小的邮件不再整封下载，改走分块读取。
CHUNKED_FETCH_THRESHOLD_BYTES = 2 * 1024 * 1024
#: 同一偏移连续分块失败的最大重试次数。
CHUNK_FETCH_RETRY_LIMIT = 6
#: IMAP socket 操作默认超时（秒）。
DEFAULT_IMAP_TIMEOUT_SECONDS = 60.0

_SIZE_PATTERN = re.compile(rb"UID (\d+).*?RFC822\.SIZE (\d+)", re.DOTALL)
_PARTIAL_FORMAT = "(BODY.PEEK[]<{offset}.{count}>)"


class ImapError(Exception):
    """IMAP 连接、登录或拉取失败。"""


@dataclass(frozen=True)
class MailAttachment:
    """附件元数据；只记录文件名、类型和大小，不保存内容。"""

    filename: str
    content_type: str
    size_bytes: int


@dataclass(frozen=True)
class Mail:
    """标准化邮件对象。"""

    uid: str
    message_id: str
    subject: str
    sender: str
    recipients: tuple[str, ...]
    received_at: datetime | None
    body_text: str
    body_html: str
    attachments: tuple[MailAttachment, ...] = ()


@dataclass(frozen=True)
class ImapConfig:
    """IMAP 连接配置。"""

    host: str
    username: str
    password: str = field(repr=False)
    port: int = 993
    mailbox: str = "INBOX"
    use_ssl: bool = True
    #: 单次 socket 操作超时；分块读取时每块都需在该时间内完成。
    timeout: float = DEFAULT_IMAP_TIMEOUT_SECONDS


class ImapMailFetcher:
    """通过 IMAP 读取邮箱内容。

    用法：
        config = ImapConfig(host="imap.example.com", username="me@example.com", password="...")
        with ImapMailFetcher(config) as fetcher:
            mails = fetcher.fetch_latest(limit=10)
    """

    def __init__(self, config: ImapConfig) -> None:
        self._config = config
        self._connection: imaplib.IMAP4 | None = None

    def __enter__(self) -> Self:
        """进入上下文时建立连接。"""
        self.connect()
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        """退出上下文时关闭连接。"""
        self.close()

    def connect(self) -> None:
        """建立 IMAP 连接并登录。

        Raises:
            ImapError: 连接、TLS 或登录失败。
        """
        connection: imaplib.IMAP4 | None = None
        try:
            if self._config.use_ssl:
                connection = imaplib.IMAP4_SSL(
                    self._config.host,
                    self._config.port,
                    timeout=self._config.timeout,
                )
            else:
                connection = imaplib.IMAP4(
                    self._config.host,
                    self._config.port,
                    timeout=self._config.timeout,
                )
                connection.starttls()
            connection.login(self._config.username, self._config.password)
        except (imaplib.IMAP4.error, OSError) as exc:
            if connection is not None:
                try:
                    connection.logout()
                except (imaplib.IMAP4.error, OSError):
                    pass
            raise ImapError("IMAP 连接或登录失败") from exc

        self._connection = connection
        logger.info("imap_connected", extra={"host": self._config.host})

    def close(self) -> None:
        """关闭连接；关闭失败只记录警告，不向调用方抛出。"""
        if self._connection is None:
            return

        try:
            self._connection.logout()
        except (imaplib.IMAP4.error, OSError):
            logger.warning("imap_logout_failed", extra={"host": self._config.host})
        finally:
            self._connection = None

    def fetch_latest(self, limit: int = 20, unread_only: bool = False) -> list[Mail]:
        """拉取最新邮件。

        使用 `BODY.PEEK[]` 读取，不改变邮件的已读状态。

        Args:
            limit: 最多返回多少封，必须在 1–100 之间。
            unread_only: 为 True 时只拉取未读邮件。

        Returns:
            按 UID 升序（旧→新）排列的邮件列表。

        Raises:
            ValueError: limit 超出范围。
            ImapError: 未连接、选择邮箱失败或拉取失败。
        """
        if not 1 <= limit <= 100:
            raise ValueError("limit 必须在 1 到 100 之间")

        connection = self._require_connection()
        try:
            status, _ = connection.select(self._config.mailbox, readonly=True)
            if status != "OK":
                raise ImapError(f"无法选择邮箱：{self._config.mailbox}")

            criteria = "UNSEEN" if unread_only else "ALL"
            status, data = connection.uid("search", None, criteria)
            if status != "OK" or not data:
                raise ImapError("IMAP 搜索邮件失败")

            uids = data[0].split()[-limit:]
            mails: list[Mail] = []
            for uid in uids:
                raw = self._fetch_raw(connection, uid)
                if raw is None:
                    continue
                mails.append(parse_mail(uid.decode("ascii", errors="ignore"), raw))
        except (imaplib.IMAP4.error, OSError) as exc:
            raise ImapError("IMAP 拉取邮件失败") from exc

        logger.info(
            "imap_fetch_completed",
            extra={"host": self._config.host, "count": len(mails)},
        )
        return mails

    def fetch_since(self, last_uid: int = 0, limit: int = 50) -> list[Mail]:
        """按 UID 增量拉取新邮件。

        Args:
            last_uid: 上次同步到的最大 UID；0 表示从头拉取。
            limit: 单次最多返回多少封，必须在 1–200 之间。

        Returns:
            按 UID 升序排列的邮件列表。

        Raises:
            ValueError: limit 超出范围。
            ImapError: 未连接、选择邮箱失败或拉取失败。
        """
        if not 1 <= limit <= 200:
            raise ValueError("limit 必须在 1 到 200 之间")

        return [
            parse_mail(uid, raw)
            for uid, raw in self.fetch_raw_since(last_uid=last_uid, limit=limit)
        ]

    def fetch_raw_since(
        self,
        last_uid: int = 0,
        limit: int = 50,
    ) -> list[tuple[str, bytes]]:
        """按 UID 增量拉取原始邮件字节。

        只读取 `UID > last_uid` 的邮件，使用 `BODY.PEEK[]`，不改变已读状态。
        超过 `CHUNKED_FETCH_THRESHOLD_BYTES` 的邮件改用
        `BODY.PEEK[]<偏移.长度>` 分块下载：整封下载耗时过长时 QQ 会断开连接，
        分块后每块都能在 socket 超时内完成，断线时重连并从已下载偏移继续。

        Args:
            last_uid: 上次同步到的最大 UID；0 表示从头拉取。
            limit: 单次最多返回多少封，必须在 1–200 之间。

        Returns:
            `(uid, 原始字节)` 列表，按 UID 升序排列。

        Raises:
            ValueError: limit 超出范围。
            ImapError: 未连接、选择邮箱失败或拉取失败。
        """
        if not 1 <= limit <= 200:
            raise ValueError("limit 必须在 1 到 200 之间")

        connection = self._require_connection()
        try:
            status, _ = connection.select(self._config.mailbox, readonly=True)
            if status != "OK":
                raise ImapError(f"无法选择邮箱：{self._config.mailbox}")

            criteria = "ALL" if last_uid <= 0 else f"UID {last_uid + 1}:*"
            status, data = connection.uid("search", None, criteria)
            if status != "OK":
                raise ImapError("IMAP 搜索邮件失败")

            raw_uids = data[0].split() if data and data[0] else []
            selected = [
                uid for uid in raw_uids if uid.isdigit() and int(uid) > last_uid
            ][:limit]

            sizes = self._fetch_sizes(selected)
            results: list[tuple[str, bytes]] = []
            for uid in selected:
                key = uid.decode("ascii", errors="ignore")
                raw = self._fetch_message(uid, sizes.get(key))
                if raw is not None:
                    results.append((key, raw))
        except (imaplib.IMAP4.error, OSError) as exc:
            raise ImapError("IMAP 增量拉取邮件失败") from exc

        logger.info(
            "imap_fetch_since_completed",
            extra={
                "host": self._config.host,
                "last_uid": last_uid,
                "count": len(results),
            },
        )
        return results

    def _fetch_sizes(self, uids: list[bytes]) -> dict[str, int]:
        """批量查询邮件大小，用于决定是否分块读取。

        查询失败时返回空表（后续按整封读取），连接被断开时先重连，
        避免把已失效的连接留给下一封邮件。

        Args:
            uids: 待查询的 UID 列表（字节形式，与原生命令一致）。

        Returns:
            `{uid 字符串: 字节数}`；无法解析的邮件不在结果中。
        """
        if not uids:
            return {}

        start = uids[0].decode("ascii", errors="ignore")
        try:
            status, data = self._require_connection().uid(
                "fetch", f"{start}:*", "(RFC822.SIZE)"
            )
        except (imaplib.IMAP4.abort, OSError):
            self._reconnect()
            return {}
        if status != "OK":
            return {}

        sizes: dict[str, int] = {}
        for item in data or []:
            head = item[0] if isinstance(item, tuple) else item
            if not isinstance(head, (bytes, bytearray)):
                continue
            match = _SIZE_PATTERN.search(head)
            if match is not None:
                sizes[match.group(1).decode("ascii", errors="ignore")] = int(
                    match.group(2)
                )
        return sizes

    def _fetch_message(self, uid: bytes, size: int | None) -> bytes | None:
        """读取一封邮件；超大或整封读取被断开时回退到分块读取。

        Args:
            uid: IMAP UID（字节形式）。
            size: 邮件字节数；未知时为 None。

        Returns:
            原始邮件字节；邮件已不存在时为 None。

        Raises:
            ImapError: 重连或分块读取失败。
        """
        try:
            if size is not None and size > CHUNKED_FETCH_THRESHOLD_BYTES:
                return self._fetch_raw_chunked(uid, size)
            return self._fetch_raw(self._require_connection(), uid)
        except (imaplib.IMAP4.abort, OSError):
            # 连接已被服务器断开：重连后一律分块读取，避免再次整封超时。
            self._reconnect()
            return self._fetch_raw_chunked(uid, size)

    def _fetch_raw_chunked(self, uid: bytes, size: int | None) -> bytes:
        """分块读取一封邮件；断线重连后从已下载偏移继续。

        Args:
            uid: IMAP UID（字节形式）。
            size: 邮件总字节数；未知时读到不足一整块为止。

        Returns:
            完整的原始邮件字节。

        Raises:
            ImapError: 连续多次分块失败，或读取长度与预期不符。
        """
        chunks: list[bytes] = []
        offset = 0
        retries = 0
        while size is None or offset < size:
            try:
                status, data = self._require_connection().uid(
                    "fetch",
                    uid,
                    _PARTIAL_FORMAT.format(
                        offset=offset, count=RAW_FETCH_CHUNK_BYTES
                    ),
                )
                payload = self._first_literal(data) if status == "OK" else None
            except (imaplib.IMAP4.abort, OSError):
                retries += 1
                if retries > CHUNK_FETCH_RETRY_LIMIT:
                    raise ImapError("IMAP 分块拉取邮件失败")
                time.sleep(min(2 * retries, 10))
                self._reconnect()
                continue

            if not payload:
                break
            chunks.append(payload)
            offset += len(payload)
            retries = 0
            if size is None and len(payload) < RAW_FETCH_CHUNK_BYTES:
                break

        raw = b"".join(chunks)
        if not raw or (size is not None and len(raw) < size):
            raise ImapError("IMAP 分块拉取邮件长度不完整")
        return raw

    def _reconnect(self) -> None:
        """重建连接并重新选择邮箱；用于整封读取被服务器断开后的恢复。"""
        self.close()
        self.connect()
        status, _ = self._require_connection().select(
            self._config.mailbox, readonly=True
        )
        if status != "OK":
            raise ImapError(f"无法选择邮箱：{self._config.mailbox}")

    def count_messages(self) -> int:
        """统计当前邮箱中的邮件数量。

        只执行搜索，不拉取正文，用于连接自检。

        Returns:
            邮箱中的邮件总数。

        Raises:
            ImapError: 未连接、选择邮箱失败或搜索失败。
        """
        connection = self._require_connection()
        try:
            status, _ = connection.select(self._config.mailbox, readonly=True)
            if status != "OK":
                raise ImapError(f"无法选择邮箱：{self._config.mailbox}")

            status, data = connection.uid("search", None, "ALL")
            if status != "OK":
                raise ImapError("IMAP 搜索邮件失败")
            return len(data[0].split()) if data and data[0] else 0
        except (imaplib.IMAP4.error, OSError) as exc:
            raise ImapError("IMAP 统计邮件失败") from exc

    def max_uid(self) -> int | None:
        """返回当前邮箱中的最大 UID，用于核查拉取是否落后。

        Returns:
            最大 UID；邮箱为空时返回 None。

        Raises:
            ImapError: 未连接、选择邮箱失败或搜索失败。
        """
        connection = self._require_connection()
        try:
            status, _ = connection.select(self._config.mailbox, readonly=True)
            if status != "OK":
                raise ImapError(f"无法选择邮箱：{self._config.mailbox}")

            status, data = connection.uid("search", None, "ALL")
            if status != "OK":
                raise ImapError("IMAP 搜索邮件失败")
            uids = [
                int(uid) for uid in data[0].split() if uid.isdigit()
            ] if data and data[0] else []
            return max(uids) if uids else None
        except (imaplib.IMAP4.error, OSError) as exc:
            raise ImapError("IMAP 查询最大 UID 失败") from exc

    def _require_connection(self) -> imaplib.IMAP4:
        """返回当前连接；未连接时抛出 ImapError。"""
        if self._connection is None:
            raise ImapError("IMAP 尚未连接")
        return self._connection

    @staticmethod
    def _fetch_raw(connection: imaplib.IMAP4, uid: bytes) -> bytes | None:
        """按 UID 读取原始邮件字节，不标记已读。"""
        status, data = connection.uid("fetch", uid, "(BODY.PEEK[])")
        if status != "OK" or not data:
            return None
        return ImapMailFetcher._first_literal(data)

    @staticmethod
    def _first_literal(data: list[object] | None) -> bytes | None:
        """从 FETCH 响应中取出第一个字面量（邮件内容）。"""
        for item in data or []:
            if (
                isinstance(item, tuple)
                and len(item) >= 2
                and isinstance(item[1], (bytes, bytearray))
            ):
                return bytes(item[1])
        return None


def parse_mail(uid: str, raw: bytes) -> Mail:
    """把 RFC822 原始邮件解析为 `Mail` 对象。

    Args:
        uid: IMAP UID，作为邮件在当前邮箱内的标识。
        raw: 原始邮件字节。

    Returns:
        标准化邮件对象。
    """
    message = message_from_bytes(raw)
    body_text, body_html, attachments = _extract_content(message)

    return Mail(
        uid=uid,
        message_id=_decode_header(message.get("Message-ID")),
        subject=_decode_header(message.get("Subject")),
        sender=_format_sender(message.get("From")),
        recipients=_format_addresses(message.get("To")),
        received_at=_parse_date(message.get("Date")),
        body_text=body_text,
        body_html=body_html,
        attachments=attachments,
    )


def fetch_latest_mails(
    config: ImapConfig,
    limit: int = 20,
    unread_only: bool = False,
) -> list[Mail]:
    """使用配置拉取最新邮件，自动管理连接。

    Args:
        config: IMAP 连接配置。
        limit: 最多返回多少封。
        unread_only: 是否只拉取未读邮件。

    Returns:
        邮件列表。
    """
    with ImapMailFetcher(config) as fetcher:
        return fetcher.fetch_latest(limit=limit, unread_only=unread_only)


def _decode_header(value: str | None) -> str:
    """解码 MIME 编码的邮件头。"""
    if not value:
        return ""

    parts: list[str] = []
    for part, charset in decode_header(value):
        if isinstance(part, bytes):
            parts.append(_decode_bytes(part, charset))
        else:
            parts.append(part)
    return "".join(parts).strip()


def _decode_bytes(value: bytes, charset: str | None) -> str:
    """按指定编码解码字节；未知编码回退到 UTF-8。"""
    try:
        return value.decode(charset or "utf-8", errors="replace")
    except LookupError:
        return value.decode("utf-8", errors="replace")


def _format_sender(value: str | None) -> str:
    """把 From 头格式化为 `姓名 <邮箱>` 或纯邮箱。"""
    addresses = getaddresses([value or ""])
    if not addresses:
        return ""

    name, address = addresses[0]
    name = _decode_header(name)
    if not address:
        return name
    return f"{name} <{address}>" if name else address


def _format_addresses(value: str | None) -> tuple[str, ...]:
    """把地址头解析为邮箱地址元组。"""
    if not value:
        return ()

    return tuple(address for _, address in getaddresses([value]) if address)


def _parse_date(value: str | None) -> datetime | None:
    """解析 Date 头；无法解析时返回 None。"""
    if not value:
        return None

    try:
        return parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        return None


def _extract_content(
    message: Message,
) -> tuple[str, str, tuple[MailAttachment, ...]]:
    """提取纯文本、HTML 和附件元数据。"""
    text_parts: list[str] = []
    html_parts: list[str] = []
    attachments: list[MailAttachment] = []

    for part in message.walk():
        if part.is_multipart():
            continue

        content_type = part.get_content_type()
        filename = part.get_filename()
        disposition = part.get_content_disposition()

        if filename or disposition == "attachment":
            payload = part.get_payload(decode=True) or b""
            attachments.append(
                MailAttachment(
                    filename=_decode_header(filename) or "未命名附件",
                    content_type=content_type,
                    size_bytes=len(payload),
                )
            )
            continue

        if content_type == "text/plain":
            text_parts.append(_decode_payload(part))
        elif content_type == "text/html":
            html_parts.append(_decode_payload(part))

    return (
        "\n".join(filter(None, text_parts)),
        "\n".join(filter(None, html_parts)),
        tuple(attachments),
    )


def _decode_payload(part: Message) -> str:
    """解码 text/plain 或 text/html 的正文。"""
    payload = part.get_payload(decode=True)
    if payload is None:
        return ""

    return _decode_bytes(payload, part.get_content_charset())
