"""数据学习后台：开关、金标准、复核队列与回归评测。"""

from __future__ import annotations

import json
from typing import Any

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from sqlalchemy.ext.asyncio import AsyncSession

from back.app.admin.auth import require_admin
from back.app.admin.learning_validator import validate_label_json
from back.app.admin.repositories.learning_repository import (
    GOLD_STATUSES,
    LearningRepository,
)
from back.app.admin.templates import templates
from back.app.core.db import get_session

router = APIRouter()
repository = LearningRepository()


def _pretty(value: dict[str, object] | None) -> str:
    """把 JSON 格式化为 textarea 预填文本。"""
    if not value:
        return ""
    return json.dumps(value, ensure_ascii=False, indent=2, sort_keys=True)


async def _page_context(
    session: AsyncSession,
    admin_email: str,
    *,
    email_id: str = "",
    message: str = "",
    error: str = "",
) -> dict[str, Any]:
    """加载数据学习页所需的全部数据。"""
    setting = await repository.get_setting(session)
    prefill = None
    if email_id:
        prefill = await repository.get_prefill(session, email_id)
        if prefill is None:
            error = error or "not_found"
    return {
        "admin_email": admin_email,
        "active": "learning",
        "learning": setting,
        "stats": await repository.stats(session),
        "reviews": await repository.list_reviews(session, status="pending", limit=20),
        "gold_examples": await repository.list_gold(session, limit=100),
        "runs": await repository.list_runs(session, limit=10),
        "prefill": prefill,
        "gold_form": {
            "email_id": prefill.email_id if prefill else "",
            "subject": prefill.subject if prefill else "",
            "category": "",
            "keywords": "",
            "label_json": _pretty(prefill.current_json if prefill else None),
            "status": "draft",
            "is_few_shot": False,
        },
        "message": message,
        "error": error,
    }


@router.get("/learning", response_class=HTMLResponse)
async def learning_page(
    request: Request,
    email_id: str = "",
    message: str = "",
    error: str = "",
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """渲染数据学习总览。"""
    context = await _page_context(
        session,
        admin_email,
        email_id=email_id,
        message=message,
        error=error,
    )
    return templates.TemplateResponse(request, "learning.html", context)


@router.post("/learning/toggle", response_class=RedirectResponse, status_code=303)
async def toggle_learning(
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    """开启/关闭数据学习服务；开启时立即同步一次复核队列。"""
    setting = await repository.get_setting(session)
    enabled = not setting.enabled
    await repository.set_enabled(session, enabled, admin_email)
    if enabled:
        added = await repository.sync_review_queue(session)
        return RedirectResponse(
            url=f"/admin/learning?message=enabled&added={added}",
            status_code=303,
        )
    return RedirectResponse(url="/admin/learning?message=disabled", status_code=303)


@router.post("/learning/sync", response_class=RedirectResponse, status_code=303)
async def sync_reviews(
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    """手动同步复核队列。"""
    setting = await repository.get_setting(session)
    if not setting.enabled:
        return RedirectResponse(
            url="/admin/learning?error=disabled", status_code=303
        )
    added = await repository.sync_review_queue(session)
    return RedirectResponse(
        url=f"/admin/learning?message=synced&added={added}",
        status_code=303,
    )


@router.post("/learning/gold", response_class=RedirectResponse, status_code=303)
async def save_gold(
    email_id: str = Form(...),
    category: str = Form(""),
    keywords: str = Form(""),
    label_json: str = Form(...),
    status: str = Form("draft"),
    is_few_shot: str | None = Form(default=None),
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    """新增/更新一条金标准。"""
    setting = await repository.get_setting(session)
    if not setting.enabled:
        return RedirectResponse(
            url="/admin/learning?error=disabled", status_code=303
        )
    data, error = validate_label_json(label_json)
    if error is not None or data is None:
        return RedirectResponse(
            url=f"/admin/learning?email_id={email_id}&error=label_invalid",
            status_code=303,
        )
    if status not in GOLD_STATUSES:
        status = "draft"
    saved = await repository.save_gold(
        session,
        email_id=email_id,
        label_json=data,
        category=category,
        keywords=keywords,
        status=status,
        is_few_shot=(is_few_shot or "").lower() in {"1", "on", "true"},
        admin_email=admin_email,
    )
    if saved is None:
        return RedirectResponse(
            url="/admin/learning?error=not_found", status_code=303
        )
    return RedirectResponse(
        url="/admin/learning?message=gold_saved", status_code=303
    )


@router.post(
    "/learning/reviews/{review_id}/confirm",
    response_class=RedirectResponse,
    status_code=303,
)
async def confirm_review(
    review_id: str,
    label_json: str = Form(...),
    category: str = Form(""),
    keywords: str = Form(""),
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    """确认复核并写入金标准。"""
    setting = await repository.get_setting(session)
    if not setting.enabled:
        return RedirectResponse(
            url="/admin/learning?error=disabled", status_code=303
        )
    data, error = validate_label_json(label_json)
    if error is not None or data is None:
        return RedirectResponse(
            url="/admin/learning?error=label_invalid", status_code=303
        )
    email_id = await repository.confirm_review(
        session,
        review_id=review_id,
        label_json=data,
        category=category,
        keywords=keywords,
        admin_email=admin_email,
    )
    if email_id is None:
        return RedirectResponse(
            url="/admin/learning?error=not_found", status_code=303
        )
    return RedirectResponse(
        url="/admin/learning?message=review_confirmed", status_code=303
    )


@router.post(
    "/learning/reviews/{review_id}/reject",
    response_class=RedirectResponse,
    status_code=303,
)
async def reject_review(
    review_id: str,
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    """驳回一条复核。"""
    setting = await repository.get_setting(session)
    if not setting.enabled:
        return RedirectResponse(
            url="/admin/learning?error=disabled", status_code=303
        )
    email_id = await repository.reject_review(
        session, review_id=review_id, admin_email=admin_email
    )
    if email_id is None:
        return RedirectResponse(
            url="/admin/learning?error=not_found", status_code=303
        )
    return RedirectResponse(
        url="/admin/learning?message=review_rejected", status_code=303
    )


@router.post(
    "/learning/evaluations",
    response_class=RedirectResponse,
    status_code=303,
)
async def create_evaluation(
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> RedirectResponse:
    """创建一次回归评测，由 worker-ai 后台执行。"""
    setting = await repository.get_setting(session)
    if not setting.enabled:
        return RedirectResponse(
            url="/admin/learning?error=disabled", status_code=303
        )
    run = await repository.create_evaluation_run(session, admin_email)
    if run is None:
        return RedirectResponse(
            url="/admin/learning?error=no_gold", status_code=303
        )
    return RedirectResponse(
        url="/admin/learning?message=evaluation_queued", status_code=303
    )


@router.get("/learning/evaluations/{run_id}", response_class=HTMLResponse)
async def evaluation_detail(
    request: Request,
    run_id: str,
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """渲染一次回归评测的逐封结果。"""
    detail = await repository.get_run_detail(session, run_id)
    if detail is None:
        raise HTTPException(status_code=404, detail="评测不存在")
    return templates.TemplateResponse(
        request,
        "learning_evaluation.html",
        {
            "admin_email": admin_email,
            "active": "learning",
            "detail": detail,
        },
    )
