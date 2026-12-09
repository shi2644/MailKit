"""管理后台路由集合。"""

from fastapi import APIRouter

from back.app.admin.routes import (
    alerts,
    analyses,
    attachments,
    auth,
    chat,
    dashboard,
    database,
    failures,
    issues,
    learning,
    logs,
    simulations,
    users,
)

router = APIRouter(prefix="/admin")
router.include_router(auth.router)
router.include_router(dashboard.router)
router.include_router(users.router)
router.include_router(chat.router)
router.include_router(issues.router)
router.include_router(failures.router)
router.include_router(analyses.router)
router.include_router(attachments.router)
router.include_router(database.router)
router.include_router(logs.router)
router.include_router(alerts.router)
router.include_router(learning.router)
router.include_router(simulations.router)
