"""MailKit API 应用入口。"""

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.api.routers.auth import router as auth_router
from app.api.routers.auto_forward import router as auto_forward_router
from app.api.routers.calendar import router as calendar_router
from app.api.routers.chat import router as chat_router
from app.api.routers.client_alerts import router as client_alert_router
from app.api.routers.emails import router as email_router
from app.api.routers.health import router as health_router
from app.api.routers.internal import router as internal_router
from app.api.routers.mailboxes import router as mailbox_router
from app.api.routers.profile import router as profile_router
from app.api.routers.reminders import router as reminder_router
from app.api.routers.schedules import router as schedule_router
from app.api.routers.subscriptions import router as subscription_router
from app.api.routers.tools import router as tools_router
from app.api.routers.users import router as user_router
from app.api.routers.voice import router as voice_router
from app.api.routers.wechat_bind import router as wechat_bind_router
from app.core.config import settings
from app.core.errors import DomainError


def create_app() -> FastAPI:
    """创建并配置 FastAPI 应用。

    Returns:
        已注册路由与异常处理的 FastAPI 实例。
    """
    application = FastAPI(title=settings.app_name)
    application.include_router(health_router)
    application.include_router(auth_router)
    application.include_router(mailbox_router)
    application.include_router(auto_forward_router)
    application.include_router(calendar_router)
    application.include_router(chat_router)
    application.include_router(internal_router)
    application.include_router(client_alert_router)
    application.include_router(email_router)
    application.include_router(schedule_router)
    application.include_router(subscription_router)
    application.include_router(profile_router)
    application.include_router(reminder_router)
    application.include_router(tools_router)
    application.include_router(user_router)
    application.include_router(voice_router)
    application.include_router(wechat_bind_router)

    @application.exception_handler(DomainError)
    async def handle_domain_error(
        request: Request,
        exc: DomainError,
    ) -> JSONResponse:
        """把业务异常映射为统一 JSON 错误。"""
        return JSONResponse(
            status_code=exc.status_code,
            content={"detail": exc.message},
        )

    return application


app = create_app()
