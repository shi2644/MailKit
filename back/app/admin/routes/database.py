"""管理后台数据库看板：全部数据表的只读浏览。"""

from __future__ import annotations

import json
import math
from datetime import datetime
from typing import Any
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse, Response
from sqlalchemy.ext.asyncio import AsyncSession

from back.app.admin.auth import require_admin
from back.app.admin.repositories.database_repository import (
    PAGE_SIZE,
    DatabaseRepository,
)
from back.app.admin.templates import datetime_fmt, filesize, templates
from back.app.admin.view_preferences import (
    ViewOptions,
    clear_view_preference,
    resolve_view_options,
    save_view_preference,
)
from back.app.core.db import get_session

router = APIRouter()
repository = DatabaseRepository()

_CELL_PREVIEW_LIMIT = 200


def _full_text(value: Any) -> str:
    """把单元格值转成完整文本（详情页使用）。"""
    if value is None:
        return "—"
    if isinstance(value, datetime):
        return datetime_fmt(value)
    if isinstance(value, (dict, list)):
        return json.dumps(value, ensure_ascii=False, indent=2)
    return str(value)


def _build_cells(
    table: Any,
    row: dict[str, Any],
    binary_columns: set[str],
    preview: bool,
) -> list[dict[str, Any]]:
    """把一行数据转成模板可渲染的单元格列表。

    Args:
        table: SQLAlchemy 表对象。
        row: 查询结果行。
        binary_columns: 二进制列名集合（值此时是字节长度）。
        preview: True 时截断长文本，False 时返回完整内容。
    """
    cells: list[dict[str, Any]] = []
    for column in table.columns:
        value = row.get(column.key)
        if column.key in binary_columns:
            size = int(value) if value is not None else None
            cells.append(
                {
                    "column": column.key,
                    "binary": True,
                    "size": size,
                    "text": f"二进制 · {filesize(size)}" if size is not None else "—",
                    "truncated": False,
                }
            )
            continue

        text = _full_text(value)
        truncated = preview and len(text) > _CELL_PREVIEW_LIMIT
        if truncated:
            text = f"{text[:_CELL_PREVIEW_LIMIT]}…"
        cells.append(
            {
                "column": column.key,
                "binary": False,
                "size": None,
                "text": text,
                "truncated": truncated,
            }
        )
    return cells


@router.get("/database", response_class=HTMLResponse)
async def database_overview(
    request: Request,
    q: str = "",
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """渲染数据库看板：全部表与行数，并支持直接跨表搜索字段内容。"""
    summaries = await repository.list_tables(session)
    keyword = q.strip()[:100]
    hits = await repository.search_all(session, keyword) if keyword else []
    hit_total = sum(item.match_count for item in hits)
    total_rows = sum(item.row_count for item in summaries)
    return templates.TemplateResponse(
        request,
        "database_overview.html",
        {
            "admin_email": admin_email,
            "summaries": summaries,
            "table_count": len(summaries),
            "total_rows": total_rows,
            "q": keyword,
            "hits": hits,
            "hit_total": hit_total,
            "active": "database",
        },
    )


@router.get("/database/search", response_class=HTMLResponse)
async def database_search(
    request: Request,
    q: str = "",
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """跨表搜索：在全部表的全部可搜索字段中查找同一关键词。

    必须先于 `/database/{table_name}` 注册，避免把 search 当成表名。
    """
    keyword = q.strip()[:100]
    hits = await repository.search_all(session, keyword) if keyword else []
    total = sum(item.match_count for item in hits)
    return templates.TemplateResponse(
        request,
        "database_search.html",
        {
            "admin_email": admin_email,
            "active": "database",
            "q": keyword,
            "hits": hits,
            "total": total,
        },
    )


@router.get("/database/{table_name}", response_class=HTMLResponse)
async def database_table(
    request: Request,
    table_name: str,
    page: int = Query(1, ge=1),
    q: str = "",
    column: str = "",
    fields: list[str] = Query(default=[]),
    sort: str = "",
    direction: str = Query(default="", alias="dir"),
    view: int = 0,
    view_reset: int = 0,
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """渲染单表分页数据；支持搜索、选择显示字段与排序。

    字段与排序偏好按表分别保存在长期 Cookie，下次打开仍沿用。
    """
    table = repository.get_table(table_name)
    if table is None:
        raise HTTPException(status_code=404, detail="数据表不存在")

    searchable = repository.searchable_columns(table)
    if column and column not in searchable:
        raise HTTPException(status_code=400, detail="搜索字段不存在")

    columns = [table_column.key for table_column in table.columns]
    sortable = repository.sortable_columns(table)
    pk_key = repository.primary_key_column(table).key
    field_options = {key: key for key in columns}
    sort_options = {key: key for key in sortable}
    page_key = f"database:{table_name}"

    if view_reset:
        options = ViewOptions(tuple(columns), pk_key, False)
        preference = None
    else:
        options, preference = resolve_view_options(
            request,
            page_key,
            fields=fields,
            sort=sort,
            direction=direction,
            save=bool(view),
            allowed_fields=field_options,
            default_fields=columns,
            allowed_sorts=sort_options or {pk_key: pk_key},
            default_sort=pk_key,
            default_descending=False,
        )

    visible_columns = [key for key in options.fields if key in columns]
    if pk_key not in visible_columns:
        visible_columns.insert(0, pk_key)

    keyword = q.strip()[:100]
    total = await repository.count_rows(session, table, keyword, column)
    pages = max(1, math.ceil(total / PAGE_SIZE))
    current = min(page, pages)
    rows = await repository.fetch_rows(
        session,
        table,
        (current - 1) * PAGE_SIZE,
        PAGE_SIZE,
        query=keyword,
        column_name=column,
        sort_column=options.sort,
        descending=options.descending,
    )
    binary_columns = repository.binary_columns(table)

    params: list[tuple[str, str]] = []
    if keyword:
        params.append(("q", keyword))
    if column:
        params.append(("column", column))
    extra_query = f"&{urlencode(params)}" if params else ""

    view_rows = [
        {
            "pk": str(row.get(pk_key, "")),
            "cells": [
                cell
                for cell in _build_cells(table, row, binary_columns, preview=True)
                if cell["column"] in visible_columns
            ],
        }
        for row in rows
    ]

    response = templates.TemplateResponse(
        request,
        "database_table.html",
        {
            "admin_email": admin_email,
            "active": "database",
            "table_name": table_name,
            "comment": repository.comment(table_name),
            "columns": columns,
            "visible_columns": visible_columns,
            "search_columns": searchable,
            "rows": view_rows,
            "total": total,
            "page": current,
            "pages": pages,
            "q": keyword,
            "column": column,
            "extra_query": extra_query,
            "view": options,
            "field_options": field_options,
            "sort_options": sort_options,
        },
    )
    if preference is not None:
        save_view_preference(response, request, page_key, preference)
    elif view_reset:
        clear_view_preference(response, request, page_key)
    return response


@router.get("/database/{table_name}/{pk_value}", response_class=HTMLResponse)
async def database_row(
    request: Request,
    table_name: str,
    pk_value: str,
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> HTMLResponse:
    """渲染单行完整内容。"""
    table = repository.get_table(table_name)
    if table is None:
        raise HTTPException(status_code=404, detail="数据表不存在")

    row = await repository.fetch_row(session, table, pk_value)
    if row is None:
        raise HTTPException(status_code=404, detail="记录不存在")

    cells = _build_cells(
        table,
        row,
        repository.binary_columns(table),
        preview=False,
    )
    return templates.TemplateResponse(
        request,
        "database_row.html",
        {
            "admin_email": admin_email,
            "active": "database",
            "table_name": table_name,
            "pk_value": pk_value,
            "cells": cells,
        },
    )


@router.get("/database/{table_name}/{pk_value}/blob/{column_name}")
async def database_blob(
    table_name: str,
    pk_value: str,
    column_name: str,
    admin_email: str = Depends(require_admin),
    session: AsyncSession = Depends(get_session),
) -> Response:
    """下载二进制列（附件、原始邮件等）。"""
    del admin_email
    table = repository.get_table(table_name)
    if table is None:
        raise HTTPException(status_code=404, detail="数据表不存在")

    data = await repository.fetch_blob(session, table, pk_value, column_name)
    if data is None:
        raise HTTPException(status_code=404, detail="内容不存在")

    filename = f"{table_name}-{pk_value}-{column_name}.bin"
    return Response(
        content=data,
        media_type="application/octet-stream",
        headers={"Content-Disposition": f'attachment; filename="{filename}"'},
    )
