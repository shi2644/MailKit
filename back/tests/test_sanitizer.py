"""邮件 HTML 清洗测试。"""

from back.app.admin.sanitizer import sanitize_email_html


def test_sanitizer_removes_scripts_and_event_handlers() -> None:
    """脚本、事件属性与 javascript 链接必须被移除。"""
    raw = (
        '<p style="color:#333" onclick="alert(1)">正文</p>'
        "<script>alert(1)</script>"
        '<a href="javascript:alert(1)">链接</a>'
        '<img src="x" onerror="alert(1)">'
    )

    cleaned = sanitize_email_html(raw)

    assert "<script" not in cleaned
    assert "onclick" not in cleaned
    assert "onerror" not in cleaned
    assert "javascript:" not in cleaned
    assert 'style="color:#333"' in cleaned


def test_sanitizer_keeps_email_layout_tags() -> None:
    """表格与基础排版标签保留，便于还原邮件样式。"""
    raw = (
        '<table><tr><td style="padding:8px">单元格</td></tr></table>'
        "<p><strong>加粗</strong> <em>斜体</em></p>"
    )

    cleaned = sanitize_email_html(raw)

    assert "<table>" in cleaned
    assert "<td" in cleaned
    assert "<strong>" in cleaned


def test_sanitizer_handles_empty_value() -> None:
    """空值返回空字符串。"""
    assert sanitize_email_html(None) == ""
    assert sanitize_email_html("") == ""
