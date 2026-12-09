"""日志归档存储与采集测试；使用临时目录与假 Docker 客户端。"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

from back.app.admin.log_archive import (
    LogArchiver,
    LogArchiveStore,
    seconds_until_next_run,
)


def _day(offset: int = 0) -> str:
    """返回相对今天偏移的 UTC 日期字符串。"""
    return (datetime.now(UTC).date() - timedelta(days=offset)).isoformat()


def test_append_groups_lines_by_timestamp_day(tmp_path) -> None:
    """带时间戳的行按行内日期归档，无时间戳的行归到当天。"""
    store = LogArchiveStore(tmp_path)
    earlier = _day(1)
    today = _day(0)

    store.append_lines(
        "api",
        [
            f"{earlier}T23:59:00.000000000Z old line",
            f"{today}T00:01:00.000000000Z new line",
            "line without timestamp",
        ],
    )

    earlier_text = (tmp_path / "api" / f"{earlier}.log").read_text(
        encoding="utf-8"
    )
    today_text = (tmp_path / "api" / f"{today}.log").read_text(encoding="utf-8")
    assert earlier_text.splitlines() == [f"{earlier}T23:59:00.000000000Z old line"]
    assert f"{today}T00:01:00.000000000Z new line" in today_text
    assert "line without timestamp" in today_text


def test_list_days_and_read_day(tmp_path) -> None:
    """归档列表与读取。"""
    store = LogArchiveStore(tmp_path)
    earlier = _day(1)
    store.append_lines("api", [f"{earlier}T10:00:00Z hello"])

    days = store.list_days("api")

    assert [day.date for day in days] == [earlier]
    assert days[0].compressed is False
    assert days[0].size_bytes > 0

    text, compressed = store.read_day("api", earlier)
    assert text is not None and "hello" in text
    assert compressed is False
    assert store.read_day("api", "1999-01-01") == (None, False)


def test_compress_older_than_compresses_and_reads(tmp_path) -> None:
    """超过保留期的归档应压缩为 .gz，且仍能读取。"""
    store = LogArchiveStore(tmp_path)
    old = _day(40)
    store.append_lines("api", [f"{old}T10:00:00Z old line"])

    assert store.compress_older_than(30) == 1
    assert not (tmp_path / "api" / f"{old}.log").exists()
    assert (tmp_path / "api" / f"{old}.log.gz").exists()

    text, compressed = store.read_day("api", old)
    assert text is not None and "old line" in text
    assert compressed is True

    store.append_lines("api", [f"{_day(0)}T10:00:00Z fresh line"])
    assert store.compress_older_than(30) == 0


class FakeContainer:
    """假容器：logs() 返回固定日志行并记录调用参数。"""

    def __init__(self, lines: list[str]) -> None:
        self._lines = lines
        self.calls: list[dict[str, object]] = []

    def logs(self, **kwargs: object) -> bytes:
        self.calls.append(kwargs)
        return "\n".join(self._lines).encode("utf-8")


class FakeContainers:
    """假容器集合。"""

    def __init__(self, container: FakeContainer) -> None:
        self._container = container

    def list(self, all: bool = True, filters: object = None) -> list[FakeContainer]:
        return [self._container]


class FakeClient:
    """假 Docker 客户端。"""

    def __init__(self, container: FakeContainer) -> None:
        self.containers = FakeContainers(container)


def test_archiver_collects_and_tracks_state(tmp_path) -> None:
    """采集应写入当天文件，首次用 tail 回填、之后按 since 增量。"""
    store = LogArchiveStore(tmp_path)
    container = FakeContainer([f"{_day(0)}T08:00:00.000000000Z line one"])
    archiver = LogArchiver(
        store, ["api"], client_factory=lambda: FakeClient(container)
    )

    archiver.collect_once()

    text = (tmp_path / "api" / f"{_day(0)}.log").read_text(encoding="utf-8")
    assert "line one" in text
    assert container.calls[0].get("tail") == 2000
    state = store.read_state()
    assert isinstance(state.get("api"), (int, float))
    assert "_last_compress" in state

    archiver.collect_once()
    assert container.calls[1].get("since") is not None


def test_archiver_skips_when_docker_unavailable(tmp_path) -> None:
    """Docker 不可用时采集应安静跳过。"""
    store = LogArchiveStore(tmp_path)
    archiver = LogArchiver(store, ["api"], client_factory=lambda: None)

    archiver.collect_once()

    assert store.list_days("api") == []


def test_seconds_until_next_run_counts_to_beijing_2am() -> None:
    """调度按 UTC+8 的凌晨 2 点计算，恰好到点则顺延一整天。"""
    # 2026-11-23 01:00 CST（= 前一日 17:00 UTC）→ 1 小时后
    assert seconds_until_next_run(
        datetime(2026, 11, 22, 17, 0, tzinfo=UTC), 2
    ) == 3600
    # 2026-11-23 03:00 CST → 23 小时后
    assert seconds_until_next_run(
        datetime(2026, 11, 22, 19, 0, tzinfo=UTC), 2
    ) == 23 * 3600
    # 恰好 2026-11-23 02:00 CST → 顺延到次日
    assert seconds_until_next_run(
        datetime(2026, 11, 22, 18, 0, tzinfo=UTC), 2
    ) == 24 * 3600
