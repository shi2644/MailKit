"""转发邮件解析。

中心 QQ 邮箱收到的可能是：
- 普通邮件；
- 以 `message/rfc822` 内嵌的转发邮件；
- 以 `.eml` 附件转发的邮件；
- 用户邮箱自动转发到中心邮箱、正文内带原始邮件头块（本产品主流程）。

`parse_inbound_mail` 处理前三种：剥掉 MIME 转发壳，收集归属匹配可用的收件人地址。
`parse_forwarded_mail` 处理第四种：提取外层发件人（即用户绑定邮箱）、
还原正文中的原始发件人与正文，产出第一层处理结果。
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field, replace
from datetime import UTC, datetime
from email import message_from_bytes
from email.header import decode_header
from email.message import Message
from email.utils import getaddresses, parsedate_to_datetime

from shared.mail.mailtool import Mail, parse_mail

RECIPIENT_HEADERS = (
    "to",
    "cc",
    "delivered-to",
    "x-original-to",
    "envelope-to",
    "x-forwarded-to",
)
FORWARD_SUBJECT_PREFIXES = ("fwd:", "fw:", "转发:", "转发：")


@dataclass(frozen=True)
class ParsedInboundMail:
    """一封中心邮箱邮件的解析结果。"""

    uid: str
    wrapper_subject: str
    original: Mail
    recipients: tuple[str, ...]
    is_forwarded: bool
    original_message_id: str


def parse_inbound_mail(uid: str, raw: bytes) -> ParsedInboundMail:
    """解析中心邮箱收到的原始邮件。

    Args:
        uid: 中心邮箱内的 IMAP UID。
        raw: 原始邮件字节。

    Returns:
        解析结果；若存在内嵌转发邮件，`original` 为内层原始邮件。
    """
    wrapper = message_from_bytes(raw)
    nested = _find_nested_message(wrapper)
    source = nested if nested is not None else wrapper

    original = parse_mail(uid, source.as_bytes())
    recipients = _dedupe((*_extract_recipients(wrapper), *_extract_recipients(source)))
    wrapper_subject = str(wrapper.get("Subject") or "")

    return ParsedInboundMail(
        uid=uid,
        wrapper_subject=wrapper_subject,
        original=original,
        recipients=recipients,
        is_forwarded=_is_forwarded(wrapper, nested, wrapper_subject),
        original_message_id=original.message_id or str(wrapper.get("Message-ID") or ""),
    )


def _find_nested_message(message: Message) -> Message | None:
    """查找内嵌的原始邮件。"""
    for part in message.walk():
        if part.get_content_type() == "message/rfc822":
            payload = part.get_payload()
            if isinstance(payload, list) and payload and isinstance(payload[0], Message):
                return payload[0]

        filename = (part.get_filename() or "").lower()
        if filename.endswith(".eml"):
            payload = part.get_payload(decode=True)
            if isinstance(payload, bytes) and payload:
                return message_from_bytes(payload)

    return None


def _extract_recipients(message: Message) -> tuple[str, ...]:
    """从常见收件人头中提取地址。"""
    addresses: list[str] = []
    for header in RECIPIENT_HEADERS:
        for _name, address in getaddresses(message.get_all(header, [])):
            normalized = address.strip().lower()
            if normalized:
                addresses.append(normalized)
    return tuple(addresses)


def _is_forwarded(wrapper: Message, nested: Message | None, subject: str) -> bool:
    """判断外层邮件是否为转发。"""
    if nested is not None:
        return True
    if wrapper.get_all("x-forwarded-to"):
        return True
    return subject.strip().lower().startswith(FORWARD_SUBJECT_PREFIXES)


def _dedupe(values: tuple[str, ...]) -> tuple[str, ...]:
    """保序去重。"""
    seen: set[str] = set()
    result: list[str] = []
    for value in values:
        if value not in seen:
            seen.add(value)
            result.append(value)
    return tuple(result)


_FORWARD_SENDER_LABELS = frozenset({"发件人", "from"})
_FORWARD_HEADER_LABELS = frozenset(
    {
        "发件人",
        "发送时间",
        "发送日期",
        "已发送",
        "已发送时间",
        "日期",
        "时间",
        "收件人",
        "抄送",
        "主题",
        "重要性",
        "from",
        "sent",
        "date",
        "to",
        "cc",
        "subject",
        "importance",
    }
)
_HEADER_LINE_RE = re.compile(r"^\s*(?P<label>[^:：]{1,20}?)\s*[:：]\s*(?P<value>.*)$")
_EMAIL_RE = re.compile(r"[A-Za-z0-9._%+\-]+@[A-Za-z0-9.\-]+\.[A-Za-z]{2,}")
_ORIGINAL_RECIPIENT_HEADERS = (
    "delivered-to",
    "x-original-to",
    "envelope-to",
    "x-forwarded-to",
)


@dataclass(frozen=True)
class RestoredMail:
    """从转发正文中还原出的原始邮件。

    Attributes:
        sender_name: 原始发件人显示名；没有时为 None。
        sender_address: 原始发件人邮箱；只有显示名时为 None。
        subject: 原始邮件主题。
        body_text: 原始正文（纯文本）。
        recipient_addresses: 原始邮件中的收件人地址（原邮件内容，不用于用户归属）。
    """

    sender_name: str | None
    sender_address: str | None
    subject: str
    body_text: str
    recipient_addresses: tuple[str, ...] = ()


@dataclass(frozen=True)
class ForwardedAttachment:
    """从外层 MIME 中提取的附件；内容只在入库时使用，不写日志。"""

    filename: str
    content_type: str
    content: bytes = field(default=b"", repr=False, compare=False)
    #: Content-ID（去掉尖括号），用于 HTML 正文中的 cid 图片还原。
    content_id: str | None = None


@dataclass(frozen=True)
class ForwardedMail:
    """中心邮箱收到的一封自动转发邮件的第一层处理结果。

    Attributes:
        uid: 中心邮箱内的 IMAP UID。
        forwarder_address: 外层发件人地址（QQ 抬头显示的发件人，即用户绑定的邮箱），
            用于匹配用户。
        original: 从正文中还原的原始邮件。
        forwarder_name: 外层发件人的显示名，例如 `Test User (SSE,202600000)`；
            用于从姓名型地址匹配到学号型绑定邮箱。
        user_id: 用户标识；第一层处理时为 None，由后续归属步骤填充。
        raw_mime: 外层原始邮件字节，用于未绑定邮件留档；`repr=False`
            避免日志或异常信息泄露邮件内容。
        body_html: 外层 MIME 的 HTML 正文（邮件原文，用于小程序 100% 还原）。
        provider_message_id: 外层 Message-ID；缺失时回退为 `uid:<uid>`，
            作为 `emails` 表去重键的一部分。
        received_at: 外层 Date 头解析出的收到时间；无法解析时为 None。
        attachments: 外层 MIME 中的附件，入库时写入 `email_attachments`。
    """

    uid: str
    forwarder_address: str
    original: RestoredMail
    forwarder_name: str | None = None
    user_id: str | None = None
    raw_mime: bytes = field(default=b"", repr=False, compare=False)
    body_html: str = field(default="", repr=False, compare=False)
    provider_message_id: str = ""
    received_at: datetime | None = None
    attachments: tuple[ForwardedAttachment, ...] = field(
        default=(), repr=False, compare=False
    )


def parse_forwarded_mail(uid: str, raw: bytes) -> ForwardedMail:
    """解析自动转发到中心邮箱的邮件，还原原始邮件。

    在纯文本正文中查找以「发件人」或「From」开头的转发头块，
    头块之后的内容视为原始正文。找不到头块时按普通邮件处理：
    外层发件人、主题和正文即原始邮件内容。

    仅解析纯文本正文；只有 HTML 正文的邮件会走普通邮件回退。

    Args:
        uid: 中心邮箱内的 IMAP UID。
        raw: 原始 RFC822 字节。

    Returns:
        第一层处理结果；`user_id` 为 None，等待归属步骤填充。
    """
    wrapper = message_from_bytes(raw)
    wrapper_mail = parse_mail(uid, raw)
    forwarder_name, forwarder_address = _first_sender(wrapper.get_all("From", []))
    original_recipients = _extract_original_recipients(wrapper)

    restored = _parse_forward_block(wrapper_mail.body_text, wrapper_mail.subject)
    if restored is None:
        sender_name, sender_address = split_sender(wrapper_mail.sender)
        restored = RestoredMail(
            sender_name=sender_name,
            sender_address=sender_address,
            subject=_strip_forward_prefix(wrapper_mail.subject),
            body_text=wrapper_mail.body_text,
            recipient_addresses=original_recipients,
        )
    else:
        restored = replace(
            restored,
            recipient_addresses=_dedupe(
                restored.recipient_addresses + original_recipients
            ),
        )

    return ForwardedMail(
        uid=uid,
        forwarder_address=forwarder_address,
        original=restored,
        forwarder_name=forwarder_name,
        raw_mime=raw,
        body_html=_extract_html_body(wrapper),
        provider_message_id=_provider_message_id(wrapper, uid),
        received_at=_received_at(wrapper.get("Date")),
        attachments=_extract_attachments(wrapper),
    )


def _parse_forward_block(
    body_text: str,
    fallback_subject: str,
) -> RestoredMail | None:
    """查找并解析正文中的转发头块；没有头块时返回 None。"""
    lines = body_text.splitlines()
    for index, line in enumerate(lines):
        match = _HEADER_LINE_RE.match(line)
        if match is None:
            continue
        if match.group("label").strip().lower() not in _FORWARD_SENDER_LABELS:
            continue

        headers, body_start = _read_header_block(lines, index)
        if len(headers) < 2:
            continue

        sender_value = headers.get("发件人") or headers.get("from") or ""
        sender_name, sender_address = split_sender(sender_value)
        if not sender_name and not sender_address:
            continue

        subject = headers.get("主题") or headers.get("subject")
        recipient_value = headers.get("收件人") or headers.get("to")
        recipients = extract_addresses(
            [recipient_value] if recipient_value else []
        )
        # QQ 转发的邮件经常把「收件人」写成原发件人（如 Minerva College），
        # 这不代表邮件归属，不能用来匹配用户或计入黑名单。
        if sender_address is not None:
            recipients = tuple(
                address for address in recipients if address != sender_address
            )
        return RestoredMail(
            sender_name=sender_name,
            sender_address=sender_address,
            subject=subject.strip() if subject else _strip_forward_prefix(fallback_subject),
            body_text="\n".join(lines[body_start:]).strip(),
            recipient_addresses=recipients,
        )

    return None


def _read_header_block(
    lines: list[str],
    start: int,
) -> tuple[dict[str, str], int]:
    """从 start 行开始读取转发头块，返回头字段与正文起始行。"""
    headers: dict[str, str] = {}
    index = start
    while index < len(lines):
        line = lines[index]
        if not line.strip():
            index += 1
            if headers:
                break
            continue

        match = _HEADER_LINE_RE.match(line)
        if match is None:
            break

        label = match.group("label").strip().lower()
        if label not in _FORWARD_HEADER_LABELS:
            break

        headers[label] = match.group("value").strip()
        index += 1

    while index < len(lines) and not lines[index].strip():
        index += 1
    return headers, index


def split_sender(value: str) -> tuple[str | None, str | None]:
    """把 `姓名 <邮箱>` 形式的发件人拆成姓名与邮箱。

    公共函数：历史数据修复（repair_senders）也使用同一套拆分规则。
    """
    if not value:
        return None, None

    match = _EMAIL_RE.search(value)
    address = match.group(0).lower() if match else None
    name_part = value[: match.start()] if match else value
    name = name_part.split("<", 1)[0].strip().strip('"').strip()
    return (name or None), address


def extract_addresses(values: list[str]) -> tuple[str, ...]:
    """从地址头值中提取邮箱地址（小写、去重）。

    公共函数：历史数据修复（repair_senders）也使用同一套提取规则。

    不使用 `email.utils.getaddresses`：部分客户端会在显示名里放未加引号的
    逗号（如 `Test User (HSS,202600000)`），标准解析会直接返回空。
    """
    addresses: list[str] = []
    for value in values:
        for match in _EMAIL_RE.finditer(value):
            addresses.append(match.group(0).lower())
    return _dedupe(tuple(addresses))


def _extract_original_recipients(message: Message) -> tuple[str, ...]:
    """从原始收件人邮件头中提取地址。

    只取 Delivered-To / X-Original-To 等转发链头部，
    不取外层 To（那是中心邮箱地址，不用于用户匹配）。
    """
    values: list[str] = []
    for header in _ORIGINAL_RECIPIENT_HEADERS:
        values.extend(message.get_all(header, []))
    return extract_addresses(values)


def _first_sender(values: list[str] | None) -> tuple[str | None, str]:
    """从地址头中取出第一个发件人的显示名与邮箱。

    只接受真正的邮箱地址。Exchange DN（`/O=.../CN=...`）不是邮箱，
    直接忽略，避免后续把它当作绑定邮箱去匹配。

    Returns:
        `(显示名, 小写邮箱地址)`；没有地址时返回 `(None, "")`。
    """
    for value in values or []:
        match = _EMAIL_RE.search(value)
        if match is None:
            continue

        name_part = value[: match.start()].split("<", 1)[0]
        name = _decode_mime_text(name_part.strip().strip('"').strip())
        return (name or None), match.group(0).lower()
    return None, ""


def _provider_message_id(message: Message, uid: str) -> str:
    """取外层 Message-ID；缺失时用 UID 生成稳定标识。"""
    value = str(message.get("Message-ID") or "").strip()
    return value or f"uid:{uid}"


def _received_at(value: str | None) -> datetime | None:
    """解析外层 Date 头，统一为带时区的 UTC 时间。"""
    if not value:
        return None

    try:
        parsed = parsedate_to_datetime(value)
    except (TypeError, ValueError, OverflowError):
        return None
    if parsed is None:
        return None
    if parsed.tzinfo is None:
        return parsed.replace(tzinfo=UTC)
    return parsed.astimezone(UTC)


def _extract_attachments(message: Message) -> tuple[ForwardedAttachment, ...]:
    """提取外层 MIME 中的附件内容。

    只取带文件名或 `Content-Disposition: attachment` 的叶子节点；
    正文部件不在这里处理。内嵌图片同时记录 Content-ID，供 HTML 还原。
    """
    attachments: list[ForwardedAttachment] = []
    for part in message.walk():
        if part.is_multipart():
            continue
        filename = part.get_filename()
        disposition = part.get_content_disposition()
        content_id = part.get("Content-ID")
        if not filename and disposition != "attachment" and not content_id:
            continue

        payload = part.get_payload(decode=True)
        attachments.append(
            ForwardedAttachment(
                filename=_decode_mime_text(filename) or "未命名附件",
                content_type=part.get_content_type(),
                content=payload if isinstance(payload, bytes) else b"",
                content_id=_normalize_content_id(content_id),
            )
        )
    return tuple(attachments)


def _normalize_content_id(value: str | None) -> str | None:
    """把 `<abc@x>` 形式的 Content-ID 规整为 `abc@x`。"""
    if not value:
        return None
    normalized = value.strip().strip("<>").strip()
    return normalized or None


def _extract_html_body(message: Message) -> str:
    """提取外层 MIME 的 HTML 正文，用于小程序按原文还原展示。"""
    for part in message.walk():
        if part.is_multipart():
            continue
        if part.get_content_type() != "text/html":
            continue
        if part.get_content_disposition() == "attachment":
            continue
        payload = part.get_payload(decode=True)
        if not isinstance(payload, bytes) or not payload:
            continue
        charset = part.get_content_charset() or "utf-8"
        try:
            return payload.decode(charset, errors="replace")
        except LookupError:
            return payload.decode("utf-8", errors="replace")
    return ""


def _decode_mime_text(value: str | None) -> str:
    """解码 MIME 编码的头部文本（显示名、附件文件名）。"""
    if not value:
        return ""

    parts: list[str] = []
    for part, charset in decode_header(value):
        if isinstance(part, bytes):
            try:
                parts.append(part.decode(charset or "utf-8", errors="replace"))
            except LookupError:
                parts.append(part.decode("utf-8", errors="replace"))
        else:
            parts.append(part)
    return "".join(parts).strip()


def _strip_forward_prefix(subject: str) -> str:
    """去掉主题开头的转发前缀。"""
    text = subject.strip()
    lowered = text.lower()
    for prefix in FORWARD_SUBJECT_PREFIXES:
        if lowered.startswith(prefix):
            return text[len(prefix):].strip()
    return text
