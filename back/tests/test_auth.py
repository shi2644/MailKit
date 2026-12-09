"""管理后台认证测试。"""

from back.app.core.security import hash_password, verify_password
from fastapi.testclient import TestClient


def test_hash_password_roundtrip() -> None:
    """哈希后可以用原密码校验。"""
    password_hash = hash_password("test-password")

    assert verify_password("test-password", password_hash) is True
    assert verify_password("wrong-password", password_hash) is False


def test_login_page_renders(client: TestClient) -> None:
    """登录页可访问。"""
    response = client.get("/admin/login")

    assert response.status_code == 200
    assert "MailKit Admin" in response.text


def test_protected_page_redirects_to_login(client: TestClient) -> None:
    """未登录访问仪表盘时重定向。"""
    response = client.get("/admin/")

    assert response.status_code == 303
    assert "/admin/login" in response.headers["location"]


def test_login_with_wrong_password_returns_401(client: TestClient) -> None:
    """错误密码返回 401。"""
    response = client.post(
        "/admin/login",
        data={"email": "admin@example.com", "password": "wrong-password"},
    )

    assert response.status_code == 401


def test_login_with_correct_password_redirects(client: TestClient) -> None:
    """正确密码登录后跳转仪表盘。"""
    response = client.post(
        "/admin/login",
        data={"email": "admin@example.com", "password": "test-password"},
    )

    assert response.status_code == 303
    assert response.headers["location"] == "/admin/"


def test_health_returns_ok(client: TestClient) -> None:
    """后台健康检查可用。"""
    response = client.get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
