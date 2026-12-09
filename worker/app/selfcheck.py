"""周期自检与系统告警写入。

自检清单的展示信息在 `shared/contracts/self_checks.py`；本模块负责执行：
- 每次运行都写入 `self_check_runs`；
- 自检发现异常（alert/error）时创建或更新该自检的活动告警
  （`system_alerts`，同一自检同时最多一条活动告警）；
- 自检恢复正常后自动把活动告警标记为 resolved。

运行在 worker-ingest 进程内（需要 IMAP 凭据与 Redis 游标）。
日志只记录自检 code 与状态，不记录邮箱凭据或邮件内容。
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable, Sequence
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Protocol

from shared.contracts.self_checks import SELF_CHECK_META, SelfCheckMeta
from shared.db.models import SelfCheckRun, SystemAlert
from shared.mail.mailtool import ImapConfig, ImapError, ImapMailFetcher
from sqlalchemy import select
from sqlalchemy.ext.asyncio import AsyncSession, async_sessionmaker

from worker.app.core.config import WorkerSettings
from worker.app.ingest.cursor import RedisCursor

logger = logging.getLogger(__name__)


class MaxUidFetcher(Protocol):
    """自检所需的最小 IMAP 客户端接口。"""

    def __enter__(self) -> MaxUidFetcher: ...

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None: ...

    def max_uid(self) -> int | None: ...

STATUS_OK = "ok"
STATUS_ALERT = "alert"
STATUS_ERROR = "error"
ALERT_ACTIVE = "active"
ALERT_RESOLVED = "resolved"
SUMMARY_MAX = 300
#: 周期下限，避免误配成秒级把邮箱和数据库压垮。
MIN_INTERVAL_SECONDS = 30.0


@dataclass(frozen=True)
class CheckResult:
    """一次自检的结果。

    Attributes:
        status: `ok`（正常）、`alert`（发现异常）或 `error`（自检执行失败）。
        summary: 中文摘要，会写入运行记录与告警详情（不含敏感信息）。
        severity: 覆盖自检默认的告警级别；None 时使用元数据中的级别。
    """

    status: str
    summary: str
    severity: str | None = None


@dataclass(frozen=True)
class SelfCheck:
    """一个可运行的自检机制。"""

    meta: SelfCheckMeta
    run: Callable[[], Awaitable[CheckResult]]


def build_default_checks(
    settings: WorkerSettings,
    cursor: RedisCursor,
) -> list[SelfCheck]:
    """构造当前启用的自检清单。

    Args:
        settings: Worker 配置（IMAP 连接参数与自检周期）。
        cursor: 中心邮箱的 UID 拉取游标。

    Returns:
        自检列表；新增自检时在这里追加。
    """
    return [uid_lag_check(settings, cursor)]


def uid_lag_check(
    settings: WorkerSettings,
    cursor: RedisCursor,
    fetcher_factory: Callable[[ImapConfig], MaxUidFetcher] = ImapMailFetcher,
) -> SelfCheck:
    """构造「邮件拉取 UID 核查」自检。

    对比邮箱当前最大 UID 与本地游标：游标落后说明有新邮件未被拉取。

    Args:
        settings: Worker 配置（IMAP 连接参数）。
        cursor: 中心邮箱的 UID 拉取游标。
        fetcher_factory: IMAP 客户端工厂，测试时可替换。

    Returns:
        可直接交给 SelfCheckRunner 的自检对象。
    """
    meta = SELF_CHECK_META["ingest_uid_lag"]

    async def run() -> CheckResult:
        try:
            max_uid = await asyncio.to_thread(
                _fetch_max_uid, settings, fetcher_factory
            )
        except ImapError:
            return CheckResult(status=STATUS_ERROR, summary="无法连接邮箱完成 UID 核查")
        last_uid = await cursor.get()
        if max_uid is None or max_uid <= last_uid:
            return CheckResult(
                status=STATUS_OK,
                summary=f"游标 {last_uid} 已是最新，无积压邮件",
            )
        lag = max_uid - last_uid
        return CheckResult(
            status=STATUS_ALERT,
            summary=(
                f"有 {lag} 封新邮件尚未拉取"
                f"（游标 {last_uid}，邮箱最大 UID {max_uid}）"
            ),
        )

    return SelfCheck(meta=meta, run=run)


def _fetch_max_uid(
    settings: WorkerSettings,
    fetcher_factory: Callable[[ImapConfig], MaxUidFetcher],
) -> int | None:
    """在独立连接上查询邮箱最大 UID；同步函数，由调用方放入线程执行。"""
    config = ImapConfig(
        host=settings.imap_host,
        port=settings.imap_port,
        username=settings.imap_username,
        password=settings.imap_password.get_secret_value(),
        mailbox=settings.imap_mailbox,
        use_ssl=settings.imap_use_ssl,
    )
    with fetcher_factory(config) as fetcher:
        return fetcher.max_uid()


class SelfCheckRunner:
    """周期执行自检并把结果写入数据库。"""

    def __init__(
        self,
        interval_seconds: float,
        session_factory: async_sessionmaker[AsyncSession],
        checks: Sequence[SelfCheck],
    ) -> None:
        """初始化 runner。

        Args:
            interval_seconds: 运行周期；低于 `MIN_INTERVAL_SECONDS` 时按下限执行。
            session_factory: 数据库会话工厂。
            checks: 自检清单。
        """
        self._interval = max(MIN_INTERVAL_SECONDS, float(interval_seconds))
        self._session_factory = session_factory
        self._checks = list(checks)

    async def run_forever(self) -> None:
        """持续运行自检，直到进程被停止。"""
        logger.info(
            "self_check_runner_started",
            extra={
                "checks": [check.meta.code for check in self._checks],
                "interval_seconds": self._interval,
            },
        )
        while True:
            try:
                await self.run_once()
            except asyncio.CancelledError:
                raise
            except Exception:
                logger.exception("self_check_round_failed")
            await asyncio.sleep(self._interval)

    async def run_once(self) -> None:
        """执行一轮自检并逐条落库。"""
        for check in self._checks:
            result = await self._run_check(check)
            await self._record(check, result)
            logger.info(
                "self_check_completed",
                extra={"check": check.meta.code, "status": result.status},
            )

    async def _run_check(self, check: SelfCheck) -> CheckResult:
        """执行单个自检；自身异常转为 error 结果，不中断整轮。"""
        try:
            return await check.run()
        except asyncio.CancelledError:
            raise
        except Exception:
            logger.exception(
                "self_check_failed", extra={"check": check.meta.code}
            )
            return CheckResult(
                status=STATUS_ERROR, summary="自检执行异常，请查看服务日志"
            )

    async def _record(self, check: SelfCheck, result: CheckResult) -> None:
        """写入运行记录，并创建/更新/关闭该自检的活动告警。"""
        now = datetime.now(UTC)
        severity = result.severity or check.meta.severity
        async with self._session_factory() as session:
            session.add(
                SelfCheckRun(
                    check_code=check.meta.code,
                    status=result.status,
                    summary=result.summary[:SUMMARY_MAX],
                )
            )
            alert = await session.scalar(
                select(SystemAlert).where(
                    SystemAlert.check_code == check.meta.code,
                    SystemAlert.status == ALERT_ACTIVE,
                )
            )
            if result.status == STATUS_OK:
                if alert is not None:
                    alert.status = ALERT_RESOLVED
                    alert.resolved_at = now
            elif alert is None:
                session.add(
                    SystemAlert(
                        check_code=check.meta.code,
                        severity=severity,
                        title=check.meta.name,
                        detail=result.summary[:SUMMARY_MAX],
                        status=ALERT_ACTIVE,
                        first_seen_at=now,
                        last_seen_at=now,
                    )
                )
            else:
                alert.severity = severity
                alert.detail = result.summary[:SUMMARY_MAX]
                alert.last_seen_at = now
            await session.commit()
