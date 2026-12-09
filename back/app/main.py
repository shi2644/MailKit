"""MailKit 管理后台应用入口。"""

from __future__ import annotations

import asyncio
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager, suppress
from pathlib import Path

from fastapi import FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from back.app.admin.auth import AdminAuthRequired, admin_auth_redirect
from back.app.admin.learning_sync import LearningSyncTask
from back.app.admin.log_archive import LogArchiver, LogArchiveStore
from back.app.admin.logs import LOG_COMPONENTS
from back.app.admin.routes import router as admin_router
from back.app.core.config import settings
from back.app.core.db import engine


@asynccontextmanager
async def lifespan(application: FastAPI) -> AsyncIterator[None]:
    """应用生命周期：启动日志归档任务，关闭时释放资源。"""
    del application
    archiver = LogArchiver(
        LogArchiveStore(Path(settings.log_archive_dir)),
        [component.service for component in LOG_COMPONENTS],
        run_hour=settings.log_archive_run_hour,
        compress_after_days=settings.log_compress_after_days,
    )
    archive_task = asyncio.create_task(archiver.run_forever())
    learning_task = asyncio.create_task(LearningSyncTask().run_forever())
    try:
        yield
    finally:
        archive_task.cancel()
        learning_task.cancel()
        with suppress(asyncio.CancelledError):
            await archive_task
        with suppress(asyncio.CancelledError):
            await learning_task
        await engine.dispose()


def create_app() -> FastAPI:
    """创建管理后台应用。

    Returns:
        已注册路由、模板、静态资源和会话中间件的 FastAPI 实例。
    """
    application = FastAPI(title=settings.app_name, lifespan=lifespan)
    application.add_middleware(
        SessionMiddleware,
        secret_key=settings.session_secret,
        session_cookie="cove_admin_session",
        max_age=8 * 60 * 60,
        same_site="lax",
        https_only=settings.session_https_only,
    )
    application.add_exception_handler(AdminAuthRequired, admin_auth_redirect)
    application.mount(
        "/admin/static",
        StaticFiles(directory=str(Path(__file__).resolve().parent / "admin" / "static")),
        name="admin-static",
    )
    application.include_router(admin_router)

    @application.get("/health")
    async def health() -> dict[str, str]:
        """后台健康检查。"""
        return {"status": "ok"}

    return application


app = create_app()
