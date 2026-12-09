from __future__ import annotations

import hashlib

import app.main as main_module
from app.config import Settings
from app.main import create_app
from fastapi.testclient import TestClient

TOKEN = "test-token"
TIMESTAMP = "1700000000"
NONCE = "abc"
SIGNATURE = hashlib.sha1(
    "".join(sorted((TOKEN, TIMESTAMP, NONCE))).encode("utf-8")
).hexdigest()

TEXT_XML = """<xml>
  <ToUserName><![CDATA[gh_demo]]></ToUserName>
  <FromUserName><![CDATA[openid_user]]></FromUserName>
  <CreateTime>1700000000</CreateTime>
  <MsgType><![CDATA[text]]></MsgType>
  <Content><![CDATA[你好]]></Content>
  <MsgId>1234567890123456</MsgId>
</xml>"""

SUBSCRIBE_XML = """<xml>
  <ToUserName><![CDATA[gh_demo]]></ToUserName>
  <FromUserName><![CDATA[openid_user]]></FromUserName>
  <CreateTime>1700000000</CreateTime>
  <MsgType><![CDATA[event]]></MsgType>
  <Event><![CDATA[subscribe]]></Event>
</xml>"""


def _client() -> TestClient:
    return TestClient(create_app(Settings(token=TOKEN)))


def _params(signature: str = SIGNATURE) -> dict[str, str]:
    return {
        "signature": signature,
        "timestamp": TIMESTAMP,
        "nonce": NONCE,
    }


def test_health() -> None:
    assert _client().get("/health").json() == {"ok": True}


def test_get_verify_ok() -> None:
    response = _client().get(
        "/wechat",
        params={**_params(), "echostr": "hello-wechat"},
    )
    assert response.status_code == 200
    assert response.text == "hello-wechat"


def test_get_verify_bad_signature() -> None:
    response = _client().get(
        "/wechat",
        params={**_params("bad"), "echostr": "hello"},
    )
    assert response.status_code == 403


def test_post_text_replies() -> None:
    response = _client().post(
        "/wechat",
        params=_params(),
        content=TEXT_XML.encode("utf-8"),
        headers={"Content-Type": "text/xml"},
    )
    assert response.status_code == 200
    assert "<ToUserName><![CDATA[openid_user]]></ToUserName>" in response.text
    assert "<FromUserName><![CDATA[gh_demo]]></FromUserName>" in response.text
    assert "你好，我是 MailKit 小满" in response.text


def test_post_subscribe_welcomes() -> None:
    response = _client().post(
        "/wechat",
        params=_params(),
        content=SUBSCRIBE_XML.encode("utf-8"),
        headers={"Content-Type": "text/xml"},
    )
    assert response.status_code == 200
    assert "MailKit 小满" in response.text


def test_post_bad_signature() -> None:
    response = _client().post(
        "/wechat",
        params=_params("bad"),
        content=TEXT_XML.encode("utf-8"),
        headers={"Content-Type": "text/xml"},
    )
    assert response.status_code == 403


def test_post_rejects_doctype() -> None:
    response = _client().post(
        "/wechat",
        params=_params(),
        content=b'<!DOCTYPE xml><xml></xml>',
        headers={"Content-Type": "text/xml"},
    )
    assert response.status_code == 400


def test_agent_mode_reports_token_failure(monkeypatch) -> None:
    """agent 开启但微信 token 不可用时，被动回复可读提示而不是静默。"""
    settings = Settings(
        token=TOKEN,
        mp_app_id="mp-app",
        mp_app_secret="mp-secret",
        chat_api_url="http://example.invalid/internal",
        internal_api_token="internal",
    )

    def fail_token(_settings: Settings) -> str:
        raise RuntimeError("invalid ip")

    monkeypatch.setattr(main_module, "get_access_token", fail_token)
    client = TestClient(create_app(settings))
    response = client.post(
        "/wechat",
        params=_params(),
        content=TEXT_XML.encode("utf-8"),
        headers={"Content-Type": "text/xml"},
    )
    assert response.status_code == 200
    assert "服务号还没配置好" in response.text


def test_bind_command_sends_code(monkeypatch) -> None:
    """发「绑定」时后台生成并发送绑定码。"""
    settings = Settings(
        token=TOKEN,
        mp_app_id="mp-app",
        mp_app_secret="mp-secret",
        chat_api_url="http://example.invalid/internal/chat/command",
        internal_api_token="internal",
    )
    sent: list[str] = []
    monkeypatch.setattr(main_module, "get_access_token", lambda _s: "token")
    monkeypatch.setattr(main_module, "send_typing", lambda _s, _o: None)
    monkeypatch.setattr(main_module, "request_bind_code", lambda _s, _o: "123456")
    monkeypatch.setattr(
        main_module,
        "send_customer_text",
        lambda _s, _o, text: sent.append(text),
    )

    client = TestClient(create_app(settings))
    bind_xml = TEXT_XML.replace("你好", "绑定")
    response = client.post(
        "/wechat",
        params=_params(),
        content=bind_xml.encode("utf-8"),
        headers={"Content-Type": "text/xml"},
    )
    assert response.status_code == 200
    assert response.text == ""
    assert sent
    assert "123456" in sent[0]


def test_unbind_command_removes_binding(monkeypatch) -> None:
    """发「解绑」时调用主项目解绑并提示需要重新绑定。"""
    settings = Settings(
        token=TOKEN,
        mp_app_id="mp-app",
        mp_app_secret="mp-secret",
        chat_api_url="http://example.invalid/internal/chat/command",
        internal_api_token="internal",
    )
    sent: list[str] = []
    monkeypatch.setattr(main_module, "get_access_token", lambda _s: "token")
    monkeypatch.setattr(main_module, "send_typing", lambda _s, _o: None)
    monkeypatch.setattr(main_module, "unbind_wechat", lambda _s, _o: True)
    monkeypatch.setattr(
        main_module,
        "send_customer_text",
        lambda _s, _o, text: sent.append(text),
    )

    client = TestClient(create_app(settings))
    unbind_xml = TEXT_XML.replace("你好", "解绑")
    response = client.post(
        "/wechat",
        params=_params(),
        content=unbind_xml.encode("utf-8"),
        headers={"Content-Type": "text/xml"},
    )
    assert response.status_code == 200
    assert response.text == ""
    assert sent
    assert "已解除服务号绑定" in sent[0]
    assert "重新" in sent[0] or "绑定" in sent[0]


def test_post_aes_mode_rejected() -> None:
    response = _client().post(
        "/wechat",
        params={**_params(), "encrypt_type": "aes", "msg_signature": "x"},
        content=TEXT_XML.encode("utf-8"),
        headers={"Content-Type": "text/xml"},
    )
    assert response.status_code == 400
    assert "明文模式" in response.json()["detail"]
