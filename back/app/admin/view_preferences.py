"""后台列表视图偏好：字段选择与排序，持久化在长期 Cookie。

管理员在「视图设置」里勾选字段、选择排序后，偏好写入一年有效期的
`cove_admin_view` Cookie；下次打开后台（含重新登录、重启浏览器）仍沿用。
Cookie 只保存字段名与排序键，不含任何业务数据或凭据。
"""

from __future__ import annotations

import json
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from typing import Any

from fastapi import Request
from starlette.responses import Response

COOKIE_NAME = "cove_admin_view"
COOKIE_MAX_AGE = 60 * 60 * 24 * 365
MAX_COOKIE_BYTES = 3800


@dataclass(frozen=True)
class ViewOptions:
    """当前生效的字段与排序。"""

    fields: tuple[str, ...]
    sort: str
    descending: bool

    @property
    def direction(self) -> str:
        """排序方向的查询参数值。"""
        return "desc" if self.descending else "asc"


def load_preferences(request: Request) -> dict[str, dict[str, Any]]:
    """读取全部页面的视图偏好；损坏的 Cookie 按空处理。"""
    raw = request.cookies.get(COOKIE_NAME, "")
    if not raw:
        return {}
    try:
        data = json.loads(raw)
    except (TypeError, ValueError):
        return {}
    if not isinstance(data, dict):
        return {}
    return {
        str(page): value
        for page, value in data.items()
        if isinstance(value, dict)
    }


def _stored_page(request: Request, page: str) -> dict[str, Any]:
    """读取单个页面的偏好。"""
    return load_preferences(request).get(page, {})


def _valid_fields(
    values: object,
    allowed: Mapping[str, str],
) -> list[str]:
    """把任意值过滤成合法字段列表（去重、保持顺序）。"""
    if not isinstance(values, list):
        return []
    return [
        field
        for field in dict.fromkeys(values)
        if isinstance(field, str) and field in allowed
    ]


def resolve_view_options(
    request: Request,
    page: str,
    *,
    fields: Sequence[str],
    sort: str,
    direction: str,
    save: bool,
    allowed_fields: Mapping[str, str],
    default_fields: Sequence[str],
    allowed_sorts: Mapping[str, str],
    default_sort: str,
    default_descending: bool,
) -> tuple[ViewOptions, dict[str, Any] | None]:
    """计算当前页面应使用的字段与排序。

    Args:
        request: 当前请求（读取 Cookie 偏好）。
        page: 页面键，例如 `analyses`、`users`、`database:users`。
        fields: 本次查询参数中的字段（勾选框可重复）。
        sort: 本次查询参数中的排序键。
        direction: 本次查询参数中的方向（asc/desc）。
        save: 是否来自「视图设置」表单提交；为 True 时基于本次参数并返回待保存偏好。
        allowed_fields: 允许显示的字段映射（键 → 展示名）。
        default_fields: 默认显示的字段。
        allowed_sorts: 允许的排序键映射（键 → 展示名）。
        default_sort: 默认排序键。
        default_descending: 默认是否降序。

    Returns:
        `(当前生效的视图选项, 需要写入 Cookie 的偏好或 None)`。
    """
    if save:
        chosen = _valid_fields(list(fields), allowed_fields) or list(
            default_fields
        )
        sort_key = sort if sort in allowed_sorts else default_sort
        if direction in {"asc", "desc"}:
            descending = direction == "desc"
        else:
            descending = default_descending
        preference = {
            "fields": chosen,
            "sort": sort_key,
            "dir": "desc" if descending else "asc",
        }
        return ViewOptions(tuple(chosen), sort_key, descending), preference

    stored = _stored_page(request, page)
    chosen = _valid_fields(stored.get("fields"), allowed_fields)
    if not chosen:
        chosen = list(default_fields)
    stored_sort = stored.get("sort")
    sort_key = (
        stored_sort
        if isinstance(stored_sort, str) and stored_sort in allowed_sorts
        else default_sort
    )
    stored_dir = stored.get("dir")
    if stored_dir in {"asc", "desc"}:
        descending = stored_dir == "desc"
    else:
        descending = default_descending
    return ViewOptions(tuple(chosen), sort_key, descending), None


def _write_cookie(
    response: Response,
    request: Request,
    store: dict[str, dict[str, Any]],
    keep_page: str,
) -> None:
    """把偏好字典写入 Cookie；超长时只保留当前页面。"""
    payload = json.dumps(store, ensure_ascii=False, separators=(",", ":"))
    if len(payload.encode("utf-8")) > MAX_COOKIE_BYTES:
        payload = json.dumps(
            {keep_page: store[keep_page]} if keep_page in store else {},
            ensure_ascii=False,
            separators=(",", ":"),
        )
    response.set_cookie(
        COOKIE_NAME,
        payload,
        max_age=COOKIE_MAX_AGE,
        path="/admin",
        httponly=True,
        samesite="lax",
        secure=request.url.scheme == "https",
    )


def save_view_preference(
    response: Response,
    request: Request,
    page: str,
    preference: dict[str, Any],
) -> None:
    """保存单个页面的视图偏好。"""
    store = load_preferences(request)
    store[page] = preference
    _write_cookie(response, request, store, keep_page=page)


def clear_view_preference(
    response: Response,
    request: Request,
    page: str,
) -> None:
    """清除单个页面的视图偏好（恢复默认）。"""
    store = load_preferences(request)
    store.pop(page, None)
    _write_cookie(response, request, store, keep_page=page)
