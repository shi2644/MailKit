"""Outlook 自动转发配置接口测试；使用假 Microsoft 客户端。"""

from __future__ import annotations

from typing import Any

from fastapi.testclient import TestClient

from app.core.crypto import TokenCipher
from app.main import app
from app.services.microsoft_graph import (
    CONSENT_REQUIRED_CODE,
    DeviceCode,
    GraphProfile,
    MicrosoftAuthError,
    TokenResult,
    _is_consent_required,
    get_microsoft_client,
)
from tests.helpers import auth_headers, register_user


class FakeMicrosoftClient:
    """可编排结果的 Microsoft 客户端。"""

    def __init__(self) -> None:
        self.device = DeviceCode(
            device_code="device-code",
            user_code="ABCD-EFGH",
            verification_uri="https://microsoft.com/devicelogin",
            expires_in=900,
            interval=1,
            message="打开页面并输入代码",
        )
        self.poll_results: list[TokenResult | None | Exception] = []
        self.profile = GraphProfile(
            id="graph-user",
            display_name="Test User",
            addresses=("user@example.com",),
        )
        self.rule_id = "rule-1"
        self.rule_error: Exception | None = None
        self.rule_calls: list[tuple[str, str, str]] = []

    async def request_device_code(self) -> DeviceCode:
        return self.device

    async def poll_device_token(
        self, device_code: str
    ) -> TokenResult | None:
        result = self.poll_results.pop(0)
        if isinstance(result, Exception):
            raise result
        return result

    async def get_profile(self, access_token: str) -> GraphProfile:
        return self.profile

    async def ensure_forward_rule(
        self,
        access_token: str,
        forward_to: str,
        rule_name: str,
    ) -> str:
        if self.rule_error is not None:
            raise self.rule_error
        self.rule_calls.append((access_token, forward_to, rule_name))
        return self.rule_id


def _bind_mailbox(
    api: tuple[TestClient, Any],
    headers: dict[str, str],
    address: str,
    provider: str = "outlook",
) -> dict[str, Any]:
    """绑定一个测试邮箱并返回响应。"""
    client, sender = api
    response = client.post(
        "/mailboxes/verification-codes",
        json={"address": address},
        headers=headers,
    )
    assert response.status_code == 202
    code = sender.latest(address, "bind_mailbox")
    response = client.post(
        "/mailboxes",
        json={"address": address, "provider": provider, "code": code},
        headers=headers,
    )
    assert response.status_code == 201
    return response.json()


def _token() -> TokenResult:
    """构造一次成功令牌。"""
    return TokenResult(
        access_token="access-token",
        refresh_token="refresh-token",
        expires_in=3600,
        scope="offline_access User.Read MailboxSettings.ReadWrite",
    )


def test_consent_required_detection() -> None:
    """AADSTS65001 / 90094 应被识别为需要管理员批准。"""
    assert _is_consent_required(
        "AADSTS65001: The user or administrator has not consented to use the "
        "application."
    )
    assert _is_consent_required("AADSTS90094: Requesting admin approval")
    assert not _is_consent_required("AADSTS700016: Application not found")


def test_token_cipher_roundtrip() -> None:
    """OAuth 凭证应加密保存并可解密。"""
    cipher = TokenCipher("lDlqArVD6BSEizT3LJB8Sbn0V11A4Bn_nriaijTQ-zY=")
    encrypted = cipher.encrypt("refresh-token")

    assert encrypted != "refresh-token"
    assert cipher.decrypt(encrypted) == "refresh-token"


def test_forward_target_returns_central_address(api) -> None:
    """手动配置可读取中心转发地址。"""
    client, _ = api
    tokens = register_user(api, "user@example.com")

    response = client.get(
        "/mailboxes/forward-target", headers=auth_headers(tokens)
    )

    assert response.status_code == 200
    assert response.json()["address"] == "cove@example.com"
    assert response.json()["auto_forward_available"] is True


def test_start_auto_forward_creates_pending_flow(api) -> None:
    """Outlook 邮箱应能发起设备码授权。"""
    client, _ = api
    tokens = register_user(api, "user@example.com")
    headers = auth_headers(tokens)
    mailbox = _bind_mailbox(api, headers, "user@example.com")
    fake = FakeMicrosoftClient()
    app.dependency_overrides[get_microsoft_client] = lambda: fake

    response = client.post(
        f"/mailboxes/{mailbox['id']}/auto-forward/start",
        headers=headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["flow_id"]
    assert body["user_code"] == "ABCD-EFGH"
    assert body["verification_uri"] == "https://microsoft.com/devicelogin"

    state = client.get(
        f"/mailboxes/{mailbox['id']}/auto-forward", headers=headers
    )
    assert state.status_code == 200
    assert state.json()["configured"] is False


def test_poll_pending_then_success_creates_rule(api) -> None:
    """授权完成后应校验账号并创建转发规则。"""
    client, _ = api
    tokens = register_user(api, "user@example.com")
    headers = auth_headers(tokens)
    mailbox = _bind_mailbox(api, headers, "user@example.com")
    fake = FakeMicrosoftClient()
    fake.poll_results = [None, _token()]
    app.dependency_overrides[get_microsoft_client] = lambda: fake

    start = client.post(
        f"/mailboxes/{mailbox['id']}/auto-forward/start",
        headers=headers,
    )
    flow_id = start.json()["flow_id"]

    pending = client.get(
        f"/mailboxes/{mailbox['id']}/auto-forward/{flow_id}",
        headers=headers,
    )
    assert pending.status_code == 200
    assert pending.json()["status"] == "pending"

    succeeded = client.get(
        f"/mailboxes/{mailbox['id']}/auto-forward/{flow_id}",
        headers=headers,
    )
    assert succeeded.status_code == 200
    body = succeeded.json()
    assert body["status"] == "succeeded"
    assert body["configured"] is True
    assert body["rule_id"] == "rule-1"
    assert fake.rule_calls == [
        ("access-token", "cove@example.com", "MailKit 自动转发")
    ]

    state = client.get(
        f"/mailboxes/{mailbox['id']}/auto-forward", headers=headers
    )
    assert state.json()["configured"] is True
    assert state.json()["account_email"] == "user@example.com"


def test_poll_rejects_account_mismatch(api) -> None:
    """授权账号与绑定邮箱不一致时不能创建规则。"""
    client, _ = api
    tokens = register_user(api, "user@example.com")
    headers = auth_headers(tokens)
    mailbox = _bind_mailbox(api, headers, "user@example.com")
    fake = FakeMicrosoftClient()
    fake.poll_results = [_token()]
    fake.profile = GraphProfile(
        id="graph-user",
        display_name="Other",
        addresses=("other@example.com",),
    )
    app.dependency_overrides[get_microsoft_client] = lambda: fake

    start = client.post(
        f"/mailboxes/{mailbox['id']}/auto-forward/start",
        headers=headers,
    )
    flow_id = start.json()["flow_id"]
    response = client.get(
        f"/mailboxes/{mailbox['id']}/auto-forward/{flow_id}",
        headers=headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "failed"
    assert "不一致" in body["message"]
    assert fake.rule_calls == []


def test_poll_reports_tenant_forwarding_block(api) -> None:
    """组织禁止外转时返回可操作的提示。"""
    client, _ = api
    tokens = register_user(api, "user@example.com")
    headers = auth_headers(tokens)
    mailbox = _bind_mailbox(api, headers, "user@example.com")
    fake = FakeMicrosoftClient()
    fake.poll_results = [_token()]
    fake.rule_error = MicrosoftAuthError(
        "学校或组织未允许自动转发到外部地址，请联系邮箱管理员开通",
        "ErrorAccessDenied",
    )
    app.dependency_overrides[get_microsoft_client] = lambda: fake

    start = client.post(
        f"/mailboxes/{mailbox['id']}/auto-forward/start",
        headers=headers,
    )
    flow_id = start.json()["flow_id"]
    response = client.get(
        f"/mailboxes/{mailbox['id']}/auto-forward/{flow_id}",
        headers=headers,
    )

    assert response.status_code == 200
    body = response.json()
    assert body["status"] == "failed"
    assert "管理员" in body["message"]


def test_poll_reports_admin_consent_with_link(api) -> None:
    """学校禁止用户自行同意时，应返回管理员授权链接。"""
    client, _ = api
    tokens = register_user(api, "user@example.com")
    headers = auth_headers(tokens)
    mailbox = _bind_mailbox(api, headers, "user@example.com")
    fake = FakeMicrosoftClient()
    fake.poll_results = [
        MicrosoftAuthError(
            "学校要求管理员批准此应用。请把管理员授权链接发给学校 IT，"
            "批准后回到这里重试即可。",
            CONSENT_REQUIRED_CODE,
        )
    ]
    app.dependency_overrides[get_microsoft_client] = lambda: fake

    start = client.post(
        f"/mailboxes/{mailbox['id']}/auto-forward/start",
        headers=headers,
    )
    flow_id = start.json()["flow_id"]
    response = client.get(
        f"/mailboxes/{mailbox['id']}/auto-forward/{flow_id}",
        headers=headers,
    )

    body = response.json()
    assert response.status_code == 200
    assert body["status"] == "failed"
    assert body["needs_admin_consent"] is True
    assert "/adminconsent?client_id=test-microsoft-client" in body[
        "admin_consent_url"
    ]

    again = client.get(
        f"/mailboxes/{mailbox['id']}/auto-forward/{flow_id}",
        headers=headers,
    )
    assert again.json()["needs_admin_consent"] is True


def test_auto_forward_rejects_non_outlook_mailbox(api) -> None:
    """QQ 邮箱不支持 Graph 自动配置。"""
    client, _ = api
    tokens = register_user(api, "user@example.com")
    headers = auth_headers(tokens)
    mailbox = _bind_mailbox(
        api, headers, "user@example.com", provider="qq"
    )
    fake = FakeMicrosoftClient()
    app.dependency_overrides[get_microsoft_client] = lambda: fake

    response = client.post(
        f"/mailboxes/{mailbox['id']}/auto-forward/start",
        headers=headers,
    )

    assert response.status_code == 400


def test_auto_forward_requires_login(api) -> None:
    """未登录不能发起自动配置。"""
    client, _ = api

    response = client.post("/mailboxes/any/auto-forward/start")

    assert response.status_code == 401
