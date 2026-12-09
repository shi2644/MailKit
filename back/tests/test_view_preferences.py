"""后台视图偏好测试：字段选择、排序与跨请求持久化。"""

from __future__ import annotations

import re

from fastapi.testclient import TestClient


def _analyses_view_params() -> list[tuple[str, str]]:
    """选择两个字段并按评分升序。"""
    return [
        ("view", "1"),
        ("fields", "sender"),
        ("fields", "score"),
        ("sort", "score"),
        ("dir", "asc"),
    ]


def test_analyses_view_settings_persist(db_client: TestClient) -> None:
    """提交视图设置后写入 Cookie，再次打开仍沿用。"""
    first = db_client.get("/admin/analyses", params=_analyses_view_params())

    assert first.status_code == 200
    assert "cove_admin_view" in first.headers.get("set-cookie", "")
    assert 'value="sender" checked' in first.text
    assert 'value="score" checked' in first.text
    assert 'value="mailbox" checked' not in first.text
    assert '<option value="score" selected>' in first.text
    assert '<option value="asc" selected>' in first.text
    assert "视图设置 · 2 个字段" in first.text

    reopened = db_client.get("/admin/analyses")
    assert 'value="sender" checked' in reopened.text
    assert 'value="mailbox" checked' not in reopened.text
    assert '<option value="score" selected>' in reopened.text
    assert "视图设置 · 2 个字段" in reopened.text


def test_analyses_reset_restores_defaults(db_client: TestClient) -> None:
    """恢复默认后字段回到全选。"""
    db_client.get("/admin/analyses", params=_analyses_view_params())

    reset = db_client.get("/admin/analyses", params={"view_reset": "1"})

    assert reset.status_code == 200
    assert 'value="mailbox" checked' in reset.text
    assert "视图设置 · 8 个字段" in reset.text


def test_database_fields_and_sort_persist(db_client: TestClient) -> None:
    """数据表页只显示选中列，排序与列选择在重新打开后保持。"""
    first = db_client.get(
        "/admin/database/users",
        params=[
            ("view", "1"),
            ("fields", "login_email"),
            ("fields", "display_name"),
            ("sort", "login_email"),
            ("dir", "asc"),
        ],
    )

    assert first.status_code == 200
    assert "cove_admin_view" in first.headers.get("set-cookie", "")
    headers = re.findall(r"<th>([^<]*)</th>", first.text)
    assert headers == ["id", "login_email", "display_name"]
    assert first.text.index("db-explorer@example.com") < first.text.index(
        "unique-search@example.com"
    )

    reopened = db_client.get("/admin/database/users")
    assert re.findall(r"<th>([^<]*)</th>", reopened.text) == headers
    assert reopened.text.index("db-explorer@example.com") < reopened.text.index(
        "unique-search@example.com"
    )


def test_database_sort_descending(db_client: TestClient) -> None:
    """降序排序按值倒排。"""
    response = db_client.get(
        "/admin/database/users",
        params=[("view", "1"), ("sort", "login_email"), ("dir", "desc")],
    )

    assert response.status_code == 200
    assert response.text.index("unique-search@example.com") < response.text.index(
        "db-explorer@example.com"
    )


def test_users_fields_persist(db_client: TestClient) -> None:
    """用户页可隐藏画像列，并在重新打开时保持。"""
    first = db_client.get(
        "/admin/users",
        params=[
            ("view", "1"),
            ("fields", "email"),
            ("fields", "counts"),
            ("sort", "login_email"),
            ("dir", "asc"),
        ],
    )

    assert first.status_code == 200
    assert "user-row--cols-4" in first.text
    assert "user-personas" not in first.text
    assert "user-counts" in first.text
    assert first.text.index("db-explorer@example.com") < first.text.index(
        "unique-search@example.com"
    )

    reopened = db_client.get("/admin/users")
    assert "user-row--cols-4" in reopened.text
    assert "user-personas" not in reopened.text


def test_invalid_view_values_fall_back_to_defaults(db_client: TestClient) -> None:
    """非法字段/排序/方向不报错，回退到默认设置。"""
    response = db_client.get(
        "/admin/users",
        params=[
            ("view", "1"),
            ("fields", "not_a_field"),
            ("sort", "not_a_sort"),
            ("dir", "sideways"),
        ],
    )

    assert response.status_code == 200
    assert "视图设置 · 5 个字段" in response.text
    assert '<option value="created_at" selected>' in response.text
    assert '<option value="desc" selected>' in response.text
