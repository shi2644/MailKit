"""健康检查测试。"""

from fastapi.testclient import TestClient

from app.main import app


def test_health_returns_ok() -> None:
    """健康检查应返回 200 和 ok。"""
    response = TestClient(app).get("/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}
