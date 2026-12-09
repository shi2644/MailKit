"""提醒轮询：模板失败时降级客服消息。"""

from __future__ import annotations

from app import poller
from app.config import Settings


def _settings() -> Settings:
    return Settings(
        token="token",
        mp_app_id="mp",
        mp_app_secret="secret",
        chat_api_url="http://api/internal/chat/command",
        internal_api_token="internal",
        template_id="template",
    )


def test_reminders_enabled_without_template() -> None:
    settings = Settings(
        token="token",
        mp_app_id="mp",
        mp_app_secret="secret",
        chat_api_url="http://api/internal/chat/command",
        internal_api_token="internal",
        template_id="",
    )
    assert settings.reminders_enabled is True


def test_template_failure_falls_back_to_customer_message(monkeypatch) -> None:
    sent: list[tuple[str, str]] = []
    acked: list[tuple[str, str, str | None]] = []

    monkeypatch.setattr(
        poller,
        "fetch_due_reminders",
        lambda _settings: [
            {
                "id": "n1",
                "mp_openid": "openid",
                "title": "日程提醒",
                "body": "15:00 开会",
            }
        ],
    )

    def fail_template(*_args):
        raise RuntimeError("40037")

    def ok_customer(_settings, openid, content):
        sent.append((openid, content))

    monkeypatch.setattr(poller, "send_template_message", fail_template)
    monkeypatch.setattr(poller, "send_customer_text", ok_customer)
    monkeypatch.setattr(
        poller,
        "ack_notification",
        lambda _settings, nid, status, reason=None: acked.append(
            (nid, status, reason)
        ),
    )

    poller._tick(_settings())

    assert sent == [("openid", "【MailKit】日程提醒\n15:00 开会")]
    assert acked == [("n1", "sent", "template_failed_customer_fallback")]


def test_quota_failure_keeps_notification_for_retry(monkeypatch) -> None:
    """主动发送额度不足时保留通知，等待后续重试。"""
    acked: list[tuple[str, str, str | None]] = []

    monkeypatch.setattr(
        poller,
        "fetch_due_reminders",
        lambda _settings: [
            {"id": "n3", "mp_openid": "openid", "title": "归档简报", "body": "正文"}
        ],
    )

    def quota_error(*_args):
        from app.wechat_api import WeChatAPIError

        raise WeChatAPIError("微信接口失败：45009", errcode=45009)

    monkeypatch.setattr(poller, "send_template_message", quota_error)
    monkeypatch.setattr(poller, "send_customer_text", quota_error)
    monkeypatch.setattr(
        poller,
        "ack_notification",
        lambda _settings, nid, status, reason=None: acked.append(
            (nid, status, reason)
        ),
    )

    poller._tick(_settings())

    assert acked == [("n3", "deferred", "WeChatAPIError;WeChatAPIError")]


def test_customer_fallback_failure_marks_failed(monkeypatch) -> None:
    acked: list[tuple[str, str, str | None]] = []

    monkeypatch.setattr(
        poller,
        "fetch_due_reminders",
        lambda _settings: [
            {"id": "n2", "mp_openid": "openid", "title": "提醒", "body": "正文"}
        ],
    )
    monkeypatch.setattr(
        poller,
        "send_template_message",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("template")),
    )
    monkeypatch.setattr(
        poller,
        "send_customer_text",
        lambda *_args: (_ for _ in ()).throw(RuntimeError("customer")),
    )
    monkeypatch.setattr(
        poller,
        "ack_notification",
        lambda _settings, nid, status, reason=None: acked.append(
            (nid, status, reason)
        ),
    )

    poller._tick(_settings())

    assert acked == [("n2", "failed", "RuntimeError;RuntimeError")]
