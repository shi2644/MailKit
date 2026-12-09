"""数据库看板测试：表清单、分页浏览、行详情与权限。"""

from __future__ import annotations

from fastapi.testclient import TestClient


def test_database_overview_lists_all_tables(db_client: TestClient) -> None:
    """看板列出全部表（含接入保护新表）。"""
    response = db_client.get("/admin/database")

    assert response.status_code == 200
    assert "users" in response.text
    assert "unbound_emails" in response.text
    assert "email_blacklist" in response.text


def test_table_page_shows_seed_row(db_client: TestClient) -> None:
    """表页展示分页数据与列头。"""
    response = db_client.get("/admin/database/users")

    assert response.status_code == 200
    assert "db-explorer@example.com" in response.text
    assert "login_email" in response.text


def test_row_detail_shows_full_row(db_client: TestClient) -> None:
    """行详情按主键展示完整字段。"""
    response = db_client.get("/admin/database/users/db-explorer-user")

    assert response.status_code == 200
    assert "数据库测试" in response.text
    assert "db-explorer@example.com" in response.text


def test_search_all_columns_filters_rows(db_client: TestClient) -> None:
    """全字段搜索只返回匹配行。"""
    response = db_client.get("/admin/database/users", params={"q": "独特搜索"})

    assert response.status_code == 200
    assert "独特搜索目标" in response.text
    assert "db-explorer@example.com" not in response.text


def test_search_specific_column(db_client: TestClient) -> None:
    """指定字段搜索命中与不命中都正确。"""
    hit = db_client.get(
        "/admin/database/users",
        params={"q": "db-explorer", "column": "login_email"},
    )
    assert hit.status_code == 200
    assert "db-explorer@example.com" in hit.text

    miss = db_client.get(
        "/admin/database/users",
        params={"q": "db-explorer", "column": "display_name"},
    )
    assert miss.status_code == 200
    assert "匹配 0 行" in miss.text


def test_invalid_search_column_returns_400(db_client: TestClient) -> None:
    """不存在的搜索字段返回 400。"""
    response = db_client.get(
        "/admin/database/users",
        params={"q": "x", "column": "not_a_column"},
    )

    assert response.status_code == 400


def test_overview_direct_search_shows_hits(db_client: TestClient) -> None:
    """最外层看板可直接跨表搜索字段内容，表清单仍然展示。"""
    response = db_client.get("/admin/database", params={"q": "unique-search"})

    assert response.status_code == 200
    assert "db-search-user" in response.text
    assert "命中 1 行" in response.text
    # 表清单不会被搜索过滤掉
    assert "auth_sessions" in response.text


def test_overview_direct_search_no_hits(db_client: TestClient) -> None:
    """看板搜索无结果时展示空状态，表清单仍可浏览。"""
    response = db_client.get("/admin/database", params={"q": "zzz-no-such"})

    assert response.status_code == 200
    assert "没有匹配的数据" in response.text
    assert "users" in response.text


def test_cross_table_search_returns_hits(db_client: TestClient) -> None:
    """跨表搜索返回命中表、行数与主键样例。"""
    response = db_client.get(
        "/admin/database/search", params={"q": "unique-search"}
    )

    assert response.status_code == 200
    assert "users" in response.text
    assert "db-search-user" in response.text
    assert "命中 1 行" in response.text


def test_cross_table_search_without_keyword_shows_hint(
    db_client: TestClient,
) -> None:
    """未输入关键词时展示引导而不是结果。"""
    response = db_client.get("/admin/database/search")

    assert response.status_code == 200
    assert "输入关键词" in response.text


def test_cross_table_search_no_hits(db_client: TestClient) -> None:
    """无匹配时展示空状态。"""
    response = db_client.get(
        "/admin/database/search", params={"q": "zzz-no-such-value"}
    )

    assert response.status_code == 200
    assert "没有匹配的数据" in response.text


def test_cross_table_search_requires_login(client: TestClient) -> None:
    """未登录访问跨表搜索时重定向登录页。"""
    response = client.get("/admin/database/search")

    assert response.status_code == 303


def test_unknown_table_returns_404(db_client: TestClient) -> None:
    """未知表名返回 404，不接受任意 SQL。"""
    assert db_client.get("/admin/database/not_a_table").status_code == 404


def test_missing_row_returns_404(db_client: TestClient) -> None:
    """不存在的记录返回 404。"""
    assert db_client.get("/admin/database/users/missing").status_code == 404


def test_blob_rejects_non_binary_column(db_client: TestClient) -> None:
    """非二进制列不能下载。"""
    response = db_client.get(
        "/admin/database/users/db-explorer-user/blob/login_email"
    )

    assert response.status_code == 404


def test_database_requires_login(client: TestClient) -> None:
    """未登录访问数据库看板时重定向到登录页。"""
    response = client.get("/admin/database")

    assert response.status_code == 303
    assert "/admin/login" in response.headers["location"]
