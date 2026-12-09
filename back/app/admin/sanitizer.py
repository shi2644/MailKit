"""邮件 HTML 清洗。

邮件正文属于不可信输入：必须移除脚本、事件属性、表单和危险链接后
才能在管理后台渲染。样式属性保留，尽量还原邮件原始排版。
"""

from __future__ import annotations

import nh3

ALLOWED_TAGS: set[str] = {
    "a",
    "abbr",
    "b",
    "blockquote",
    "br",
    "caption",
    "center",
    "code",
    "col",
    "colgroup",
    "dd",
    "del",
    "div",
    "dl",
    "dt",
    "em",
    "font",
    "h1",
    "h2",
    "h3",
    "h4",
    "h5",
    "h6",
    "hr",
    "i",
    "img",
    "ins",
    "li",
    "ol",
    "p",
    "pre",
    "s",
    "small",
    "span",
    "strong",
    "sub",
    "sup",
    "table",
    "tbody",
    "td",
    "tfoot",
    "th",
    "thead",
    "tr",
    "u",
    "ul",
}

ALLOWED_ATTRIBUTES: dict[str, set[str]] = {
    "*": {"class", "style", "title", "dir", "lang"},
    "a": {"href", "target"},
    "img": {"src", "alt", "width", "height", "border"},
    "font": {"color", "face", "size"},
    "table": {
        "width",
        "cellpadding",
        "cellspacing",
        "border",
        "align",
        "bgcolor",
    },
    "td": {"colspan", "rowspan", "width", "height", "align", "valign", "bgcolor"},
    "th": {"colspan", "rowspan", "width", "height", "align", "valign", "bgcolor"},
    "col": {"width", "span"},
}

ALLOWED_URL_SCHEMES: set[str] = {"http", "https", "mailto", "tel"}


def sanitize_email_html(value: str | None) -> str:
    """清洗邮件 HTML，返回可安全渲染的片段。

    Args:
        value: 原始邮件 HTML；为空时返回空字符串。

    Returns:
        移除脚本、表单、事件属性与危险链接后的 HTML。
    """
    if not value:
        return ""

    return nh3.clean(
        value,
        tags=ALLOWED_TAGS,
        attributes=ALLOWED_ATTRIBUTES,
        url_schemes=ALLOWED_URL_SCHEMES,
        link_rel="noopener noreferrer",
        strip_comments=True,
    )
