"""把入库的邮件 HTML 还原为可安全渲染的原文。

- `cid:` 内嵌图片替换为 data URI（受单张与总量上限约束，避免响应过大）；
- 去掉脚本、样式、iframe 等危险标签与事件属性；
- 清洗后 HTML 超长时截断并提示（完整内容走 .eml 下载）；
- 输出供小程序 rich-text 直接渲染，尽量保留原始排版。
"""

from __future__ import annotations

import base64
import re
from collections.abc import Sequence

from shared.db.models import EmailAttachment

#: 单个内嵌图片内联到 HTML 的最大字节数；超过则只保留占位提示。
CID_INLINE_MAX_BYTES = 200_000
#: 全部内嵌图片内联的字节总量预算；超出预算的图片不再内联。
CID_INLINE_TOTAL_BYTES = 1_000_000
#: 清洗后 HTML 的最大字符数；超出部分截断，完整内容由 .eml 下载提供。
HTML_MAX_CHARS = 1_000_000

_SCRIPT_BLOCK = re.compile(
    r"<(script|style|iframe|object|embed|noscript)\b[^>]*>.*?</\1\s*>",
    re.IGNORECASE | re.DOTALL,
)
_STANDALONE_TAG = re.compile(
    r"<(script|style|iframe|object|embed|link|meta|base)\b[^>]*/?>",
    re.IGNORECASE,
)
_EVENT_ATTR = re.compile(
    r"\son\w+\s*=\s*(\"[^\"]*\"|'[^']*'|[^\s>]+)",
    re.IGNORECASE,
)
_JS_URL = re.compile(
    r"(href|src)\s*=\s*([\"'])\s*javascript:[^\"']*\2",
    re.IGNORECASE,
)
_CID_SRC = re.compile(r"src\s*=\s*([\"'])cid:([^\"']+)\1", re.IGNORECASE)
_IMG_TAG = re.compile(r"<img\b([^>]*)>", re.IGNORECASE)
_STYLE_ATTR = re.compile(r"(style\s*=\s*)([\"'])(.*?)\2", re.IGNORECASE | re.DOTALL)

#: 超预算图片的占位提示；这类图片会出现在附件列表中，不隐藏信息。
CID_PLACEHOLDER_ALT = "图片过大未内联显示，请从下方附件查看原图"

_TRUNCATION_NOTICE = (
    '<div style="margin-top:16px;color:#888;font-size:13px;">'
    "……正文过长，此处已截断；完整原文请点击「下载 .eml」查看。"
    "</div>"
)


def oversized_cid_ids(
    html: str, attachments: Sequence[EmailAttachment]
) -> set[str]:
    """返回不应内联的 cid（缺失、单张超限或总量预算耗尽，小写）。

    这些图片在原文中只保留占位提示，同时必须出现在附件列表中，
    保证用户仍能拿到原图。
    """
    budget = CID_INLINE_TOTAL_BYTES
    oversized: set[str] = set()
    seen: set[str] = set()
    for match in _CID_SRC.finditer(html):
        content_id = match.group(2).strip().strip("<>").strip()
        key = content_id.lower()
        if key in seen:
            continue
        seen.add(key)
        attachment = _find_attachment(content_id, attachments)
        if (
            attachment is None
            or not attachment.content
            or len(attachment.content) > CID_INLINE_MAX_BYTES
            or len(attachment.content) > budget
        ):
            oversized.add(key)
            continue
        budget -= len(attachment.content)
    return oversized


def render_original_html(
    html: str,
    attachments: Sequence[EmailAttachment],
) -> str:
    """清洗邮件 HTML 并还原 cid 图片。

    Args:
        html: 入库时保存的邮件 HTML 原文。
        attachments: 该邮件的全部附件（含内嵌图片）。

    Returns:
        可直接渲染的 HTML；原文为空时返回空字符串。
        内嵌图片受单张与总量预算约束，超出部分替换为占位提示；
        清洗后超长时截断并在末尾附提示。
    """
    if not html:
        return ""

    oversized = oversized_cid_ids(html, attachments)
    cleaned = _SCRIPT_BLOCK.sub("", html)
    cleaned = _STANDALONE_TAG.sub("", cleaned)
    cleaned = _EVENT_ATTR.sub("", cleaned)
    cleaned = _JS_URL.sub(r'\1=\2#\2', cleaned)
    cleaned = _CID_SRC.sub(
        lambda match: _cid_replacement(match, attachments, oversized), cleaned
    )
    cleaned = _IMG_TAG.sub(_responsive_img, cleaned)

    if len(cleaned) > HTML_MAX_CHARS:
        cleaned = cleaned[:HTML_MAX_CHARS] + _TRUNCATION_NOTICE
    return cleaned


def _responsive_img(match: re.Match[str]) -> str:
    """给图片补最大宽度，避免原始排版在手机上横向溢出。"""
    attrs = match.group(1)
    style = _STYLE_ATTR.search(attrs)
    if style is not None:
        existing = style.group(3).strip().rstrip(";")
        merged = f"{existing};max-width:100%;height:auto;" if existing else (
            "max-width:100%;height:auto;"
        )
        attrs = (
            f"{attrs[: style.start()]}{style.group(1)}{style.group(2)}"
            f"{merged}{style.group(2)}{attrs[style.end():]}"
        )
    else:
        attrs = f'{attrs.rstrip()} style="max-width:100%;height:auto;"'
    return f"<img{attrs}>"


def _cid_replacement(
    match: re.Match[str],
    attachments: Sequence[EmailAttachment],
    oversized: set[str],
) -> str:
    """把单个 cid: 引用替换为 data URI；超预算/缺失时替换为占位。"""
    quote = match.group(1)
    content_id = match.group(2).strip().strip("<>").strip()
    attachment = _find_attachment(content_id, attachments)
    if content_id.lower() in oversized or attachment is None:
        return _cid_placeholder(quote)
    content_type = attachment.content_type or "application/octet-stream"
    encoded = base64.b64encode(attachment.content).decode("ascii")
    return f"src={quote}data:{content_type};base64,{encoded}{quote}"


def _cid_placeholder(quote: str) -> str:
    """超预算/缺失图片的占位标签：不保留 cid 引用，避免 rich-text 尝试加载。"""
    return f'src={quote}{quote} alt="{CID_PLACEHOLDER_ALT}"'


def _find_attachment(
    content_id: str, attachments: Sequence[EmailAttachment]
) -> EmailAttachment | None:
    """按 Content-ID 找附件（大小写不敏感）。"""
    wanted = content_id.lower()
    for attachment in attachments:
        if (attachment.content_id or "").lower() == wanted:
            return attachment
    return None
