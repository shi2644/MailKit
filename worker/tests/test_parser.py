"""转发邮件解析测试；使用内联 MIME 样本，不连接真实邮箱。"""

from worker.app.pipeline.parser import parse_forwarded_mail, parse_inbound_mail

FORWARDED = b"""From: forwarder@example.com
To: cove@qq.com
Subject: Fwd: 2026 scholarship
MIME-Version: 1.0
Content-Type: multipart/mixed; boundary="outer"

--outer
Content-Type: text/plain; charset=utf-8

Forwarded message
--outer
Content-Type: message/rfc822

From: school@example.edu
To: Student <student@example.com>
Cc: advisor@example.edu
Subject: 2026 scholarship
Message-ID: <orig-123@example.edu>
Date: Wed, 12 Nov 2026 09:12:00 +0800
Content-Type: text/plain; charset=utf-8

Please submit materials.
--outer--
"""

EML_ATTACHMENT = b"""From: forwarder@example.com
To: cove@qq.com
Subject: Fwd: hello
MIME-Version: 1.0
Content-Type: multipart/mixed; boundary="b"

--b
Content-Type: text/plain; charset=utf-8

See attached.

--b
Content-Type: application/octet-stream; name="original.eml"
Content-Disposition: attachment; filename="original.eml"

From: sender@example.com
To: user@example.com
Subject: hello
Message-ID: <hello-1@example.com>
Content-Type: text/plain; charset=utf-8

Hello from the original message.
--b--
"""

PLAIN = b"""From: sender@example.com
To: user@example.com
Subject: plain mail
Message-ID: <plain-1@example.com>
Content-Type: text/plain; charset=utf-8

Plain body.
"""

INLINE_FORWARD_CN = """From: forwarder@example.com
To: cove@qq.com
Subject: Fwd: meeting notes
MIME-Version: 1.0
Content-Type: text/plain; charset=utf-8

请见下方转发内容。

发件人: Alice <alice@example.com>
发送时间: 2026年11月12日 09:12
收件人: user@example.com
主题: meeting notes
重要性: 高

原始正文第一行。
原始正文第二行。
""".encode()

INLINE_FORWARD_EN = b"""From: forwarder@example.com
To: cove@qq.com
Subject: FW: English original
MIME-Version: 1.0
Content-Type: text/plain; charset=utf-8

FYI.

________________________________

From: Bob <bob@example.com>
Sent: Wednesday, November 12, 2026 9:12 AM
To: team@example.com
Subject: English original

English original body.
"""

INLINE_FORWARD_NAME_ONLY = """From: forwarder@example.com
To: cove@qq.com
Subject: Fwd: library notice
MIME-Version: 1.0
Content-Type: text/plain; charset=utf-8

发件人: Music Library
发送时间: 2026年11月4日 17:29
主题: library notice

正文。
""".encode()

EXCHANGE_DN = b"""From: /O=EXCHANGELABS/OU=EXCHANGE ADMINISTRATIVE GROUP/CN=RECIPIENTS/CN=USER1
To: cove@qq.com
Subject: plain notice
MIME-Version: 1.0
Content-Type: text/plain; charset=utf-8

Plain body.
"""

PLAIN_WITH_ORIGINAL_TO = b"""From: sender@example.com
To: cove@qq.com
Delivered-To: user@example.com
Subject: plain mail
MIME-Version: 1.0
Content-Type: text/plain; charset=utf-8

Plain body.
"""

INLINE_FORWARD_DISPLAY_COMMA = """From: forwarder@example.com
To: cove@qq.com
Subject: Fwd: notice
MIME-Version: 1.0
Content-Type: text/plain; charset=utf-8

发件人: Alice <alice@example.com>
发送时间: 2026年11月12日 09:12
收件人: Yuhan Liu (HSS,226030139) <yuhanliu9@example.com>
主题: notice

正文。
""".encode()

QQ_FORWARD_SAME_RECIPIENT = """From: forwarder@example.com
To: cove@qq.com
Subject: Fwd: invitation
MIME-Version: 1.0
Content-Type: text/plain; charset=utf-8

发件人: Minerva College <minerva@cuhk.edu.cn>
发送时间: Friday, 13 November 2026 16:43:24
收件人: Minerva College <minerva@cuhk.edu.cn>
主题: 【活动邀请】第44期厚含·艺文雅趣

正文内容。
""".encode()

QQ_FORWARD_WITH_DISPLAY_ID = """From: "Haoyu Shi (SSE,202600000)" <alias@example.com>
To: test@example.com
Subject: Fwd: 课程通知
MIME-Version: 1.0
Content-Type: text/plain; charset=utf-8

发件人: Minerva College <minerva@cuhk.edu.cn>
发送时间: Saturday, 15 November 2026 08:20:00
主题: 课程通知

正文。
""".encode()


def test_parse_nested_rfc822_forward() -> None:
    """message/rfc822 转发应还原内层原始邮件。"""
    parsed = parse_inbound_mail("101", FORWARDED)

    assert parsed.is_forwarded is True
    assert parsed.original.subject == "2026 scholarship"
    assert parsed.original_message_id == "<orig-123@example.edu>"
    assert "Please submit materials." in parsed.original.body_text
    assert "student@example.com" in parsed.recipients
    assert "cove@qq.com" in parsed.recipients


def test_parse_eml_attachment_forward() -> None:
    """以 .eml 附件转发的邮件应被解析为原始邮件。"""
    parsed = parse_inbound_mail("102", EML_ATTACHMENT)

    assert parsed.is_forwarded is True
    assert parsed.original.subject == "hello"
    assert parsed.original_message_id == "<hello-1@example.com>"
    assert "user@example.com" in parsed.recipients


def test_parse_plain_mail() -> None:
    """普通邮件不应被误判为转发。"""
    parsed = parse_inbound_mail("103", PLAIN)

    assert parsed.is_forwarded is False
    assert parsed.original.subject == "plain mail"
    assert parsed.recipients == ("user@example.com",)


def test_parse_forwarded_mail_restores_chinese_block() -> None:
    """中文转发头块应还原原始发件人与正文。"""
    parsed = parse_forwarded_mail("201", INLINE_FORWARD_CN)

    assert parsed.forwarder_address == "forwarder@example.com"
    assert parsed.user_id is None
    assert parsed.original.sender_name == "Alice"
    assert parsed.original.sender_address == "alice@example.com"
    assert parsed.original.recipient_addresses == ("user@example.com",)
    assert parsed.original.subject == "meeting notes"
    assert "原始正文第一行。" in parsed.original.body_text
    assert "请见下方转发内容" not in parsed.original.body_text


def test_parse_forwarded_mail_restores_english_block() -> None:
    """英文转发头块（带分隔线）应还原原始邮件。"""
    parsed = parse_forwarded_mail("202", INLINE_FORWARD_EN)

    assert parsed.forwarder_address == "forwarder@example.com"
    assert parsed.original.sender_name == "Bob"
    assert parsed.original.sender_address == "bob@example.com"
    assert parsed.original.recipient_addresses == ("team@example.com",)
    assert parsed.original.subject == "English original"
    assert parsed.original.body_text == "English original body."


OUTLOOK_FORWARD = """From: Haoyu Shi <alias@example.com>
To: cove@qq.com
Subject: Long Feng Science Forum Seminar
Message-ID: <outer-950@qq.com>
Date: Mon, 23 Nov 2026 09:05:10 +0800
MIME-Version: 1.0
Content-Type: text/plain; charset=utf-8

________________________________

发件人: Longfeng Forum <longfengforum@cuhk.edu.cn>
已发送: 2026年11月23日星期一 17:05:05 (UTC+08:00) Beijing
收件人: All Students <OALLStudents@link.cuhk.edu.cn>
主题: Long Feng Science Forum Seminar Series | Seminar #350

Dear All,

You are cordially invited to the 350th seminar.
""".encode()


def test_parse_forwarded_mail_restores_outlook_style_block() -> None:
    """Outlook 式转发头（使用「已发送」标签）也应还原原始发件人与正文。"""
    parsed = parse_forwarded_mail("950", OUTLOOK_FORWARD)

    assert parsed.forwarder_address == "alias@example.com"
    assert parsed.original.sender_name == "Longfeng Forum"
    assert parsed.original.sender_address == "longfengforum@cuhk.edu.cn"
    assert (
        parsed.original.subject
        == "Long Feng Science Forum Seminar Series | Seminar #350"
    )
    assert parsed.original.recipient_addresses == (
        "oallstudents@link.cuhk.edu.cn",
    )
    assert "You are cordially invited" in parsed.original.body_text
    assert "发件人" not in parsed.original.body_text
    assert "已发送" not in parsed.original.body_text


def test_parse_forwarded_mail_keeps_name_only_sender() -> None:
    """转发头块只有显示名时，邮箱地址应为 None。"""
    parsed = parse_forwarded_mail("203", INLINE_FORWARD_NAME_ONLY)

    assert parsed.original.sender_name == "Music Library"
    assert parsed.original.sender_address is None
    assert parsed.original.recipient_addresses == ()
    assert parsed.original.body_text == "正文。"


def test_parse_forwarded_mail_falls_back_for_plain_mail() -> None:
    """没有转发头块的普通邮件应使用外层信息。"""
    parsed = parse_forwarded_mail("204", PLAIN)

    assert parsed.forwarder_address == "sender@example.com"
    assert parsed.original.sender_address == "sender@example.com"
    assert parsed.original.subject == "plain mail"
    assert parsed.original.body_text.strip() == "Plain body."


def test_parse_forwarded_mail_ignores_non_email_forwarder() -> None:
    """Exchange DN 不是邮箱，forwarder_address 应为空。"""
    parsed = parse_forwarded_mail("205", EXCHANGE_DN)

    assert parsed.forwarder_address == ""
    assert parsed.original.subject == "plain notice"


def test_parse_forwarded_mail_extracts_original_recipient_header() -> None:
    """没有转发头块时，从 Delivered-To 提取原始收件人。"""
    parsed = parse_forwarded_mail("206", PLAIN_WITH_ORIGINAL_TO)

    assert parsed.original.recipient_addresses == ("user@example.com",)


def test_parse_forwarded_mail_handles_comma_in_display_name() -> None:
    """显示名里的逗号不应影响收件人地址提取。"""
    parsed = parse_forwarded_mail("207", INLINE_FORWARD_DISPLAY_COMMA)

    assert parsed.original.recipient_addresses == ("yuhanliu9@example.com",)


def test_parse_forwarded_mail_drops_recipient_equal_to_sender() -> None:
    """QQ 转发把收件人写成原发件人时，不能当作收件人。"""
    parsed = parse_forwarded_mail("208", QQ_FORWARD_SAME_RECIPIENT)

    assert parsed.original.sender_address == "minerva@cuhk.edu.cn"
    assert parsed.original.recipient_addresses == ()


def test_parse_forwarded_mail_keeps_outer_display_name() -> None:
    """外层发件人显示名（含学号）应保留，用于姓名地址匹配。"""
    parsed = parse_forwarded_mail("209", QQ_FORWARD_WITH_DISPLAY_ID)

    assert parsed.forwarder_name == "Haoyu Shi (SSE,202600000)"
    assert parsed.forwarder_address == "alias@example.com"
