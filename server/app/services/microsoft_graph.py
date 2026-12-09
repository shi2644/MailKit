"""Microsoft OAuth 设备码与 Graph 邮件规则客户端。

只使用委派权限（Delegated Permission）：`offline_access`、`User.Read`、
`MailboxSettings.ReadWrite`；不申请应用程序权限，不使用 client secret。
只与 Microsoft 官方端点通信；不记录设备码、访问令牌或刷新令牌。
"""

from __future__ import annotations

from dataclasses import dataclass

import httpx

from app.core.config import Settings, settings
from app.core.errors import ServiceUnavailableError

CONSENT_REQUIRED_CODE = "consent_required"
_CONSENT_ERROR_HINTS = (
    "AADSTS65001",  # 用户或管理员尚未同意此应用
    "AADSTS90094",  # 需要管理员同意
    "admin approval",
    "管理员批准",
    "consent_required",
)


def _is_consent_required(description: str) -> bool:
    """判断 Microsoft 错误是否属于「需要管理员批准」。"""
    lowered = description.lower()
    return any(hint.lower() in lowered for hint in _CONSENT_ERROR_HINTS)


class MicrosoftAuthError(Exception):
    """Microsoft 授权或 Graph 调用失败。"""

    def __init__(self, message: str, code: str = "") -> None:
        """初始化。

        Args:
            message: 面向用户的中文错误信息。
            code: Microsoft 返回的错误码，仅用于服务端排查。
        """
        super().__init__(message)
        self.message = message
        self.code = code


@dataclass(frozen=True)
class DeviceCode:
    """设备码授权开始信息。"""

    device_code: str
    user_code: str
    verification_uri: str
    expires_in: int
    interval: int
    message: str


@dataclass(frozen=True)
class TokenResult:
    """设备码授权成功后的令牌。"""

    access_token: str
    refresh_token: str | None
    expires_in: int
    scope: str


@dataclass(frozen=True)
class GraphProfile:
    """Graph `/me` 的基础资料。"""

    id: str
    display_name: str
    addresses: tuple[str, ...]


class MicrosoftGraphClient:
    """设备码授权 + Graph 邮件规则。"""

    def __init__(
        self,
        config: Settings | None = None,
        transport: httpx.AsyncBaseTransport | None = None,
    ) -> None:
        """初始化客户端。

        Args:
            config: 应用配置；默认使用全局 settings。
            transport: httpx 传输层，测试时可注入。
        """
        self._settings = config or settings
        self._transport = transport

        if not self._settings.microsoft_client_id:
            raise ServiceUnavailableError(
                "Microsoft OAuth 未配置，请先完成 Azure 应用注册"
            )
        if not self._settings.oauth_token_encryption_key.get_secret_value():
            raise ServiceUnavailableError("OAuth 加密密钥未配置")

    @property
    def scopes(self) -> str:
        """授权范围。"""
        return self._settings.microsoft_scopes

    def _authority(self) -> str:
        """返回租户授权根地址。"""
        tenant = self._settings.microsoft_tenant.strip() or "common"
        return (
            f"{self._settings.microsoft_login_base_url.rstrip('/')}/{tenant}"
        )

    async def request_device_code(self) -> DeviceCode:
        """申请设备码与用户码。"""
        url = f"{self._authority()}/oauth2/v2.0/devicecode"
        payload = {
            "client_id": self._settings.microsoft_client_id,
            "scope": self.scopes,
        }
        body = await self._post_form(url, payload)
        if "device_code" not in body or "user_code" not in body:
            raise MicrosoftAuthError("Microsoft 授权服务返回数据不完整")
        return DeviceCode(
            device_code=str(body["device_code"]),
            user_code=str(body["user_code"]),
            verification_uri=str(
                body.get("verification_uri") or "https://microsoft.com/devicelogin"
            ),
            expires_in=int(body.get("expires_in") or 900),
            interval=max(1, int(body.get("interval") or 5)),
            message=str(body.get("message") or ""),
        )

    async def poll_device_token(self, device_code: str) -> TokenResult | None:
        """轮询设备码令牌；尚未授权时返回 None。"""
        url = f"{self._authority()}/oauth2/v2.0/token"
        payload = {
            "grant_type": "urn:ietf:params:oauth:grant-type:device_code",
            "client_id": self._settings.microsoft_client_id,
            "device_code": device_code,
        }
        status, body = await self._post_form_raw(url, payload)
        if status == 200 and body.get("access_token"):
            return TokenResult(
                access_token=str(body["access_token"]),
                refresh_token=(
                    str(body["refresh_token"])
                    if body.get("refresh_token")
                    else None
                ),
                expires_in=int(body.get("expires_in") or 3600),
                scope=str(body.get("scope") or self.scopes),
            )

        error = str(body.get("error") or "")
        description = str(body.get("error_description") or "")
        if error in {"authorization_pending", "slow_down"}:
            return None
        if error == "expired_token":
            raise MicrosoftAuthError("授权已过期，请重新发起", error)
        if error == "authorization_declined":
            raise MicrosoftAuthError("你取消了 Microsoft 授权", error)
        if error == "bad_verification_code":
            raise MicrosoftAuthError("授权码无效，请重新发起", error)
        if _is_consent_required(description):
            raise MicrosoftAuthError(
                "学校要求管理员批准此应用。请把管理员授权链接发给学校 IT，"
                "批准后回到这里重试即可。",
                CONSENT_REQUIRED_CODE,
            )
        raise MicrosoftAuthError(
            description or "Microsoft 授权失败",
            error,
        )

    async def get_profile(self, access_token: str) -> GraphProfile:
        """读取授权账号的邮箱地址，用于校验绑定邮箱。"""
        url = f"{self._settings.graph_base_url.rstrip('/')}/me"
        params = {
            "$select": "id,displayName,mail,userPrincipalName,proxyAddresses"
        }
        status, body = await self._request(
            "GET", url, access_token, params=params
        )
        if status >= 400:
            # 部分租户不允许读取 proxyAddresses，退回基础字段。
            status, body = await self._request(
                "GET",
                url,
                access_token,
                params={"$select": "id,displayName,mail,userPrincipalName"},
            )
        if status >= 400:
            self._raise_graph_error(status, body)
        addresses: set[str] = set()
        for key in ("mail", "userPrincipalName"):
            value = str(body.get(key) or "").strip().lower()
            if "@" in value:
                addresses.add(value)
        for item in body.get("proxyAddresses") or []:
            value = str(item).strip().lower()
            if ":" in value:
                value = value.split(":", 1)[1]
            if "@" in value:
                addresses.add(value)
        return GraphProfile(
            id=str(body.get("id") or ""),
            display_name=str(body.get("displayName") or ""),
            addresses=tuple(sorted(addresses)),
        )

    async def ensure_forward_rule(
        self,
        access_token: str,
        forward_to: str,
        rule_name: str,
    ) -> str:
        """创建或更新收件箱转发规则，返回规则 ID。

        使用 `forwardTo`（而非 `redirectTo`）：转发邮件的发件人保持为
        用户绑定邮箱，符合平台按外层发件人归属的规则。
        """
        rules_url = (
            f"{self._settings.graph_base_url.rstrip('/')}"
            "/me/mailFolders/inbox/messageRules"
        )
        rules = await self._get_json(rules_url, access_token)
        existing = next(
            (
                rule
                for rule in rules.get("value", [])
                if str(rule.get("displayName") or "") == rule_name
            ),
            None,
        )

        payload = {
            "displayName": rule_name,
            "sequence": 1,
            "isEnabled": True,
            "actions": {
                "forwardTo": [{"emailAddress": {"address": forward_to}}],
            },
        }
        if existing is not None:
            rule_id = str(existing.get("id") or "")
            status, body = await self._request(
                "PATCH",
                f"{rules_url}/{rule_id}",
                access_token,
                json=payload,
            )
        else:
            status, body = await self._request(
                "POST", rules_url, access_token, json=payload
            )
            rule_id = str(body.get("id") or "")

        if status >= 400:
            self._raise_graph_error(status, body)
        if not rule_id:
            raise MicrosoftAuthError("创建转发规则失败：未返回规则 ID")
        return rule_id

    async def _post_form(self, url: str, payload: dict[str, str]) -> dict:
        """提交表单并要求成功，返回 JSON。"""
        status, body = await self._post_form_raw(url, payload)
        if status >= 400:
            raise MicrosoftAuthError(
                str(body.get("error_description") or "Microsoft 授权失败"),
                str(body.get("error") or ""),
            )
        return body

    async def _post_form_raw(
        self, url: str, payload: dict[str, str]
    ) -> tuple[int, dict]:
        """提交表单，返回状态码与 JSON。"""
        try:
            async with httpx.AsyncClient(
                timeout=20.0, transport=self._transport
            ) as client:
                response = await client.post(url, data=payload)
                return response.status_code, self._json(response)
        except httpx.HTTPError as exc:
            raise MicrosoftAuthError("无法连接 Microsoft 授权服务") from exc

    async def _get_json(
        self,
        url: str,
        access_token: str,
        params: dict[str, str] | None = None,
    ) -> dict:
        """发起带 Bearer 的 GET，失败时转换为业务错误。"""
        status, body = await self._request(
            "GET", url, access_token, params=params
        )
        if status >= 400:
            self._raise_graph_error(status, body)
        return body

    async def _request(
        self,
        method: str,
        url: str,
        access_token: str,
        params: dict[str, str] | None = None,
        json: dict | None = None,
    ) -> tuple[int, dict]:
        """发起 Graph 请求。"""
        headers = {"Authorization": f"Bearer {access_token}"}
        try:
            async with httpx.AsyncClient(
                timeout=20.0, transport=self._transport
            ) as client:
                response = await client.request(
                    method,
                    url,
                    params=params,
                    json=json,
                    headers=headers,
                )
                return response.status_code, self._json(response)
        except httpx.HTTPError as exc:
            raise MicrosoftAuthError("无法连接 Microsoft Graph 服务") from exc

    @staticmethod
    def _json(response: httpx.Response) -> dict:
        """安全解析 JSON 响应。"""
        try:
            body = response.json()
        except ValueError:
            return {}
        return body if isinstance(body, dict) else {}

    @staticmethod
    def _raise_graph_error(status: int, body: dict) -> None:
        """把 Graph 错误转换为面向用户的提示。"""
        error = body.get("error") or {}
        code = str(error.get("code") or "")
        if status == 401:
            raise MicrosoftAuthError("Microsoft 授权已失效，请重新授权", code)
        if status == 403:
            raise MicrosoftAuthError(
                "学校或组织未允许自动转发到外部地址，请联系邮箱管理员开通",
                code,
            )
        raise MicrosoftAuthError(
            "创建转发规则失败，请稍后重试", code
        )


def get_microsoft_client() -> MicrosoftGraphClient:
    """FastAPI 依赖：返回 Microsoft 客户端。"""
    return MicrosoftGraphClient()
