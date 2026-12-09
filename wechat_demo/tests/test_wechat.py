from __future__ import annotations

from app.wechat import build_text_reply, parse_message

TEXT_XML = """<xml>
  <ToUserName><![CDATA[gh_demo]]></ToUserName>
  <FromUserName><![CDATA[openid_user]]></FromUserName>
  <CreateTime>1700000000</CreateTime>
  <MsgType><![CDATA[text]]></MsgType>
  <Content><![CDATA[你好]]></Content>
  <MsgId>1234567890123456</MsgId>
</xml>""".encode()


def test_parse_text() -> None:
    message = parse_message(TEXT_XML)
    assert message.to_user == "gh_demo"
    assert message.from_user == "openid_user"
    assert message.msg_type == "text"
    assert message.content == "你好"
    assert message.msg_id == "1234567890123456"


def test_build_text_reply_direction() -> None:
    message = parse_message(TEXT_XML)
    xml = build_text_reply(message, "收到", now=1700000001)
    assert "<ToUserName><![CDATA[openid_user]]></ToUserName>" in xml
    assert "<FromUserName><![CDATA[gh_demo]]></FromUserName>" in xml
    assert "<CreateTime>1700000001</CreateTime>" in xml
    assert "<Content><![CDATA[收到]]></Content>" in xml


def test_build_text_reply_escapes_cdata_end() -> None:
    message = parse_message(TEXT_XML)
    xml = build_text_reply(message, "a]]>b", now=1700000001)
    assert "<![CDATA[a]]]]><![CDATA[>b]]>" in xml
