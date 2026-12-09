"""容器日志归档：每日凌晨落盘、按天分文件、超过保留期自动 gzip。

后台容器每天凌晨（默认 02:00，UTC+8）通过 Docker API 抓取各服务新增日志，
按日志行自带的 UTC 日期追加到 `<LOG_ARCHIVE_DIR>/<service>/<YYYY-MM-DD>.log`；
超过 `log_compress_after_days`（默认 30 天）的文件压缩为 `.log.gz`，
后台查看归档时现场解压（慢一点可以接受）。归档属于维护任务，放在凌晨执行，
避免占用白天业务资源。

各服务的采集进度（上次采集到的 Unix 时间）保存在
`<LOG_ARCHIVE_DIR>/state.json`；后台重启后从断点继续，不重复不丢失整段。

Docker 自身的 json-file 日志另由 compose 的轮转限制大小；
本模块保证历史日志不会因轮转被清掉。每日一次采集要求单服务日日志量
小于轮转总量（默认 3 × 20MB），本项目服务远低于该水位。
"""

from __future__ import annotations

import asyncio
import gzip
import json
import logging
import re
import shutil
import time
from collections.abc import Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, date, datetime, timedelta, timezone
from pathlib import Path
from typing import Any

from back.app.core.config import settings

logger = logging.getLogger(__name__)

STATE_FILE = "state.json"
LAST_COMPRESS_KEY = "_last_compress"
#: 首次采集时回填的最近行数。
BOOTSTRAP_TAIL_LINES = 2000
#: 查看归档时最多展示的行数。
MAX_ARCHIVE_LINES = 5000
#: 归档调度的时区：凌晨 2 点按北京时间。
BEIJING = timezone(timedelta(hours=8))
_LINE_DAY = re.compile(r"^(\d{4}-\d{2}-\d{2})T")


@dataclass(frozen=True)
class ArchiveDay:
    """一个已归档的日期文件。"""

    date: str
    size_bytes: int
    compressed: bool


class LogArchiveStore:
    """日志归档的磁盘读写。"""

    def __init__(self, root: Path) -> None:
        """初始化。

        Args:
            root: 归档根目录，例如 `/srv/logs`。
        """
        self._root = root

    def read_state(self) -> dict[str, Any]:
        """读取采集进度；文件缺失或损坏时返回空表。"""
        try:
            with open(self._root / STATE_FILE, encoding="utf-8") as handle:
                data = json.load(handle)
        except (OSError, ValueError):
            return {}
        return data if isinstance(data, dict) else {}

    def write_state(self, state: dict[str, Any]) -> None:
        """保存采集进度。"""
        self._root.mkdir(parents=True, exist_ok=True)
        with open(self._root / STATE_FILE, "w", encoding="utf-8") as handle:
            json.dump(state, handle, ensure_ascii=False)

    def append_lines(self, service: str, lines: Sequence[str]) -> None:
        """按行内时间戳把日志分组追加到对应日期的文件。

        没有时间戳的行归到当天。

        Args:
            service: 服务名。
            lines: 带 Docker 时间戳前缀的日志行。
        """
        if not lines:
            return
        today = datetime.now(UTC).date().isoformat()
        grouped: dict[str, list[str]] = {}
        for line in lines:
            match = _LINE_DAY.match(line)
            day = match.group(1) if match else today
            grouped.setdefault(day, []).append(line)

        directory = self._root / service
        directory.mkdir(parents=True, exist_ok=True)
        for day, day_lines in grouped.items():
            with open(directory / f"{day}.log", "a", encoding="utf-8") as handle:
                handle.write("\n".join(day_lines) + "\n")

    def list_days(self, service: str) -> list[ArchiveDay]:
        """列出某个服务的归档日期，最新的在前。"""
        directory = self._root / service
        if not directory.is_dir():
            return []

        days: dict[str, ArchiveDay] = {}
        for path in directory.iterdir():
            if path.name.endswith(".log.gz"):
                day, compressed = path.name[:-7], True
            elif path.name.endswith(".log"):
                day, compressed = path.name[:-4], False
            else:
                continue
            try:
                date.fromisoformat(day)
            except ValueError:
                continue
            existing = days.get(day)
            if existing is not None and not existing.compressed:
                continue
            days[day] = ArchiveDay(
                date=day, size_bytes=path.stat().st_size, compressed=compressed
            )
        return sorted(days.values(), key=lambda item: item.date, reverse=True)

    def read_day(
        self, service: str, day: str, max_lines: int = MAX_ARCHIVE_LINES
    ) -> tuple[str | None, bool]:
        """读取一天的归档，返回 `(最后若干行文本, 是否压缩文件)`。

        Args:
            service: 服务名。
            day: `YYYY-MM-DD`。
            max_lines: 最多返回的行数。

        Returns:
            文本与是否压缩；该日期没有归档时返回 `(None, False)`。
        """
        directory = self._root / service
        plain = directory / f"{day}.log"
        compressed = directory / f"{day}.log.gz"
        if plain.is_file():
            opener = open(plain, encoding="utf-8", errors="replace")
            is_compressed = False
        elif compressed.is_file():
            opener = gzip.open(
                compressed, mode="rt", encoding="utf-8", errors="replace"
            )
            is_compressed = True
        else:
            return None, False

        with opener as handle:
            lines = handle.readlines()
        text = "".join(lines[-max_lines:]).rstrip("\n")
        return text, is_compressed

    def compress_older_than(self, days: int) -> int:
        """把早于 `days` 天的未压缩归档改为 gzip。

        Args:
            days: 保留未压缩的天数。

        Returns:
            本次压缩的文件数量。
        """
        threshold = datetime.now(UTC).date() - timedelta(days=days)
        compressed_count = 0
        for path in self._root.glob("*/*.log"):
            try:
                file_day = date.fromisoformat(path.stem)
            except ValueError:
                continue
            if file_day >= threshold:
                continue
            gz_path = path.with_name(path.name + ".gz")
            with open(path, "rb") as source, gzip.open(
                gz_path, "wb", compresslevel=6
            ) as target:
                shutil.copyfileobj(source, target)
            path.unlink()
            compressed_count += 1
        return compressed_count


def _docker_client() -> Any | None:
    """创建 Docker 客户端；不可用时返回 None。"""
    try:
        import docker
    except ImportError:
        return None
    try:
        return docker.from_env()
    except docker.errors.DockerException:
        return None


def seconds_until_next_run(now_utc: datetime, run_hour: int) -> float:
    """距离下一个 `run_hour`（UTC+8 整点）的秒数。

    恰好等于目标时刻时返回一整天的秒数，避免同一分钟内重复触发。

    Args:
        now_utc: 当前时间（UTC，带时区）。
        run_hour: 目标整点（0-23，按 UTC+8）。

    Returns:
        距下一次执行的秒数（0 到 86400）。
    """
    local = now_utc.astimezone(BEIJING)
    target = local.replace(hour=run_hour, minute=0, second=0, microsecond=0)
    if target <= local:
        target += timedelta(days=1)
    return (target - local).total_seconds()


class LogArchiver:
    """每日凌晨抓取容器日志写入归档。"""

    def __init__(
        self,
        store: LogArchiveStore,
        services: Sequence[str],
        *,
        run_hour: int = 2,
        compress_after_days: int = 30,
        client_factory: Callable[[], Any | None] = _docker_client,
    ) -> None:
        """初始化。

        Args:
            store: 归档存储。
            services: 需要归档的 compose 服务名。
            run_hour: 每天执行的整点（UTC+8），默认凌晨 2 点。
            compress_after_days: 多少天前的归档开始压缩。
            client_factory: Docker 客户端工厂，测试时可替换。
        """
        self._store = store
        self._services = list(services)
        self._run_hour = min(23, max(0, int(run_hour)))
        self._compress_after_days = max(1, int(compress_after_days))
        self._client_factory = client_factory

    async def run_forever(self) -> None:
        """每天在 `run_hour`（UTC+8）执行一次归档，其余时间休眠。"""
        logger.info(
            "log_archiver_started",
            extra={"services": self._services, "run_hour": self._run_hour},
        )
        while True:
            delay = seconds_until_next_run(datetime.now(UTC), self._run_hour)
            await asyncio.sleep(delay)
            try:
                await asyncio.to_thread(self.collect_once)
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("log_archive_round_failed")

    def collect_once(self) -> None:
        """抓取一次各服务新增日志并落盘；顺手处理过期压缩。"""
        client = self._client_factory()
        if client is None:
            logger.warning("log_archive_docker_unavailable")
            return

        state = self._store.read_state()
        for service in self._services:
            try:
                lines = self._fetch_new_lines(client, service, state.get(service))
            except Exception:
                logger.warning(
                    "log_archive_fetch_failed", extra={"service": service}
                )
                continue
            if lines:
                self._store.append_lines(service, lines)
            state[service] = time.time()

        today = datetime.now(UTC).date().isoformat()
        if state.get(LAST_COMPRESS_KEY) != today:
            compressed = self._store.compress_older_than(
                self._compress_after_days
            )
            state[LAST_COMPRESS_KEY] = today
            if compressed:
                logger.info(
                    "log_archive_compressed", extra={"count": compressed}
                )

        self._store.write_state(state)

    def _fetch_new_lines(
        self, client: Any, service: str, since: Any
    ) -> list[str]:
        """读取一个服务自上次采集以来的日志行。"""
        containers = client.containers.list(
            all=True,
            filters={"label": f"com.docker.compose.service={service}"},
        )
        if not containers:
            return []

        kwargs: dict[str, Any] = {"timestamps": True}
        if isinstance(since, (int, float)):
            kwargs["since"] = int(since)
        else:
            kwargs["tail"] = BOOTSTRAP_TAIL_LINES
        raw = containers[0].logs(**kwargs)
        text = raw.decode("utf-8", errors="replace")
        return [line for line in text.splitlines() if line.strip()]


def get_archive_store() -> LogArchiveStore:
    """FastAPI 依赖：按配置返回归档存储；测试时可覆盖。"""
    return LogArchiveStore(Path(settings.log_archive_dir))
