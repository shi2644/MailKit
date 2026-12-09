"""自检执行与告警写入测试；使用内存 SQLite 与假邮箱客户端。"""

from __future__ import annotations

import asyncio

from shared.contracts.self_checks import SELF_CHECK_META
from shared.db.models import Base, SelfCheckRun, SystemAlert
from shared.mail.mailtool import ImapError
from sqlalchemy import func, select
from sqlalchemy.ext.asyncio import async_sessionmaker, create_async_engine
from worker.app.core.config import WorkerSettings
from worker.app.selfcheck import (
    CheckResult,
    SelfCheck,
    SelfCheckRunner,
    build_default_checks,
    uid_lag_check,
)


class FakeCursor:
    """内存版 UID 游标。"""

    def __init__(self, uid: int) -> None:
        self._uid = uid

    async def get(self) -> int:
        return self._uid


class FakeFetcher:
    """假 IMAP 客户端：只返回固定最大 UID。"""

    def __init__(self, max_uid: int | None) -> None:
        self._max_uid = max_uid

    def __enter__(self) -> FakeFetcher:
        return self

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        return None

    def max_uid(self) -> int | None:
        return self._max_uid


class BrokenFetcher:
    """连接即失败的假 IMAP 客户端。"""

    def __enter__(self) -> BrokenFetcher:
        raise ImapError("connect failed")

    def __exit__(self, exc_type: object, exc: object, tb: object) -> None:
        return None

    def max_uid(self) -> int | None:
        return None


def _factory_for(max_uid: int | None):
    """构造返回固定结果的 fetcher_factory。"""
    return lambda config: FakeFetcher(max_uid)


def test_uid_check_alerts_when_cursor_behind() -> None:
    """游标落后于邮箱最大 UID 时应产生 alert 结果。"""

    async def run() -> None:
        check = uid_lag_check(
            WorkerSettings(), FakeCursor(900), _factory_for(910)
        )
        result = await check.run()

        assert result.status == "alert"
        assert "10 封" in result.summary

    asyncio.run(run())


def test_uid_check_ok_when_cursor_current() -> None:
    """游标追上邮箱最大 UID 时为正常。"""

    async def run() -> None:
        check = uid_lag_check(
            WorkerSettings(), FakeCursor(910), _factory_for(910)
        )
        result = await check.run()

        assert result.status == "ok"

    asyncio.run(run())


def test_uid_check_ok_when_mailbox_empty() -> None:
    """邮箱为空时不告警。"""

    async def run() -> None:
        check = uid_lag_check(
            WorkerSettings(), FakeCursor(0), _factory_for(None)
        )
        result = await check.run()

        assert result.status == "ok"

    asyncio.run(run())


def test_uid_check_reports_error_when_imap_unavailable() -> None:
    """IMAP 连不上时返回 error，供 runner 升级为告警。"""

    async def run() -> None:
        check = uid_lag_check(
            WorkerSettings(), FakeCursor(900), lambda config: BrokenFetcher()
        )
        result = await check.run()

        assert result.status == "error"
        assert "无法连接邮箱" in result.summary

    asyncio.run(run())


def test_build_default_checks_registers_uid_check() -> None:
    """默认清单包含 UID 核查，且与共享说明一致。"""
    checks = build_default_checks(WorkerSettings(), FakeCursor(0))

    assert [check.meta.code for check in checks] == ["ingest_uid_lag"]
    assert checks[0].meta is SELF_CHECK_META["ingest_uid_lag"]


async def _prepare():
    """创建只含自检相关表的内存数据库。"""
    engine = create_async_engine("sqlite+aiosqlite:///:memory:")
    async with engine.begin() as connection:
        await connection.run_sync(
            Base.metadata.create_all,
            tables=[SelfCheckRun.__table__, SystemAlert.__table__],
        )
    return engine, async_sessionmaker(engine, expire_on_commit=False)


def test_runner_creates_updates_and_resolves_alert() -> None:
    """告警应随自检异常创建、持续更新，恢复后自动关闭。"""

    async def run() -> None:
        engine, factory = await _prepare()
        results = [
            CheckResult(status="alert", summary="有 2 封新邮件尚未拉取"),
            CheckResult(status="alert", summary="有 3 封新邮件尚未拉取"),
            CheckResult(status="ok", summary="游标已是最新"),
        ]

        async def fake_run() -> CheckResult:
            return results.pop(0)

        check = SelfCheck(meta=SELF_CHECK_META["ingest_uid_lag"], run=fake_run)
        runner = SelfCheckRunner(180, factory, [check])

        await runner.run_once()
        async with factory() as session:
            alert = await session.scalar(select(SystemAlert))
            assert alert is not None
            assert alert.status == "active"
            assert alert.severity == "critical"
            assert alert.detail == "有 2 封新邮件尚未拉取"

        await runner.run_once()
        async with factory() as session:
            alerts = (await session.scalars(select(SystemAlert))).all()
            assert len(alerts) == 1
            assert alerts[0].detail == "有 3 封新邮件尚未拉取"

        await runner.run_once()
        async with factory() as session:
            alert = await session.scalar(select(SystemAlert))
            assert alert is not None
            assert alert.status == "resolved"
            assert alert.resolved_at is not None
            run_count = await session.scalar(
                select(func.count()).select_from(SelfCheckRun)
            )
            assert run_count == 3
        await engine.dispose()

    asyncio.run(run())


def test_runner_turns_exception_into_error_alert() -> None:
    """自检自身抛异常时写入 error 记录并产生告警。"""

    async def run() -> None:
        engine, factory = await _prepare()

        async def broken_run() -> CheckResult:
            raise RuntimeError("boom")

        check = SelfCheck(
            meta=SELF_CHECK_META["ingest_uid_lag"], run=broken_run
        )
        runner = SelfCheckRunner(180, factory, [check])

        await runner.run_once()
        async with factory() as session:
            alert = await session.scalar(select(SystemAlert))
            run_row = await session.scalar(select(SelfCheckRun))

            assert alert is not None
            assert alert.status == "active"
            assert "自检执行异常" in alert.detail
            assert run_row is not None
            assert run_row.status == "error"
        await engine.dispose()

    asyncio.run(run())
