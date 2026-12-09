"""管理后台日志页测试；使用假日志源，不连接 Docker。"""

from __future__ import annotations

from back.app.admin.log_archive import ArchiveDay, get_archive_store
from back.app.admin.logs import get_log_source
from back.app.main import app


class FakeLogSource:
    """记录调用参数的假日志源。"""

    def __init__(
        self, lines: list[str] | None = None, error: str | None = None
    ) -> None:
        self._lines = lines or []
        self._error = error
        self.calls: list[tuple[str, int, str]] = []

    def fetch(
        self, service: str, *, tail: int, level: str
    ) -> tuple[list[str], str | None]:
        self.calls.append((service, tail, level))
        return self._lines, self._error


def _use(source: FakeLogSource) -> None:
    """把日志源依赖替换为假实现。"""
    app.dependency_overrides[get_log_source] = lambda: source


class FakeArchiveStore:
    """假归档存储。"""

    def __init__(
        self,
        days: list[ArchiveDay] | None = None,
        text: str | None = None,
    ) -> None:
        self._days = days or []
        self._text = text

    def list_days(self, service: str) -> list[ArchiveDay]:
        return self._days

    def read_day(
        self, service: str, day: str, max_lines: int = 5000
    ) -> tuple[str | None, bool]:
        return self._text, self._text is not None


def _use_archive(store: FakeArchiveStore) -> None:
    """把归档存储依赖替换为假实现。"""
    app.dependency_overrides[get_archive_store] = lambda: store


def test_logs_overview_lists_all_components(db_client) -> None:
    """日志入口页应列出全部组件的名称与说明。"""
    response = db_client.get("/admin/logs")

    assert response.status_code == 200
    for name in ("API 服务", "邮件接入 Worker", "邮件处理 Worker", "PostgreSQL", "Redis"):
        assert name in response.text


def test_log_detail_renders_explanation_and_output(db_client) -> None:
    """日志页应逐条展示（时间/级别/来源/内容），并附组件说明。"""
    source = FakeLogSource(
        [
            "2026-11-23T08:00:00.123456789Z "
            "2026-11-23 16:00:00,123 INFO worker.app.ingest idle_catch_up_completed"
        ]
    )
    _use(source)
    try:
        response = db_client.get("/admin/logs/worker-ingest")
    finally:
        app.dependency_overrides.pop(get_log_source, None)

    assert response.status_code == 200
    assert "日志阅读说明" in response.text
    assert "idle_catch_up_completed" in response.text
    assert "INFO" in response.text
    assert "worker.app.ingest" in response.text
    # Docker UTC 时间戳应转换为北京时间展示。
    assert "16:00:00" in response.text
    assert source.calls == [("worker-ingest", 200, "all")]


def test_log_detail_falls_back_to_defaults_for_invalid_params(db_client) -> None:
    """非法级别与行数参数应回退到默认值。"""
    source = FakeLogSource(["line"])
    _use(source)
    try:
        response = db_client.get("/admin/logs/api?level=bogus&tail=7")
    finally:
        app.dependency_overrides.pop(get_log_source, None)

    assert response.status_code == 200
    assert source.calls == [("api", 200, "all")]


def test_log_detail_unknown_component_returns_404(db_client) -> None:
    """未知组件应返回 404。"""
    response = db_client.get("/admin/logs/unknown")

    assert response.status_code == 404


def test_log_detail_shows_error_when_docker_unavailable(db_client) -> None:
    """Docker 不可用时页面应显示错误说明而不是报错。"""
    source = FakeLogSource(error="无法连接 Docker（socket 未挂载或权限不足）。")
    _use(source)
    try:
        response = db_client.get("/admin/logs/worker-pipeline")
    finally:
        app.dependency_overrides.pop(get_log_source, None)

    assert response.status_code == 200
    assert "无法连接 Docker" in response.text


def test_log_detail_archive_view_renders_archived_text(db_client) -> None:
    """指定日期时展示归档内容，不读取实时日志。"""
    source = FakeLogSource(["live line"])
    store = FakeArchiveStore(
        days=[ArchiveDay(date="2026-10-01", size_bytes=2048, compressed=True)],
        text="2026-10-01T09:00:00Z ERROR archived boom",
    )
    _use(source)
    _use_archive(store)
    try:
        response = db_client.get("/admin/logs/api?date=2026-10-01")
    finally:
        app.dependency_overrides.pop(get_log_source, None)
        app.dependency_overrides.pop(get_archive_store, None)

    assert response.status_code == 200
    assert "归档输出" in response.text
    assert "archived boom" in response.text
    assert "已压缩" in response.text
    assert source.calls == []


def test_log_detail_archive_missing_day_returns_404(db_client) -> None:
    """没有该日期的归档时返回 404。"""
    store = FakeArchiveStore(days=[], text=None)
    _use_archive(store)
    try:
        response = db_client.get("/admin/logs/api?date=2026-10-02")
    finally:
        app.dependency_overrides.pop(get_archive_store, None)

    assert response.status_code == 404
