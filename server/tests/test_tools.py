"""工具接口测试：二维码生成。"""

from __future__ import annotations

from tests.helpers import auth_headers, register_user


def test_qrcode_requires_login(api) -> None:
    """未登录不能生成二维码。"""
    client, _ = api
    assert client.get("/tools/qrcode", params={"text": "https://x.com"}).status_code == 401


def test_qrcode_generates_png(api_factory) -> None:
    """登录后可生成 PNG 二维码。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "qr@example.com")
    headers = auth_headers(tokens)

    response = client.get(
        "/tools/qrcode",
        params={"text": "https://example.com/join"},
        headers=headers,
    )

    assert response.status_code == 200
    assert response.headers["content-type"].startswith("image/png")
    assert response.content[:8] == b"\x89PNG\r\n\x1a\n"
    assert len(response.content) > 100


def test_qrcode_rejects_missing_or_oversized_text(api_factory) -> None:
    """缺少文本或文本超长时返回参数错误。"""
    client, sender, _ = api_factory
    tokens = register_user((client, sender), "qr2@example.com")
    headers = auth_headers(tokens)

    assert client.get("/tools/qrcode", headers=headers).status_code == 422
    assert (
        client.get(
            "/tools/qrcode",
            params={"text": "x" * 513},
            headers=headers,
        ).status_code
        == 422
    )
