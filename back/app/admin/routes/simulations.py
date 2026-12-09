"""管理后台：模拟测试邮件发送与处理追踪。"""

from __future__ import annotations

import json
import urllib.error
import urllib.parse
import urllib.request

from fastapi import APIRouter, Depends, Form, Query, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from shared.contracts.simulation import DEFAULT_SIMULATION_KIND, SIMULATION_KINDS
from sqlalchemy.ext.asyncio import AsyncSession

from back.app.admin.auth import require_admin
from back.app.admin.repositories.simulation_repository import (
    SimulationAdminRepository,
)
from back.app.admin.templates import templates
from back.app.core.config import settings
from back.app.core.db import get_session

router = APIRouter()
repository = SimulationAdminRepository()


def _send_simulation(payload: dict[str, object]) -> dict[str, object]:
    if not settings.internal_api_token:
        raise RuntimeError("INTERNAL_API_TOKEN 未配置")
    url = (
        f"{settings.api_internal_url.rstrip('/')}/internal/simulation/send"
    )
    request = urllib.request.Request(
        url,
        data=json.dumps(payload, ensure_ascii=False).encode("utf-8"),
        headers={
            "Content-Type": "application/json",
            "X-Internal-Token": settings.internal_api_token,
        },
        method="POST",
    )
    try:
        with urllib.request.urlopen(request, timeout=25) as response:
            data = json.loads(response.read().decode("utf-8"))
    except urllib.error.HTTPError as exc:
        try:
            detail = json.loads(exc.read().decode("utf-8")).get("detail")
        except Exception:  # noqa: BLE001
            detail = None
        raise RuntimeError(str(detail or f"接口返回 {exc.code}")) from exc
    except Exception as exc:  # noqa: BLE001
        raise RuntimeError("主项目接口不可用") from exc
    if not isinstance(data, dict):
        raise RuntimeError("主项目返回格式异常")
    return data


@router.get("/simulations", response_class=HTMLResponse)
async def simulations(
    request: Request,
    highlight: str = Query(default=""),
    error: str = Query(default=""),
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """渲染模拟测试页。"""
    rows = await repository.list_runs(session)
    options = await repository.target_options(session)
    kinds = [
        {"code": code, **definition}
        for code, definition in SIMULATION_KINDS.items()
    ]
    waiting = any(
        row.stage in {"发送中", "等待到达", "已到达待研判"} for row in rows
    )
    return templates.TemplateResponse(
        request,
        "simulations.html",
        {
            "admin_email": admin_email,
            "active": "simulations",
            "rows": rows,
            "targets": options,
            "kinds": kinds,
            "default_kind": DEFAULT_SIMULATION_KIND,
            "highlight": highlight,
            "error": error,
            "waiting": waiting,
        },
    )


@router.post("/simulations")
async def create_simulation(
    target_email: str = Form(...),
    kind: str = Form(default=DEFAULT_SIMULATION_KIND),
    subject: str = Form(default=""),
    body: str = Form(default=""),
    admin_email: str = Depends(require_admin),
) -> RedirectResponse:
    """发送一封模拟测试邮件，并跳回追踪页。"""
    try:
        run = _send_simulation(
            {
                "target_email": target_email.strip(),
                "kind": kind,
                "subject": subject.strip(),
                "body": body.strip(),
                "created_by": admin_email,
            }
        )
    except RuntimeError as exc:
        return RedirectResponse(
            "/admin/simulations?error="
            + urllib.parse.quote(str(exc)[:300]),
            status_code=303,
        )
    run_id = str(run.get("id") or "")
    return RedirectResponse(
        f"/admin/simulations?highlight={urllib.parse.quote(run_id)}",
        status_code=303,
    )
